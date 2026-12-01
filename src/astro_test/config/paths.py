"""Runtime resource and writable storage path resolution for ASTRO-TEST.

Supports:
- Source/editable workspace checkouts (relative to CWD or repo root)
- Frozen PyInstaller bundles (sys._MEIPASS and executable directory)
- Arbitrary shortcut working directories and read-only installation folders (e.g. Program Files)
"""

import os
import sys
import tempfile
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def resolve_resource_path(relative_path: str | Path) -> Path:
    """
    Resolves a bundled read-only asset or sample dataset across CWD, PyInstaller _MEIPASS,
    frozen executable directory, and repository root.
    """
    rel = Path(relative_path)
    if rel.is_absolute():
        return rel

    candidates: list[Path] = [Path.cwd() / rel]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / rel)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / rel)
        candidates.append(exe_dir / "_internal" / rel)
    candidates.append(_repo_root() / rel)

    for cand in candidates:
        if cand.exists():
            return cand.resolve()

    if meipass:
        return (Path(meipass) / rel).resolve()
    return candidates[0].resolve()


def get_user_data_base_dir() -> Path:
    """Returns per-user writable application data directory for ASTRO-TEST."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "ASTRO-TEST"
        return Path.home() / "AppData" / "Local" / "ASTRO-TEST"
    return Path.home() / ".local" / "share" / "ASTRO-TEST"


def _is_dir_writable(target: Path) -> bool:
    """Checks whether files can be created inside target directory without raising PermissionError."""
    try:
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target, prefix=".astro_probe_", delete=True):
            pass
        return True
    except OSError:
        return False


def resolve_writable_dir(relative_dir: str | Path) -> Path:
    """
    Resolves a writable directory for logs, SQLite DBs, and exports.
    Uses CWD-relative directory for writable dev checkouts, and falls back to
    per-user AppData when frozen or when CWD is read-only.
    """
    rel = Path(relative_dir)
    if rel.is_absolute():
        rel.mkdir(parents=True, exist_ok=True)
        return rel

    if not getattr(sys, "frozen", False):
        cwd_candidate = Path.cwd() / rel
        if _is_dir_writable(cwd_candidate):
            return rel

    fallback = get_user_data_base_dir() / rel
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def resolve_writable_file(relative_path: str | Path) -> Path | str:
    """Resolves a writable file path cleanly, preserving ':memory:' and absolute paths."""
    if str(relative_path) == ":memory:":
        return ":memory:"
    rel = Path(relative_path)
    if rel.is_absolute():
        rel.parent.mkdir(parents=True, exist_ok=True)
        return rel
    return resolve_writable_dir(rel.parent) / rel.name
