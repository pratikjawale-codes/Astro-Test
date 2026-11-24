import sqlite3

def check_db():
    con = sqlite3.connect("data/astra_telemetry.db")
    cur = con.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tables = [r[0] for r in cur.fetchall()]
    counts = {}
    for t in tables:
        cur.execute(f"SELECT COUNT(*) FROM {t}")
        counts[t] = cur.fetchone()[0]
    con.close()
    operational_tables = [t for t in tables if t != "schema_migrations"]
    op_counts = {t: counts[t] for t in operational_tables}
    print("Operational table row counts:", op_counts)
    total_op_rows = sum(op_counts.values())
    print(f"Total operational rows in production database: {total_op_rows}")
    assert total_op_rows == 0, f"Expected 0 operational rows, found {total_op_rows}"
    print("Database is 100% clean (0 user/telemetry rows across all operational tables).")

if __name__ == "__main__":
    check_db()
