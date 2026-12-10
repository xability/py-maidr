"""The quartile lines of ``seaborn.violinplot(inner="quart")`` as a box layer.

Measured on seaborn 0.13.2. With ``inner="quart"`` seaborn draws, for every
violin, its body (a ``PolyCollection``) and then three two-point ``Line2D``\\ s
at the 25th, 50th and 75th percentile of the group, each as wide as the body
is at that value. A group with no variance gets neither: seaborn draws one
flat line for it and moves on.

What maidr.js does with a ``violin_box`` layer decides the rest (measured
with the bundled 5.0.0, and 4.18.1 where it differs):

* its sections are minimum, 25%, 50%, 75% and maximum. The minimum cannot be
  left out: it is the section a reader lands on when entering the layer and
  when moving from one violin to the next, and a point without ``min`` puts
  ``undefined`` into the layer's value range. Measured in a browser (4.18.1)
  with ``min`` and ``max`` removed from this layer: every arrow key raised
  ``Failed to set the 'value' property on 'AudioParam'`` and no point was
  announced. ``min`` and ``max`` are therefore emitted, as the smallest and
  largest observation of the group, read from seaborn's own frame. They are
  the data's, they are named "Minimum" and "Maximum", and nothing marks them
  on the chart, so they carry no selector. Tukey whisker ends, which the
  default ``inner="box"`` layer emits because seaborn draws them there, would
  be values that are neither drawn nor the extremes, and are not used;
* it outlines the median from ``q2``, and, since 5.0.0 (xability/maidr#1796),
  the 25% and 75% stops from ``q1`` and ``q3``, the keys its ``box`` model
  reads. The selectors name the two lines there, so each quartile stop is
  outlined on its own line. ``iq`` is empty: no element of this chart spans
  the quartiles. 4.18.1 took the 25% and 75% outlines from the two ends of
  the ``iq`` element only, and announced those two stops without an
  outline.

The quartiles are read from the lines, not recomputed. The group's data is
used to decide which violin a trio belongs to and to supply the extremes.
"""

from __future__ import annotations

import uuid
from typing import Any, Collection, Sequence

import numpy as np
from matplotlib.axes import Axes
from matplotlib.collections import PolyCollection
from matplotlib.lines import Line2D

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.plot.violin_box_plot import ViolinBoxPlot

#: How far a line's end may sit from the body's edge, as a share of the
#: body's width, and a drawn quartile from the group's, as a share of the
#: group's range. Both are exact up to floating point in what was measured.
_TOLERANCE = 1e-6


def is_quartile_inner(inner: Any) -> bool:
    """
    Whether seaborn draws quartile lines for this ``inner`` value.

    Parameters
    ----------
    inner : Any
        The ``inner`` argument ``_CategoricalPlotter.plot_violins`` received.

    Returns
    -------
    bool
        True for ``"quart"`` and the longer spellings seaborn accepts
        (``"quartile"``, ``"quartiles"``): it tests ``inner.startswith``.
    """
    return isinstance(inner, str) and inner.startswith("quart")


def _scaled(ax: Axes, points: np.ndarray) -> np.ndarray:
    """
    Data coordinates in the space seaborn computed them in.

    Seaborn takes percentiles and interpolates the body's edges on the scaled
    axis (the logarithm, on a log axis) and draws the inverse. The checks in
    this module are exact there and only approximate in data coordinates.

    Parameters
    ----------
    ax : Axes
        The axes the points were drawn on.
    points : numpy.ndarray
        ``(n, 2)`` data coordinates.

    Returns
    -------
    numpy.ndarray
        ``(n, 2)``, each column passed through its axis' scale transform.
    """
    return np.column_stack(
        [
            ax.xaxis.get_transform().transform(points[:, 0]),
            ax.yaxis.get_transform().transform(points[:, 1]),
        ]
    )


def _flat_line(ax: Axes, line: Line2D, value_column: int) -> np.ndarray | None:
    """
    A line's two ends on the scaled axes, if it could be a quartile line.

    Parameters
    ----------
    ax : Axes
        The axes the line was drawn on.
    line : Line2D
        A line the violin call added.
    value_column : int
        Column of the measurement axis: 1 for a vertical violin, 0 otherwise.

    Returns
    -------
    numpy.ndarray or None
        ``(2, 2)`` scaled coordinates, or None unless the line has exactly
        two finite points at one value.
    """
    points = np.asarray(line.get_xydata(), dtype=float)
    if points.shape != (2, 2) or not np.isfinite(points).all():
        return None
    points = _scaled(ax, points)
    if not np.isfinite(points).all():
        return None
    if points[0, value_column] != points[1, value_column]:
        return None
    return points


def _body_span(
    outline: np.ndarray, value: float, value_column: int
) -> tuple[float, float] | None:
    """
    Where a violin body's outline crosses one value.

    Parameters
    ----------
    outline : numpy.ndarray
        ``(n, 2)`` closed outline of the body, on the scaled axes.
    value : float
        A position on the measurement axis.
    value_column : int
        Column of the measurement axis.

    Returns
    -------
    tuple[float, float] or None
        The lowest and highest position on the category axis at which the
        outline is at ``value``, or None when it never is.
    """
    along = outline[:, value_column]
    across = outline[:, 1 - value_column]
    start, end = along[:-1], along[1:]
    crosses = (np.minimum(start, end) <= value) & (value <= np.maximum(start, end))
    if not crosses.any():
        return None

    start, end = start[crosses], end[crosses]
    from_, to = across[:-1][crosses], across[1:][crosses]
    rise = end - start
    level = rise == 0
    share = np.where(level, 0.0, (value - start) / np.where(level, 1.0, rise))
    hits = np.concatenate([from_ + share * (to - from_), to[level]])
    return float(hits.min()), float(hits.max())


def _trio_of(
    outline: np.ndarray,
    candidates: list[tuple[Line2D, np.ndarray]],
    value_column: int,
) -> list[tuple[Line2D, np.ndarray]]:
    """
    The candidate lines that run from one edge of a body to the other.

    Parameters
    ----------
    outline : numpy.ndarray
        ``(n, 2)`` closed outline of the body, on the scaled axes.
    candidates : list
        ``(line, scaled ends)`` pairs not yet given to a body.
    value_column : int
        Column of the measurement axis.

    Returns
    -------
    list
        The pairs whose two ends are the body's two edges at the line's
        value, in the order given.
    """
    across = outline[:, 1 - value_column]
    slack = _TOLERANCE * float(np.ptp(across))
    found = []
    for line, ends in candidates:
        span = _body_span(outline, float(ends[0, value_column]), value_column)
        if span is None:
            continue
        low, high = sorted(ends[:, 1 - value_column])
        if abs(low - span[0]) <= slack and abs(high - span[1]) <= slack:
            found.append((line, ends))
    return found


def _group_quartiles(
    ax: Axes, values: Any, value_column: int
) -> tuple[np.ndarray, float, float, float] | None:
    """
    One group's quartiles as seaborn computes them, and its extremes.

    Parameters
    ----------
    ax : Axes
        The axes the group was drawn on, for the measurement axis' scale.
    values : Any
        The group's observations, from seaborn's frame.
    value_column : int
        Column of the measurement axis.

    Returns
    -------
    tuple or None
        ``(quartiles, slack, minimum, maximum)``: the three percentiles on
        the scaled axis, how far a drawn one may sit from them, and the
        smallest and largest observation in data units. None when the group
        cannot have quartile lines: not numeric, empty, not drawable on the
        axis' scale, or without variance.
    """
    try:
        observed = np.asarray(values, dtype=float)
    except (TypeError, ValueError):
        return None
    observed = observed[np.isfinite(observed)]
    if observed.size == 0:
        return None

    axis = ax.yaxis if value_column == 1 else ax.xaxis
    with np.errstate(divide="ignore", invalid="ignore"):
        scaled = np.asarray(axis.get_transform().transform(observed), dtype=float)
    if not np.isfinite(scaled).all() or np.ptp(scaled) == 0:
        return None

    return (
        np.percentile(scaled, [25, 50, 75]),
        _TOLERANCE * float(np.ptp(scaled)),
        float(observed.min()),
        float(observed.max()),
    )


def read_quartile_violins(
    ax: Axes,
    groups: Sequence[str],
    values: Sequence[Any],
    orientation: str,
    lines: Collection[Line2D],
    bodies: Collection[Any],
) -> list[dict]:
    """
    Pair the quartile lines one violin call drew with the groups they describe.

    Two steps, neither of which trusts the order the lines were drawn in:

    1. a line belongs to the body whose two edges its ends sit on. That is
       how seaborn places it, and it holds for dodged, split and overlapping
       (``dodge=False``) violins alike. A line on no body is not a quartile
       line: the flat line of a group without variance, for one;
    2. a body's three lines belong to the group whose 25th, 50th and 75th
       percentile they are drawn at. Draw order only breaks a tie between
       groups with identical quartiles.

    The layer is declined, by returning nothing, when a body does not hold
    exactly three such lines or its three match no group: emitting the rest
    would pair some violin with a neighbour's values. A group seaborn drew no
    body for is left out, as it is from the density layer.

    Parameters
    ----------
    ax : Axes
        The panel the violins were drawn on.
    groups : sequence of str
        Group names, in the order the default violin layer emits them.
    values : sequence
        Each group's observations, from seaborn's frame.
    orientation : str
        ``"vert"`` or ``"horz"``.
    lines : collection of Line2D
        The lines this call added to the panel.
    bodies : collection
        The collections this call added to the panel.

    Returns
    -------
    list[dict]
        One dict per violin, in group order, with keys ``group``, ``lines``
        (the q1, median and q3 ``Line2D``), ``quartiles`` (their values in
        data units, read from the lines), ``min`` and ``max`` (the group's
        extreme observations). Empty when the layer is declined.
    """
    value_column = 1 if orientation == "vert" else 0

    own_lines = {id(line) for line in lines}
    candidates = []
    for line in ax.lines:
        if id(line) not in own_lines:
            continue
        ends = _flat_line(ax, line, value_column)
        if ends is not None:
            candidates.append((line, ends))

    own_bodies = {id(body) for body in bodies}
    trios: list[list[tuple[Line2D, np.ndarray]]] = []
    for body in ax.collections:
        if not isinstance(body, PolyCollection) or id(body) not in own_bodies:
            continue
        paths = body.get_paths()
        if not paths:
            continue
        outline = _scaled(ax, np.asarray(paths[0].vertices, dtype=float))
        outline = outline[np.isfinite(outline).all(axis=1)]
        if len(outline) < 3:
            return []
        outline = np.vstack([outline, outline[:1]])

        trio = _trio_of(outline, candidates, value_column)
        if len(trio) != 3:
            return []
        claimed = {id(line) for line, _ in trio}
        candidates = [pair for pair in candidates if id(pair[0]) not in claimed]
        # q1, median, q3 by value; equal values keep seaborn's draw order.
        trios.append(sorted(trio, key=lambda pair: pair[1][0, value_column]))

    expected = [_group_quartiles(ax, group, value_column) for group in values]
    paired: dict[int, dict] = {}
    for trio in trios:
        drawn = np.array([ends[0, value_column] for _, ends in trio])
        match = next(
            (
                index
                for index, stats in enumerate(expected)
                if stats is not None
                and index not in paired
                and index < len(groups)
                and np.all(np.abs(drawn - stats[0]) <= stats[1])
            ),
            None,
        )
        if match is None:
            return []
        paired[match] = {
            "group": str(groups[match]),
            "lines": tuple(line for line, _ in trio),
            "quartiles": tuple(
                float(np.asarray(line.get_xydata(), dtype=float)[0, value_column])
                for line, _ in trio
            ),
            "min": expected[match][2],
            "max": expected[match][3],
        }

    return [paired[index] for index in sorted(paired)]


class ViolinQuartilePlot(ViolinBoxPlot):
    """
    The ``violin_box`` layer of a violin drawn with ``inner="quart"``.

    Emits the same point and selector shape as :class:`ViolinBoxPlot`, in the
    same order, so the layer reads like the default violin's. ``q1``, ``q2``
    and ``q3`` are the values of the three drawn lines. ``min`` and ``max``
    are the group's smallest and largest observation: they are not drawn as
    marks with ``inner="quart"`` and have no selector. See the module
    docstring for why they are emitted and why ``iq`` is empty.

    Parameters
    ----------
    ax : Axes
        The axes the violins were drawn on.
    violins : list[dict]
        What :func:`read_quartile_violins` returned.
    orientation : str
        ``"vert"`` or ``"horz"``.
    """

    def __init__(self, ax: Axes, violins: list[dict], orientation: str) -> None:
        super().__init__(
            ax,
            groups=[violin["group"] for violin in violins],
            values=[],
            orientation=orientation,
        )
        self._violins = violins
        self._quartile_gids: list[tuple[str, str, str]] = []
        self._support_highlighting = True

    def _extract_plot_data(self) -> list[dict]:
        """
        Build one ``BoxPoint`` per violin and tag its three lines.

        Returns
        -------
        list[dict]
            ``z, lowerOutliers, min, q1, q2, q3, max, upperOutliers`` per
            violin, in the order :meth:`ViolinBoxPlot._in_emitted_order`
            gives. The outlier lists are empty: none are drawn or computed.
        """
        # Rebuilt per render, as the element list is (#354).
        self._quartile_gids = []
        rows: list[dict] = []
        for violin in self._violins:
            gids = []
            for line in violin["lines"]:
                gid = f"maidr-{uuid.uuid4()}"
                line.set_gid(gid)
                gids.append(gid)
                self._elements.append(line)
            self._quartile_gids.append((gids[0], gids[1], gids[2]))

            q1, q2, q3 = violin["quartiles"]
            rows.append(
                {
                    MaidrKey.Z.value: violin["group"],
                    MaidrKey.LOWER_OUTLIER.value: [],
                    MaidrKey.MIN.value: violin["min"],
                    MaidrKey.Q1.value: q1,
                    MaidrKey.Q2.value: q2,
                    MaidrKey.Q3.value: q3,
                    MaidrKey.MAX.value: violin["max"],
                    MaidrKey.UPPER_OUTLIER.value: [],
                }
            )
        return self._in_emitted_order(rows)

    def _get_selector(self) -> list[dict]:
        """
        Name each violin's three drawn lines.

        Returns
        -------
        list[dict]
            One ``BoxSelector`` per violin, in the order of the data. ``q1``,
            ``q2`` and ``q3`` each match the one ``<path>`` of a line;
            ``min``, ``max`` and ``iq`` are empty because nothing is drawn
            for them.
        """
        selectors = [
            {
                MaidrKey.LOWER_OUTLIER.value: [],
                MaidrKey.MIN.value: "",
                MaidrKey.IQ.value: "",
                MaidrKey.Q1.value: f"g[id='{q1}'] > path",
                MaidrKey.Q2.value: f"g[id='{q2}'] > path",
                MaidrKey.Q3.value: f"g[id='{q3}'] > path",
                MaidrKey.MAX.value: "",
                MaidrKey.UPPER_OUTLIER.value: [],
            }
            for q1, q2, q3 in self._quartile_gids
        ]
        return self._in_emitted_order(selectors)
