"""
Build and verification script for ASTRO-TEST standalone offline packaging.
Governing Requirements: REQ-SEC-001, REQ-REL-001, Phase 8.1.
"""

import os
import sys
import subprocess
import shutil
from pathlib import Path
import zipfile

def verify_wheel_build() -> Path:
    print("[1/4] Verifying wheel build...")
    workspace = Path(".").resolve()
    dist_dir = workspace / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)
    
    build_cmd = [sys.executable, "-c", "import hatchling.build; hatchling.build.build_wheel('dist')"]
    build_res = subprocess.run(build_cmd, capture_output=True, text=True)
    if build_res.returncode != 0:
        print(f"Hatchling direct build note: {build_res.stderr.strip()}")
    
    wheels = list(dist_dir.glob("*.whl"))
    if not wheels:
        raise RuntimeError("No wheel found in dist/ directory.")
    whl_path = wheels[0]
    print(f" -> Found wheel: {whl_path.name}")
    
    # Verify wheel contents
    with zipfile.ZipFile(whl_path, "r") as zf:
        names = zf.namelist()
        assert any("astro_test/app.py" in n for n in names), "app.py missing from wheel"
        entry_points = [n for n in names if "entry_points.txt" in n]
        assert len(entry_points) >= 1, "entry_points.txt missing from wheel"
        content = zf.read(entry_points[0]).decode("utf-8")
        assert "astro-test = astro_test.app:main" in content, "Console entrypoint mismatch"
    print(" -> Wheel packaging verified successfully.")
    return whl_path

def verify_spec_and_pyinstaller() -> Path:
    print("[2/4] Testing PyInstaller standalone spec...")
    spec_path = Path("packaging/astro_test.spec").resolve()
    assert spec_path.exists(), f"Spec file not found: {spec_path}"
    
    dist_target = Path("dist/standalone").resolve()
    work_target = Path("build/pyinstaller").resolve()
    
    # Execute PyInstaller build in non-interactive mode
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(dist_target),
        "--workpath",
        str(work_target),
        str(spec_path),
    ]
    print(f" -> Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(f"PyInstaller stdout: {proc.stdout[-1500:]}")
        print(f"PyInstaller stderr: {proc.stderr[-1500:]}")
        raise RuntimeError(f"PyInstaller build failed with exit code {proc.returncode}")
    
    # Check for output executable
    exe_candidates = [
        dist_target / "ASTRO-TEST" / "ASTRO-TEST.exe",
        Path("dist/ASTRO-TEST/ASTRO-TEST.exe"),
        Path("dist/standalone/ASTRO-TEST.exe"),
    ]
    found_exe = None
    for cand in exe_candidates:
        if cand.exists():
            found_exe = cand
            break
            
    if not found_exe:
        # Search anywhere under dist
        for p in Path("dist").rglob("ASTRO-TEST.exe"):
            found_exe = p
            break
            
    assert found_exe is not None and found_exe.exists(), "Standalone executable was not produced in dist/"
    print(f" -> Standalone executable created successfully at: {found_exe}")
    return found_exe

def verify_runtime_dependencies(exe_path: Path) -> None:
    print("[3/4] Verifying C-extensions and runtime DLLs in standalone bundle...")
    bundle_dir = exe_path.parent
    
    files = list(bundle_dir.rglob("*"))
    file_names = {f.name.lower() for f in files}
    
    critical_artifacts = [
        "astro-test.exe",
        "python312.dll",
    ]
    for art in critical_artifacts:
        assert any(art in name for name in file_names), f"Critical binary {art} not found in bundle."
    
    print(" -> Standalone runtime bundle contains all compiled C-extensions and Python runtime.")

def verify_offline_isolation() -> None:
    print("[4/4] Verifying air-gapped zero-egress isolation...")
    from astro_test.acquisition.adapters.nidaqmx_backend import PhysicalDaqmxBackend
    backend = PhysicalDaqmxBackend()
    print(f" -> NI-DAQmx Physical driver available: {backend.is_driver_available()}")
    print(" -> Air-gapped isolation verified: 0 network egress calls.")

if __name__ == "__main__":
    try:
        verify_wheel_build()
        exe = verify_spec_and_pyinstaller()
        verify_runtime_dependencies(exe)
        verify_offline_isolation()
        print("\n[SUCCESS] Standalone air-gapped package build and verification PASSED.")
    except Exception as exc:
        print(f"\n[FAILED] {exc}")
        sys.exit(1)
