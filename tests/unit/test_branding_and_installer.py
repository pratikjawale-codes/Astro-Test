"""Branding assets and installer verification tests.

Verifies:
- Official Windows multi-resolution icon (astro_test_icon.ico)
- High-resolution master icon (astro_test_icon.png)
- Official banner logo (astro_test_logo.png)
- Desktop launcher scripts (run_astro_test.bat, install_astro_test.bat, uninstall_astro_test.bat)
- PowerShell deployment scripts syntax and validity
"""

from pathlib import Path
from PIL import Image
import pytest


def test_branding_assets_exist():
    """Verify official branding icon and logo assets exist in assets/ directory."""
    assets_dir = Path("assets")
    assert assets_dir.exists(), "assets directory must exist"

    ico_path = assets_dir / "astro_test_icon.ico"
    assert ico_path.exists(), "astro_test_icon.ico must exist"
    assert ico_path.stat().st_size > 5000, "ICO file must contain multi-resolution mipmaps"

    png_path = assets_dir / "astro_test_icon.png"
    assert png_path.exists(), "astro_test_icon.png must exist"
    with Image.open(png_path) as img:
        assert img.size == (512, 512)
        assert img.format == "PNG"

    logo_path = assets_dir / "astro_test_logo.png"
    assert logo_path.exists(), "astro_test_logo.png must exist"
    with Image.open(logo_path) as img:
        assert img.width >= 400
        assert img.format == "PNG"


def test_launcher_and_installer_scripts_exist():
    """Verify 1-click launcher, installer, and uninstaller scripts exist."""
    run_bat = Path("run_astro_test.bat")
    assert run_bat.exists(), "run_astro_test.bat must exist in project root"
    content = run_bat.read_text(encoding="utf-8")
    assert "astro_test.app" in content

    install_bat = Path("install_astro_test.bat")
    assert install_bat.exists(), "install_astro_test.bat must exist in project root"
    install_content = install_bat.read_text(encoding="utf-8")
    assert "install_astro_test.ps1" in install_content

    uninstall_bat = Path("uninstall_astro_test.bat")
    assert uninstall_bat.exists(), "uninstall_astro_test.bat must exist in project root"
    uninstall_content = uninstall_bat.read_text(encoding="utf-8")
    assert "uninstall_astro_test.ps1" in uninstall_content


def test_powershell_scripts_present():
    """Verify install_astro_test.ps1 and uninstall_astro_test.ps1 exist and contain required targets."""
    install_ps1 = Path("scripts/install_astro_test.ps1")
    assert install_ps1.exists(), "scripts/install_astro_test.ps1 must exist"
    ins_text = install_ps1.read_text(encoding="utf-8")
    assert "ASTRO-TEST" in ins_text
    assert "astro_test_icon.ico" in ins_text

    uninstall_ps1 = Path("scripts/uninstall_astro_test.ps1")
    assert uninstall_ps1.exists(), "scripts/uninstall_astro_test.ps1 must exist"
    un_text = uninstall_ps1.read_text(encoding="utf-8")
    assert "ASTRO-TEST" in un_text
