from __future__ import annotations

import math
import uuid
from numbers import Real
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.collections import PolyCollection
from matplotlib.container import ErrorbarContainer
from matplotlib.lines import Line2D

from maidr.core.enum import PlotType
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import _draw_quietly, common, wrap_seaborn
from maidr.patch.network_graph import DRAWINGS
from maidr.core.context_manager import ContextManager
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.prebuilt import PrebuiltPlot
from maidr.core.plot.regplot import BAND_OWNED
from maidr.util.confidence_band import edges_of
from maidr.util.line_error_bars import series_lines
from maidr.util.step_utils import is_step_layer

#: The attribute the accumulated series live on. A layer describes the lines
#: its own calls drew; see `line()` for what sweeping the axes collected.
DRAWN_SERIES = "_maidr_line_series"

#: The "this axes already has a layer" latch. Kept beside ``DRAWN_SERIES``
#: because the two are reset together and nothing else may set either.
PLOT_CREATED = "_maidr_plot_created"


def forget_axes_state(ax: Axes) -> None:
    """Drop the per-axes registration state this module stashes.

    ``line()`` records two things directly on the ``Axes`` object: the
    accumulated series, and a latch saying a layer already exists. Both are
    plain instance attributes, so ``ax.clear()`` leaves them untouched --
    matplotlib resets the state *it* owns, and knows nothing about these.

    That makes them the one thing a clear has to be told about. Without
    this, clearing an axes and drawing on it again finds the latch still
    set, registers no layer at all, and leaves the chart **completely
    undescribed** -- worse than the stale layer that clearing exists to
    remove. It also leaves the series list holding ``Line2D`` objects that
    were detached by the clear.

    ``network_graph`` keeps the networkx graphs drawn on an axes the same
    way, and one left behind would take in the nodes of the next.

    ``ax.containers``, which ``barplot`` gates on, needs none of this: it
    belongs to matplotlib, which empties it on clear. These two modules are
    the only ones that keep their own state on an axes.

    Parameters
    ----------
    ax : Axes
        The axes being cleared.
    """
    for attribute in (DRAWN_SERIES, PLOT_CREATED, DRAWINGS):
        if hasattr(ax, attribute):
            delattr(ax, attribute)


def line(wrapped, instance, args, kwargs) -> Axes | list[Line2D]:
    """
    Wrapper for line plotting functions that creates a single MAIDR plot per axes to handle
    multiline plots (matplotlib) and single-call plots (seaborn) correctly by preventing
    multiple MAIDR layers and using internal context to avoid cyclic processing.

    The layer type is decided here rather than in a separate patch because
    ``Axes.step`` is not its own renderer: it sets ``drawstyle="steps-*"`` and
    delegates to ``Axes.plot``, which this wrapper already intercepts. Choosing
    the type from the resulting artists' drawstyles therefore covers
    ``ax.step``, ``plt.step``, ``ax.plot(drawstyle="steps-post")`` and
    ``sns.lineplot(drawstyle="steps-mid")`` with one rule, and — because no
    second interception point is added — one call can never register both a
    STEP and a LINE layer for the same axes.
    """
    # Don't proceed if the call is made internally by the patched function.
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # `seaborn.lineplot` returns an Axes rather than the lines it drew, so the
    # only way to know which of them are its own is to look before and after.
    # `Axes.plot` hands its lines straight back, so it needs no snapshot -- and
    # `instance` tells the two apart before the call, being the Axes for the
    # bound method and None for the module-level seaborn function.
    #
    # Worth splitting rather than snapshotting unconditionally. Measured on an
    # axes carrying 2,000 lines, `list(ax.get_lines())` costs 369 us per call
    # against roughly 600 us for the whole patched `ax.plot` -- a third of it,
    # on the path that never reads the result.
    #
    # On the seaborn side the target is resolved the way seaborn resolves it,
    # `plt.gca()` and all: the common idiom passes no `ax=` either, which left
    # the snapshot empty and made *every* line on the axes look newly drawn.
    # Measured on the pairing this whole change is about::
    #
    #     sns.boxplot(data=df, x="g", y="v")        # no ax=
    #     sns.lineplot(data=summary, x="g", y="v")  # no ax=
    #     -> line layer: 11 series, values are whisker endpoints
    #
    # `plt.gca()` creates an axes when there is none, which is not a side
    # effect worth avoiding here: seaborn is about to call it and create the
    # same one a moment later.
    # Keyed by `id()` rather than kept as a list, matching what the boxen patch
    # already does with the collections it snapshots. `Line2D` defines no
    # `__eq__`, so the two agree today; the set is O(1) per lookup where the
    # list was O(n), which turns the diff below from quadratic in the lines on
    # the axes into linear.
    before = None
    bands_before = None
    if not isinstance(instance, Axes):
        target = kwargs.get("ax")
        if target is None:
            target = plt.gca()
        before = (
            {id(line) for line in target.get_lines()}
            if isinstance(target, Axes)
            else set()
        )
        if isinstance(target, Axes):
            bands_before = (target, {id(drawn) for drawn in target.collections})

    # Set the internal context to avoid cyclic processing.
    with ContextManager.set_internal_context():
        # Patch the plotting function.
        plot = _draw_quietly(wrapped, args, kwargs)

    # Get the axes from the plot result (works for both matplotlib and seaborn)
    ax = FigureManager.get_axes(plot)
    if ax is None:
        # If we can't get axes from plot, try from instance
        ax = instance if isinstance(instance, Axes) else getattr(instance, "axes", None)

    # A call that drew no points is not a layer. `seaborn.utils._default_color`
    # plots a throwaway artist to resolve a default color and removes it
    # again -- the mechanism #373 described for area layers, which
    # `sns.residplot` reached here until it was wrapped (`maidr/patch/regplot.py`
    # now draws it in the internal context). Measured on one: the returned
    # line is in data space and carries an empty `get_xydata()`.
    #
    # Registering it produces a layer with no artist of its own, so `_series()`
    # falls back to sweeping the axes and describes whatever else is there. In
    # a residual plot the only other thing is the `axhline`, so the chart
    # announced a reference line as its data (#434).
    #
    # Emptiness is the test rather than "already detached", because seaborn
    # removes the probe *after* this returns -- the line is still attached at
    # the moment the decision is made, so detachment is not observable yet.
    # It also agrees with #421: a layer with no points is a phantom, not an
    # empty reading.
    # Which branch runs is decided by whether a snapshot was taken, not by the
    # shape of the return value. Tying them together is what keeps a surprise
    # from `Axes.plot` -- a future release returning something other than a
    # list -- from silently falling through to the sweep this change removes.
    # Drawing nothing is the safe answer there; describing the axes is not.
    if before is None:
        drawn = (
            [line for line in plot if isinstance(line, Line2D)]
            if isinstance(plot, list)
            else []
        )
    else:
        drawn = [
            line
            for line in (ax.get_lines() if ax is not None else [])
            if id(line) not in before
        ]
    if drawn and all(line.get_xydata().size == 0 for line in drawn):
        return plot

    if ax is None:
        return plot

    if bands_before is not None:
        _own_bands(ax, *bands_before)

    # Keep the lines this layer's own calls drew, so extraction describes those
    # rather than sweeping the axes.
    #
    # A box plot, violin or boxen renders its whiskers, caps and medians as
    # `Line2D` objects in data space, so a sweep collects them too. One
    # `ax.plot()` over such a chart -- a target, a control limit, last year's
    # median -- is enough. Measured, with a single reference line:
    #
    #     ax.plot + sns.boxplot     line layer: 11 series   (should be 1)
    #     ax.plot + sns.violinplot  line layer:  7 series
    #     ax.plot + sns.boxenplot   line layer:  3 series
    #
    # Every extra series is two points long, because a whisker is a segment.
    # The reader is walked through box geometry announced exactly as data
    # would be (#440).
    #
    # The internal context already separates the two, which is what makes this
    # cheap: a companion chart draws its lines inside its own patch's context,
    # so `line()` returns above without recording them, while a user's
    # `ax.plot` reaches here. Measured on that same chart -- the user's call
    # arrives with the context clear, all twelve of the box plot's arrive with
    # it set.
    #
    # Accumulated on the axes rather than passed per call, because several
    # `ax.plot()` calls are meant to be *one* multi-series layer. The list is
    # handed over by reference and extraction is lazy, so lines added after the
    # layer is registered still reach it -- which is what the sweep provided
    # and the only part of it worth keeping.
    #
    # Listing is by identity -- `Line2D` defines no `__eq__`, so that is all
    # `in` ever tested -- and it is only the seaborn path that can list a line
    # twice: its `drawn` is a diff against a snapshot, which can include an
    # earlier call's lines when the axes snapshotted was not the one drawn
    # on. `Axes.plot` hands back the lines it just made, none of which can be
    # listed yet, so that path extends outright. Checking every line against
    # the whole list cost a walk that grew with the axes -- 8 us per call over
    # 1,000 lines, 77 us over 8,000 -- paid once per `ax.plot()` for nothing
    # (#755).
    series = getattr(ax, DRAWN_SERIES, None)
    if series is None:
        series = []
        setattr(ax, DRAWN_SERIES, series)
    if before is None:
        series.extend(drawn)
    else:
        # The set is taken once: `drawn` is a snapshot difference of
        # `ax.get_lines()`, which never lists one artist twice, so the batch
        # has nothing to check against itself.
        listed = {id(line) for line in series}
        series.extend(line for line in drawn if id(line) not in listed)

    # Check if a MAIDR plot already exists for this axes
    if not hasattr(ax, PLOT_CREATED):
        # Classify from the rendered artists: a layer is a step plot only when
        # every data-bearing line *it owns* is a step line.
        #
        # Asked of `series` rather than the axes for the reason above. A step
        # chart drawn over a box plot saw the box's whiskers in the mix and
        # concluded the axes was not piecewise-constant, so it registered as
        # LINE -- which means `MultiLinePlot` instead of `StepPlot`, and the
        # ordinal level names go with it.
        plot_type = PlotType.STEP if is_step_layer(series) else PlotType.LINE
        # Create MAIDR plot only once for this axes using common()
        common(
            plot_type,
            lambda *a, **k: plot,
            instance,
            args,
            dict(kwargs, lines=series),
        )
        # Mark that a MAIDR plot has been created for this axes
        setattr(ax, PLOT_CREATED, True)

    return plot


# Patch matplotlib function.
wrapt.wrap_function_wrapper(Axes, "plot", line)


def seaborn_line(wrapped, instance, args, kwargs) -> Any:
    """
    Wrap ``seaborn.lineplot``, reading a median with a percentile interval as one.

    ``sns.lineplot(estimator="median", errorbar=("pi", 80))`` draws, at each
    x, the median of the observations there and the band between their 10th
    and 90th percentiles -- a percentile band, whose quantiles the arguments
    name exactly. One such series, with no ``hue``, ``style``, ``size`` or
    ``units`` split, is registered as maidr.js's ``percentile_band``: the
    reader enters each x on the median and moves up and down to the bounds,
    each announced with the band it bounds. Anything else -- a mean, a
    confidence interval, several series -- is the line it always was, and so
    is a call that did not draw exactly one line and one band.

    ``err_style="bars"`` draws error bars in place of the band, and is read
    by :func:`_seaborn_line_with_error_bars` whatever the estimator.

    Parameters
    ----------
    wrapped : Callable
        ``seaborn.lineplot``.
    instance : Any
        Unused; a module-level function.
    args, kwargs : Any
        As passed by the caller.

    Returns
    -------
    Any
        Whatever ``seaborn.lineplot`` returned.
    """
    if _draws_error_bars(kwargs) and not ContextManager.is_internal_context():
        return _seaborn_line_with_error_bars(wrapped, instance, args, kwargs)

    width = _median_percentile_width(kwargs)
    if (
        width is None
        or ContextManager.is_internal_context()
        or any(kwargs.get(split) is not None for split in _SPLITS)
    ):
        return line(wrapped, instance, args, kwargs)

    target = kwargs.get("ax")
    if not isinstance(target, Axes):
        target = plt.gca()
    lines_before = {id(drawn) for drawn in target.get_lines()}
    collections_before = {id(drawn) for drawn in target.collections}
    with ContextManager.set_internal_context():
        plot = _draw_quietly(wrapped, args, kwargs)

    ax = FigureManager.get_axes(plot) or target
    lines = [
        drawn
        for drawn in ax.get_lines()
        if id(drawn) not in lines_before and drawn.get_xydata().size
    ]
    bands = [
        drawn
        for drawn in ax.collections
        if id(drawn) not in collections_before and isinstance(drawn, PolyCollection)
    ]
    _own_bands(ax, target, collections_before)
    band = _percentile_band(ax, lines, bands, width)
    if band is None:
        _register_lines(ax, lines, plot, instance, args, kwargs)
    else:
        FigureManager.add_plot(band)
    return plot


def _own_bands(ax: Axes, target: Axes, collections_before: set) -> None:
    """
    Mark the shaded regions a ``seaborn.lineplot`` call drew as its own.

    The ``line`` layer (or the ``percentile_band`` layer) reads them as its
    series' interval. A ``smooth`` registered without a record of its call's
    regions -- ``ax.plot(..., label="kde")`` or ``label="linear fit"`` -- reads
    any region that brackets it except one marked :data:`BAND_OWNED`. Measured
    on seaborn 0.13.2 before this mark, such a line drawn inside a
    ``lineplot``'s band took it, and the ``lineplot``'s line, handed the band
    as claimed by the smooth, lost it (#1028).

    Only the regions this call added are marked: the axes is the one the
    snapshot was taken of, so a region the caller drew earlier, such as a
    ``fill_between`` for a fit drawn by hand, is not taken from that fit.

    Parameters
    ----------
    ax : Axes
        The axes the call drew on.
    target : Axes
        The axes the snapshot was taken of.
    collections_before : set
        ``id()`` of each collection on ``target`` before the call.
    """
    if ax is not target:
        return
    for drawn in ax.collections:
        if id(drawn) not in collections_before and isinstance(drawn, PolyCollection):
            setattr(drawn, BAND_OWNED, True)


def _draws_error_bars(kwargs: dict) -> bool:
    """Whether a ``seaborn.lineplot`` call asks for ``err_style="bars"``."""
    style = kwargs.get("err_style")
    return isinstance(style, str) and style == "bars"


def _seaborn_line_with_error_bars(wrapped, instance, args, kwargs) -> Any:
    """
    Draw a ``seaborn.lineplot(err_style="bars")`` and register its lines.

    seaborn draws each estimate line and then calls ``ax.errorbar`` for its
    intervals. That call adds a data line with the estimate's coordinates
    and no stroke, and with ``capsize`` two cap lines, all ``Line2D``.
    Measured before this path existed, on a frame with three observations
    per x::

        sns.lineplot(df, x="t", y="y", err_style="bars")
        -> one line layer, the same 30-point series twice, no yMin/yMax
        ... err_kws={"capsize": 3}
        -> the same series four times

    Only the estimate lines are registered here. Each is paired with the
    bars drawn for it (:func:`maidr.util.line_error_bars.series_lines`), and
    the line layer reads those bars as each point's ``yMin``/``yMax``, as it
    reads a band. ``ax.errorbar`` runs under the internal context, so no
    ``error_bar`` layer is registered beside the line.

    Parameters
    ----------
    wrapped : Callable
        ``seaborn.lineplot``.
    instance : Any
        Unused; a module-level function.
    args, kwargs : Any
        As passed by the caller.

    Returns
    -------
    Any
        Whatever ``seaborn.lineplot`` returned.
    """
    target = kwargs.get("ax")
    if not isinstance(target, Axes):
        target = plt.gca()
    lines_before = {id(drawn) for drawn in target.get_lines()}
    containers_before = {id(drawn) for drawn in target.containers}
    with ContextManager.set_internal_context():
        plot = _draw_quietly(wrapped, args, kwargs)

    ax = FigureManager.get_axes(plot) or target
    drawn = [line for line in ax.get_lines() if id(line) not in lines_before]
    containers = [
        container
        for container in ax.containers
        if id(container) not in containers_before
        and isinstance(container, ErrorbarContainer)
    ]
    # The lines with no points are the ones seaborn adds for a legend.
    lines = [line for line in series_lines(drawn, containers) if line.get_xydata().size]
    _register_lines(ax, lines, plot, instance, args, kwargs)
    return plot


#: The ``seaborn.lineplot`` arguments that split it into several series.
_SPLITS = ("hue", "style", "size", "units")


def _median_percentile_width(kwargs: dict) -> float | None:
    """
    The interval width a median-and-percentile ``lineplot`` call names.

    Returns
    -------
    float or None
        The width in percent -- ``errorbar="pi"`` is seaborn's 95 -- or
        None when the estimator is not the median or the error bar not a
        percentile interval.
    """
    estimator = kwargs.get("estimator")
    if not (
        (isinstance(estimator, str) and estimator == "median") or estimator is np.median
    ):
        return None
    errorbar = kwargs.get("errorbar")
    if errorbar == "pi":
        return 95.0
    if (
        isinstance(errorbar, tuple)
        and len(errorbar) == 2
        and errorbar[0] == "pi"
        and isinstance(errorbar[1], Real)
        and not isinstance(errorbar[1], (bool, np.bool_))
        and 0 < errorbar[1] < 100
    ):
        return float(errorbar[1])
    return None


def _percentile_band(
    ax: Axes, lines: list, bands: list, width: float
) -> PrebuiltPlot | None:
    """
    The ``percentile_band`` layer of one median line and its band, or None.

    The band is read at the line's own positions, as a line's confidence
    band is (:func:`maidr.util.confidence_band.edges_of`). A numeric x axis
    only: a date or category axis keeps the line reading, which formats its
    positions for announcement.
    """
    # `get_converter()` from matplotlib 3.10; the attribute before it.
    axis = ax.xaxis
    converter = (
        axis.get_converter() if hasattr(axis, "get_converter") else axis.converter
    )
    if len(lines) != 1 or len(bands) != 1 or converter is not None:
        return None
    (median,), (band,) = lines, bands
    x, y = (np.asarray(values, dtype=float) for values in median.get_data())
    if x.size == 0 or not np.isfinite(x).all():
        return None
    edges = edges_of(band, x, y)
    if edges is None:
        return None
    lower, upper = edges
    low, high = (100 - width) / 200, (100 + width) / 200
    data = []
    for at, mid, lo, hi in zip(x.tolist(), y.tolist(), lower, upper):
        quantiles = [
            {"level": level, "value": float(value)}
            for level, value in ((low, lo), (0.5, mid), (high, hi))
            if value is not None and math.isfinite(value)
        ]
        if quantiles:
            data.append({"x": at, "quantiles": quantiles})
    if not data:
        return None
    for mark in (band, median):
        if mark.get_gid() is None:
            mark.set_gid(f"maidr-{uuid.uuid4()}")
    return PrebuiltPlot(
        ax,
        PlotType.PERCENTILE_BAND,
        labels={"x": ax.get_xlabel(), "y": ax.get_ylabel()},
        data=data,
        # One band, then the median's line: the shape the trace reads as
        # one element per band. A collection is written either as a path or
        # as a `<use>` of a path hoisted into `<defs>`, by how often matplotlib
        # judges the path reused, so the band names both forms.
        selectors=[
            f"g[id='{band.get_gid()}'] > path, g[id='{band.get_gid()}'] > g > use",
            f"g[id='{median.get_gid()}'] > path",
        ],
    )


def _register_lines(ax, lines, plot, instance, args, kwargs) -> None:
    """Register the lines a ``seaborn.lineplot`` call drew, as ``line()`` does."""
    if not lines:
        return
    series = getattr(ax, DRAWN_SERIES, None)
    if series is None:
        series = []
        setattr(ax, DRAWN_SERIES, series)
    listed = {id(drawn) for drawn in series}
    series.extend(drawn for drawn in lines if id(drawn) not in listed)
    if not hasattr(ax, PLOT_CREATED):
        plot_type = PlotType.STEP if is_step_layer(series) else PlotType.LINE
        common(
            plot_type,
            lambda *a, **k: plot,
            instance,
            args,
            dict(kwargs, lines=series),
        )
        setattr(ax, PLOT_CREATED, True)


@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    # Patch seaborn function.
    wrap_seaborn("lineplot", seaborn_line)
