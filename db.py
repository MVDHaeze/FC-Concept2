import sqlite3
import sys
from datetime import datetime
from pathlib import Path


def app_dir():
    """Next to the .exe when frozen, next to the script otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


DB_PATH = app_dir() / "data" / "workouts.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY,
    started_at  TEXT NOT NULL,
    ended_at    TEXT NOT NULL,
    n_strokes   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS strokes (
    session_id    INTEGER NOT NULL REFERENCES sessions(id),
    stroke_number INTEGER NOT NULL,
    timestamp     TEXT NOT NULL,
    distance_m    REAL,
    spm           INTEGER,
    watts         INTEGER,
    n_points      INTEGER,
    peak_force_N  REAL,
    PRIMARY KEY (session_id, stroke_number)
);
CREATE TABLE IF NOT EXISTS force_samples (
    session_id    INTEGER NOT NULL,
    stroke_number INTEGER NOT NULL,
    sample_idx    INTEGER NOT NULL,
    force_N       REAL NOT NULL,
    PRIMARY KEY (session_id, stroke_number, sample_idx),
    FOREIGN KEY (session_id, stroke_number)
        REFERENCES strokes(session_id, stroke_number)
);
"""


def connect(path=None):
    """Open the database (creating the folder and tables if needed)."""
    path = Path(path) if path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def save_session(started_at, strokes, path=None):
    """
    Save one workout.

    strokes: {stroke_number: {"ts": str, "distance_m": float, "spm": int,
                              "watts": int, "force": [float, ...]}}
    Returns (session_id, n_strokes_saved), or None if there was nothing to save.
    """
    # Skip empty placeholder rows (e.g. the initial stroke 0)
    valid = {n: r for n, r in strokes.items()
             if r["force"] or r["watts"] or r["distance_m"]}
    if not valid:
        return None

    con = connect(path)
    try:
        with con:  # single transaction
            sid = con.execute(
                "INSERT INTO sessions (started_at, ended_at, n_strokes) VALUES (?, ?, ?)",
                (started_at, datetime.now().isoformat(timespec="seconds"), len(valid)),
            ).lastrowid
            for n in sorted(valid):
                r = valid[n]
                f = r["force"]
                con.execute(
                    "INSERT INTO strokes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (sid, n, r["ts"], r["distance_m"], r["spm"], r["watts"],
                     len(f), max(f) if f else None))
                con.executemany(
                    "INSERT INTO force_samples VALUES (?, ?, ?, ?)",
                    [(sid, n, i, v) for i, v in enumerate(f)])
        return sid, len(valid)
    finally:
        con.close()

