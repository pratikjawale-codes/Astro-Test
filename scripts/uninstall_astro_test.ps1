<#
.SYNOPSIS
    ASTRO-TEST Automated Windows Uninstallation Script
.DESCRIPTION
    Safely closes running application instances, removes Desktop and
    Start Menu shortcuts, and cleans up environment / caches.
#>

param(
    [switch]$Force = $false,
    [switch]$KeepData = $false
)

$ErrorActionPreference = "SilentlyContinue"
$WorkspaceRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $WorkspaceRoot

Write-Host "======================================================================" -ForegroundColor Yellow
Write-Host "  ASTRO-TEST INDUSTRIAL TELEMETRY WORKSTATION - UNINSTALLER" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Yellow

# 1. Close running ASTRO-TEST instances
Write-Host "`n[1/4] Terminating any active ASTRO-TEST instances..." -ForegroundColor Yellow
Get-Process | Where-Object { $_.ProcessName -like "*astro_test*" -or $_.MainWindowTitle -like "*ASTRO-TEST*" } | Stop-Process -Force -ErrorAction SilentlyContinue
Write-Host " -> Active processes stopped." -ForegroundColor Green

# 2. Remove Shortcuts
Write-Host "`n[2/4] Removing Desktop and Start Menu Shortcuts..." -ForegroundColor Yellow

$DesktopFolder = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Desktop)
$DesktopShortcut = Join-Path $DesktopFolder "ASTRO-TEST Telemetry Workstation.lnk"
if (Test-Path $DesktopShortcut) {
    Remove-Item -Path $DesktopShortcut -Force
    Write-Host " -> Removed Desktop Shortcut: $DesktopShortcut" -ForegroundColor Green
}

$StartMenuPrograms = [System.Environment]::GetFolderPath([System.Environment+SpecialFolder]::Programs)
$StartMenuAppFolder = Join-Path $StartMenuPrograms "ASTRO-TEST"
if (Test-Path $StartMenuAppFolder) {
    Remove-Item -Path $StartMenuAppFolder -Recurse -Force
    Write-Host " -> Removed Start Menu Folder: $StartMenuAppFolder" -ForegroundColor Green
}

# 3. Handle Telemetry Databases
Write-Host "`n[3/4] Telemetry Data Storage Check..." -ForegroundColor Yellow
$DataDir = Join-Path $WorkspaceRoot "data"
if (-not $KeepData -and -not $Force) {
    Write-Host " Telemetry databases are located at: $DataDir"
    $response = Read-Host " Do you wish to delete test database files (data/*.db)? [y/N]"
    if ($response -match "^[yY]") {
        Get-ChildItem -Path $DataDir -Filter "*.db*" | Remove-Item -Force
        Write-Host " -> Telemetry databases removed." -ForegroundColor Green
    } else {
        Write-Host " -> Preserved telemetry data in $DataDir" -ForegroundColor Cyan
    }
} else {
    Write-Host " -> Preserving telemetry data." -ForegroundColor Cyan
}

# 4. Clean up Virtual Environment & Build Caches
Write-Host "`n[4/4] Cleaning build artifacts and virtual environment..." -ForegroundColor Yellow
$VenvDir = Join-Path $WorkspaceRoot ".venv"
if (Test-Path $VenvDir) {
    Remove-Item -Path $VenvDir -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host " -> Removed .venv environment." -ForegroundColor Green
}

$BuildDir = Join-Path $WorkspaceRoot "build"
if (Test-Path $BuildDir) { Remove-Item -Path $BuildDir -Recurse -Force -ErrorAction SilentlyContinue }
$DistDir = Join-Path $WorkspaceRoot "dist"
if (Test-Path $DistDir) { Remove-Item -Path $DistDir -Recurse -Force -ErrorAction SilentlyContinue }

Write-Host "`n======================================================================" -ForegroundColor Green
Write-Host "  UNINSTALLATION COMPLETE - SHORTCUTS & ENVIRONMENT REMOVED" -ForegroundColor Green
Write-Host "======================================================================`n"
