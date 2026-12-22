@echo off
setlocal
chcp 65001 >nul
title POLIDOC - Despliegue a Produccion

set "SCRIPT_PS1=%~dp0desplegar_produccion.ps1"

if not exist "%SCRIPT_PS1%" (
    echo [ERROR] No se encontro "%SCRIPT_PS1%"
    pause
    exit /b 1
)

:menu
cls
echo ========================================================
echo   POLIDOC - Despliegue a Produccion
echo ========================================================
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_PS1%" -SoloVerificar
echo.
echo   [1] Despliegue normal (aviso de 5 min con contador)
echo   [2] Despliegue inmediato (sin aviso, 0 min)
echo   [3] Actualizar estado de usuarios conectados
echo   [0] Salir
echo ========================================================
choice /C 1230 /N /M "Selecciona una opcion [1/2/3/0]: "

if errorlevel 4 goto salir
if errorlevel 3 goto menu
if errorlevel 2 goto inmediato
if errorlevel 1 goto normal
goto salir

:normal
echo.
echo Iniciando despliegue con aviso de 5 minutos...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_PS1%" -MinutosAviso 5
set "RC=%ERRORLEVEL%"
goto fin

:inmediato
echo.
echo Iniciando despliegue inmediato sin aviso...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_PS1%" -MinutosAviso 0
set "RC=%ERRORLEVEL%"
goto fin

:fin
echo.
if "%RC%"=="0" (
    echo [OK] Proceso finalizado correctamente.
) else (
    echo [ERROR] El proceso termino con errores - codigo %RC%.
)
echo.
pause
exit /b %RC%

:salir
exit /b 0
