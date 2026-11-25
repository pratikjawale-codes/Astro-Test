@echo off
setlocal
cd /d "%~dp0"
title ASTRO-TEST Installer

echo ======================================================================
echo   ASTRO-TEST INDUSTRIAL TELEMETRY WORKSTATION - 1-CLICK INSTALLER
echo ======================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install_astro_test.ps1"

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Installation encountered an error.
    pause
    exit /b %errorlevel%
)

echo.
echo Press any key to exit installer or close this window...
pause >nul
exit /b 0
