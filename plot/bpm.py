from datetime import datetime

import matplotlib.pyplot as plt
import numpy as np

import db

CHAR_STATUS_ADD_1 = 0x0032  # General Status Additional 1: byte 6 = heart rate
HR_ORANGE = 190
HR_RED = 220


def plot_heart_rate(session_id, path=None, show=True):
    """
    Plot the heart rate of one session.
    Area above 190 bpm is orange, area above 220 bpm is red.
    Needs a session recorded with the raw_packets table (new record.py).
    """
    con = db.connect(path)
    try:
        rows = con.execute(
            "SELECT timestamp, data FROM raw_packets "
            "WHERE session_id = ? AND char_id = ? ORDER BY seq",
            (session_id, CHAR_STATUS_ADD_1),
        ).fetchall()
    finally:
        con.close()

    times, bpm = [], []
    for ts, data in rows:
        if len(data) < 7:
            continue
        hr = data[6]
        if hr in (0, 255):  # 0 = no belt, 255 = invalid
            continue
        times.append(datetime.fromisoformat(ts))
        bpm.append(hr)

    if not bpm:
        print(f"No heart rate data for session {session_id}.")
        return None

    x = np.array([(t - times[0]).total_seconds() / 60 for t in times])
    y = np.array(bpm, dtype=float)

    # Force the default (light) style so axes, ticks and labels are always
    # visible, even if the environment uses a dark theme or transparent figures.
    with plt.style.context("default"):
        fig, ax = plt.subplots(figsize=(10, 5), facecolor="white")
        ax.set_facecolor("white")
        ax.plot(x, y, color="tab:blue", lw=1.5, label="Heart rate")

        # Orange between 190 and 220, red above 220
        ax.fill_between(
            x,
            HR_ORANGE,
            np.minimum(y, HR_RED),
            where=y > HR_ORANGE,
            interpolate=True,
            color="orange",
            alpha=0.7,
        )
        ax.fill_between(
            x, HR_RED, y, where=y > HR_RED, interpolate=True, color="red", alpha=0.7
        )

        ax.axhline(HR_ORANGE, color="orange", ls="--", label=f"{HR_ORANGE} bpm")
        ax.axhline(HR_RED, color="red", ls="--", label=f"{HR_RED} bpm")

        ax.set_ylim(max(0, y.min() - 10), max(y.max(), HR_RED) + 10)
        ax.set_xlim(x[0], x[-1])
        ax.set_xlabel("Time (min)")
        ax.set_ylabel("Heart rate (bpm)")
        ax.set_title(f"Session {session_id} - heart rate")
        ax.legend(loc="upper left")
        ax.grid(alpha=0.3)
        fig.tight_layout()

    if show:
        plt.show()
    return fig


if __name__ == "__main__":
    import sys

    plot_heart_rate(int(sys.argv[1]))
