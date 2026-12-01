# Spufy Backend para Windows

Versión portátil del backend de Spufy. Funciona en cualquier Windows 10/11 de 64 bits **sin instalar Python ni dependencias**.

## Uso rápido (ejecutable con UI)

1. Copia `SpufyBackend.exe` a una carpeta con permisos de escritura
   (por ejemplo `C:\Spufy` o un USB).
2. Haz doble clic en `SpufyBackend.exe`.
3. Se abre automáticamente `http://127.0.0.1:8000/ui` en tu navegador.
4. La primera vez se crean junto al ejecutable:
   - `config.json` - configuración editable desde la UI.
   - `data\` - catalogo, letras, portadas y backups.
5. La consola muestra la ruta de datos, la carpeta de musica y el puerto real.

Si el puerto 8000 está ocupado, se usa el siguiente libre (8001, 8002).
Para detenerlo: cierra la ventana de la consola o pulsa `Ctrl+C`.

## Interfaz Web (UI)

Al iniciar, se abre `http://127.0.0.1:8000/ui` que incluye:

- **Configuracion General**: host, puerto, carpeta de musica, carpeta de datos.
- **Enriquecimiento Automatico**: habililitar/desabilitar letras y portadas.
- **Escanear Musica**: boton para escanear la carpeta configurada o seleccionar otra.
- **Estado del Servidor**: canciones totales, uso de memoria, puerto activo.
- **Guardado Automatico**: los cambios se guardan en `config.json`.

### Abrir la UI manualmente

Visita: `http://127.0.0.1:8000/ui`

### API Docs (documentacion interactiva)

Visita: `http://127.0.0.1:8000/api/docs`

## Configuracion (`config.json`)

```json
{
  "host": "0.0.0.0",
  "port": 8000,
  "music_folder": "",
  "data_dir": "",
  "enrich_on_scan": true,
  "lyrics_enabled": true,
  "covers_enabled": true,
  "open_browser": true
}
```

| Campo | Descripcion |
|---|---|
| `host` | `0.0.0.0` permite acceso desde la red local; `127.0.0.1` solo local. |
| `port` | Puerto HTTP preferido. Si está ocupado, se usa el siguiente libre. |
| `music_folder` | Vacio = `%USERPROFILE%\Music`. |
| `data_dir` | Vacio = `data\` junto al ejecutable. |
| `enrich_on_scan` | Reconocimiento, letras y portadas al escanear. |
| `lyrics_enabled` | Buscar letras (LRCLIB, lyrics.ovh, Lyrist). |
| `covers_enabled` | Buscar y descargar portadas. |
| `open_browser` | `true` abre `/ui`, `false` abre `/api/docs`. |

Si la carpeta del ejecutable no es escribible (por ejemplo `Program Files`),
la configuracion y los datos se guardan en `%LOCALAPPDATA%\Spufy`.

## Escanear musica

### Desde la UI

1. En la UI, ve a "Escanear Musica".
2. Introduce la carpeta o deja la configurada.
3. Haz clic en "Escanear carpeta".
4. La UI muestra progreso en tiempo real y resultados.

### Desde PowerShell (sin UI)

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/scan?folder=C:\Users\TU_USUARIO\Music"
```

### Con `curl`

```bat
curl -X POST "http://127.0.0.1:8000/api/scan?folder=C:\Users\TU_USUARIO\Music"
```

El escaneo **no pide token**.

### Stream SSE de progreso

Para monitorear el progreso en tiempo real:

```bat
curl -N "http://127.0.0.1:8000/api/scan/events?folder=C:\Users\TU_USUARIO\Music"
```

Cada linea es un evento SSE con formato JSON:
- `progress`: porcentaje (0-100)
- `total`: numero total de archivos
- `message`: texto del evento
- `type`: `info`, `ok`, `error`, `done`
- `done`: `true` cuando termina

## Endpoints principales

| Metodo | Ruta | Descripcion |
|---|---|---|
| GET | `/api/health` | Estado y memoria. |
| GET | `/api/home` | Catalogo completo. |
| GET | `/ui` | Interfaz web embebida. |
| GET | `/api/stream/{id}` | Audio con soporte Range. |
| GET | `/api/cover/{id}` | Portada. |
| GET | `/api/lyrics/{id}` | Letra y fuente. |
| GET | `/api/playlists/{id}` | Lista de reproduccion. |
| POST | `/api/scan?folder=...` | Escanear carpeta. |
| GET | `/api/scan/events?folder=...` | Stream SSE del escaneo. |
| GET | `/api/config` | Configuracion actual. |
| POST | `/api/config` | Guardar configuracion. |
| GET | `/api/docs` | Documentacion interactiva Swagger. |

Las playlists las gestiona el frontend; el backend no las crea ni almacena.

## Firewall

Si usas `"host": "0.0.0.0"`, Windows puede pedir permiso de firewall la
primera vez. Acepta solo en redes de confianza.

## Antivirus

Los `.exe` generados con PyInstaller a veces dan falsos positivos. Si ocurre,
añade una exclusion para la carpeta del ejecutable.

## Compilar el ejecutable

Requisitos: Python 3.9+ y conexion a Internet para instalar dependencias.

```bat
build_exe.bat
```

{o r -}

```powershell
powershell -ExecutionPolicy Bypass -File .\\build_exe.ps1
```

El resultado queda en `dist\\SpufyBackend.exe` y se copia a `SpufyBackend.exe`.

## Ejecutar desde el codigo fuente

```bat
run_source.bat
```

{o r -}

```bat
python -m pip install -r requirements.txt
python main.py
```

## Diferencias con la version Linux

- No usa `systemd`, `install.sh` ni token de escaneo.
- Los datos se guardan junto al ejecutable, no en `/opt/spufy/data`.
- El puerto se elige automaticamente si está ocupado.
- Incluye interfaz web embebida: accede via `http://localhost:8000/ui`.

## Archivos incluidos

| Archivo | Descripcion |
|---|---|
| `SpufyBackend.exe` | Ejecutable portatil (38.7 MB). |
| `frontend.html` | Interfaz web embebida (15.7 KB). |
| `main.py` | Codigo fuente del backend. |
| `spufy_config.py` | Configuracion portable. |
| `README.md` | Este archivo. |
| `requirements.txt` | Dependencias de Python. |
| `build_exe.bat` / `build_exe.ps1` | Scripts para compilar. |
| `config.example.json` | Ejemplo de configuracion. |