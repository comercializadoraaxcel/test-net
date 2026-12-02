import os
import platform
import subprocess
import urllib.parse
import webbrowser
import re
import socket
import ipaddress
import concurrent.futures
import time
from datetime import datetime


# ============================================================
# CONFIGURACIÓN
# ============================================================

ARCHIVO_LOG = "historial_red.txt"

TIMEOUT_PING = 700
MAX_WORKERS = 50

# Puertos que ayudan a identificar routers / access points
PUERTOS_ROUTER = [53, 80, 443, 8080, 8443]


MENSAJE_ALERTA = (
    "⚠️ [ALERTA DE RED]\n"
    "Uno de los pisos está presentando fallas de internet. "
    "Estamos revisando la situación."
)

MENSAJE_GENERAL = (
    "🚨 [ALERTA GENERAL DE RED]\n"
    "Se ha detectado una posible caída general de internet en la oficina. "
    "Estamos revisando la situación."
)


# ============================================================
# LOG
# ============================================================
def registrar_en_log(texto):

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    entrada = f"[{timestamp}] {texto}\n"

    try:

        ruta_log = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            ARCHIVO_LOG
        )

        with open(ruta_log, "a", encoding="utf-8") as f:
            f.write(entrada)

    except Exception:
        pass
# ============================================================
# HORARIO LABORAL
# ============================================================
def esta_en_horario_laboral():

    ahora = datetime.now()

    if ahora.weekday() > 4:
        return False

    inicio = datetime.strptime(
        "07:30:00",
        "%H:%M:%S"
    ).time()

    fin = datetime.strptime(
        "17:00:00",
        "%H:%M:%S"
    ).time()

    return inicio <= ahora.time() <= fin
# ============================================================
# OBTENER RED ACTUAL DE WINDOWS
# ============================================================
def obtener_configuracion_red():

    """
    Obtiene automáticamente:
    - IP del PC
    - Gateway
    - Red /24

    Ejemplo:
    PC      192.168.1.168
    Gateway 192.168.1.254
    Red     192.168.1.0/24
    """

    try:

        resultado = subprocess.check_output(
            "ipconfig",
            shell=True,
            text=True,
            encoding="cp850",
            errors="ignore"
        )

        ips = re.findall(
            r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)",
            resultado
        )

        # Ignorar interfaces virtuales típicas
        ips_validas = [
            ip for ip in ips
            if not ip.startswith("172.")
            and not ip.startswith("169.254.")
        ]

        if not ips_validas:
            return None, None, None

        ip_local = ips_validas[0]

        # Obtener gateway mediante route print
        route = subprocess.check_output(
            "route print -4",
            shell=True,
            text=True,
            encoding="cp850",
            errors="ignore"
        )

        gateway_match = re.search(
            r"0\.0\.0\.0\s+0\.0\.0\.0\s+"
            r"(\d+\.\d+\.\d+\.\d+)",
            route
        )

        gateway = (
            gateway_match.group(1)
            if gateway_match
            else None
        )

        red = ipaddress.ip_network(
            f"{ip_local}/24",
            strict=False
        )

        return ip_local, gateway, red

    except Exception as e:

        registrar_en_log(
            f"ERROR obteniendo configuración: {e}"
        )

        return None, None, None
# ============================================================
# PING
# ============================================================
def hacer_ping(ip):

    startupinfo = None

    if platform.system().lower() == "windows":

        startupinfo = subprocess.STARTUPINFO()

        startupinfo.dwFlags |= (
            subprocess.STARTF_USESHOWWINDOW
        )

    try:

        resultado = subprocess.run(
            [
                "ping",
                "-n", "1",
                "-w", str(TIMEOUT_PING),
                str(ip)
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startupinfo=startupinfo
        )

        return resultado.returncode == 0

    except Exception:
        return False
# ============================================================
# DESCUBRIMIENTO DE TODA LA RED
# ============================================================
def descubrir_red(red):

    """
    Hace ping a todas las IP de la subred.

    Esto también obliga a Windows a poblar
    su tabla ARP.
    """

    activos = []

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        futuros = {
            executor.submit(
                hacer_ping,
                str(ip)
            ): str(ip)

            for ip in red.hosts()
        }

        for futuro in concurrent.futures.as_completed(
            futuros
        ):

            ip = futuros[futuro]

            try:

                if futuro.result():
                    activos.append(ip)

            except Exception:
                pass

    return activos
# ============================================================
# LEER ARP
# ============================================================
def obtener_tabla_arp(red):

    try:

        resultado = subprocess.check_output(
            "arp -a",
            shell=True,
            text=True,
            encoding="cp850",
            errors="ignore"
        )

    except Exception:
        return {}

    patron = re.compile(
        r"(\d+\.\d+\.\d+\.\d+)\s+"
        r"([0-9a-fA-F]{2}(?:-[0-9a-fA-F]{2}){5})"
    )

    dispositivos = {}

    for ip, mac in patron.findall(resultado):

        try:

            if ipaddress.ip_address(ip) in red:

                dispositivos[ip] = (
                    mac.upper()
                )

        except ValueError:
            pass

    return dispositivos
# ============================================================
# PROBAR PUERTO
# ============================================================
def puerto_abierto(ip, puerto):

    try:

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        ) as sock:

            sock.settimeout(0.35)

            return (
                sock.connect_ex(
                    (ip, puerto)
                ) == 0
            )

    except Exception:
        return False
# ============================================================
# ANALIZAR DISPOSITIVO
# ============================================================
def analizar_dispositivo(ip, mac, gateway):

    puertos = []

    for puerto in PUERTOS_ROUTER:

        if puerto_abierto(ip, puerto):
            puertos.append(puerto)

    score = 0

    # Gateway = router principal
    if ip == gateway:
        score += 10

    # DNS
    if 53 in puertos:
        score += 3

    # Interfaces web
    if 80 in puertos:
        score += 2

    if 443 in puertos:
        score += 2

    if 8080 in puertos:
        score += 1

    if 8443 in puertos:
        score += 1

    return {
        "ip": ip,
        "mac": mac,
        "puertos": puertos,
        "score": score
    }
# ============================================================
# BUSCAR ROUTERS / AP AUTOMÁTICAMENTE
# ============================================================
def detectar_routers(red, gateway):

    print("Escaneando red...")

    # Primero llenar ARP
    descubrir_red(red)

    tabla_arp = obtener_tabla_arp(red)

    dispositivos = []

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=20
    ) as executor:

        futuros = []

        for ip, mac in tabla_arp.items():

            futuros.append(
                executor.submit(
                    analizar_dispositivo,
                    ip,
                    mac,
                    gateway
                )
            )

        for futuro in concurrent.futures.as_completed(
            futuros
        ):

            try:

                dispositivos.append(
                    futuro.result()
                )

            except Exception:
                pass

    dispositivos.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    return dispositivos
# ============================================================
# MOSTRAR RESULTADOS
# ============================================================
def mostrar_dispositivos(dispositivos):

    print()
    print("=" * 70)
    print(" DISPOSITIVOS DE RED DETECTADOS")
    print("=" * 70)

    for d in dispositivos:

        print(
            f"{d['ip']:<16} "
            f"{d['mac']:<20} "
            f"Puertos: {str(d['puertos']):<20} "
            f"Score: {d['score']}"
        )
# ============================================================
# SELECCIONAR EQUIPOS A MONITOREAR
# ============================================================
def obtener_equipos_red(
    dispositivos,
    gateway
):

    """
    Seleccionamos:

    1. Gateway principal.
    2. Dispositivos con interfaz web/DNS que
       parecen equipos de infraestructura.

    Máximo 3 equipos porque actualmente
    esperamos 3 routers/AP.
    """

    candidatos = []

    # Gateway siempre primero
    for d in dispositivos:

        if d["ip"] == gateway:
            candidatos.append(d)
            break

    # Otros candidatos
    for d in dispositivos:

        if d["ip"] == gateway:
            continue

        if d["score"] >= 2:

            candidatos.append(d)

        if len(candidatos) >= 3:
            break

    return candidatos
# ============================================================
# WHATSAPP
# ============================================================
def abrir_whatsapp_con_mensaje(texto):

    mensaje = urllib.parse.quote(texto)

    url = (
        f"https://wa.me/?text={mensaje}"
    )

    try:
        webbrowser.open(url)

    except Exception:
        pass
# ============================================================
# MAIN
# ============================================================
def main():

    if not esta_en_horario_laboral():
        return

    print()
    print("=" * 70)
    print(" MONITOR DE RED AXCEL")
    print("=" * 70)
    # --------------------------------------------------------
    # Detectar configuración
    # --------------------------------------------------------
    ip_local, gateway, red = (
        obtener_configuracion_red()
    )

    if not red:
        registrar_en_log(
            "ERROR | No fue posible determinar la red."
        )
        return

    print()
    print(f"PC      : {ip_local}")
    print(f"Gateway : {gateway}")
    print(f"Red     : {red}")

    # --------------------------------------------------------
    # Detectar infraestructura
    # --------------------------------------------------------
    dispositivos = detectar_routers(
        red,
        gateway
    )

    mostrar_dispositivos(
        dispositivos
    )

    # --------------------------------------------------------
    # Elegir routers/AP
    # --------------------------------------------------------
    equipos = obtener_equipos_red(
        dispositivos,
        gateway
    )

    print()
    print("=" * 70)
    print(" EQUIPOS QUE SERÁN MONITOREADOS")
    print("=" * 70)

    for equipo in equipos:
        print(
            f"{equipo['ip']} "
            f"| {equipo['mac']} "
            f"| Score {equipo['score']}"
        )

    # --------------------------------------------------------
    # Validación
    # --------------------------------------------------------
    if len(equipos) < 3:
        registrar_en_log(
            "ADVERTENCIA | "
            f"Solo se detectaron {len(equipos)} "
            "equipos candidatos."
        )

        # No generar alerta todavía porque podría
        # tratarse simplemente de un problema
        # durante el descubrimiento.
        return

    # --------------------------------------------------------
    # Comprobar conectividad
    # --------------------------------------------------------
    caidos = []
    for equipo in equipos:
        if not hacer_ping(
            equipo["ip"]
        ):
            caidos.append(equipo)

    # --------------------------------------------------------
    # TODO OK
    # --------------------------------------------------------
    if not caidos:
        detalle = " | ".join(
            f"{e['ip']} [{e['mac']}]"
            for e in equipos
        )

        registrar_en_log(
            f"OK | Infraestructura detectada: {detalle}"
        )

        return

    # --------------------------------------------------------
    # FALLO DETECTADO - REINTENTAR AL MINUTO
    # --------------------------------------------------------

    detalle_caidos = " | ".join(
        f"{e['ip']} [{e['mac']}]"
        for e in caidos
    )

    registrar_en_log(
        "FALLO DE RED | "
        f"Equipos sin respuesta: {detalle_caidos}"
    )

    print()
    print("⚠️  Fallo detectado. Reintentando en 1 minuto para confirmar...")
    print("    (Solo se alertará si persiste tras este reintento)")

    time.sleep(60)
    # --------------------------------------------------------
    # Comprobar nuevamente tras reintento
    # --------------------------------------------------------
    caidos_confirmados = []

    for equipo in equipos:
        if not hacer_ping(equipo["ip"]):
            caidos_confirmados.append(equipo)

    # Si tras el reintento todos responden -> recuperación
    if not caidos_confirmados:
        registrar_en_log(
            "RECUPERADO | Todos los equipos volvieron a responder tras reintento de 1 minuto."
        )

        print()
        print("✅  Conectividad restablecida. No se envía alerta.")

        return

    # Si tras el reintento siguen caídos -> confirmar fallo y alertar
    detalle_caidos_confirmados = " | ".join(
        f"{e['ip']} [{e['mac']}]"
        for e in caidos_confirmados
    )

    registrar_en_log(
        "FALLO CONFIRMADO | "
        f"Equipos sin respuesta tras reintento: {detalle_caidos_confirmados}"
    )

    print()
    print("🚨  El fallo persiste tras el reintento. Enviando alerta por WhatsApp...")

    if len(caidos_confirmados) == len(equipos):
        abrir_whatsapp_con_mensaje(
            MENSAJE_GENERAL
        )
    else:
        abrir_whatsapp_con_mensaje(
            MENSAJE_ALERTA
        )


if __name__ == "__main__":
    main()
