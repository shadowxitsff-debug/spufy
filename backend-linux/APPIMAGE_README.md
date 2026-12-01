# Spufy Backend Linux - AppImage Portable

## 📦 Archivos Generados

Esta carpeta contiene el backend Spufy listo para compilación en AppImage para Linux.

## 🚀 Opción 1: Compilar en Linux (Recomendado)

### Requisitos previos:
```bash
# En Debian/Ubuntu:
sudo apt update
sudo apt install python3 python3-pip python3-venv
```

### Pasos para generar el AppImage:

```bash
cd /ruta/a/backend-linux

# 1. Crear entorno virtual
python3 -m venv venv
source venv/bin/activate

# 2. Instalar dependencias
pip install pyinstaller fastapi uvicorn mutagen aiofiles python-multipart

# 3. Compilar
chmod +x generate_appimage.sh
./generate_appimage.sh

# Alternativamente:
python3 generate_appimage.py
```

### Resultado:
- `spufy-backend.AppImage` - Ejecutable portátil (funciona en cualquier Debian/Ubuntu)

## 🐳 Opción 2: Usar Docker

```bash
# Crear Dockerfile en backend-linux:
cat > Dockerfile << 'EOF'
FROM python:3.11-slim

WORKDIR /app
COPY . .

RUN pip install pyinstaller fastapi uvicorn mutagen aiofiles python-multipart

RUN pyinstaller --onefile \
    --name spufy-backend \
    --add-data "data:./data" \
    --hidden-import data.repository \
    --hidden-import data.scanner \
    --hidden-import data.enrichment \
    --hidden-import fastapi \
    --hidden-import uvicorn \
    main.py

RUN chmod +x dist/spufy-backend

ENTRYPOINT ["./dist/spufy-backend"]
EOF

# Compilar:
docker build -t spufy-backend .
docker run -p 8000:8000 spufy-backend
```

## ⚙️ Configuración del AppImage

### Variables de Entorno:

| Variable | Descripción | Default |
|----------|-------------|---------|
| `PUFY_HOST` | IP a escuchar | `0.0.0.0` |
| `PUFY_PORT` | Puerto | `8000` |
| `PUFY_MUSIC_FOLDER` | Carpeta de música | `/var/music` |
| `PUFY_WORKERS` | Workers Uvicorn | `1` |
| `PUFY_ENRICH_ON_SCAN` | Enriquecimiento | `1` |
| `PUFY_LYRICS_ENABLED` | Buscar letras | `1` |
| `PUFY_COVERS_ENABLED` | Buscar portadas | `1` |
| `PUFY_ACOUSTID_KEY` | Clave AcoustID | (vacío) |

### Ejemplo de uso:

```bash
# Ejecutar AppImage con configuración personalizada
PUFY_PORT=9000 PUFY_MUSIC_FOLDER=/home/user/Música ./spufy-backend.AppImage

# Escanear música
curl -X POST "http://localhost:8000/api/scan?folder=/home/user/Música"

# Verificar estado
curl http://localhost:8000/api/health
```

## 🔧 API Endpoints

- `GET /api/health` - Estado del servidor y memoria
- `GET /api/home` - Catálogo de canciones
- `GET /api/playlists/{id}` - Detalles de playlist
- `GET /api/stream/{track_id}` - Streaming HTTP con Range
- `GET /api/cover/{track_id}` - Portada de canción
- `GET /api/lyrics/{track_id}` - Letra de canción
- `POST /api/scan` - Escanear carpeta de música

## 📁 Estructura del Archivo

```
backend-linux/
├── main.py              # Código principal
├── requirements.txt     # Dependencias
├── data/                # Módulo de datos
│   ├── __init__.py
│   ├── repository.py
│   ├── scanner.py
│   ├── enrichment.py
│   └── *.json          # Bases de datos
├── data/covers/         # Portadas descargadas
├── data/backups/        # Backups automáticos
├── generate_appimage.sh    # Script de compilación
├── generate_appimage.py    # Script Python alternativo
└── README.md           # Esta documentación
```

## 🛠️ Solución de Problemas

### El AppImage no se ejecuta:
```bash
chmod +x spufy-backend.AppImage
./spufy-backend.AppImage
```

### Error de permisos:
```bash
# Asegurar que todos los permisos son correctos
find . -type f -exec chmod 644 {} \;
find . -type f -name "*.py" -exec chmod 755 {} \;
chmod 755 generate_appimage.sh
```

### El servidor no arranca:
```bash
# Ver logs detallados
PUFY_HOST=0.0.0.0 PUFY_PORT=8000 ./spufy-backend.AppImage
```

## 📊 Uso de Recursos

- **RAM**: < 10MB (en reposo), ~50MB durante escaneo
- **CPU**: 1-2% en reposo
- **Almacenamiento**: JSON + portadas (depende de la biblioteca)

## 🔗 Enlaces útiles

- Documentación: https://spufy.online
- GitHub: https://github.com/spufy/spufy
- Reportar bugs: https://github.com/spufy/spufy/issues