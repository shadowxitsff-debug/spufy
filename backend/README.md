# Spufy - Plataforma Privada de Streaming Musical

Backend ultra-ligero para Debian Linux diseñado para servidores con recursos limitados (Core 2 Duo, 2GB RAM).

## Características

- **Ultra-ligero**: Menos de 10MB de RAM en uso
- **Sin dependencias pesadas**: Solo FastAPI, Uvicorn, mutagen (HTTP con stdlib)
- **Almacenamiento JSON atómico**: Sin bases de datos pesadas
- **Streaming HTTP Range**: Soporte completo para precarga del navegador
- **Backups rotativos**: Máximo 3 backups automáticos por archivo
- **Índices en memoria**: Búsquedas O(1) instantáneas
- **Reconocimiento automático**: metadatos + MusicBrainz + AcoustID opcional
- **Letras automáticas**: lyrics.ovh / Lyrist, guardadas junto a la canción
- **Portadas automáticas**: carátula embebida, iTunes y Cover Art Archive
- **Playlists solo en el frontend**: el backend no las crea ni las almacena

## Requisitos del Sistema

- Debian Linux (probado en Debian 10/11)
- Python 3.8+
- Intel Core 2 Duo
- 2GB RAM (recomendado 512MB para el proceso)

## Instalación

### 1. Crear usuario dedicado

```bash
sudo useradd -r -s /bin/false spufy
```

### 2. Instalar Python y dependencias

```bash
# Actualizar sistema
sudo apt update && sudo apt upgrade -y

# Instalar Python 3 y pip
sudo apt install -y python3 python3-pip python3-venv

# Crear entorno virtual
sudo mkdir -p /opt/spufy
sudo chown spufy:spufy /opt/spufy
sudo -u spufy python3 -m venv /opt/spufy/venv
```

### 3. Copiar código de Spufy

```bash
# En el servidor
sudo cp -r /ruta/de/spufy-backend/* /opt/spufy/
sudo chown -R spufy:spufy /opt/spufy
```

### 4. Instalar dependencias Python

```bash
sudo -u spufy /opt/spufy/venv/bin/pip install --no-cache-dir -r requirements.txt
```

### 5. Configurar carpeta de música

```bash
# Crear carpeta para música
sudo mkdir -p /var/music
sudo chown spufy:spufy /var/music

# O subir archivos de música
sudo -u spufy mkdir -p /var/music/MiPlaylist
sudo -u spufy cp /ruta/a/mis/canciones/* /var/music/MiPlaylist/
```

### 5b. (Opcional) Huella acústica para canciones sin etiquetas

El reconocimiento por huella usa Chromaprint (`fpcalc`) + AcoustID. Es
opcional: si no está instalado, Spufy usa metadatos y MusicBrainz.

```bash
sudo apt install -y libchromaprint-tools
# Obtén una clave gratuita en https://acoustid.org/new-application
# y configúrala como PUFY_ACOUSTID_KEY en el servicio.
```

### 6. Instalar como servicio systemd

```bash
# Copiar servicio
sudo cp /opt/spufy/spufy.service /etc/systemd/system/

# Recargar systemd
sudo systemctl daemon-reload

# Habilitar e iniciar
sudo systemctl enable spufy
sudo systemctl start spufy

# Verificar estado
sudo systemctl status spufy
```

### 7. Escanear música (primer escaneo)

```bash
# Escaneo sin token (por defecto)
curl -X POST "http://localhost:8000/api/scan?folder=/var/music"

# Si configuraste PUFY_SCAN_TOKEN, añade el header:
# -H "X-Scan-Token: TU_TOKEN_SEGURO_AQUI"
```

## Configuración

### Variables de Entorno

| Variable | Descripción | Por defecto |
|----------|-------------|-------------|
| `PUFY_HOST` | IP de escucha | `0.0.0.0` |
| `PUFY_PORT` | Puerto HTTP | `8000` |
| `PUFY_WORKERS` | Workers Uvicorn | `1` |
| `PUFY_MUSIC_FOLDER` | Carpeta de música | `/var/music` |
| `PUFY_SCAN_TOKEN` | Token opcional para escaneo (si está vacío, no se pide) | vacío |
| `PUFY_ENRICH_ON_SCAN` | Reconocer/letra/portada al escanear | `1` |
| `PUFY_LYRICS_ENABLED` | Buscar letras automáticamente | `1` |
| `PUFY_COVERS_ENABLED` | Buscar portadas automáticamente | `1` |
| `PUFY_MB_ALWAYS` | Consultar MusicBrainz siempre (más lento) | `0` |
| `PUFY_ACOUSTID_KEY` | Clave AcoustID (fingerprinting opcional) | vacío |
| `PUFY_COVERS_DIR` | Carpeta de portadas descargadas | `data/covers` |
| `PUFY_HTTP_TIMEOUT` | Timeout de red en segundos | `8` |
| `PUFY_USER_AGENT` | User-Agent para APIs externas | `Spufy/1.1 ...` |

### Ejemplo de configuración con valores seguros

```bash
# Editar servicio
sudo nano /etc/systemd/system/spufy.service

# Reemplazar:
# Environment=PUFY_SCAN_TOKEN=tu_token_super_secreto_12345  # opcional
Environment=PUFY_MUSIC_FOLDER=/media/music

# Recargar
sudo systemctl daemon-reload
sudo systemctl restart spufy
```

## Uso de API

### Health Check

```bash
curl http://localhost:8000/api/health
```

Respuesta:
```json
{
  "status": "healthy",
  "server": "spufy-backend",
  "memory": {"rss_mb": 45.2, "rss_kb": 46284},
  "timestamp": "2024-01-15T10:00:00.000000Z",
  "version": "1.1.0"
}
```

### Catálogo / Inicio

```bash
curl http://localhost:8000/api/home
```

Devuelve `tracks` (catálogo completo) y una vista efímera `library` dentro de
`playlists` para compatibilidad con el cliente actual. No se guarda ninguna
playlist en el servidor.

### Obtener playlist (compatibilidad)

```bash
curl http://localhost:8000/api/playlists/library
curl http://localhost:8000/api/playlists/{playlist_id}
```

`library` devuelve el catálogo actual. Las playlists de usuario las gestiona
el frontend; el backend no las crea, modifica ni registra accesos.

### Streaming Audio (con Range)

```bash
# Descargar primeros 64KB para precarga
curl -H "Range: bytes=0-65535" http://localhost:8000/api/stream/{track_id} -o chunk.mp3
```

### Obtener Portada

```bash
curl -I http://localhost:8000/api/cover/{track_id}
# Usa Cache-Control y ETag del navegador
```

La portada se guarda localmente durante el escaneo (carátula embebida, iTunes
o Cover Art Archive). Si solo existe la URL oficial, el endpoint redirige a ella.

### Obtener Letra

```bash
curl http://localhost:8000/api/lyrics/{track_id}
```

```json
{
  "track_id": "track_...",
  "available": true,
  "lyrics": "Is this the real life?...",
  "source": "lyrics.ovh"
}
```

Si no se encontró letra: `available: false` y `lyrics: ""`. Nunca se inventa
contenido.

### Escanear Música

```bash
# Sin token (por defecto)
curl -X POST "http://localhost:8000/api/scan?folder=/var/music"

# Solo si configuraste PUFY_SCAN_TOKEN:
# curl -X POST "http://localhost:8000/api/scan?folder=/var/music" \
#   -H "X-Scan-Token: tu_token_secreto"
```

Durante el escaneo, cada canción nueva o incompleta se reconoce
automáticamente:

1. Se leen los tags con **mutagen**.
2. Si faltan título/artista/álbum, se consulta **MusicBrainz** (umbral de
   confianza conservador para evitar asignaciones erróneas).
3. Si sigue siendo ambiguo y hay `fpcalc` + `PUFY_ACOUSTID_KEY`, se usa la
   huella acústica (**AcoustID**).
4. Se obtiene la portada (embebida → iTunes → Cover Art Archive).
5. Se busca la letra y se asocia a la canción correcta.
6. Se omiten duplicados (mismo MusicBrainz ID o mismo artista+título+duración).

El escaneo corre en un hilo aparte, por lo que el streaming y `/api/health`
siguen respondiendo. No se crean playlists.

## Estructura de Archivos

```
/opt/spufy/
├── main.py              # Servidor FastAPI principal
├── requirements.txt     # Dependencias Python
├── spufy.service        # Archivo de servicio systemd
├── README.md            # Este archivo
├── data/
│   ├── __init__.py
│   ├── repository.py    # Motor de almacenamiento JSON
│   ├── scanner.py       # Scanner de música con mutagen
│   ├── enrichment.py    # Reconocimiento, letras y portadas
│   ├── tracks.json      # Índice de tracks (incluye letra)
│   ├── playlists.json   # Legado de solo lectura (no se reescribe)
│   ├── stats.json       # Estadísticas de uso
│   └── covers/          # Portadas descargadas (se crea al escanear)
└── backups/             # Backups rotativos (max 3)
    ├── tracks.json.bak.1
    ├── tracks.json.bak.2
    └── etc...
```

## Monitorización

### Ver logs del servicio

```bash
sudo journalctl -u spufy -f
```

### Uso de memoria

```bash
# Ver memoria del proceso
ps aux | grep spufy
cat /proc/$(pgrep -f "python.*main.py")/status | grep VmRSS
```

### Ver estadísticas de uso

```bash
# Acceder a stats (requiere ver datos JSON directamente)
sudo cat /opt/spufy/data/stats.json | python3 -m json.tool
```

## Seguridad

### Recomendaciones

1. **Proteger el escaneo**: Si el servidor está expuesto, define `PUFY_SCAN_TOKEN` con un valor único y seguro
2. **Firewall**: Solo expone puerto 8000 solo si es necesario
3. **HTTPS**: Usa nginx como reverse proxy con certbot
4. **Usuario dedicado**: El servicio corre como usuario `spufy`

### Ejemplo con nginx (proxy reverso)

```nginx
server {
    listen 80;
    server_name spufy.tudominio.com;
    
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

## Optimización para Core 2 Duo

- 1 worker únicamente
- Memory limit: 256MB máximo
- CPU quota: 50% máximo
- Process count limitado a 5
- Nice priority 19 (baja prioridad)
- Timeout de keep-alive: 30 segundos

## Migración a SQLite (Futuro)

El patrón Repository/Adapter está diseñado para migración fácil a SQLite:

```python
# En data/repository.py, cambiar:
from .sqlite_repository import SQLiteStorage

storage = SQLiteStorage('spufy.db')
```

## Uso desde Python (Cliente API)

### Ejemplo básico

```python
import requests

API_BASE = "http://localhost:8000/api"

# Health check
resp = requests.get(f"{API_BASE}/health")
print(resp.json())
# {'status': 'healthy', 'server': 'spufy-backend', ...}

# Listar playlists
resp = requests.get(f"{API_BASE}/home")
home = resp.json()
for playlist in home['playlists']:
    print(f"{playlist['title']} - {playlist['track_count']} tracks")

# Obtener playlist completa
resp = requests.get(f"{API_BASE}/playlists/{playlist_id}")
playlist = resp.json()
for track_id in playlist['tracks']:
    print(f"  {track_id}")

# Streaming con Range (precarga)
headers = {"Range": "bytes=0-65535"}
resp = requests.get(f"{API_BASE}/stream/{track_id}", headers=headers)
# resp.status_code == 206
# resp.headers['Content-Range'] == 'bytes 0-65535/1234567'

# Descargar portada
resp = requests.get(f"{API_BASE}/cover/{track_id}")
with open("cover.jpg", "wb") as f:
    f.write(resp.content)

# Escanear música (sin token por defecto)
resp = requests.post(f"{API_BASE}/scan?folder=/var/music")
print(resp.json())

# Si configuraste PUFY_SCAN_TOKEN:
# headers = {"X-Scan-Token": "tu_token"}
# resp = requests.post(f"{API_BASE}/scan?folder=/var/music", headers=headers)
```

### Cliente asíncrono con aiohttp

```python
import aiohttp
import asyncio

async def load_playlists():
    async with aiohttp.ClientSession() as session:
        async with session.get("http://localhost:8000/api/home") as resp:
            data = await resp.json()
            return data['playlists']

async def stream_audio(track_id, chunk_callback):
    headers = {"Range": "bytes=0-8191"}
    async with aiohttp.ClientSession() as session:
        async with session.get(f"http://localhost:8000/api/stream/{track_id}", headers=headers) as resp:
            async for chunk in resp.content.iter_chunked(1024):
                chunk_callback(chunk)

asyncio.run(load_playlists())
```

## Uso desde HTML/JavaScript

### Ejemplo básico de streaming

```html
<!DOCTYPE html>
<html>
<head>
    <title>Spufy Player</title>
</head>
<body>
    <div id="playlist"></div>
    <audio id="player" controls></audio>

    <script>
        const API = "http://localhost:8000/api";
        
        // Cargar playlists
        fetch(`${API}/home`)
            .then(r => r.json())
            .then(data => {
                const container = document.getElementById('playlist');
                data.playlists.forEach(p => {
                    const div = document.createElement('div');
                    div.innerHTML = `<h3>${p.title}</h3>`;
                    container.appendChild(div);
                });
            });
        
        // Play track (streaming con Range automático del navegador)
        function playTrack(trackId) {
            const player = document.getElementById('player');
            player.src = `${API}/stream/${trackId}`;
            // El navegador usa Range automáticamente para precarga
            player.play();
        }
    </script>
</body>
</html>
```

### Archivo demo completo

Ver `examples/demo.html` para un ejemplo funcional con:
- Health check visual
- Reproducción de tracks
- Streaming optimizado

## Próximos Pasos

1. **Escanear música**: `python3 scripts/init_example.py` (crea datos de prueba)
2. **Iniciar servidor**: `python3 main.py` o `systemctl start spufy`
3. **Ver API docs**: http://localhost:8000/api/docs
4. **Probar streaming**: Abrir `examples/demo.html` en navegador

## Licencia

MIT License - Uso libre para servidores privados