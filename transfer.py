"""
One-off transfer of the old workouts.db into the new database.

Usage:
    python transfer_old_db.py                      # data/workouts.db -> data/workouts_v2.db
    python transfer_old_db.py OLD.db NEW.db        # custom paths

The old file is only read, never modified. Session ids are kept, so every
stroke and force sample stays linked to its session. Old sessions get
workout type 0 ("Unknown (legacy)") and no targets. If the old DB already has
some of the newer columns/tables, those are copied too (matching column names).
"""

import sqlite3
import sys
from pathlib import Path

import db

# Parents first, so foreign keys are satisfied
TABLES = ["sessions", "intervals", "strokes", "force_samples", "raw_packets"]


def columns(con, schema, table):
    return [r[1] for r in con.execute(f"PRAGMA {schema}.table_info({table})")]


def main(old_path, new_path):
    old_path, new_path = Path(old_path), Path(new_path)
    if not old_path.exists():
        sys.exit(f"Old database not found: {old_path}")
    if old_path.resolve() == new_path.resolve():
        sys.exit("Old and new database must be different files.")

    con = db.connect(new_path)  # creates the new schema if needed
    try:
        if con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]:
            sys.exit(
                f"{new_path} already contains sessions; refusing to "
                "import twice. Delete it first to start over."
            )

        con.execute("ATTACH DATABASE ? AS old", (str(old_path),))
        old_tables = {
            r[0]
            for r in con.execute(
                "SELECT name FROM old.sqlite_master WHERE type = 'table'"
            )
        }

        with con:  # one transaction: all or nothing
            for t in TABLES:
                if t not in old_tables:
                    continue
                common = [
                    c for c in columns(con, "old", t) if c in columns(con, "main", t)
                ]
                cols = ", ".join(common)
                con.execute(f"INSERT INTO main.{t} ({cols}) SELECT {cols} FROM old.{t}")

        print("Transfer complete:")
        for t in TABLES:
            n_new = con.execute(f"SELECT COUNT(*) FROM main.{t}").fetchone()[0]
            n_old = (
                con.execute(f"SELECT COUNT(*) FROM old.{t}").fetchone()[0]
                if t in old_tables
                else 0
            )
            flag = "OK" if n_new == n_old else "MISMATCH"
            print(f"  {t:14s} old={n_old:<8d} new={n_new:<8d} {flag}")

        bad = con.execute("PRAGMA foreign_key_check").fetchall()
        print("Foreign key check:", "OK" if not bad else f"{len(bad)} problems")
    finally:
        con.close()


if __name__ == "__main__":
    old = (
        sys.argv[1] if len(sys.argv) > 1 else db.app_dir() / "data" / "workouts_old.db"
    )
    new = sys.argv[2] if len(sys.argv) > 2 else db.DB_PATH
    main(old, new)
