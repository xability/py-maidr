"""Pair the inner-box lines of ``seaborn.violinplot`` with their groups.

Measured on seaborn 0.13.2. With ``inner="box"`` seaborn draws, for each group
in the order it iterates them (category levels, then hue levels within each),
three ``Line2D``\\ s: the whisker (two points), the box (two points) and the
median (one point, drawn as a marker). A group whose density cannot be fitted
(one observation, or no variance) gets one flat two-point line across the
violin's position, at the group's mean, instead.

``violinplot._classify_sns_box_lines`` groups the lines by their position on
the category axis. Two violins at one position share a bucket: a split violin
(each half's box is moved aside by a screen-space transform, not in data
coordinates) and ``dodge=False`` both put one hue level on top of another, so
the six lines at that position were read as one violin and the next violin had
no selector. On ``sns.violinplot(df, x="g", y="y", hue="h", split=True)``,
four groups were emitted with two selectors.

:func:`box_lines_in_draw_order` reads the lines in the order seaborn drew them
instead and checks each violin's lines against its group: the median line must
sit at the group's median and a flat line at the group's mean, both in the
scaled space seaborn computes them in. It returns ``None`` when any line does
not fit, and the caller then classifies by position as before.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np
from matplotlib.axes import Axes
from matplotlib.lines import Line2D


def _points(line: Line2D) -> np.ndarray:
    """A line's data coordinates as a float ``(n, 2)`` array."""
    return np.asarray(line.get_xydata(), dtype=float).reshape(-1, 2)


def _at(scaled: float, expected: float) -> bool:
    """Whether a drawn value is the computed one, up to float rounding."""
    return bool(np.isclose(scaled, expected, rtol=1e-9, atol=1e-12))


def box_lines_in_draw_order(
    ax: Axes,
    added: Sequence[Line2D],
    values: Sequence[np.ndarray],
    orientation: str,
) -> list[dict] | None:
    """
    One ``{"whisker", "iq", "median"}`` map per group, read in draw order.

    Parameters
    ----------
    ax : Axes
        The panel the violins were drawn on.
    added : sequence of Line2D
        The lines this call added to the panel, in the order they were drawn.
    values : sequence of numpy.ndarray
        Each group's observations, in the order ``_panel_groups`` returns
        them, which is the order seaborn draws them in.
    orientation : str
        ``"vert"`` or ``"horz"``.

    Returns
    -------
    list of dict or None
        One map per group, in group order, as ``_classify_sns_box_lines``
        returns them; a group drawn as a flat line has only ``whisker`` set.
        ``None`` when the lines do not account for the groups one for one.
    """
    if not added or not values:
        return None

    value_column = 1 if orientation == "vert" else 0
    position_column = 1 - value_column
    axis = ax.yaxis if orientation == "vert" else ax.xaxis
    scale = axis.get_transform().transform

    lines = list(added)
    result: list[dict] = []
    index = 0
    for group in values:
        observed = np.asarray(group, dtype=float)
        observed = scale(observed[np.isfinite(observed)])
        observed = observed[np.isfinite(observed)]
        if not len(observed) or index >= len(lines):
            return None

        trio = lines[index : index + 3]
        shapes = [len(_points(line)) for line in trio]
        if shapes == [2, 2, 1]:
            whisker, box, median = (_points(line) for line in trio)
            # The whisker and the box run along the value axis at the
            # violin's position; the median is one point on the box.
            for segment in (whisker, box):
                if segment[0, position_column] != segment[1, position_column]:
                    return None
            drawn = scale(median[:, value_column])[0]
            if not _at(drawn, float(np.median(observed))):
                return None
            result.append({"whisker": trio[0], "iq": trio[1], "median": trio[2]})
            index += 3
            continue

        flat = _points(lines[index])
        if len(flat) != 2 or flat[0, value_column] != flat[1, value_column]:
            return None
        drawn = scale(flat[:1, value_column])[0]
        if not _at(drawn, float(np.mean(observed))):
            return None
        result.append({"whisker": lines[index], "iq": None, "median": None})
        index += 1

    if index != len(lines):
        return None
    return result
