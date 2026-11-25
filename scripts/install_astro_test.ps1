<#
.SYNOPSIS
    ASTRO-TEST Automated Windows Deployment & Installer Script
.DESCRIPTION
    Sets up isolated virtual environment, installs dependencies,
    generates application icon assets, and creates Windows Desktop
    and Start Menu shortcuts with official branding.
#>

param(
    [switch]$NoShortcuts = $false,
    [switch]$DevMode = $false
)

$ErrorActionPreference = "Stop"
$WorkspaceRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $WorkspaceRoot

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "  ASTRO-TEST INDUSTRIAL TELEMETRY WORKSTATION - INSTALLER" -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "Target Directory: $WorkspaceRoot"

# 1. Check Python installation
Write-Host "`n[1/5] Detecting Python Environment..." -ForegroundColor Yellow
$PythonCmd = $null
if (Get-Command uv -ErrorAction SilentlyContinue) {
    $PythonCmd = "uv"
    Write-Host " -> Found high-performance package manager: uv" -ForegroundColor Green
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pyVer = python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    Write-Host " -> Found system Python: $pyVer" -ForegroundColor Green
    $PythonCmd = "python"
} else {
    Write-Host " [ERROR] Python 3.11+ was not found on your system PATH." -ForegroundColor Red
    Write-Host " Please install Python from https://www.python.org/downloads/ and check 'Add Python to PATH'."
    exit 1
}

# 2. Virtual Environment Setup
Write-Host "`n[2/5] Creating / Verifying Isolated Virtual Environment (.venv)..." -ForegroundColor Yellow
$VenvDir = Join-Path $WorkspaceRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPythonW = Join-Path $VenvDir "Scripts\pythonw.exe"

if (-not (Test-Path $VenvPython)) {
    if ($PythonCmd -eq "uv") {
        uv venv .venv
    } else {
        python -m venv .venv
    }
    Write-Host " -> Created virtual environment in $VenvDir" -ForegroundColor Green
} else {
    Write-Host " -> Virtual environment already exists at $VenvDir" -ForegroundColor Green
}

# 3. Install Dependencies
Write-Host "`n[3/5] Installing Application Dependencies..." -ForegroundColor Yellow
if ($PythonCmd -eq "uv") {
    uv sync --all-extras
} else {
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -e ".[dev]"
}
Write-Host " -> Dependencies successfully installed & synced." -ForegroundColor Green

# 4. Generate Application Branding Icons
Write-Host "`n[4/5] Generating Application Branding Icons & Assets..." -ForegroundColor Yellow
$IconGenScript = Join-Path $WorkspaceRoot "scripts\generate_app_icons.py"
if (Test-Path $IconGenScript) {
    & $VenvPython $IconGenScript
}
$IconPath = Join-Path $WorkspaceRoot "assets\astro_test_icon.ico"
Write-Host " -> Master Windows Icon: $IconPath" -ForegroundColor Green

# 5. Create Desktop & Start Menu Shortcuts
if (-not $NoShortcuts) {
    Write-Host "`n[5/5] Creating Windows Desktop and Start Menu Shortcuts..." -ForegroundColor Yellow
    $WshShell = New-Object -ComObject WScript.Shell

    # A. Desktop Shortcut
    $DesktopFolder = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Desktop)
    $DesktopShortcutPath = Join-Path $DesktopFolder "ASTRO-TEST Telemetry Workstation.lnk"
    
    $Shortcut = $WshShell.CreateShortcut($DesktopShortcutPath)
    $Shortcut.TargetPath = $VenvPythonW
    $Shortcut.Arguments = "-m astro_test.app"
    $Shortcut.WorkingDirectory = $WorkspaceRoot
    $Shortcut.IconLocation = "$IconPath, 0"
    $Shortcut.Description = "ASTRO-TEST Industrial DAQ & Telemetry Workstation"
    $Shortcut.Save()
    Write-Host " -> Desktop Shortcut Created: $DesktopShortcutPath" -ForegroundColor Green

    # B. Start Menu Shortcut
    $StartMenuPrograms = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Programs)
    $StartMenuAppFolder = Join-Path $StartMenuPrograms "ASTRO-TEST"
    if (-not (Test-Path $StartMenuAppFolder)) {
        New-Item -ItemType Directory -Path $StartMenuAppFolder -Force | Out-Null
    }

    $StartShortcutPath = Join-Path $StartMenuAppFolder "ASTRO-TEST Telemetry Workstation.lnk"
    $StartShortcut = $WshShell.CreateShortcut($StartShortcutPath)
    $StartShortcut.TargetPath = $VenvPythonW
    $StartShortcut.Arguments = "-m astro_test.app"
    $StartShortcut.WorkingDirectory = $WorkspaceRoot
    $StartShortcut.IconLocation = "$IconPath, 0"
    $StartShortcut.Description = "ASTRO-TEST Industrial DAQ & Telemetry Workstation"
    $StartShortcut.Save()
    Write-Host " -> Start Menu Shortcut Created: $StartShortcutPath" -ForegroundColor Green

    # C. Start Menu Uninstaller Shortcut
    $UninstallBat = Join-Path $WorkspaceRoot "uninstall_astro_test.bat"
    $UninstallShortcutPath = Join-Path $StartMenuAppFolder "Uninstall ASTRO-TEST.lnk"
    $UninstallShortcut = $WshShell.CreateShortcut($UninstallShortcutPath)
    $UninstallShortcut.TargetPath = "cmd.exe"
    $UninstallShortcut.Arguments = "/c `"$UninstallBat`""
    $UninstallShortcut.WorkingDirectory = $WorkspaceRoot
    $UninstallShortcut.Description = "Uninstall ASTRO-TEST and remove shortcuts"
    $UninstallShortcut.Save()
    Write-Host " -> Start Menu Uninstaller Shortcut Created: $UninstallShortcutPath" -ForegroundColor Green
}

Write-Host "`n======================================================================" -ForegroundColor Cyan
Write-Host "  INSTALLATION COMPLETE - ASTRO-TEST IS READY FOR OPERATION" -ForegroundColor Green
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host " • Double-click the Desktop shortcut: 'ASTRO-TEST Telemetry Workstation'"
Write-Host " • Or run directly from terminal:     .\run_astro_test.bat"
Write-Host "======================================================================`n"
