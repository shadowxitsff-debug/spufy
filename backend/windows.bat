
@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
title Spufy - Instalador Windows

echo.
echo ==========================================
echo       Spufy - Instalacion Automatica
echo ==========================================
echo.

:: ==========================================
:: CONFIGURACION
:: ==========================================

set "PUFY_DIR=C:\Spufy"
set "MUSIC_DIR=C:\Spufy\music"
set "BACKUP_DIR=C:\Spufy\backups"
set "PORT=8000"
set "SOURCE_DIR=%~dp0"
set "PYTHON="

:: ==========================================
:: 1. COMPROBAR PERMISOS
:: ==========================================

echo [1/8] Comprobando permisos...

net session >nul 2>&1
if errorlevel 1 (
    echo ERROR: Ejecuta este instalador como administrador.
    pause
    exit /b 1
)

:: ==========================================
:: 2. COMPROBAR PYTHON
:: ==========================================

echo.
echo [2/8] Comprobando Python...

where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; print(sys.version)" >nul 2>&1
    if not errorlevel 1 set "PYTHON=py -3"
)

if not defined PYTHON (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import sys" >nul 2>&1
        if not errorlevel 1 set "PYTHON=python"
    )
)

if not defined PYTHON (
    echo ERROR: Python no esta instalado o no esta disponible.
    echo Descarga Python desde https://www.python.org/downloads/
    pause
    exit /b 1
)

%PYTHON% --version

:: ==========================================
:: 3. GENERAR TOKEN
:: ==========================================

echo.
echo [3/8] Generando token seguro...

for /f "delims=" %%T in ('%PYTHON% -c "import secrets; print(secrets.token_hex(32))"') do set "SCAN_TOKEN=%%T"

if not defined SCAN_TOKEN (
    echo ERROR: No se pudo generar el token.
    pause
    exit /b 1
)

echo Token generado correctamente.

:: ==========================================
:: 4. CREAR DIRECTORIOS
:: ==========================================

echo.
echo [4/8] Creando directorios...

for %%D in ("%PUFY_DIR%" "%MUSIC_DIR%" "%BACKUP_DIR%") do (
    if not exist "%%~D" mkdir "%%~D"
    if not exist "%%~D" (
        echo ERROR: No se pudo crear %%~D
        pause
        exit /b 1
    )
)

:: ==========================================
:: 5. COPIAR ARCHIVOS
:: ==========================================


echo.
echo [5/8] Copiando archivos...

if not exist "%~dp0main.py" (
    echo ERROR: No se encuentra main.py.
    pause
    exit /b 1
)

robocopy "%~dp0." "C:\Spufy" /E /R:2 /W:2 /COPY:DAT /DCOPY:DAT /NP /XD ".git" "__pycache__" "venv" ".venv" "music" "backups" /XF "install.sh" "install.bat" "*.pyc" ".env"

set "COPY_RESULT=%ERRORLEVEL%"

if %COPY_RESULT% GEQ 8 (
    echo ERROR: Fallo la copia. Codigo: %COPY_RESULT%
    pause
    exit /b 1
)

echo Archivos copiados correctamente.


:: ==========================================
:: 6. ENTORNO PYTHON Y DEPENDENCIAS
:: ==========================================

echo.
echo [6/8] Configurando entorno Python...

if not exist "%PUFY_DIR%\.venv\Scripts\python.exe" (
    %PYTHON% -m venv "%PUFY_DIR%\.venv"
    if errorlevel 1 (
        echo ERROR: No se pudo crear el entorno virtual.
        pause
        exit /b 1
    )
)

set "VENV_PYTHON=%PUFY_DIR%\.venv\Scripts\python.exe"

"%VENV_PYTHON%" -m pip install --upgrade pip

if errorlevel 1 (
    echo ERROR: No se pudo actualizar pip.
    pause
    exit /b 1
)

if exist "%PUFY_DIR%\requirements.txt" (
    "%VENV_PYTHON%" -m pip install -r "%PUFY_DIR%\requirements.txt"
) else (
    "%VENV_PYTHON%" -m pip install fastapi uvicorn mutagen
)

if errorlevel 1 (
    echo ERROR: Fallo la instalacion de dependencias.
    pause
    exit /b 1
)

:: ==========================================
:: 7. CONFIGURACION
:: ==========================================

echo.
echo [7/8] Guardando configuracion...

(
    echo PUFY_HOST=0.0.0.0
    echo PUFY_PORT=%PORT%
    echo PUFY_MUSIC_FOLDER=%MUSIC_DIR%
    echo PUFY_SCAN_TOKEN=%SCAN_TOKEN%
) > "%PUFY_DIR%\.env"

if errorlevel 1 (
    echo ERROR: No se pudo guardar .env
    pause
    exit /b 1
)

:: Crear archivo de inicio
(
    echo @echo off
    echo title Spufy API
    echo cd /d "%PUFY_DIR%"
    echo set "PUFY_HOST=0.0.0.0"
    echo set "PUFY_PORT=%PORT%"
    echo set "PUFY_MUSIC_FOLDER=%MUSIC_DIR%"
    echo set "PUFY_SCAN_TOKEN=%SCAN_TOKEN%"
    echo "%VENV_PYTHON%" main.py
    echo pause
) > "%PUFY_DIR%\start.bat"

if errorlevel 1 (
    echo ERROR: No se pudo crear start.bat
    pause
    exit /b 1
)

:: ==========================================
:: 8. FINALIZAR
:: ==========================================

echo.
echo [8/8] Instalacion completada.

echo.
echo ==========================================
echo       Spufy instalado correctamente
echo ==========================================
echo.
echo Directorio: %PUFY_DIR%
echo Musica:     %MUSIC_DIR%
echo Puerto:     %PORT%
echo.
echo Token de escaneo:
echo %SCAN_TOKEN%
echo.
echo Guarda este token. No lo compartas.
echo.

:: ==========================================
:: INICIAR BACKEND
:: ==========================================

echo Iniciando Spufy...

powershell -NoProfile -Command "try { $c = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction Stop; exit 1 } catch { exit 0 }"

if errorlevel 1 (
    echo ERROR: El puerto %PORT% ya esta ocupado.
    echo No se iniciara otra instancia.
    pause
    exit /b 1
)

start "Spufy API" cmd /k ""%PUFY_DIR%\start.bat""

:: Esperar a que el backend responda
echo Esperando al servidor...

set "SERVER_READY=0"

for /L %%I in (1,1,20) do (
    if not defined SERVER_READY (
        "%VENV_PYTHON%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:%PORT%/api/health', timeout=2)" >nul 2>&1
        if not errorlevel 1 set "SERVER_READY=1"
    )
    if not defined SERVER_READY timeout /t 1 /nobreak >nul
)

if not defined SERVER_READY (
    echo.
    echo ADVERTENCIA: El servidor no respondio en 20 segundos.
    echo Revisa la ventana de Spufy API para ver el error.
    pause
    exit /b 1
)

echo.
echo Spufy esta funcionando correctamente.

:: ==========================================
:: ESCANEO OPCIONAL
:: ==========================================

echo.
set /p "SCAN_NOW=¿Deseas escanear la musica ahora? (S/N): "

if /i "%SCAN_NOW%"=="S" (
    echo.
    echo Escaneando musica...

    "%VENV_PYTHON%" -c "import urllib.request,urllib.parse,os; u='http://127.0.0.1:%PORT%/api/scan?'+urllib.parse.urlencode({'folder':r'%MUSIC_DIR%'}); r=urllib.request.Request(u,headers={'X-Scan-Token':r'%SCAN_TOKEN%'},method='POST'); print(urllib.request.urlopen(r,timeout=300).read().decode())"

    if errorlevel 1 (
        echo.
        echo ERROR: El escaneo fallo. Revisa la ventana del servidor.
    )
)

:: ==========================================
:: INFORMACION FINAL
:: ==========================================

echo.
echo ==========================================
echo             SPUFY LISTO
echo ==========================================
echo.
echo API:          http://localhost:%PORT%
echo Health:       http://localhost:%PORT%/api/health
echo Documentacion: http://localhost:%PORT%/api/docs
echo.
echo Musica:       %MUSIC_DIR%
echo Configuracion: %PUFY_DIR%\.env
echo Inicio:       %PUFY_DIR%\start.bat
echo.
pause
exit /b 0
