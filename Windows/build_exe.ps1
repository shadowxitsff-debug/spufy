# Genera un SpufyBackend.exe portable (un solo archivo) con PyInstaller.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "[1/3] Instalando dependencias..."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller

Write-Host "[2/3] Limpiando compilaciones anteriores..."
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
Remove-Item -Force SpufyBackend.spec -ErrorAction SilentlyContinue

Write-Host "[3/3] Generando SpufyBackend.exe..."
python -m PyInstaller --noconfirm --clean --onefile `
  --name SpufyBackend `
  --collect-all uvicorn `
  --collect-all fastapi `
  --collect-all starlette `
  --collect-all anyio `
  --collect-all mutagen `
  --hidden-import uvicorn.logging `
  --hidden-import uvicorn.loops.auto `
  --hidden-import uvicorn.protocols.http.auto `
  --hidden-import uvicorn.protocols.websockets.auto `
  --hidden-import uvicorn.lifespan.on `
  main.py

Copy-Item -Force dist\SpufyBackend.exe .\SpufyBackend.exe
Write-Host ""
Write-Host "Listo: $PSScriptRoot\SpufyBackend.exe"
