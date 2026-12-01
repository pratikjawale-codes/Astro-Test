@echo off
setlocal
cd /d "%~dp0"
title ASTRO-TEST Industrial Telemetry Workstation

REM Check if standalone executable exists
if exist "dist\standalone\ASTRO-TEST\ASTRO-TEST.exe" (
    if "%~1"=="" (
        start "" "dist\standalone\ASTRO-TEST\ASTRO-TEST.exe"
        exit /b 0
    ) else (
        "dist\standalone\ASTRO-TEST\ASTRO-TEST.exe" %*
        exit /b %errorlevel%
    )
)

REM Check if .venv exists
if exist ".venv\Scripts\python.exe" (
    if "%~1"=="" (
        if exist ".venv\Scripts\pythonw.exe" (
            start "" ".venv\Scripts\pythonw.exe" -m astro_test.app
            exit /b 0
        )
    )
    ".venv\Scripts\python.exe" -m astro_test.app %*
    exit /b %errorlevel%
)

REM Fallback to uv or system python
where uv >nul 2>&1
if %errorlevel% equ 0 (
    uv run python -m astro_test.app %*
    exit /b %errorlevel%
)

where python >nul 2>&1
if %errorlevel% equ 0 (
    python -m astro_test.app %*
    exit /b %errorlevel%
)

echo [ERROR] ASTRO-TEST environment not detected.
echo Please double-click 'install_astro_test.bat' to install dependencies.
pause
exit /b 1
