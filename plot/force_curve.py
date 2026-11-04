import pandas as pd
import numpy as np
import sql
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

ALPHA_SCALE = 3  # higher = more opaque overall
ALPHA_MIN, ALPHA_MAX = 0.01, 0.6
N_AVG_POINTS = 101  # resolution (0–100 %, 1 % steps) for the average curve


def stroke_alpha(n_strokes: int) -> float:
    """Per-line alpha so that stacked lines accumulate opacity."""
    return float(np.clip(ALPHA_SCALE / n_strokes, ALPHA_MIN, ALPHA_MAX))


def load_force_curves(session_id: int) -> list[np.ndarray]:
    """Fetch every stroke's force curve for a session."""
    # TODO: replace with a single batched query if `sql` supports it.
    return [
        np.asarray(sql.get_force_curve(session_id, n), dtype=float)
        for n in sql.get_session_stroke_numbers(session_id)
    ]


def normalize_x(curve: np.ndarray) -> np.ndarray:
    """X-axis for a curve, expressed as stroke progress in percent."""
    return np.linspace(0, 100, len(curve))


def resample_curves(curves: list[np.ndarray], n_points: int = N_AVG_POINTS):
    """Resample all curves onto a common 0–100 % grid.

    Returns the grid (n_points,) and the resampled matrix (n_strokes, n_points).
    """
    grid = np.linspace(0, 100, n_points)
    resampled = np.empty((len(curves), n_points))
    for i, curve in enumerate(curves):
        resampled[i] = np.interp(grid, normalize_x(curve), curve)
    return grid, resampled


def plot_session_force_curves(
    session_id: int, ax: Axes | None = None
) -> tuple[Figure, Axes]:
    """Plot all force curves of a session plus their average."""
    curves = load_force_curves(session_id)
    if not curves:
        raise ValueError(f"No force curves found for session {session_id}")

    if ax is None:
        fig, ax = plt.subplots(figsize=(9, 5))
    else:
        fig = ax.figure

    bg_color = "#FFFFFF"

    fig.patch.set_facecolor(bg_color)  # Outside the axes
    ax.set_facecolor(bg_color)

    # All individual strokes as a single artist; overlaps accumulate opacity
    segments = [np.column_stack((normalize_x(c), c)) for c in curves]
    ax.add_collection(
        LineCollection(
            segments,
            colors="0.15",
            alpha=stroke_alpha(len(curves)),
            linewidths=1,
            zorder=2,
        )
    )

    # Average and quartile curves
    grid, resampled = resample_curves(curves)
    avg = resampled.mean(axis=0)
    q1, q3 = np.percentile(resampled, [25, 75], axis=0)

    ax.plot(grid, avg, color="red", linewidth=3, zorder=3)
    ax.plot(grid, q1, color="red", linewidth=1.5, linestyle=":", zorder=3)
    ax.plot(grid, q3, color="red", linewidth=1.5, linestyle=":", zorder=3)

    ax.autoscale_view()
    ax.set_xlim(0, 100)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("Stroke progress (%)")
    ax.set_ylabel("Force (N)")
    ax.set_title(f"Session {session_id}: all force curves")
    ax.grid(alpha=0.3, zorder=0)

    ax.legend(
        handles=[
            Line2D(
                [],
                [],
                color="0.15",
                alpha=0.6,
                label=f"Individual strokes (n={len(curves)})",
            ),
            Line2D([], [], color="red", linewidth=3, label="Average"),
            Line2D(
                [],
                [],
                color="red",
                linewidth=1.5,
                linestyle=":",
                label="Q1 / Q3 (25th / 75th percentile)",
            ),
        ]
    )

    return fig, ax
