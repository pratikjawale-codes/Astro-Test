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


def test_powershell_scripts_parse_cleanly_and_check_exit_codes():
    """Verify install/uninstall PowerShell scripts have 0 syntax errors and enforce exit-code & version guards."""
    import subprocess

    ps_check = (
        "$errors = $null; "
        "foreach ($p in @('scripts\\install_astro_test.ps1', 'scripts\\uninstall_astro_test.ps1')) { "
        "$tokens = $null; [System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $p).Path, [ref]$tokens, [ref]$errors) | Out-Null; "
        "if ($errors.Count -gt 0) { throw \"Parse error in $p\" } }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_check],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"PowerShell syntax check failed: {proc.stderr}"

    ins_text = Path("scripts/install_astro_test.ps1").read_text(encoding="utf-8")
    assert "LASTEXITCODE" in ins_text
    assert "DevMode" in ins_text
    assert "--no-dev" in ins_text


def test_pyinstaller_spec_ast_and_clean_pc_resources():
    """Verify packaging/astro_test.spec has valid syntax, bundles sample_data/pint, and avoids unsafe nicaiu.dll copy."""
    import ast

    spec_text = Path("packaging/astro_test.spec").read_text(encoding="utf-8")
    ast.parse(spec_text)
    assert "sample_data" in spec_text
    assert "collect_data_files" in spec_text
    assert '"pint"' in spec_text or "'pint'" in spec_text
    assert "binaries.append((str(sys32_nicaiu)" not in spec_text


def test_resource_resolution_and_windowed_logging_across_cwd_and_frozen(tmp_path: Path, monkeypatch):
    """Verify assets, sample_data, writable dirs, and pythonw None-stdout logging work outside repo root."""
    import logging
    import sys
    from astro_test.config.logging_config import setup_logging
    from astro_test.config.paths import resolve_resource_path, resolve_writable_dir

    # 1. Arbitrary clean CWD outside repo root
    monkeypatch.chdir(tmp_path)
    assert resolve_resource_path("assets/astro_test_icon.ico").is_file()
    assert resolve_resource_path("sample_data/hotfire_test_sample.csv").is_file()

    # 2. Simulated frozen PyInstaller _MEIPASS
    fake_mei = tmp_path / "meipass"
    (fake_mei / "assets").mkdir(parents=True)
    fake_ico = fake_mei / "assets" / "frozen_test.ico"
    fake_ico.write_bytes(b"ICO")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_mei), raising=False)
    assert resolve_resource_path("assets/frozen_test.ico") == fake_ico.resolve()

    # Writable directory in frozen mode resolves outside Program Files / arbitrary dir cleanly
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    wdir = resolve_writable_dir("logs")
    assert wdir.exists()
    assert "ASTRO-TEST" in str(wdir)

    # 3. Simulated pythonw.exe / console=False (sys.stdout is None) logging setup
    root_logger = logging.getLogger("astro_test")
    saved_handlers = list(root_logger.handlers)
    try:
        root_logger.handlers.clear()
        monkeypatch.setattr(sys, "stdout", None)
        lg = setup_logging(log_dir=tmp_path / "win_logs")
        lg.info("Windowed logging sanity check")
        assert (tmp_path / "win_logs" / "astro_test.log").is_file()
    finally:
        for h in list(root_logger.handlers):
            h.close()
        root_logger.handlers.clear()
        root_logger.handlers.extend(saved_handlers)


def test_inno_setup_and_release_workflow_aligned():
    """Verify Inno Setup installer script and GitHub Release workflow match PyInstaller bundle paths."""
    iss = Path("packaging/astro_test_installer.iss")
    assert iss.is_file()
    iss_text = iss.read_text(encoding="utf-8")
    assert r"..\dist\standalone\ASTRO-TEST" in iss_text
    assert r"..\assets\astro_test_icon.ico" in iss_text
    assert "OutputBaseFilename=ASTRO-TEST-Setup" in iss_text
    assert "PrivilegesRequired=lowest" in iss_text
    assert r"{autodesktop}\ASTRO-TEST" in iss_text
    assert r"{app}\ASTRO-TEST.exe" in iss_text

    rel = Path(".github/workflows/release.yml")
    assert rel.is_file()
    rel_text = rel.read_text(encoding="utf-8")
    assert "scripts/build_standalone.py" in rel_text
    assert r"packaging\astro_test_installer.iss" in rel_text
    assert "dist/installer/ASTRO-TEST-Setup.exe" in rel_text
    assert "softprops/action-gh-release" in rel_text
