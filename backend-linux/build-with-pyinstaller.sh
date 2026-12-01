#!/bin/bash
# Script alternativo de compilación de AppImage usando PyInstaller
# Esta es una alternativa más simple que requiere solo PyInstaller y Python

set -e

echo "=========================================="
echo "  Spufy AppImage Build Script (PyInstaller)"
echo "=========================================="
echo ""

# Verificar que estamos en el directorio correcto
if [ ! -f "main.py" ]; then
    echo "Error: Ejecuta este script desde la carpeta backend-linux"
    exit 1
fi

echo "[1/4] Instalando PyInstaller..."
pip3 install pyinstaller --quiet

echo ""
echo "[2/4] Creando el ejecutable con PyInstaller..."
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
echo "[3/4] Preparando estructura para AppImage..."

# Crear estructura AppDir
APPDIR="Spufy.AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin"
mkdir -p "$APPDIR/usr/share/spufy/data"
mkdir -p "$APPDIR/usr/share/spufy/covers"

# Mover ejecutable
mv dist/spufy-backend "$APPDIR/usr/bin/"

# Copiar datos
cp data/*.json "$APPDIR/usr/share/spufy/data/"

# Copiar requisitos
cp requirements.txt "$APPDIR/usr/share/spufy/"

echo ""
echo "[4/4] Creando AppRun y generando AppImage..."

# Crear AppRun
cat > "$APPDIR/AppRun" << 'EOF'
#!/bin/bash
# AppRun - Punto de entrada del AppImage

HERE="$(dirname "$(readlink -f "$0")")"

# Configurar entorno para Spufy
export PUFY_HOST="${PUFY_HOST:-0.0.0.0}"
export PUFY_PORT="${PUFY_PORT:-8000}"
export PUFY_MUSIC_FOLDER="${PUFY_MUSIC_FOLDER:-/var/music}"
export PUFY_WORKERS="${PUFY_WORKERS:-1}"
export PUFY_DATA_DIR="$HERE/usr/share/spufy/data"
export PUFY_COVERS_DIR="$HERE/usr/share/spufy/covers"

# Crear enlace simbólico para data si no existe
if [ ! -L "/./data" ]; then
    cd "$HERE/usr/share/spufy"
    ln -sf "$HERE/usr/share/spufy/data" ./data 2>/dev/null || ln -sf "$HERE/usr/share/spufy/data" data 2>/dev/null || true
fi

# Ejecutar el backend
exec "$HERE/usr/bin/spufy-backend"
EOF
chmod +x "$APPDIR/AppRun"

# Descargar herramientas si no existen
if [ ! -f "appimagetool-x86_64.AppImage" ]; then
    wget -q https://github.com/probonopd/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -O appimagetool-x86_64.AppImage || \
    curl -sL https://github.com/probonopd/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -o appimagetool-x86_64.AppImage
    chmod +x appimagetool-x86_64.AppImage
fi

# Generar AppImage
./appimagetool-x86_64.AppImage "$APPDIR" spufy-backend.AppImage

echo ""
echo "=========================================="
echo "  ¡AppImage generado exitosamente!"
echo "=========================================="
echo ""
echo "Archivo generado: spufy-backend.AppImage"
ls -lh spufy-backend.AppImage 2>/dev/null || ls -lh *.AppImage 2>/dev/null || true
echo ""
echo "Para usar:"
echo "  chmod +x spufy-backend.AppImage"
echo "  ./spufy-backend.AppImage"
echo ""
echo "El backend arrancará en http://0.0.0.0:8000"
echo ""

# Limpiar
rm -rf dist build *.spec "$APPDIR"