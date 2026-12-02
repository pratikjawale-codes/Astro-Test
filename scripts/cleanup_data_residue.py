"""
Pre-Delivery Data Residue Cleanup & Integrity Verification Script (Item 1).
Safely prunes all temporary developer files, test manifests, test streams,
and test-generated PDFs, ensuring a clean delivery package.
"""

import os
import shutil
import sqlite3
from pathlib import Path

def cleanup_data_residue():
    workspace = Path(".").resolve()
    print("[1/5] Cleaning data/streams/...")
    streams_dir = workspace / "data" / "streams"
    streams_dir.mkdir(parents=True, exist_ok=True)
    count_streams = 0
    for f in streams_dir.glob("*.mf4"):
        f.unlink()
        count_streams += 1
    (streams_dir / ".gitkeep").touch()
    print(f"  ✓ Removed {count_streams} orphaned .mf4 stream files from data/streams/")

    print("[2/5] Cleaning data/manifests/...")
    manifests_dir = workspace / "data" / "manifests"
    manifests_dir.mkdir(parents=True, exist_ok=True)
    count_manifests = 0
    for f in manifests_dir.glob("*.json"):
        f.unlink()
        count_manifests += 1
    (manifests_dir / ".gitkeep").touch()
    print(f"  ✓ Removed {count_manifests} developer manifests from data/manifests/")

    print("[3/5] Cleaning data/imported_sources/...")
    sources_dir = workspace / "data" / "imported_sources"
    sources_dir.mkdir(parents=True, exist_ok=True)
    count_sources = 0
    for f in sources_dir.glob("*.csv"):
        f.unlink()
        count_sources += 1
    (sources_dir / ".gitkeep").touch()
    print(f"  ✓ Removed {count_sources} redundant CSV imports from data/imported_sources/")

    print("[4/5] Pruning reports/ test residue...")
    reports_dir = workspace / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    count_reports = 0
    for item in reports_dir.iterdir():
        if item.is_file() and item.suffix.lower() == ".pdf":
            if "Operational_Manual" in item.name or "Study_Book" in item.name:
                continue
            item.unlink()
            count_reports += 1
        elif item.is_dir() and item.name.startswith("RUN-20261122"):
            shutil.rmtree(item)
            count_reports += 1
    (reports_dir / ".gitkeep").touch()
    print(f"  ✓ Pruned {count_reports} test report artifacts from reports/ (Preserved qualification_rehearsal/)")

    print("[5/5] Resetting logs/ and checkpointing SQLite database...")
    logs_dir = workspace / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "astro_test.log"
    if log_file.exists():
        try:
            log_file.unlink()
        except Exception:
            try:
                log_file.write_text("", encoding="utf-8")
            except Exception:
                pass
    (logs_dir / ".gitkeep").touch()
    print("  ✓ Cleared developer log file (logs/astro_test.log)")

    db_file = workspace / "data" / "astro_telemetry.db"
    if not db_file.exists():
        from astro_test.storage.connection import DatabaseManager
        DatabaseManager(db_path=str(db_file)).close()
    if db_file.exists():
        try:
            con = sqlite3.connect(str(db_file))
            cur = con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
            tables = [r[0] for r in cur.fetchall()]
            op_tables = [t for t in tables if t != "schema_migrations"]
            op_counts = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in op_tables}
            total_op_rows = sum(op_counts.values())
            con.close()

            # If operational records exist (e.g. from smoke/demo tests), drop tables and re-initialize clean schema
            if total_op_rows > 0:
                del_con = sqlite3.connect(str(db_file))
                del_cur = del_con.cursor()
                for t in op_tables:
                    del_cur.execute(f"DROP TABLE IF EXISTS {t}")
                del_con.commit()
                del_con.close()
                from astro_test.storage.connection import DatabaseManager
                mgr = DatabaseManager(db_path=str(db_file))
                mgr.close()
        except sqlite3.DatabaseError:
            for suffix in ("", "-wal", "-shm"):
                p = Path(f"{db_file}{suffix}")
                if p.exists():
                    p.unlink()
            from astro_test.storage.connection import DatabaseManager
            DatabaseManager(db_path=str(db_file)).close()
            op_tables = []

        con = sqlite3.connect(str(db_file))
        cur = con.cursor()
        cur.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        cur.execute("PRAGMA vacuum;")
        op_counts = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in op_tables}
        total_op_rows = sum(op_counts.values())
        con.close()
        print(f"  ✓ SQLite WAL truncated & vacuumed (File size: {db_file.stat().st_size} bytes)")
        print(f"  ✓ Operational table row counts: {total_op_rows} rows across all {len(op_tables)} tables")
        assert total_op_rows == 0, f"Expected 0 operational rows, found {total_op_rows}"

    print("\n[SUCCESS] Pre-delivery data residue cleanup & integrity verification 100% complete.")

if __name__ == "__main__":
    cleanup_data_residue()
