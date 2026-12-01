#!/bin/bash
# Script de compilación de AppImage para Spufy Backend Linux
# Diseñado para servidores Core 2 Duo con 2GB RAM

set -e

APPIMAGE_DIR="Spufy.AppDir"
BUILD_DIR="Spufy.AppDir/usr/bin"
DATA_DIR="Spufy.AppDir/usr/share/spufy"

echo "=========================================="
echo "  Spufy AppImage Build Script"
echo "=========================================="
echo ""

# Verificar que estamos en el directorio correcto
if [ ! -f "main.py" ]; then
    echo "Error: Ejecuta este script desde la carpeta backend-linux"
    exit 1
fi

echo "[1/8] Creando estructura de directorios..."
mkdir -p "$BUILD_DIR"
mkdir -p "$DATA_DIR/data"

echo ""
echo "[2/8] Instalando dependencias Python..."
pip3 install --target="$APPIMAGE_DIR/usr" -r requirements.txt

echo ""
echo "[3/8] Copiando archivos del backend..."
cp main.py "$BUILD_DIR/spufy"
cp -r data/* "$DATA_DIR/data/"

# Copiar scripts auxiliares si existen
if [ -f "../backend/scripts/init_example.py" ]; then
    cp ../backend/scripts/init_example.py "$DATA_DIR/scripts/" 2>/dev/null || true
fi

# Crear directorio covers vacío
mkdir -p "$DATA_DIR/covers"

echo ""
echo "[4/8] Creando script de arranque..."
cat > "$APPIMAGE_DIR/spufy-run" << 'EOF'
#!/bin/bash
# Script de arranque Spufy AppImage

# Detectar el directorio del AppImage
APPDIR="$(dirname "$(readlink -f "$0")")"

# Configurar rutas dentro del AppImage
export PYTHONPATH="$APPDIR/usr:$PYTHONPATH"
export PUFY_DATA_DIR="$APPDIR/usr/share/spufy/data"
export PUFY_COVERS_DIR="$APPDIR/usr/share/spufy/covers"

# Crear enlaces simbólicos para que el código funcione correctamente
mkdir -p "$APPDIR/usr/lib/python*/site-packages/data"
ln -sf "$APPDIR/usr/share/spufy/data" "$APPDIR/usr/lib/python*/site-packages/data" 2>/dev/null || true

# Ejecutar el backend
exec python3 "$APPDIR/usr/bin/spufy" "$@"
EOF
chmod +x "$APPIMAGE_DIR/spufy-run"

echo ""
echo "[5/8] Creando AppRun..."
cat > "$APPIMAGE_DIR/AppRun" << 'EOF'
#!/bin/bash
# AppRun - Punto de entrada del AppImage

# Detectar el directorio del AppImage
HERE="$(dirname "$(readlink -f "$0")")"

# Crear enlaces simbólicos necesarios
mkdir -p "$HERE/usr/lib"

# Configurar entorno para Spufy
export PYTHONPATH="$HERE/usr:$PYTHONPATH"
export PUFY_HOST="${PUFY_HOST:-0.0.0.0}"
export PUFY_PORT="${PUFY_PORT:-8000}"
export PUFY_MUSIC_FOLDER="${PUFY_MUSIC_FOLDER:-/var/music}"
export PUFY_WORKERS="${PUFY_WORKERS:-1}"
export PUFY_DATA_DIR="$HERE/usr/share/spufy/data"
export PUFY_COVERS_DIR="$HERE/usr/share/spufy/covers"

# Ejecutar el backend con uvicorn
exec "$HERE/usr/bin/python3" -m uvicorn main:app \
    --host "$PUFY_HOST" \
    --port "$PUFY_PORT" \
    --workers "$PUFY_WORKERS" \
    --log-level info \
    --access-log \
    --use-colors
EOF
chmod +x "$APPIMAGE_DIR/AppRun"

echo ""
echo "[6/8] Creando desktop file..."
cat > "$APPIMAGE_DIR/spufy.desktop" << 'EOF'
[Desktop Entry]
Name=Spufy Backend
Comment=Plataforma privada de streaming musical
Exec=spufy
Icon=audio-player
Terminal=true
Type=Application
Categories=AudioVideo;Audio;
StartupNotify=false
EOF

echo ""
echo "[7/8] Instalando herramientas AppImage (linuxdeploy + appimagetool)..."

# Descargar linuxdeploy si no existe
if [ ! -f "linuxdeploy" ]; then
    wget -q https://github.com/linuxdeploy/linuxdeploy/releases/download/continuous/linuxdeploy-x86_64.AppImage -O linuxdeploy
    chmod +x linuxdeploy
fi

# Descargar appimagetool si no existe
if [ ! -f "appimagetool" ]; then
    wget -q https://github.com/probonopd/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage -O appimagetool
    chmod +x appimagetool
fi

echo ""
echo "[8/8] Generando AppImage..."
ARCH=x86_64 ./linuxdeploy --appdir="$APPIMAGE_DIR" --output=appimage --icon-only 2>/dev/null || true

# Usar appimagetool para generar el archivo final
./appimagetool "$APPIMAGE_DIR" "spufy-backend.AppImage"

echo ""
echo "=========================================="
echo "  ¡AppImage generado exitosamente!"
echo "=========================================="
echo ""
echo "Archivo generado: spufy-backend.AppImage"
echo ""
echo "Para usar:"
echo "  chmod +x spufy-backend.AppImage"
echo "  ./spufy-backend.AppImage"
echo ""
echo "El backend arrancará en http://0.0.0.0:8000"
echo ""

# Limpiar
rm -rf "$APPIMAGE_DIR"