#!/bin/bash
# Script de instalación automática para Spufy en Debian
# Diseñado para servidores Core 2 Duo con 2GB RAM

set -e

echo "=========================================="
echo "  Spufy - Instalación Automática"
echo "=========================================="
echo ""

# Verificar que somos root
if [ "$EUID" -ne 0 ]; then
  echo "Error: Este script debe ejecutarse como root"
  echo "Use: sudo bash install.sh"
  exit 1
fi

# Configuración
PUFY_USER="spufy"
PUFY_DIR="/opt/spufy"
MUSIC_DIR="/var/music"
SCAN_TOKEN=$(openssl rand -hex 32)

echo "[1/8] Creando usuario dedicado..."
if ! id "$PUFY_USER" &>/dev/null; then
    useradd -r -s /bin/false "$PUFY_USER"
    echo "    Usuario '$PUFY_USER' creado"
else
    echo "    Usuario '$PUFY_USER' ya existe"
fi

echo ""
echo "[2/8] Instalando dependencias del sistema..."
apt update -qq
apt install -y -qq python3 python3-pip python3-venv ffmpeg

echo ""
echo "[3/8] Instalando mutagen para metadatos..."
pip3 install mutagen --break-system-packages 2>/dev/null || \
pip3 install mutagen --user

echo ""
echo "[4/8] Creando estructura de directorios..."
mkdir -p "$PUFY_DIR"
mkdir -p "$MUSIC_DIR"
mkdir -p "$PUFY_DIR/backups"

echo ""
echo "[5/8] Copiando archivos de Spufy..."
# Copiar todos los archivos al directorio de instalación
cp -r ./* "$PUFY_DIR/"
chmod -R 755 "$PUFY_DIR"

echo ""
echo "[6/8] Configurando permisos..."
chown -R "$PUFY_USER:$PUFY_USER" "$PUFY_DIR"
chown -R "$PUFY_USER:$PUFY_USER" "$MUSIC_DIR"

echo ""
echo "[7/8] Instalando servicio systemd..."
cp "$PUFY_DIR/spufy.service" /etc/systemd/system/

# Actualizar token en el servicio
sed -i "s|Environment=PUFY_SCAN_TOKEN=TU_TOKEN_SEGURO_AQUI|Environment=PUFY_SCAN_TOKEN=$SCAN_TOKEN|" /etc/systemd/system/spufy.service

systemctl daemon-reload
systemctl enable spufy

echo ""
echo "[8/8] Iniciando servicio..."
systemctl start spufy

echo ""
echo "=========================================="
echo "  ¡Instalación completada!"
echo "=========================================="
echo ""
echo "Configuración:"
echo "  - Puerto: 8000"
echo "  - IP: 0.0.0.0"
echo "  - Música: $MUSIC_DIR"
echo "  - Token Scan: $SCAN_TOKEN"
echo ""
echo "Comandos útiles:"
echo "  systemctl status spufy     # Ver estado"
echo "  systemctl restart spufy    # Reiniciar"
echo "  journalctl -u spufy -f     # Ver logs en tiempo real"
echo ""
echo "Para escanear música:"
echo "  curl -X POST \"http://localhost:8000/api/scan?folder=$MUSIC_DIR\" -H \"X-Scan-Token: $SCAN_TOKEN\""
echo ""

# Preguntar si escanear ahora
read -p "¿Desea escanear la carpeta de música ahora? (s/n): " -n 1 -r
echo ""
if [[ $REPLY =~ ^[Ss]$ ]]; then
    echo "Escaneeando..."
    curl -s -X POST "http://localhost:8000/api/scan?folder=$MUSIC_DIR" \
        -H "X-Scan-Token: $SCAN_TOKEN" | python3 -m json.tool
fi

echo ""
echo "✅ Spufy está listo para usar!"