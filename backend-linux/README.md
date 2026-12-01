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

## Versión AppImage Portable

Esta carpeta contiene el backend listo para empaquetar como AppImage. El AppImage es un archivo ejecutable portable que funciona en cualquier distribución Linux basada en Debian/Ubuntu sin necesidad de instalar Python.

### Uso con AppImage

1. Ejecuta el AppImage directamente:
   ```bash
   ./spufy-backend.AppImage
   ```

2. El backend arrancará en `http://0.0.0.0:8000`

3. Para escanear música:
   ```bash
   curl -X POST "http://localhost:8000/api/scan?folder=/ruta/a/tu/musica"
   ```

### Variables de Entorno

- `PUFY_HOST`: IP a escuchar (default: 0.0.0.0)
- `PUFY_PORT`: Puerto (default: 8000)
- `PUFY_MUSIC_FOLDER`: Carpeta de música (default: /var/music)
- `PUFY_WORKERS`: Número de workers Uvicorn (default: 1)
- `PUFY_ENRICH_ON_SCAN`: Habilitar enriquecimiento automático (default: 1)
- `PUFY_LYRICS_ENABLED`: Buscar letras automáticamente (default: 1)
- `PUFY_COVERS_ENABLED`: Buscar portadas automáticamente (default: 1)
- `PUFY_ACOUSTID_KEY`: Clave API AcoustID (opcional)

## API Endpoints

- `GET /api/health` - Estado del servidor y uso de memoria
- `GET /api/home` - Catálogo de canciones
- `GET /api/playlists/{id}` - Detalles de playlist
- `GET /api/stream/{track_id}` - Streaming de audio con soporte HTTP Range
- `GET /api/cover/{track_id}` - Portada de canción
- `GET /api/lyrics/{track_id}` - Letra de canción
- `POST /api/scan` - Escanear carpeta de música

## Desarrollo

Para desarrollar localmente:

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Compilación AppImage

Para generar el AppImage portable:

### Opción 1: Script Python (Recomendado)

```bash
python3 create_portable.py
```

Esto generará:
- `spufy-linux-portable.zip` - Distribución portátil con Python embebido
- `spufy-backend.AppImage` - AppImage ejecutable

### Opción 2: PyInstaller

```bash
# Instalar PyInstaller
pip install pyinstaller

# Compilar
pyinstaller --onefile \
    --name spufy-backend \
    --add-data "data:./data" \
    main.py
```

### Opción 3: Script shell

```bash
chmod +x build_appimage.py
python3 build_appimage.py
```

### Verificar el build

```bash
# Ver estado del servidor
curl http://localhost:8000/api/health

# Escanear música
curl -X POST "http://localhost:8000/api/scan?folder=/ruta/a/tu/musica"
```

## Licencia

Este proyecto es de código abierto. Consulta el archivo LICENSE para más detalles.