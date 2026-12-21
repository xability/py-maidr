from __future__ import annotations

import sys
from typing import Any

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.collections import PathCollection

from maidr.core.context_manager import ContextManager
from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.scatterplot import (
    DRAWN_POINTS,
    GROUP_LABEL,
    POINT_DEPTH,
    POINT_GROUPS,
    drawn_offsets,
    hue_groups,
)
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import drew_nothing, prospective_axes
from maidr.patch.common import _draw_quietly, wrap_seaborn


def _points_of(plot, ax: Axes | None) -> PathCollection | None:
    """
    The collection a call drew, if it can be had.

    Parameters
    ----------
    plot : Any
        Whatever the patched function returned. ``Axes.scatter`` returns the
        collection; ``seaborn.scatterplot`` returns the axes.
    ax : Axes or None
        The axes drawn on.

    Returns
    -------
    PathCollection or None
        The collection, or ``None`` when neither the return value nor the
        axes offers one.
    """
    if isinstance(plot, PathCollection):
        return plot
    collections = [
        artist
        for artist in (getattr(ax, "collections", ()) or ())
        if isinstance(artist, PathCollection)
    ]
    return collections[0] if collections else None


def _variable(value: Any, data: Any) -> tuple[str, Any] | None:
    """
    One of a seaborn call's variables, as its name and its values.

    Parameters
    ----------
    value : Any
        What the call gave for the variable: a column's name, or the values.
    data : Any
        The call's ``data``.

    Returns
    -------
    tuple of (str, Any) or None
        The name, empty when the values have none, and the values; ``None``
        when the variable was not given or cannot be found.
    """
    if value is None:
        return None
    if isinstance(value, str):
        try:
            return _own_name(value), data[value]
        except Exception:
            return None
    return _own_name(getattr(value, "name", None)), value


def _own_name(name: Any) -> str:
    """
    A variable's name, unless it is one seaborn made up.

    ``relplot`` renames every column it was given to ``_x``, ``_hue``,
    ``_size`` and so on before it calls ``scatterplot``, and a reader told a
    point's "_size" has been told an implementation detail.

    Parameters
    ----------
    name : Any
        A column's name, or a vector's ``name``.

    Returns
    -------
    str
        The name, or an empty string for none and for a made-up one.
    """
    text = "" if name is None else str(name)
    return "" if text in _SEABORN_NAMES else text


#: The names ``relplot`` gives the columns it hands ``scatterplot``.
_SEABORN_NAMES = frozenset(
    f"_{name}" for name in ("x", "y", "hue", "size", "style", "units", "weight")
)


def _mapped_by_the_caller() -> bool:
    """
    Whether ``Axes.scatter`` was called by a library that maps its own sizes.

    ``plotnine`` hands ``Axes.scatter`` marker areas it has already worked
    out from a ``size`` aesthetic, so the ``s=`` on the collection is a
    paint there and not the numbers the chart was given.

    Returns
    -------
    bool
        ``True`` when the nearest caller outside maidr and wrapt is
        plotnine.
    """
    frame = sys._getframe(1)
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if not module.startswith(("maidr.", "wrapt")):
            return module.startswith("plotnine")
        frame = frame.f_back
    return False


def _seaborn_depth(
    args: tuple, kwargs: dict, points: PathCollection, grouped: bool
) -> tuple[str, np.ndarray] | None:
    """
    The numbers a ``seaborn.scatterplot`` call drew as color or size.

    seaborn maps a numeric ``hue=`` to a color and a numeric ``size=`` to a
    marker area before it draws, so the collection holds paints, and a
    reader told a point's area in points squared has been told nothing. The
    numbers are still in the call. They are used only when the call's own
    ``x`` and ``y``, with the rows seaborn leaves out for a missing value
    taken out, are exactly the points the collection drew: that is what says
    row *n* of the data is point *n* of the chart. A categorical or date
    axis, a faceted call's reshaped data and anything else that does not
    line up is read without a third value rather than with a guessed one.

    ``hue=`` before ``size=``, the order :func:`drawn_depth` reads ``c=`` and
    ``s=`` in -- unless the hue is the grouping the layer already names its
    points by, which leaves ``z`` to the size.

    Parameters
    ----------
    args, kwargs
        The call's arguments.
    points : PathCollection
        The collection the call drew.
    grouped : bool
        Whether the hue was read as groups.

    Returns
    -------
    tuple of (str, ndarray) or None
        The variable's name and one value per offset, or ``None``.
    """
    data = kwargs.get("data", args[0] if args else None)
    read = {
        name: _variable(kwargs.get(name), data)
        for name in ("x", "y", "hue", "size", "style")
    }
    if read["x"] is None or read["y"] is None:
        return None

    try:
        import pandas as pd

        # seaborn lines vectors up by their index, not by position, so two
        # that are indexed differently are not row for row what was drawn.
        indexed = [
            found[1].index
            for found in read.values()
            if found and isinstance(found[1], pd.Series)
        ]
        if any(not index.equals(indexed[0]) for index in indexed[1:]):
            return None

        columns = {
            name: pd.Series(np.asarray(found[1]))
            for name, found in read.items()
            if found
        }
        count = len(columns["x"])
        if any(len(column) != count for column in columns.values()):
            return None
        kept = np.ones(count, dtype=bool)
        for column in columns.values():
            kept &= ~column.isna().to_numpy()
        drawn = np.column_stack(
            [
                columns["x"].to_numpy(dtype=float)[kept],
                columns["y"].to_numpy(dtype=float)[kept],
            ]
        )
        offsets = drawn_offsets(points)
        if drawn.shape != offsets.shape or not np.array_equal(drawn, offsets):
            return None

        for name in ("hue", "size"):
            found = read[name]
            if found is None or (name == "hue" and grouped):
                continue
            column = columns[name]
            if column.dtype.kind not in "iuf":
                continue
            fallback = "Color" if name == "hue" else "Size"
            return found[0] or fallback, column.to_numpy(dtype=float)[kept]
    except Exception:
        return None
    return None


def scatter(wrapped, instance, args, kwargs) -> Axes | PathCollection:
    """
    Patch for ``Axes.scatter`` and ``seaborn.scatterplot``.

    Registers one layer for the collection the call drew. Where the call
    drew a grouped scatter, the layer names each point's group and carries
    the legend; where its points have a numeric third value -- a color
    scale, a bubble's size -- it carries that as ``z``.

    The groups have to be found here rather than inside the layer because
    seaborn draws every hue group as a single ``PathCollection`` with a
    color per point, and the legend that names those colors is read as the
    call returns. They used to become a layer each (#544). maidr.js 5.2
    reads them from one layer instead -- an instrument per group, the whole
    cloud first and a view per group after it (xability/maidr#1938) -- so a
    reader can now hear the groups against each other, which separate layers
    never let them do.

    See :func:`maidr.core.plot.scatterplot.hue_groups` for every reason a
    grouped-looking chart is read without groups anyway.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # How many collections the target axes held before the call, so a call
    # that adds none can be told from one that adds a collection of no
    # points. `seaborn.scatterplot` returns the *axes*, so its return value
    # says nothing about what it drew, and an empty call went on to sweep the
    # axes and find an earlier call's points -- announcing the same points
    # twice, under two layers, with nothing to say they were the same (#623).
    #
    # Guessed axes are not trusted: the count is used only when the axes
    # counted is the one the call came back with, which is exact. Anything
    # else declines to decide and registers as before.
    #
    # Which means it is only ever read for the seaborn binding, whose return
    # value is the axes. `Axes.scatter` hands its collection back and its
    # `instance` is the axes, so a count taken there could never be used --
    # and asking pyplot for a current axes to take it had one effect only:
    # `plt.gca()` on a pyplot figure with no axes creates one, so an
    # object-oriented `ax.scatter()` put an empty panel on whatever unrelated
    # pyplot figure happened to be current (#755).
    counted = None if isinstance(instance, Axes) else prospective_axes(kwargs)
    before = len(counted.collections) if counted is not None else None

    # Hand the layer the collection this call drew. `ScatterPlot` otherwise
    # takes the *first* `PathCollection` on the axes, which is right only
    # while a layer is one collection -- and seaborn's categorical scatters
    # are one per category. Measured on a three-category `stripplot`: three
    # layers registered, all three holding category "a", and 60 of the 90
    # drawn points absent from the schema entirely (#426). Two plain
    # `ax.scatter()` calls fail the same way.
    #
    # `seaborn.scatterplot` is wrapped through this same function and returns
    # an `Axes` rather than the collection, so `_points_of` falls back to the
    # sweep -- which is correct for it, since it draws every point as a
    # single collection even under `hue`.
    with ContextManager.set_internal_context():
        plot = _draw_quietly(wrapped, args, kwargs)

    # A call that drew no points registers nothing -- as an empty artist for
    # the `ax.scatter` spelling, and as an unchanged collection count for the
    # seaborn one (#623).
    if drew_nothing(plot):
        return plot
    if (
        before is not None
        and counted is plot
        and len(plot.collections) == before
    ):
        return plot

    ax = FigureManager.get_axes(plot)
    kwargs.pop("ax", None)
    points = _points_of(plot, ax)

    groups = hue_groups(ax, points) if points is not None else None

    # `Axes.scatter` was handed the numbers it drew, and they are still on
    # the collection. seaborn's are in its call; see `_seaborn_depth`.
    depth: Any = None
    if isinstance(instance, Axes):
        depth = None if _mapped_by_the_caller() else True
    elif points is not None:
        depth = _seaborn_depth(args, kwargs, points, groups is not None)

    # The collection where there is one to hand over, which for seaborn is
    # the one a sweep of the axes would find; the return value otherwise, for
    # the layer to sweep with.
    extra: dict = {DRAWN_POINTS: plot if points is None else points}
    if depth is not None:
        extra[POINT_DEPTH] = depth
    if groups is not None:
        # One membership list per group, for the one collection this call
        # drew. `hue_groups` answers in the offsets of the collection it was
        # asked about; the layer takes a list of those, one per collection.
        extra[POINT_GROUPS] = [(name, [members]) for name, members in groups]
        # The variable the groups are levels of, for the legends that do not
        # title it: with `hue=` and `size=` together seaborn writes each
        # variable's name as an entry of the legend instead.
        if not isinstance(instance, Axes):
            data = kwargs.get("data", args[0] if args else None)
            hue = _variable(kwargs.get("hue"), data)
            if hue and hue[0]:
                extra[GROUP_LABEL] = hue[0]

    FigureManager.create_maidr(ax, PlotType.SCATTER, **dict(kwargs, **extra))
    return plot


# Patch matplotlib function.
wrapt.wrap_function_wrapper(Axes, "scatter", scatter)


@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    # Patch seaborn function.
    wrap_seaborn("scatterplot", scatter)
