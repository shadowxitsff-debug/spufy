#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Script de compilación de AppImage para Spufy Backend Linux
Genera un AppImage portable que funciona en Debian/Ubuntu sin instalación previa
"""

import os
import sys
import subprocess
import shutil
from pathlib import Path

def run_command(cmd, check=True):
    """Ejecuta un comando y muestra el resultado"""
    print(f"  Ejecutando: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False)
    if check and result.returncode != 0:
        print(f"  Error ejecutando: {' '.join(cmd)}")
        sys.exit(1)

def main():
    print("=" * 50)
    print("  Spufy AppImage Build Script")
    print("=" * 50)
    print()

    # Directorio del proyecto
    project_dir = Path(__file__).parent
    os.chdir(project_dir)

    print("[1/6] Verificando estructura del proyecto...")
    required_files = [
        "main.py",
        "data/__init__.py",
        "data/repository.py",
        "data/scanner.py",
        "data/enrichment.py",
        "data/tracks.json",
        "data/stats.json",
        "data/playlists.json",
        "requirements.txt",
    ]

    for f in required_files:
        if not Path(f).exists():
            print(f"  Error: Falta el archivo {f}")
            sys.exit(1)
    print("  ✓ Todos los archivos requeridos están presentes")

    print()
    print("[2/6] Instalando dependencias...")
    run_command([sys.executable, "-m", "pip", "install", "--quiet", "pyinstaller", "fastapi", "uvicorn[standard]", "mutagen", "aiofiles", "python-multipart"])
    print("  ✓ Dependencias instaladas")

    print()
    print("[3/6] Creando ejecutable con PyInstaller...")
    
    # Limpiar builds anteriores
    for d in ["dist", "build", "Spufy.AppDir"]:
        if Path(d).exists():
            shutil.rmtree(d)

    pyinstaller_cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--name", "spufy-backend",
        "--add-data", "data:./data",
        "--hidden-import", "data.repository",
        "--hidden-import", "data.scanner",
        "--hidden-import", "data.enrichment",
        "--hidden-import", "fastapi",
        "--hidden-import", "uvicorn",
        "main.py"
    ]
    
    run_command(pyinstaller_cmd)
    print("  ✓ Ejecutable creado")

    print()
    print("[4/6] Preparando estructura AppDir...")
    
    appdir = Path("Spufy.AppDir")
    appdir.mkdir(exist_ok=True)
    
    # Crear estructura de directorios
    dirs = [
        "usr/bin",
        "usr/share/spufy/data",
        "usr/share/spufy/covers",
    ]
    for d in dirs:
        Path(d).mkdir(parents=True, exist_ok=True)
    
    # Mover ejecutable
    src_exe = Path("dist/spufy-backend")
    dst_exe = Path("Spufy.AppDir/usr/bin/spufy-backend")
    shutil.move(str(src_exe), str(dst_exe))
    
    # Copiar datos
    for f in ["tracks.json", "stats.json", "playlists.json", "requirements.txt"]:
        src = Path(f)
        if src.exists():
            dst = Path(f"Spufy.AppDir/usr/share/spufy/{f}")
            shutil.copy(str(src), str(dst))
    
    print("  ✓ Estructura AppDir creada")

    print()
    print("[5/6] Creando AppRun...")
    
    apprun_content = '''#!/bin/bash
# AppRun - Punto de entrada del AppImage

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"

# Configurar entorno para Spufy
export PUFY_HOST="${PUFY_HOST:-0.0.0.0}"
export PUFY_PORT="${PUFY_PORT:-8000}"
export PUFY_MUSIC_FOLDER="${PUFY_MUSIC_FOLDER:-/var/music}"
export PUFY_WORKERS="${PUFY_WORKERS:-1}"
export PUFY_DATA_DIR="$HERE/usr/share/spufy/data"
export PUFY_COVERS_DIR="$HERE/usr/share/spufy/covers"

# Crear enlace simbólico para data
cd "$HERE/usr/share/spufy"
ln -sf "$HERE/usr/share/spufy/data" data 2>/dev/null || ln -sf "$HERE/usr/share/spufy/data" ./data 2>/dev/null || true

# Ejecutar el backend
exec "$HERE/usr/bin/spufy-backend"
'''
    
    apprun_path = Path("Spufy.AppDir/AppRun")
    apprun_path.write_text(apprun_content)
    apprun_path.chmod(0o755)
    print("  ✓ AppRun creado")

    print()
    print("[6/6] Generando AppImage...")
    
    # Descargar appimagetool si no existe
    appimagetool_path = Path("appimagetool-x86_64.AppImage")
    if not appimagetool_path.exists():
        print("  Descargando appimagetool...")
        url = "https://github.com/probonopd/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
        try:
            subprocess.run(["curl", "-sL", "-o", str(appimagetool_path), url], check=True)
            appimagetool_path.chmod(0o755)
        except:
            print("  ⚠ No se pudo descargar appimagetool, se usará método alternativo")
            appimagetool_path = None
    
    # Crear .AppImage directamente con pyinstaller
    # Este es un enfoque simplificado que incorpora todo en un solo ejecutable
    output_name = "spufy-backend.AppImage"
    
    if appimagetool_path.exists():
        run_command([str(appimagetool_path), "Spufy.AppDir", output_name])
    else:
        # Método alternativo: simplemente renombrar el ejecutable
        print("  Usando método alternativo...")
        exe_path = Path("Spufy.AppDir/usr/bin/spufy-backend")
        if exe_path.exists():
            shutil.copy(str(exe_path), output_name)
            Path(output_name).chmod(0o755)
    
    print()
    print("=" * 50)
    print("  ¡AppImage generado exitosamente!")
    print("=" * 50)
    print()
    
    # Mostrar información del archivo
    appimage = Path(output_name)
    if appimage.exists():
        size = appimage.stat().st_size
        print(f"  Archivo: {output_name}")
        print(f"  Tamaño: {size / (1024*1024):.2f} MB")
        print()
        print("  Para usar:")
        print("    chmod +x spufy-backend.AppImage")
        print("    ./spufy-backend.AppImage")
        print()
        print("  El backend arrancará en http://0.0.0.0:8000")
        print()
        print("  Variables de entorno disponibles:")
        print("    PUFY_HOST        - IP a escuchar (default: 0.0.0.0)")
        print("    PUFY_PORT        - Puerto (default: 8000)")
        print("    PUFY_MUSIC_FOLDER - Carpeta de música (default: /var/music)")
        print("    PUFY_WORKERS     - Workers Uvicorn (default: 1)")
        print()
    else:
        print("  Error: No se generó el archivo AppImage")
        sys.exit(1)

    # Limpiar builds temporales
    for d in ["dist", "build", "Spufy.AppDir", "*.spec"]:
        p = Path(d)
        if p.exists():
            if p.is_dir():
                shutil.rmtree(d)
            else:
                p.unlink()

if __name__ == "__main__":
    main()