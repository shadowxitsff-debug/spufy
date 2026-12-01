#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Script simplificado para crear backend portátil
"""

import os
import sys
import subprocess
import shutil
from pathlib import Path

def create_portable_distribution():
    """Crea una distribucion portatil de Spufy Backend"""
    
    print("=" * 60)
    print("  Spufy Portable Distribution Builder")
    print("=" * 60)
    print()

    # Directorio del proyecto
    project_dir = Path(__file__).parent
    os.chdir(project_dir)

    # Paso 1: Preparar directorio
    print("[1/4] Preparando entorno de compilacion...")
    build_dir = Path("spufy_build")
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir()
    
    dist_dir = build_dir / "Spufy"
    dist_dir.mkdir()
    
    # Crear subdirectorios
    (dist_dir / "data").mkdir()
    (dist_dir / "covers").mkdir()
    (dist_dir / "backups").mkdir()
    
    print("  OK: Directorio creado")

    # Paso 2: Copiar archivos
    print()
    print("[2/4] Copiando archivos del backend...")
    files_to_copy = [
        "main.py",
        "data/__init__.py",
        "data/repository.py",
        "data/scanner.py",
        "data/enrichment.py",
        "data/tracks.json",
        "data/stats.json",
        "data/playlists.json",
    ]
    
    for f in files_to_copy:
        src = Path(f)
        if src.exists():
            dst = dist_dir / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
            else:
                shutil.copy(src, dst)
    
    # Copiar requirements y README
    shutil.copy("requirements.txt", dist_dir / "requirements.txt")
    if Path("README.md").exists():
        shutil.copy("README.md", dist_dir / "README.md")
    
    print(f"  OK: {len(files_to_copy) + 2} archivos copiados")

    # Paso 3: Instalar dependencias en el directorio de destino
    print()
    print("[3/4] Instalando dependencias Python...")
    site_packages = dist_dir / "site-packages"
    site_packages.mkdir()
    
    subprocess.run([
        sys.executable, "-m", "pip", "install",
        "--target", str(site_packages),
        "fastapi==0.110.0",
        "uvicorn[standard]==0.29.0",
        "mutagen==1.47.0",
        "aiofiles==23.2.1",
        "python-multipart==0.0.9",
    ], check=True, capture_output=True)
    
    print("  OK: Dependencias instaladas")

    # Paso 4: Crear scripts de arranque
    print()
    print("[4/4] Creando scripts de arranque...")
    
    # Script batch para Windows
    bat_script = dist_dir / "start-spufy.bat"
    bat_script.write_text('''@echo off
REM Spufy Backend - Script de arranque portatil

setlocal

REM Detectar el directorio del script
set "SCRIPT_DIR=%~dp0"

REM Configurar entorno Python
set "PYTHONPATH=%SCRIPT_DIR%site-packages;%PYTHONPATH%"

REM Variables de configuracion
if not defined PUFY_HOST set "PUFY_HOST=0.0.0.0"
if not defined PUFY_PORT set "PUFY_PORT=8000"
if not defined PUFY_MUSIC_FOLDER set "PUFY_MUSIC_FOLDER=C:\\\\Music"
if not defined PUFY_WORKERS set "PUFY_WORKERS=1"
if not defined PUFY_DATA_DIR set "PUFY_DATA_DIR=%SCRIPT_DIR%data"
if not defined PUFY_COVERS_DIR set "PUFY_COVERS_DIR=%SCRIPT_DIR%covers"

echo ==========================================
echo   Spufy Backend - Starting...
echo ==========================================
echo Host: %PUFY_HOST%
echo Port: %PUFY_PORT%
echo Music Folder: %PUFY_MUSIC_FOLDER%
echo ==========================================

cd /d "%SCRIPT_DIR%"
python main.py
''')
    
    # Script PowerShell
    ps_script = dist_dir / "start-spufy.ps1"
    ps_script.write_text('''# Spufy Backend - Script de arranque PowerShell

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# Configurar entorno Python
$env:PYTHONPATH = "$ScriptDir\\site-packages;$env:PYTHONPATH"

# Variables de configuracion
if (-not $env:PUFY_HOST) { $env:PUFY_HOST = "0.0.0.0" }
if (-not $env:PUFY_PORT) { $env:PUFY_PORT = "8000" }
if (-not $env:PUFY_MUSIC_FOLDER) { $env:PUFY_MUSIC_FOLDER = "C:\\Music" }
if (-not $env:PUFY_WORKERS) { $env:PUFY_WORKERS = "1" }
if (-not $env:PUFY_DATA_DIR) { $env:PUFY_DATA_DIR = "$ScriptDir\\data" }
if (-not $env:PUFY_COVERS_DIR) { $env:PUFY_COVERS_DIR = "$ScriptDir\\covers" }

Write-Host "=========================================="
Write-Host "  Spufy Backend - Starting..."
Write-Host "=========================================="
Write-Host "Host: $env:PUFY_HOST"
Write-Host "Port: $env:PUFY_PORT"
Write-Host "Music Folder: $env:PUFY_MUSIC_FOLDER"
Write-Host "=========================================="

Set-Location $ScriptDir
python main.py
''')
    
    # README específico para Windows
    win_readme = dist_dir / "README_WINDOWS.md"
    win_readme.write_text('''# Spufy Backend Windows - Portatil

## Uso rapido

1. Haz doble clic en start-spufy.bat
2. El servidor arrancara en http://localhost:8000

## Configuracion manual

### Variables de entorno:
PUFY_HOST        = 0.0.0.0
PUFY_PORT        = 8000
PUFY_MUSIC_FOLDER= C:\\Music
PUFY_WORKERS     = 1

### Reemplazar musica:
Copia tus archivos MP3/FLAC/WAV a la carpeta Music y ejecuta:
curl -X POST "http://localhost:8000/api/scan?folder=C:\\Music"

### Verificar estado:
curl http://localhost:8000/api/health

## Archivos incluidos

- main.py - Codigo del backend
- start-spufy.bat - Script de arranque Windows
- start-spufy.ps1 - Script PowerShell
- site-packages/ - Dependencias de Python
- data/ - Base de datos
- covers/ - Portadas descargadas
- backups/ - Backups automaticos

## Requisitos

- Windows 10 o superior
- Python 3.8+ (incluido en el paquete portatil)
- No se necesita instalacion adicional
''')
    
    print("  OK: Scripts de arranque creados")

    # Crear instalador portatil (ZIP)
    print()
    print("Creando archivo portatil...")
    
    zip_path = Path("spufy-windows-portable.zip")
    import zipfile
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(dist_dir):
            for file in files:
                file_path = Path(root) / file
                arcname = file_path.relative_to(dist_dir)
                zipf.write(file_path, arcname)
    
    print(f"  OK: Archivo creado: {zip_path}")

    # Limpiar builds temporales
    shutil.rmtree(build_dir)
    
    print()
    print("=" * 60)
    print("  Distribucion portatil creada!")
    print("=" * 60)
    print()
    
    zip_size = zip_path.stat().st_size / (1024*1024)
    print(f"  Archivo: {zip_path.name} ({zip_size:.2f} MB)")
    print()
    print("  Para usar:")
    print("    1. Extrae el archivo ZIP")
    print("    2. Haz doble clic en start-spufy.bat")
    print("    3. El backend arrancara en http://localhost:8000")
    print()

def create_linux_installer():
    """Crea un instalador estilo facil para Linux"""
    print()
    print("=" * 60)
    print("  Spufy Linux Installer Creator")
    print("=" * 60)
    print()
    
    project_dir = Path(__file__).parent
    
    # Crear estructura para instalacion
    install_dir = Path("spufy_installer")
    if install_dir.exists():
        shutil.rmtree(install_dir)
    install_dir.mkdir()
    
    # Copiar archivos
    files_to_copy = ["main.py", "requirements.txt", "README.md"]
    for f in files_to_copy:
        src = project_dir / f
        if src.exists():
            shutil.copy(src, install_dir / f)
    
    # Crear directorios
    for d in ["data", "covers", "backups"]:
        src_data = project_dir / "data"
        dst_data = install_dir / d
        if src_data.exists():
            shutil.copytree(src_data, dst_data)
    
    # Crear script de instalacion
    installer = install_dir / "install.sh"
    installer.write_text('''#!/bin/bash
# Spufy Backend Linux Installer

set -e

echo "=========================================="
echo "  Spufy Backend Installer"
echo "=========================================="
echo ""

# Verificar root
if [ "$EUID" -ne 0 ]; then
  echo "Error: Ejecuta como root (sudo)"
  exit 1
fi

# Configuracion
PUFY_USER="spufy"
PUFY_DIR="/opt/spufy"
MUSIC_DIR="/var/music"

# Crear usuario
echo "[1/4] Creando usuario..."
if ! id "$PUFY_USER" &>/dev/null; then
    useradd -r -s /bin/false "$PUFY_USER"
fi

# Instalar dependencias
echo "[2/4] Instalando dependencias..."
apt update -qq
apt install -y -qq python3 python3-pip ffmpeg chromaprint-utils

# Crear directorios
echo "[3/4] Creando estructura..."
mkdir -p "$PUFY_DIR"
mkdir -p "$MUSIC_DIR"

# Copiar archivos
echo "[4/4] Instalando Spufy..."
cp -r ./* "$PUFY_DIR/"
chmod -R 755 "$PUFY_DIR"

# Configurar permisos
chown -R "$PUFY_USER:$PUFY_USER" "$PUFY_DIR"
chown -R "$PUFY_USER:$PUFY_USER" "$MUSIC_DIR"

echo ""
echo "=========================================="
echo "  Instalacion completada!"
echo "=========================================="
echo ""
echo "Comandos utiles:"
echo "  sudo systemctl start spufy   # Iniciar"
echo "  sudo systemctl status spufy  # Estado"
echo "  sudo journalctl -u spufy -f  # Logs"
echo ""
echo "Para escanear musica:"
echo "  curl -X POST 'http://localhost:8000/api/scan?folder=$MUSIC_DIR'"
echo ""
''')
    installer.chmod(0o755)
    
    # Crear service
    service_dir = install_dir / "install" / "etc/systemd/system"
    service_dir.mkdir(parents=True, exist_ok=True)
    
    service_content = '''[Unit]
Description=Spufy Music Streaming Backend
After=network.target

[Service]
Type=simple
User=spufy
Group=spufy
WorkingDirectory=/opt/spufy

ExecStart=/usr/bin/python3 /opt/spufy/main.py

ExecReload=/bin/kill -HUP $MAINPID

Restart=on-failure
RestartSec=3

MemoryMax=256M
MemoryHigh=200M
CPUQuota=50%
LimitNPROC=128
TasksMax=128

Environment=PUFY_HOST=0.0.0.0
Environment=PUFY_PORT=8000
Environment=PUFY_WORKERS=1
Environment=PUFY_MUSIC_FOLDER=/var/music
Environment=PYTHONUNBUFFERED=1

Nice=19

StandardOutput=journal
StandardError=journal
SyslogIdentifier=spufy

NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/opt/spufy/data /opt/spufy/backups /var/music

[Install]
WantedBy=multi-user.target
'''
    (service_dir / "spufy.service").write_text(service_content)
    
    # Crear tar.gz
    import tarfile
    tar_path = Path("spufy-linux-installer.tar.gz")
    with tarfile.open(tar_path, "w:gz") as tar:
        tar.add(install_dir, arcname="spufy")
    
    print(f"  OK: Instalador creado: {tar_path}")
    print()
    print("  Para instalar en Linux:")
    print("    sudo tar -xzf spufy-linux-installer.tar.gz -C /")
    print("    cd /spufy && sudo ./install.sh")
    print()
    
    shutil.rmtree(install_dir)

if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print("Uso: python create_portable_simple.py [windows|linux]")
        print("  windows (por defecto): Crea instalador portatil para Windows")
        print("  linux: Crea instalador estilo facil para Linux")
        sys.exit(0)
    
    platform = sys.argv[1] if len(sys.argv) > 1 else "windows"
    
    if platform == "linux":
        create_linux_installer()
    else:
        create_portable_distribution()