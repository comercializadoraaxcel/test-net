# Monitor de Red AXCEL

Script de Windows que detecta automáticamente la red local, identifica los
routers / access points, los monitoriza y envía un aviso por WhatsApp si
dejan de responder.

**Comportamiento actual**

1. Solo trabaja de **lunes a viernes, de 07:30 a 17:00**.
2. Detecta la IP del PC, el gateway y la red `/24` con `ipconfig` / `route print`.
3. Hace ping a toda la subred para poblar la tabla ARP.
4. Selecciona hasta 3 equipos (gateway + los de mayor puntuación).
5. Si alguno no responde, **espera 1 minuto y vuelve a comprobar**.
   - Si vuelve a responder → registra `RECUPERADO` y **no envía nada**.
   - Si sigue sin responder → registra `FALLO CONFIRMADO` y abre WhatsApp
     con el mensaje de alerta.
6. Todo queda registrado en `historial_red.txt`.

> ⚠️ El archivo es `.pyw`, por lo que **no abre consola**: los `print()` no se
> ven. Para depurar, ejecútalo con `python.exe` desde una terminal.

---

## 1. Requisitos

- Windows 10/11.
- Python 3 instalado (marcar **Add Python to PATH** durante la instalación).
- Acceso interactivo al escritorio del usuario (necesario para que
  `webbrowser.open()` abra el navegador con WhatsApp).

Comprobar la instalación:

```cmd
python --version
where python
where pythonw
```

---

## 2. Probar manualmente antes de programarlo

Desde una terminal en la carpeta del script:

```cmd
cd /d C:\Users\USUARIO\Projectos\test_net
python testing.pyw
```

Revisar el resultado:

```cmd
type historial_red.txt
```

Si estás fuera del horario laboral, el script termina sin hacer nada: ese
comportamiento es normal. Para probar, cambia temporalmente
`esta_en_horario_laboral()` para que devuelva `True`.

Tiempo estimado de una ejecución: el escaneo + el reintento de 60 s,
aproximadamente **1 a 2 minutos**.

---

## 3. Programarlo en el Programador de tareas (recomendado)

La idea es ejecutarlo **cada 5 minutos** durante todo el día; el propio script
ya se encarga de ignorar el horario nocturno y los fines de semana. Así no
dependemos de que el PC esté encendido a una hora concreta.

### Paso a paso (interfaz gráfica)

1. Pulsar `Win + R`, escribir `taskschd.msc` y Enter.
2. Panel derecho → **Crear tarea básica** (o **Crear tarea** para más opciones).
3. Nombre: `MonitorRedAXCEL`.
4. Desencadenador:
   - **Al iniciar sesión**, o bien
   - **Diariamente** a las 07:30, con casilla *Repetir tarea cada* **5 minutos**
     durante **1 día**.
5. Acción: **Iniciar un programa**.
   - **Programa o script**: ruta completa a `pythonw.exe`, p. ej.
     `C:\Users\USUARIO\AppData\Local\Programs\Python\Python312\pythonw.exe`
     (ajusta el número de versión; también puede servir `C:\Python312\pythonw.exe`).
   - **Agregar argumentos**: ruta al script entre comillas
     `"C:\Users\USUARIO\Projectos\test_net\testing.pyw"`
   - **Iniciar en**: `C:\Users\USUARIO\Projectos\test_net`
     (importante: así `historial_red.txt` se crea siempre en la carpeta correcta).
6. Condiciones:
   - **Desmarcar** *Iniciar la tarea solo si el equipo está alimentado por CA*
     si es un portátil.
7. Configuración:
   - *Si la tarea ya está en ejecución* → **No iniciar una nueva instancia**.
     Esto evita solapamientos, porque cada ejecución duerme 60 segundos.
8. Seguridad:
   - Seleccionar **Ejecutar solo cuando el usuario haya iniciado sesión**.
     No elegir *Ejecutar con independencia de que el usuario haya iniciado
     sesión o no*: sin sesión interactiva no se podrá abrir WhatsApp.
   - *Ejecutar con los privilegios más altos*: opcional. `ping`, `arp -a` y
     `route print` normalmente funcionan sin administrador.

### Alternativa por línea de comandos (CMD)

```cmd
schtasks /Create /TN "MonitorRedAXCEL" /TR "\"C:\Users\USUARIO\AppData\Local\Programs\Python\Python312\pythonw.exe\" \"C:\Users\USUARIO\Projectos\test_net\testing.pyw\"" /SC MINUTE /MO 5 /F
```

> Ejecutar desde **CMD**, no desde PowerShell (loscomillas se interpretan distinto).

Comprobar que se creó:

```cmd
schtasks /Query /TN "MonitorRedAXCEL" /V /FO LIST
```

Ejecutar una prueba ahora mismo:

```cmd
schtasks /Run /TN "MonitorRedAXCEL"
```

### Alternativa por PowerShell

```powershell
$pyw     = "C:\Users\USUARIO\Projectos\test_net\testing.pyw"
$pythonw = "C:\Users\USUARIO\AppData\Local\Programs\Python\Python312\pythonw.exe"

$a = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$pyw`"" -WorkingDirectory "C:\Users\USUARIO\Projectos\test_net"
$t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$p = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$s = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable

Register-ScheduledTask -TaskName "MonitorRedAXCEL" -Action $a -Trigger $t -Principal $p -Settings $s -Force
```

---

## 4. Verificación y mantenimiento

- El historial se escribe en
  `C:\Users\USUARIO\Projectos\test_net\historial_red.txt`.
- Líneas esperadas: `OK`, `ADVERTENCIA`, `FALLO DE RED`,
  `RECUPERADO` y `FALLO CONFIRMADO`.
- **Solo** las líneas `FALLO CONFIRMADO` deberían abrir WhatsApp.
- Si el equipo se apaga, la opción *Iniciar la tarea lo antes posible*
  (`-StartWhenAvailable`) hace que se ejecute al volver.

### Cambiar intervalos

En `testing.pyw`:

| Constante | Significado | Valor actual |
|---|---|---|
| `TIMEOUT_PING` | Espera del ping en ms | `700` |
| `MAX_WORKERS` | Hilos para escanear la red | `50` |
| `PUERTOS_ROUTER` | Puertos para puntuar equipos | `53, 80, 443, 8080, 8443` |

El reintento de 1 minuto está en `time.sleep(60)` dentro de `main()`.
Si cambias ese valor, ajusta también la repetición de la tarea para que
siempre sea mayor.

---

## 5. Solución de problemas

| Síntoma | Causa probable | Solución |
|---|---|---|
| No se ve ninguna ventana | Es `.pyw` | Normal. Revisa `historial_red.txt`. |
| `No fue posible determinar la red` | `ipconfig` / `route print` con otro idioma | Ejecutar con `python.exe` y revisar el error en el log. |
| Aparece solo `ADVERTENCIA` | Menos de 3 candidatos | Comprobar que los AP responden al ping y tienen puerto web/DNS abierto. |
| WhatsApp no se abre | Tarea configurada como "independientemente de que el usuario haya iniciado sesión" | Cambiar a "Ejecutar solo cuando el usuario haya iniciado sesión". |
| Varias ejecuciones a la vez | Repetición demasiado corta | Marcar "No iniciar una nueva instancia" y repetir cada 5 min. |
| Los ping fallan siempre | Firewall que bloquea ICMP | Probar `ping` manual contra el gateway. |
| Muchas líneas `FALLO` y `RECUPERADO` | Equipos inestables | Aumentar el reintento a 120 s. |

---

## 6. Desinstalar / pausar

Pausar:

```cmd
schtasks /Change /TN "MonitorRedAXCEL" /DISABLE
```

Eliminar:

```cmd
schtasks /Delete /TN "MonitorRedAXCEL" /F
```

También se puede hacer clic derecho sobre la tarea en `taskschd.msc` →
**Deshabilitar** o **Eliminar**.
