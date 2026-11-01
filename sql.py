from db import connect

def list_sessions(path=None):
    con = connect(path)
    try:
        return con.execute(
            "SELECT id, started_at, ended_at, n_strokes FROM sessions ORDER BY id"
        ).fetchall()
    finally:
        con.close()


def get_force_curve(session_id, stroke_number, path=None):
    """Return the force curve (in N) of one stroke as a list of floats."""
    con = connect(path)
    try:
        rows = con.execute(
            "SELECT force_N FROM force_samples "
            "WHERE session_id = ? AND stroke_number = ? ORDER BY sample_idx",
            (session_id, stroke_number)).fetchall()
        return [r[0] for r in rows]
    finally:
        con.close()

def get_session_stroke_numbers(session_id, path=None):
    con = connect(path)
    try:
        return [r[0] for r in con.execute(
            "SELECT stroke_number FROM strokes WHERE session_id = ? "
            "AND n_points > 1 ORDER BY stroke_number", (session_id,))]
    finally:
        con.close()