from __future__ import annotations

import re
import uuid
from functools import partial
from typing import Any

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.collections import PathCollection, PolyCollection
from matplotlib.lines import Line2D

from maidr.core.context_manager import ContextManager
from maidr.core.enum import PlotType
from maidr.core.enum.smooth_keywords import SMOOTH_KEYWORDS
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.maidr_plot import GROUP_NAME
from maidr.core.plot.regplot import DRAWN_BANDS
from maidr.core.plot.scatterplot import DRAWN_POINTS, _rgba
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import (
    MAX_INTERVAL_VERTICES,
    _draw_quietly,
    common,
    prospective_axes,
    wrap_seaborn,
)
from maidr.patch.scatterplot import scatter as _scatter_patch
from maidr.util.legend_names import name_for, own_label


def _is_interval_bar(line: Line2D) -> bool:
    """
    Whether a line is the confidence bar around one binned estimate.

    ``sns.regplot(x_estimator=...)`` collapses each x to an estimate and draws
    an interval around it, as an ordinary line. So the bar is a *vertical*
    segment: every vertex at one x, spanning the bound. The fitted curve is the
    opposite -- a hundred distinct x values across the axis -- which makes the
    two separable without asking seaborn anything.

    Asked of the geometry rather than of the label. The label is what the old
    sweep used, and `_child0`/`_child1` is what matplotlib names *any*
    unlabeled artist rather than something a regression line is distinguished
    by, so the bars answered to it and so did a line the caller drew
    beforehand (#451).

    The single-x test is the part that depends on `regplot` having no
    `capsize`, which it does not -- `pointplot` takes one and `regplot`'s
    signature has no equivalent. A capped bar draws its caps at two further x
    values, so were one ever added here the width test would fail first and
    the bar would be described as a curve; the vertex ceiling is only an upper
    bound and would not be what gave way.

    Parameters
    ----------
    line : Line2D
        A line this call drew.

    Returns
    -------
    bool
        True when the line is a single-x segment short enough to be one bar.
    """
    xs = np.asarray(line.get_xdata(), dtype=float)
    finite = xs[np.isfinite(xs)]
    if finite.size < 2 or finite.size > MAX_INTERVAL_VERTICES:
        return False
    return bool(np.ptp(finite) == 0)


def _interval_position(line: Line2D) -> float:
    """The single x an interval bar stands at."""
    xs = np.asarray(line.get_xdata(), dtype=float)
    return float(xs[np.isfinite(xs)][0])


def _paired_estimates(
    collection: PathCollection, intervals: list[Line2D]
) -> tuple[Line2D, list[Line2D]] | None:
    """
    Match each interval bar to the estimate it was drawn around.

    Returns the estimates as a ``Line2D`` because that is what
    :class:`~maidr.core.plot.pointplot.PointPlot` reads, and it zips its
    estimates against its intervals positionally -- so both come back in one x
    order rather than in whichever order the artists happen to sit in.

    Verified rather than assumed, the way ``pointplot``'s own split is: the
    counts must agree and every bar must stand at an estimate. When they do
    not, the caller falls back to describing the scatter and the curves
    separately, which is the reading that was there before and is merely
    incomplete rather than wrong.

    Parameters
    ----------
    collection : PathCollection
        The estimates this call drew.
    intervals : list of Line2D
        The bars this call drew.

    Returns
    -------
    tuple or None
        ``(estimates, intervals)`` in one x order, or None when they do not
        pair up.
    """
    offsets = np.asarray(collection.get_offsets(), dtype=float)
    if offsets.ndim != 2 or offsets.shape[0] != len(intervals):
        return None

    ordered_offsets = offsets[np.argsort(offsets[:, 0])]
    ordered_intervals = sorted(intervals, key=_interval_position)

    for (x, _), interval in zip(ordered_offsets, ordered_intervals):
        # A bar is drawn *at* its estimate, so any disagreement past floating
        # point means these are not the artists they look like.
        if not np.isclose(x, _interval_position(interval)):
            return None

    estimates = Line2D(ordered_offsets[:, 0], ordered_offsets[:, 1])
    estimates.axes = collection.axes
    return estimates, ordered_intervals


def _group_color(points: PathCollection | None, curves: list[Line2D]):
    """
    The one color this call drew in, when it has one.

    A ``regplot`` draws one group, so its color is what says which level of
    a ``hue=`` it belongs to -- the shape #595 named, where a *layer* is the
    artist rather than one of several on it.

    The fitted curve is asked first. It is a ``Line2D``, which carries exactly
    one color, so there is nothing to resolve; the scatter's collection can
    hold a row per point and needs checking. The scatter answers for
    ``fit_reg=False``, which draws points and no curve at all.

    Parameters
    ----------
    points : PathCollection, optional
        The scatter this call drew, when it drew one.
    curves : list of Line2D
        The fitted curves this call drew.

    Returns
    -------
    tuple of float or None
        The rounded RGBA, or ``None`` when nothing here has a single color.
    """
    for line in curves:
        return _rgba(line.get_color())
    if points is None:
        return None
    colors = {_rgba(row) for row in np.asarray(points.get_facecolor())}
    return colors.pop() if len(colors) == 1 else None


def _group_named(axes: Axes, color) -> dict:
    """
    The ``GROUP_NAME`` keyword for a call drawn in one color, if any.

    **Deferred**, not resolved here. ``lmplot(hue=...)`` is one ``regplot``
    call per level and builds its single figure legend through
    ``FacetGrid.add_legend()`` *after* every panel is drawn -- so at
    registration there is no legend anywhere, which is the timing #561 hit
    with ``pairplot`` and the reason :data:`GROUP_NAME` accepts a callable.

    Returns an empty mapping rather than ``{GROUP_NAME: None}`` so a chart
    with nothing to name hands over nothing, and the two registrations below
    read the same either way.

    Parameters
    ----------
    axes : Axes
        The axes drawn on, for the legend it will have by render.
    color : tuple of float or None
        What :func:`_group_color` found.

    Returns
    -------
    dict
        ``{GROUP_NAME: callable}``, or empty.
    """
    if color is None:
        return {}
    return {GROUP_NAME: lambda: name_for(axes, color)}


def _register_curves(
    axes: Axes, curves: list[Line2D], instance, args, kwargs, named: dict
) -> None:
    """Register each fitted curve this call drew as a SMOOTH layer."""
    for line in curves:
        if line.get_gid() is None:
            line.set_gid(f"maidr-{uuid.uuid4()}")
        common(
            PlotType.SMOOTH,
            lambda *a, **k: axes,
            instance,
            args,
            dict(kwargs, regression_line=line, **named),
        )


def regplot(wrapped, instance, args, kwargs) -> Axes:
    """
    Register ``seaborn.regplot`` as the layers it actually drew.

    Two readings were wrong, and both came of asking the *axes* which of its
    lines were fits rather than knowing which lines this call drew (#451).

    **Each confidence bar was a fitted curve of its own.**
    ``regplot(x_estimator=...)`` collapses each x to an estimate and draws an
    interval around it; those intervals are ordinary lines, so every one
    registered as a ``smooth`` layer::

        sns.regplot(df, x="dose", y="resp", x_estimator=np.mean)
          point(4), smooth(2), smooth(2), smooth(2), smooth(2), smooth(30)

    Six layers for four estimates and one line, and the count scales with the
    data -- ``x_estimator`` bins by unique x when ``x_bins`` is absent, so
    sixty distinct values give sixty-one layers. `smooth` means a computed
    fit, and a vertical bar is not one; the reader who navigates into it hears
    a curve with two points at the same x. And the estimates sat in their own
    layer, so the uncertainty was unreachable from the value it belonged to.

    **A line drawn before the regplot was announced twice.** The sweep matched
    any label starting with ``_child``, which is what matplotlib names *any*
    unlabeled artist::

        ax.plot(...); sns.regplot(...)   line, point, smooth, smooth

    The caller's own series, once correctly as `line` and again as a model of
    itself. Order decided it: a line added *after* the regplot was safe, and
    "plot the series, overlay a fit" is the ordinary way round.

    Both are answered by the before/after snapshot -- the idiom
    ``maidr/patch/lineplot.py`` and ``boxenplot.py`` already use -- plus a
    geometric split of what it returns. An interval bar stands at one x; the
    fitted curve spans the axis.

    The estimates and their intervals then travel as one ERRORBAR layer,
    through the same :class:`~maidr.core.plot.pointplot.PointPlot` that
    ``sns.pointplot`` uses, so ``yMin``/``yMax`` sit on the sample they bound.

    Parameters
    ----------
    wrapped : Callable
        The original ``seaborn.regplot``.
    instance : Any
        Unused; seaborn's plotting functions are module level.
    args, kwargs
        The caller's arguments, passed through untouched.

    Returns
    -------
    Axes
        Whatever seaborn returned.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # Sets, not lists: membership is asked once per artist below, and the
    # list form is the quadratic scan `lineplot.py` and `boxenplot.py` already
    # moved off for this reason. The artists themselves rather than their
    # `id()`s, which keeps every one alive for the comparison -- an id is only
    # unique while its object is -- and costs nothing, since an Artist hashes
    # by identity.
    target = prospective_axes(kwargs)
    before_lines = set(target.lines) if target is not None else set()
    before_collections = set(target.collections) if target is not None else set()

    with ContextManager.set_internal_context():
        drawn = _draw_quietly(wrapped, args, kwargs)

    axes = drawn if isinstance(drawn, Axes) else getattr(drawn, "axes", None)
    if not isinstance(axes, Axes):
        return drawn

    added_lines = [line for line in axes.lines if line not in before_lines]
    intervals = [line for line in added_lines if _is_interval_bar(line)]
    curves = [line for line in added_lines if line not in intervals]
    points = next(
        (
            collection
            for collection in axes.collections
            if isinstance(collection, PathCollection)
            and collection not in before_collections
        ),
        None,
    )

    # Which hue level this call is, when the chart has one. `lmplot(hue=...)`
    # calls `regplot` once per level and both of the layers below came out
    # anonymous, so a reader was handed point, curve, point, curve with
    # nothing saying which pair was which (#612).
    named = _group_named(axes, _group_color(points, curves))

    paired = (
        _paired_estimates(points, intervals)
        if points is not None and intervals
        else None
    )
    if paired is not None:
        estimates, ordered = paired
        FigureManager.create_maidr(
            axes,
            PlotType.ERRORBAR,
            estimate=estimates,
            intervals=ordered,
            **named,
        )
        described = curves
    else:
        if points is not None:
            # The scatter's own collection rather than a sweep of the axes, so
            # a regplot overlaid on another scatter reads its own points
            # (#426).
            FigureManager.create_maidr(
                axes, PlotType.SCATTER, **dict({DRAWN_POINTS: points}, **named)
            )
        # Whatever could not be paired is still described. Mistyping a bar as
        # a curve is the reading this change replaces and is bad; dropping it
        # is worse, because a layer that is not there cannot be navigated to
        # and nothing says it is missing. Written so no branch can drop one --
        # the arm that skipped them needed `scatter=False` *and* binning, which
        # seaborn cannot produce today, and a guard nothing reaches is exactly
        # the kind that stops holding when an upstream release moves.
        described = intervals + curves

    # The shaded regions this call drew: the fit's confidence band, or
    # nothing under `ci=None` or `lowess=True`. Handed over so the curve
    # reads its interval from these alone rather than from whichever region
    # on the axes brackets it first (`SmoothPlot._band_at`).
    bands = tuple(
        collection
        for collection in axes.collections
        if isinstance(collection, PolyCollection)
        and collection not in before_collections
    )
    _register_curves(
        axes, described, instance, args, dict(kwargs, **{DRAWN_BANDS: bands}), named
    )

    return drawn


def _residual_curves(axes: Axes, added_lines: list[Line2D]) -> list[Line2D]:
    """
    The fitted curves among the lines a ``residplot`` call drew.

    ``seaborn.residplot`` (0.13.2) adds up to two lines to the axes: the
    dotted zero line, ``ax.axhline(0, ls=":", c=".2")``, on every call, and
    the fit of the residuals when ``lowess=True``. The color probe
    ``_RegressionPlotter.plot`` draws, ``ax.plot([], [])``, is removed before
    the call returns and is not among them.

    The zero line is told apart by its transform, the test
    ``MultiLinePlot._is_in_data_space`` uses: ``axhline`` blends the axes
    transform on x with the data transform on y, so its x values are 0 and 1
    whatever the data. A line positioned by anything other than the axes'
    data transform is left out for the same reason -- its coordinates are not
    values of the chart -- which also declines a curve the caller moved with
    ``line_kws={"transform": ...}``.

    Parameters
    ----------
    axes : Axes
        The axes the call drew on.
    added_lines : list of Line2D
        The lines on the axes that were not there before the call.

    Returns
    -------
    list of Line2D
        The lines in data space that have at least one vertex.
    """
    return [
        line
        for line in added_lines
        if line.get_transform() is axes.transData
        and np.asarray(line.get_xydata()).size > 0
    ]


def residplot(wrapped, instance, args, kwargs) -> Axes:
    """
    Register ``seaborn.residplot`` as the layers it drew.

    ``residplot`` was not wrapped, so the matplotlib patches read it: the
    residual scatter through ``Axes.scatter`` and, with ``lowess=True``, the
    fitted curve through ``Axes.plot``, which types every line ``line``.
    Measured on seaborn 0.13.2 with 90 observations::

        regplot(lowess=True)     point (90), smooth (1 x 30)
        residplot(lowess=True)   point (90), line (1 x 90)

    The same fit of the same kind, read as a fit in one and as a data series
    in the other. The ``line`` also carried the curve at the 90 observed x
    values lowess returns, so its steps bunched where the sample did. And a
    ``regplot`` on the same axes dropped it altogether, because a ``smooth``
    supersedes the ``line`` layers of its axes
    (``Maidr._superseded_line_layers``).

    Read here rather than by a rule inside the ``Axes.plot`` patch, because
    only this call knows the line is a fit: seaborn gives the curve no label
    for ``_looks_smooth`` to match, and by the time ``Axes.plot`` runs nothing
    on the line says who drew it. The lines and collections on the axes are
    snapshotted before the draw, as ``regplot`` does, and the draw runs in the
    internal context so that neither matplotlib patch registers it a second
    time.

    What is registered:

    * the residual scatter, by the ``Axes.scatter`` patch itself, handed the
      collection this call drew. That is the patch that read it before, so
      its data, axes, selectors and name are produced by the same code;
    * each fitted curve the call drew, as a ``smooth`` layer through
      ``_register_curves`` -- the registration ``regplot`` uses, so it is
      thinned to the same 30 evenly spaced points and named from the legend
      the same way. It is registered as having no band
      (``DRAWN_BANDS`` empty): ``residplot`` fits with ``ci=None``, so a shaded
      region that brackets the curve belongs to another call.

    The zero line is not registered (see :func:`_residual_curves`), so a call
    without ``lowess=True`` is one ``point`` layer, as before. The curve is
    whatever seaborn drew: with ``order=2, lowess=True`` seaborn 0.13.2 draws
    the order-2 polynomial fit of the residuals rather than a lowess, and
    that fit is what is read.

    Parameters
    ----------
    wrapped : Callable
        The original ``seaborn.residplot``.
    instance : Any
        Unused; seaborn's plotting functions are module level.
    args, kwargs
        The caller's arguments, passed through untouched.

    Returns
    -------
    Axes
        Whatever seaborn returned.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # The artists themselves rather than their ids, as in `regplot` above.
    target = prospective_axes(kwargs)
    before_lines = set(target.lines) if target is not None else set()
    before_collections = set(target.collections) if target is not None else set()

    with ContextManager.set_internal_context():
        axes = _draw_quietly(wrapped, args, kwargs)

    if not isinstance(axes, Axes):
        return axes

    points = next(
        (
            collection
            for collection in axes.collections
            if isinstance(collection, PathCollection)
            and collection not in before_collections
        ),
        None,
    )
    if points is not None:
        # The `Axes.scatter` patch, given a draw that hands back the
        # collection already drawn. It declines an empty collection, splits a
        # legend-named hue and names the layer from the collection's label
        # exactly as it did when it saw seaborn's own `ax.scatter` call.
        _scatter_patch(lambda *a, **k: points, axes, (), {})

    curves = _residual_curves(
        axes, [line for line in axes.lines if line not in before_lines]
    )
    # `residplot` fits with `ci=None` and shades nothing, so the curve is
    # registered as having no band rather than left to find a neighbouring
    # `regplot`'s on the same axes.
    _register_curves(
        axes,
        curves,
        instance,
        (),
        {DRAWN_BANDS: ()},
        _group_named(axes, _group_color(None, curves)),
    )

    return axes


def _looks_smooth(label: str) -> bool:
    """
    Whether a line's label says it is a fitted curve.

    A keyword matches as a whole word, because "Profit" is not a fit. The
    match used to be a substring one, so any label containing ``fit``,
    ``kde`` or ``density`` -- Profit, Benefit, Fitness -- registered the
    line as a SMOOTH layer, and the per-axes rule that drops the ``line``
    duplicate of a fitted curve then took every sibling series on the axes
    with it: ``ax.plot(label="Profit"); ax.plot(label="Revenue")`` emitted
    one smooth layer and no Revenue at all (#710).

    A multi-word keyword such as ``linear fit`` is matched as a phrase that
    starts on a word boundary. Its words are not a boundary on their own:
    read as a plain substring, ``linear fit`` was found inside ``Nonlinear
    fitness``, spanning the tail of one word and the head of the next, and
    that label took its siblings with it exactly as Profit had. The phrase's
    last word may still run on, so ``Linear fitting`` keeps reading as a
    fit; a single-word keyword has to be a word of the label on its own.
    Tokens are runs of letters, so ``Group 1 KDE`` and ``kde_1`` both still
    read as a fit.

    Parameters
    ----------
    label : str
        The line's label, as matplotlib holds it.

    Returns
    -------
    bool
        True when a smooth keyword is a word, or a phrase, of the label.
    """
    text = label.lower()
    tokens = set(re.findall(r"[a-z]+", text))
    return any(
        re.search(rf"\b{re.escape(key)}", text) is not None
        if " " in key
        else key in tokens
        for key in SMOOTH_KEYWORDS
    )


def patched_plot(wrapped, instance, args, kwargs):
    """
    Patch matplotlib Axes.plot to register SMOOTH layers for MAIDR if the
    label carries a SMOOTH_KEYWORDS entry as a whole word.
    """
    # Call the original plot function
    lines = _draw_quietly(wrapped, args, kwargs)

    # Check each line for smooth keywords and register if found
    for line in lines:
        if isinstance(line, Line2D):
            label = line.get_label() or ""
            label_str = str(label)
            # Detect if this is a smooth/regression line by label
            if _looks_smooth(label_str):
                # Assign a unique gid if not already set
                if line.get_gid() is None:
                    new_gid = f"maidr-{uuid.uuid4()}"
                    line.set_gid(new_gid)
                # Register as a smooth layer, named by its own label where
                # the legend shows it beside others -- read at render, once
                # the legend exists.
                common(
                    PlotType.SMOOTH,
                    lambda *a, **k: instance,
                    instance,
                    args,
                    dict(
                        kwargs,
                        regression_line=line,
                        **{GROUP_NAME: partial(own_label, instance, line)},
                    ),
                )

    return lines


# Patch matplotlib Axes.plot for smooth line detection/registration
wrapt.wrap_function_wrapper(Axes, "plot", patched_plot)


@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    # Patch seaborn function.
    wrap_seaborn("regplot", regplot)
    wrap_seaborn("residplot", residplot)
