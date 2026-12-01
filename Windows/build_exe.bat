@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_exe.ps1"
if errorlevel 1 (
    echo.
    echo ERROR: no se pudo generar el ejecutable.
    pause
    exit /b 1
)
echo.
echo Ejecutable generado en: %~dp0SpufyBackend.exe
pause
