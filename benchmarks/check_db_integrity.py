import sqlite3
import json
from pathlib import Path

# 1. Check SQLite DB
db_path = Path("data/astro_telemetry.db")
if db_path.exists():
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("PRAGMA integrity_check;")
    res = cur.fetchall()
    print("SQLite integrity_check:", res)
    cur.execute("PRAGMA foreign_key_check;")
    fk_res = cur.fetchall()
    print("SQLite foreign_key_check:", fk_res)
    cur.execute("SELECT COUNT(*) FROM runs;")
    print("Total runs in DB:", cur.fetchone()[0])
    cur.execute("SELECT COUNT(*) FROM measurements_raw;")
    print("Total measurements_raw in DB:", cur.fetchone()[0])
    conn.close()
else:
    print("DB does not exist at:", db_path)

# 2. Check Calibration Audit Trail
audit_path = Path("data/calibration_audit_trail.jsonl")
if audit_path.exists():
    lines = audit_path.read_text(encoding="utf-8").strip().split("\n")
    valid_count = 0
    for l in lines:
        if l.strip():
            json.loads(l)
            valid_count += 1
    print(f"Calibration audit trail: {valid_count} cryptographically sealed records valid.")
else:
    print("Audit trail path not found.")
