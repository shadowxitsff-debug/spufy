#!/bin/bash
# Script para generar AppImage de Spufy Backend Linux
# Requiere: Python 3, PyInstaller, appimagetool (opcional)

set -e

echo "=========================================="
echo "  Spufy AppImage Generator"
echo "=========================================="
echo ""

# Verificar que estamos en el directorio correcto
if [ ! -f "main.py" ]; then
    echo "Error: Ejecuta este script desde backend-linux/"
    exit 1
fi

echo "[1/4] Instalando dependencias..."
pip3 install --quiet pyinstaller fastapi uvicorn mutagen aiofiles python-multipart

echo ""
echo "[2/4] Compilando con PyInstaller..."
pyinstaller --onefile \
    --name spufy-backend \
    --add-data "data:./data" \
    --hidden-import data.repository \
    --hidden-import data.scanner \
    --hidden-import data.enrichment \
    --hidden-import fastapi \
    --hidden-import uvicorn \
    main.py

echo ""
echo "[3/4] Preparando estructura AppImage..."

# Crear directorio temporal
APPDIR="Spufy.AppDir"
rm -rf "$APPDIR" 2>/dev/null || true
mkdir -p "$APPDIR/usr/bin"
mkdir -p "$APPDIR/usr/share/spufy/data"
mkdir -p "$APPDIR/usr/share/spufy/covers"

# Mover ejecutable
if [ -f "dist/spufy-backend" ]; then
    mv dist/spufy-backend "$APPDIR/usr/bin/"
fi

# Copiar datos
cp data/*.json "$APPDIR/usr/share/spufy/data/" 2>/dev/null || true
cp requirements.txt "$APPDIR/usr/share/spufy/"

echo ""
echo "[4/4] Creando AppRun y generando AppImage..."

# Crear AppRun
cat > "$APPDIR/AppRun" << 'EOF'
#!/bin/bash
# AppRun - Spufy Backend AppImage
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
export PYTHONPATH="$HERE/usr/lib/python3/dist-packages:$HERE/usr/share/spufy"
export PUFY_HOST="${PUFY_HOST:-0.0.0.0}"
export PUFY_PORT="${PUFY_PORT:-8000}"
export PUFY_MUSIC_FOLDER="${PUFY_MUSIC_FOLDER:-/var/music}"
export PUFY_WORKERS="${PUFY_WORKERS:-1}"
export PUFY_DATA_DIR="$HERE/usr/share/spufy/data"
export PUFY_COVERS_DIR="$HERE/usr/share/spufy/covers"
cd "$HERE/usr/share/spufy"
exec "$HERE/usr/bin/spufy-backend"
EOF
chmod +x "$APPDIR/AppRun"

# Descargar appimagetool si no existe
if [ ! -f "appimagetool-x86_64.AppImage" ]; then
    echo "  Descargando appimagetool..."
    curl -sL -o appimagetool-x86_64.AppImage \
        https://github.com/probonopd/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage 2>/dev/null || \
    wget -q -O appimagetool-x86_64.AppImage \
        https://github.com/probonopd/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x appimagetool-x86_64.AppImage
fi

# Generar AppImage
./appimagetool-x86_64.AppImage "$APPDIR" spufy-backend.AppImage

echo ""
echo "=========================================="
echo "  ¡AppImage generado!"
echo "=========================================="
echo ""
echo "Archivo: spufy-backend.AppImage"
ls -lh spufy-backend.AppImage 2>/dev/null || true
echo ""
echo "Para usar:"
echo "  chmod +x spufy-backend.AppImage"
echo "  ./spufy-backend.AppImage"
echo ""

# Limpiar
rm -rf "$APPDIR" dist build *.spec 2>/dev/null || true