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

function Invoke-Checked {
    param(
        [string]$Description,
        [scriptblock]$Command
    )
    & $Command
    if ($LASTEXITCODE -ne 0) {
        throw "$Description failed with exit code $LASTEXITCODE."
    }
}

# 1. Check Python 3.11+ / uv installation
Write-Host "`n[1/6] Detecting Python 3.11+ Environment..." -ForegroundColor Yellow
$PythonCmd = $null
$PyExe = $null
$PyPrefixArgs = @()

if (Get-Command uv -ErrorAction SilentlyContinue) {
    $PythonCmd = "uv"
    Write-Host " -> Found high-performance package manager: uv" -ForegroundColor Green
}

foreach ($cand in @(@("python", @()), @("python3", @()), @("py", @("-3")))) {
    $cmdName = $cand[0]
    $prefix = $cand[1]
    if (Get-Command $cmdName -ErrorAction SilentlyContinue) {
        $verOut = & $cmdName @prefix -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $verOut) {
            $parts = $verOut.Trim().Split(".")
            if ([int]$parts[0] -gt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 11)) {
                $PyExe = $cmdName
                $PyPrefixArgs = $prefix
                Write-Host " -> Verified system Python $verOut via '$cmdName'" -ForegroundColor Green
                if (-not $PythonCmd) { $PythonCmd = "python" }
                break
            } else {
                Write-Host " -> Ignoring Python $verOut (< 3.11 required)" -ForegroundColor DarkYellow
            }
        }
    }
}

if (-not $PythonCmd) {
    Write-Host " [ERROR] Python 3.11+ or uv was not found on your system PATH." -ForegroundColor Red
    Write-Host " Please install Python 3.11+ from https://www.python.org/downloads/ and check 'Add Python to PATH'."
    exit 1
}

# 2. Virtual Environment Setup
Write-Host "`n[2/6] Creating / Verifying Isolated Virtual Environment (.venv)..." -ForegroundColor Yellow
$VenvDir = Join-Path $WorkspaceRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvPythonW = Join-Path $VenvDir "Scripts\pythonw.exe"

if (-not (Test-Path $VenvPython)) {
    if ($PythonCmd -eq "uv") {
        Invoke-Checked "Creating .venv with uv" { uv venv .venv --python ">=3.11" }
    } else {
        Invoke-Checked "Creating .venv with Python" { & $PyExe @PyPrefixArgs -m venv .venv }
    }
    Write-Host " -> Created virtual environment in $VenvDir" -ForegroundColor Green
} else {
    Write-Host " -> Virtual environment already exists at $VenvDir" -ForegroundColor Green
}

# 3. Install Dependencies
Write-Host "`n[3/6] Installing Application Dependencies..." -ForegroundColor Yellow
if ($PythonCmd -eq "uv") {
    if ($DevMode) {
        Invoke-Checked "Syncing dependencies (dev + extras) with uv" { uv sync --all-extras }
    } else {
        Invoke-Checked "Syncing runtime dependencies with uv" { uv sync --no-dev }
    }
} else {
    Invoke-Checked "Upgrading pip inside .venv" { & $VenvPython -m pip install --upgrade pip }
    if ($DevMode) {
        Invoke-Checked "Installing editable package + dev extras" { & $VenvPython -m pip install -e ".[dev]" }
    } else {
        Invoke-Checked "Installing runtime package" { & $VenvPython -m pip install -e . }
    }
}
Write-Host " -> Dependencies successfully installed & synced." -ForegroundColor Green

# 4. Generate Application Branding Icons
Write-Host "`n[4/6] Generating Application Branding Icons & Assets..." -ForegroundColor Yellow
$IconGenScript = Join-Path $WorkspaceRoot "scripts\generate_app_icons.py"
if (Test-Path $IconGenScript) {
    Invoke-Checked "Generating branding assets" { & $VenvPython $IconGenScript }
}
$IconPath = Join-Path $WorkspaceRoot "assets\astro_test_icon.ico"
Write-Host " -> Master Windows Icon: $IconPath" -ForegroundColor Green

# 5. Post-Install Runtime Verification
Write-Host "`n[5/6] Verifying Clean Runtime Imports & Entrypoint..." -ForegroundColor Yellow
Invoke-Checked "Verifying ASTRO-TEST runtime imports" {
    & $VenvPython -c "import astro_test, pint, PySide6.QtWidgets, pyqtgraph, cryptography, nidaqmx; from astro_test.app import main; from astro_test.config.paths import resolve_resource_path; assert resolve_resource_path('assets/astro_test_icon.ico').exists()"
}
Write-Host " -> Runtime verification passed." -ForegroundColor Green

# 6. Create Desktop & Start Menu Shortcuts
if (-not $NoShortcuts) {
    Write-Host "`n[6/6] Creating Windows Desktop and Start Menu Shortcuts..." -ForegroundColor Yellow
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
