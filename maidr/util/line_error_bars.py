"""
The error bars ``seaborn.lineplot(err_style="bars")`` draws on a line.

With ``err_style="bars"`` seaborn draws each estimate line with ``ax.plot``
and then its intervals with ``ax.errorbar(x, y, yerr=..., linestyle="")``.
That second call leaves an ``ErrorbarContainer`` holding three kinds of
artist, measured on seaborn 0.13.2 and matplotlib 3.11:

* a data line: a ``Line2D`` with the estimate line's own coordinates,
  ``linestyle=""`` and no marker, so it draws nothing;
* cap lines, only with ``err_kws={"capsize": ...}``: two more ``Line2D``\\ s
  whose markers are the caps;
* one ``LineCollection`` with a two-point segment per bar, and an empty
  segment where the interval is NaN (one observation at an x under
  ``errorbar="sd"``).

Every one of those ``Line2D``\\ s was read as a series of its own: the line
layer listed the same series twice, four times with caps, and the bars'
extents were not read at all.

This module separates the two. :func:`series_lines` is called by the patch
with the artists one ``lineplot`` call drew: it returns the estimate lines
and leaves, on each, the bar collection drawn for it. :func:`intervals_of`
is called by the line layer at extraction and reads that collection.

The interval is read from the drawn segments, not recomputed, and paired to
the line's samples by position along x, so a chart drawn with
``err_kws={"errorevery": 2}`` gives an interval to every second point only.
It is the ``yMin``/``yMax`` a shaded band gives a line's points
(:mod:`maidr.util.confidence_band`), which maidr.js reads per point.

Bars along x are not read. ``orient="y"`` draws them with ``xerr``, and a
line point has no ``xMin``/``xMax``; the band case declines the same chart
for the same reason (``fill_betweenx``, #601).
"""

from __future__ import annotations

import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.container import ErrorbarContainer
from matplotlib.lines import Line2D

#: Attribute :func:`series_lines` sets on an estimate line: the
#: ``LineCollection`` of the error bars drawn for it.
#:
#: Kept on the artist rather than handed to the layer, because a line layer
#: is one per axes and holds its lines by reference: a second ``lineplot``
#: call on the same axes adds its lines to a layer that already exists.
ERROR_BARS = "_maidr_line_error_bars"


def _bars_along_y(container: ErrorbarContainer) -> LineCollection | None:
    """
    The collection drawing a container's intervals along y, or None.

    A call with both ``xerr`` and ``yerr`` draws two collections, x first.
    seaborn passes one of the two; ``err_kws`` can add the other.
    """
    if not container.has_yerr:
        return None
    collections = container.lines[2]
    index = 1 if container.has_xerr else 0
    if len(collections) <= index:
        return None
    bars = collections[index]
    return bars if isinstance(bars, LineCollection) else None


def series_lines(drawn: list, containers: list) -> list:
    """
    The estimate lines among what one ``lineplot`` call drew.

    Each ``ErrorbarContainer``'s data line and cap lines are left out, and
    each container's bars are recorded on the line they were drawn for.

    A container is paired with the estimate line drawn immediately before
    its data line, which is the order seaborn draws them in, and only when
    the two carry the same coordinates, which is how seaborn calls
    ``errorbar``. A container that fails either test keeps its lines out of
    the series but gives no line its bars.

    Parameters
    ----------
    drawn : list of Line2D
        The lines the call added to the axes, in drawing order.
    containers : list of ErrorbarContainer
        The error bar containers the call added to the axes.

    Returns
    -------
    list of Line2D
        The lines that are series, in drawing order.
    """
    not_series = set()
    for container in containers:
        data_line, caps, _ = container.lines
        if data_line is not None:
            not_series.add(id(data_line))
        not_series.update(id(cap) for cap in caps)

    # The estimate line drawn last before each data line.
    owners: dict = {}
    latest = None
    for line in drawn:
        if id(line) in not_series:
            owners[id(line)] = latest
        else:
            latest = line

    claimed = set()
    for container in containers:
        data_line = container.lines[0]
        owner = None if data_line is None else owners.get(id(data_line))
        bars = _bars_along_y(container)
        if owner is None or bars is None or id(owner) in claimed:
            continue
        if not np.array_equal(
            np.asarray(owner.get_xydata(), dtype=float),
            np.asarray(data_line.get_xydata(), dtype=float),
            equal_nan=True,
        ):
            continue
        claimed.add(id(owner))
        setattr(owner, ERROR_BARS, bars)

    return [line for line in drawn if id(line) not in not_series]


def error_bars_of(line: Line2D) -> LineCollection | None:
    """
    The error bars drawn for a line, while they are still on its axes.

    Parameters
    ----------
    line : Line2D
        A line of a line layer.

    Returns
    -------
    LineCollection or None
        The collection :func:`series_lines` recorded, or None for a line
        with no error bars, or whose bars were since removed from the axes.
    """
    bars = getattr(line, ERROR_BARS, None)
    if bars is None or bars.axes is None or bars.axes is not line.axes:
        return None
    return bars


def _bounds_by_position(bars: LineCollection) -> dict:
    """
    Each drawn bar's lower and upper end, keyed by its position along x.

    A segment that is not two finite points at one x is not a bar and is
    skipped: matplotlib keeps an empty segment for a NaN interval. A position
    carrying two different bars is left out, since a sample there could not
    be told which is its own.
    """
    bounds: dict = {}
    ambiguous = set()
    for segment in bars.get_segments():
        ends = np.asarray(segment, dtype=float)
        if ends.shape != (2, 2) or not np.isfinite(ends).all():
            continue
        if ends[0, 0] != ends[1, 0]:
            continue
        position = float(ends[0, 0])
        low, high = sorted((float(ends[0, 1]), float(ends[1, 1])))
        if bounds.get(position, (low, high)) != (low, high):
            ambiguous.add(position)
        bounds[position] = (low, high)
    for position in ambiguous:
        del bounds[position]
    return bounds


def intervals_of(line: Line2D) -> list | None:
    """
    The drawn interval at each of a line's samples.

    Parameters
    ----------
    line : Line2D
        A line of a line layer.

    Returns
    -------
    list or None
        None when the line has no error bars. Otherwise one entry per
        sample with a finite x, in order, which are the samples a line layer
        emits: ``(low, high)`` where a bar is drawn at the sample's x and
        contains its y, else None.
    """
    bars = error_bars_of(line)
    if bars is None:
        return None
    samples = np.asarray(line.get_xydata(), dtype=float)
    if samples.ndim != 2 or samples.shape[1] != 2:
        return []
    samples = samples[np.isfinite(samples[:, 0])]
    bounds = _bounds_by_position(bars)
    intervals: list = []
    for position, value in samples.tolist():
        interval = bounds.get(position)
        # A bar is drawn from `y - err` to `y + err` with `err >= 0`, so it
        # contains its own estimate exactly; one that does not is not this
        # sample's.
        if interval is not None and not interval[0] <= value <= interval[1]:
            interval = None
        intervals.append(interval)
    return intervals
