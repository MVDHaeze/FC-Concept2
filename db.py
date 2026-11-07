import sqlite3
import sys
from datetime import datetime
from pathlib import Path


def app_dir():
    """Next to the .exe when frozen, next to the script otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


# New database file; the old workouts.db is never touched by this module.
DB_PATH = app_dir() / "data" / "workouts.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS workout_types (
    id    INTEGER PRIMARY KEY,
    code  TEXT NOT NULL UNIQUE,
    label TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id                INTEGER PRIMARY KEY,
    started_at        TEXT NOT NULL,
    ended_at          TEXT NOT NULL,
    n_strokes         INTEGER NOT NULL,
    workout_type_id   INTEGER NOT NULL DEFAULT 0 REFERENCES workout_types(id),
    target_distance_m REAL,
    target_time_s     REAL,
    target_calories   INTEGER
);

CREATE TABLE IF NOT EXISTS intervals (
    session_id        INTEGER NOT NULL REFERENCES sessions(id),
    interval_number   INTEGER NOT NULL,
    target_distance_m REAL,
    target_time_s     REAL,
    target_calories   INTEGER,
    rest_s            REAL,
    PRIMARY KEY (session_id, interval_number)
);

CREATE TABLE IF NOT EXISTS strokes (
    session_id      INTEGER NOT NULL REFERENCES sessions(id),
    stroke_number   INTEGER NOT NULL,
    timestamp       TEXT NOT NULL,
    distance_m      REAL,
    spm             INTEGER,
    watts           INTEGER,
    n_points        INTEGER,
    peak_force_N    REAL,
    interval_number INTEGER,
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

CREATE TABLE IF NOT EXISTS raw_packets (
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    seq        INTEGER NOT NULL,
    timestamp  TEXT NOT NULL,
    char_id    INTEGER NOT NULL,   -- short UUID, e.g. 0x0037
    data       BLOB NOT NULL,
    PRIMARY KEY (session_id, seq)
);
"""

WORKOUT_TYPES = [
    # (id, code, label)
    (0, "unknown", "Unknown (legacy)"),
    (1, "just_row", "Just Row"),
    (2, "fixed_distance", "Fixed Distance"),
    (3, "fixed_time", "Fixed Time"),
    (4, "fixed_calorie", "Fixed Calorie"),
    (5, "fixed_wattminute", "Fixed Watt-minutes"),
    (6, "interval_time", "Interval (Time)"),
    (7, "interval_distance", "Interval (Distance)"),
    (8, "interval_calorie", "Interval (Calorie)"),
    (9, "variable_interval", "Variable Interval"),
]


def connect(path=None):
    """Open the database (creating the folder, tables and lookup rows if needed)."""
    path = Path(path) if path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    con.executemany(
        "INSERT OR IGNORE INTO workout_types (id, code, label) VALUES (?, ?, ?)",
        WORKOUT_TYPES,
    )
    con.commit()
    return con


def save_session(
    started_at,
    strokes,
    path=None,
    workout_type="just_row",
    target_distance_m=None,
    target_time_s=None,
    target_calories=None,
    intervals=None,
):
    """
    Save one workout.

    strokes: {stroke_number: {"ts": str, "distance_m": float, "spm": int,
                              "watts": int, "force": [float, ...],
                              "interval": int (optional, 1-based)}}
    workout_type: a code from WORKOUT_TYPES (e.g. "fixed_distance").
    intervals: optional list of dicts like
        {"distance_m": 500, "time_s": None, "calories": None, "rest_s": 60}
    Returns (session_id, n_strokes_saved), or None if there was nothing to save.
    """
    # Skip empty placeholder rows (e.g. the initial stroke 0)
    valid = {
        n: r for n, r in strokes.items() if r["force"] or r["watts"] or r["distance_m"]
    }
    if not valid:
        return None

    con = connect(path)
    try:
        with con:  # single transaction
            type_id = con.execute(
                "SELECT id FROM workout_types WHERE code = ?", (workout_type,)
            ).fetchone()
            if type_id is None:
                raise ValueError(f"Unknown workout_type: {workout_type}")

            sid = con.execute(
                """INSERT INTO sessions
                   (started_at, ended_at, n_strokes, workout_type_id,
                    target_distance_m, target_time_s, target_calories)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    started_at,
                    datetime.now().isoformat(timespec="seconds"),
                    len(valid),
                    type_id[0],
                    target_distance_m,
                    target_time_s,
                    target_calories,
                ),
            ).lastrowid

            for i, iv in enumerate(intervals or [], start=1):
                con.execute(
                    "INSERT INTO intervals VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        sid,
                        i,
                        iv.get("distance_m"),
                        iv.get("time_s"),
                        iv.get("calories"),
                        iv.get("rest_s"),
                    ),
                )

            for n in sorted(valid):
                r = valid[n]
                f = r["force"]
                con.execute(
                    """INSERT INTO strokes
                       (session_id, stroke_number, timestamp, distance_m, spm,
                        watts, n_points, peak_force_N, interval_number)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        sid,
                        n,
                        r["ts"],
                        r["distance_m"],
                        r["spm"],
                        r["watts"],
                        len(f),
                        max(f) if f else None,
                        r.get("interval"),
                    ),
                )
                con.executemany(
                    "INSERT INTO force_samples VALUES (?, ?, ?, ?)",
                    [(sid, n, i, v) for i, v in enumerate(f)],
                )
        return sid, len(valid)
    finally:
        con.close()


def save_raw_packets(session_id, packets, path=None):
    """packets: list of (timestamp_str, char_id, bytes)."""
    if not packets:
        return 0
    con = connect(path)
    try:
        with con:
            con.executemany(
                "INSERT INTO raw_packets VALUES (?, ?, ?, ?, ?)",
                [
                    (session_id, i, ts, cid, bytes(data))
                    for i, (ts, cid, data) in enumerate(packets)
                ],
            )
        return len(packets)
    finally:
        con.close()
