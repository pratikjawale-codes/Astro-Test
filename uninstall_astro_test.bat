@echo off
setlocal
cd /d "%~dp0"
title ASTRO-TEST Uninstaller

echo ======================================================================
echo   ASTRO-TEST INDUSTRIAL TELEMETRY WORKSTATION - UNINSTALLER
echo ======================================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\uninstall_astro_test.ps1"

echo.
echo Press any key to exit...
pause >nul
exit /b 0
