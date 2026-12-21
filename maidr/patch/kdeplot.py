from __future__ import annotations

import uuid
from functools import partial
from typing import Any, Callable

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.contour import ContourSet
from matplotlib.lines import Line2D
from matplotlib.collections import PolyCollection
from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.contour import tag
from maidr.core.plot.maidr_plot import GROUP_NAME
from maidr.core.plot.regplot import DRAWN_BANDS

# `_handle_color` and `legend_of` are re-exported rather than used here:
# both moved out when the color matching became shared, and both are
# imported from this module by name elsewhere.
from maidr.core.plot.scatterplot import _handle_color, _rgba  # noqa: F401
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import (
    _draw_quietly,
    common,
    plotter_axes,
    prospective_axes,
    wrap_seaborn,
)
from maidr.core.context_manager import ContextManager
from maidr.patch.filled_density import recording, register_filled

# `legend_of` and `_names_for` are re-exported rather than used here:
# `tests/core/plot/test_hue_kde_naming.py` and
# `tests/core/plot/test_pairplot_group_names.py` reach the color match
# through this module, which is where it lived before it moved to
# `maidr/util/legend_names.py`. The blanket noqa is what lets them.
from maidr.util.legend_names import (  # noqa: F401
    legend_of,
    names_for as _names_for,
    names_for_panel as _names_for_panel,
    own_label,
)
from maidr.util.mesh_names import contour_set_names
from maidr.util.svg_utils import unique_lines_by_xy


def _contour_sets_of(ax: Axes | None) -> list:
    """
    The contour sets already on an axes.

    Held as the artists themselves rather than as their ids, for the reason
    ``maidr/patch/histogram.py``'s ``_containers_of`` gives: an id compared
    after the object it named was freed can be matched by an unrelated artist
    allocated at the same address.

    Parameters
    ----------
    ax : Axes or None
        The axes to look at, or None when it does not exist yet.

    Returns
    -------
    list
        The contour sets on it, in draw order.
    """
    return [
        artist
        for artist in (getattr(ax, "collections", ()) or ())
        if isinstance(artist, ContourSet)
    ]


def _register_field(ax: Axes | None, before: list, faceted: bool = False) -> None:
    """
    Register a field this call drew as a CONTOUR layer.

    A **bivariate** ``kdeplot`` is not a curve: seaborn draws the joint
    density as a contour set of iso-value curves, which has no line for
    ``_register_smooth`` to find. The call therefore declined and the chart
    went out silent -- the same shape as #522, where the recursion guard
    suppressed a registration the outer patch then declined. ``Axes.contour``
    is patched and would have claimed it, but ``kde`` sets the internal
    context around its own call so that it can make the registration itself.

    Asked of the sets *this call added* rather than of everything on the axes:
    an ``ax.contour(...)`` drawn beforehand has already registered a layer of
    its own, and claiming it again would put the same field in the schema
    twice.

    A **filled** density is not registered here, for the reason
    ``maidr/patch/contour.py`` gives for ``contourf``: its outlines run along
    two different level curves stitched together, so announcing one as a
    level's curve would be right for half of its points. Its level curves are
    read from the grid seaborn drew it from instead, by
    :func:`maidr.patch.filled_density.register_filled`.

    With ``hue=`` the call draws one set per level, and each layer carries
    its level's name where the legend gives one; see :func:`_set_names`.

    Parameters
    ----------
    ax : Axes or None
        The axes the call drew on.
    before : list
        The contour sets that were on it beforehand.
    faceted : bool
        Whether this panel is one of several; see
        :func:`~maidr.util.legend_names.names_for_panel`.
    """
    if ax is None:
        return

    seen = {id(drawn) for drawn in before}
    # A set that reaches none of its levels draws nothing and is no layer, so
    # it is not one of the sets a name tells apart either.
    drew = [
        drawn
        for drawn in _contour_sets_of(ax)
        if id(drawn) not in seen
        and not drawn.filled
        and any(len(path.vertices) for path in drawn.get_paths())
    ]
    for drawn, name in zip(drew, _set_names(faceted)(ax, drew)):
        tag(drawn)
        FigureManager.create_maidr(
            ax, PlotType.CONTOUR, contour_set=drawn, **{GROUP_NAME: name}
        )


def _set_names(faceted: bool = False) -> Callable[[Axes, list], list]:
    """
    The naming of the contour sets one bivariate density drew on one axes.

    A bivariate ``kdeplot(hue=...)`` draws one contour set per level and
    registered one ``contour`` layer per set with nothing to tell them
    apart. Measured on seaborn 0.13.2, filled and unfilled alike::

        kdeplot(x=, y=, hue="h")   contour, contour   neither named

    Each is now named from the legend swatch drawn in its color
    (:func:`~maidr.util.mesh_names.contour_set_names`), as the univariate
    curves are by :func:`_curve_names` and a bivariate histogram's meshes by
    :func:`~maidr.util.mesh_names.mesh_names`.

    Resolved at render (:func:`deferred_names`): a ``pairplot`` builds its
    legend after every panel is drawn.

    Handed to :func:`maidr.patch.filled_density.register_filled` and used by
    :func:`_register_field`, so that the filled and the unfilled sets of the
    same data are named by the same rule. A plain ``ax.contour`` is not
    named: its patch asks for no name.

    Parameters
    ----------
    faceted : bool
        Whether the panel is one of several, which lets a panel holding one
        set still be named (#608).

    Returns
    -------
    callable
        Takes the axes and the sets a call drew on it, in draw order, and
        returns one zero-argument callable per set, naming it or ``None``.
    """

    def names(ax: Axes, sets: list) -> list:
        return deferred_names(lambda: contour_set_names(ax, sets, faceted), len(sets))

    return names


def _curve_names(ax: Axes, curves: list, faceted: bool = False) -> list:
    """
    Name each KDE curve from the legend swatch drawn in its color.

    A ``kdeplot(hue=...)`` draws one curve per group and both distributions
    are announced -- but with nothing to tell them apart, so a reader hears
    the identical announcement twice (#558). The colors are what separate
    them on screen and the legend is what names those colors, which is the
    match ``scatterplot.hue_groups`` already makes point by point and
    ``patch/histogram`` container by container.

    Not by position. Measured on seaborn 0.13.2 the legend runs the reverse of
    the draw order -- curves drawn orange then blue against entries listed
    ``['y', 'x']`` -- so pairing them off gives each curve the other group's
    name.

    Every reason to decline leaves the curves unnamed rather than naming them
    wrongly: no legend, a curve no swatch claims, or a swatch that names two
    things. A lone curve is left unnamed whatever the legend says, because a
    name on the only layer of a chart reads as though there were another to
    tell it from -- unless the chart is a grid and this is one panel of it,
    where the other layers exist and are drawn next door (#608).

    Parameters
    ----------
    ax : Axes
        The axes drawn on, for its legend.
    curves : list
        The KDE lines, in draw order.
    faceted : bool
        Whether this panel is one of several.

    Returns
    -------
    list
        One entry per curve, naming it or ``None``.
    """
    return _names_for_panel(ax, [_rgba(curve.get_color()) for curve in curves], faceted)


def _fill_names(ax: Axes, fills: list, faceted: bool = False) -> list:
    """
    Name each filled KDE band from the legend swatch drawn in its color.

    ``kdeplot(hue=..., fill=True)`` draws no lines at all -- measured, two
    groups give two ``PolyCollection`` bands and no ``Line2D`` at all -- so the
    curve match above never sees them. A band's ``get_facecolor`` carries the
    same translucent color its swatch does, which is the whole difference.

    Parameters
    ----------
    ax : Axes
        The axes drawn on, for its legend.
    fills : list
        The bands, in draw order.
    faceted : bool
        Whether this panel is one of several.

    Returns
    -------
    list
        One entry per band, naming it or ``None``.
    """
    return _names_for_panel(ax, [_collection_color(fill) for fill in fills], faceted)


def _collection_color(collection) -> tuple | None:
    """
    The one color a collection is filled with, if it has one.

    Parameters
    ----------
    collection : PolyCollection
        The band.

    Returns
    -------
    tuple or None
        The rounded RGBA, or ``None`` when it is filled with several colors
        or none.
    """
    colors = {_rgba(row) for row in collection.get_facecolor()}
    if len(colors) != 1:
        return None
    return colors.pop()


def deferred_names(resolve, count: int) -> list:
    """
    One lazy name per artist, resolved together the first time any is asked.

    The match itself is unchanged; **when** it runs is the whole point. A
    ``pairplot(hue=...)`` draws every panel before ``PairGrid.add_legend()``
    builds the legend, so at registration there is no legend anywhere --
    measured, neither on the axes nor on the figure -- and every diagonal
    panel came out anonymous while the scatters beside it were named (#561).

    Resolved once and shared: the layers of one call must agree, and a legend
    read per layer would be read once per layer for no gain. A caller who
    relabels the legend between drawing and rendering therefore changes what
    the chart says, which is the divergence ``MaidrPlot._legend_title``
    already accepts for ``axes.z``.

    Parameters
    ----------
    resolve : callable
        Returns the whole list of names, in artist order.
    count : int
        How many artists there are.

    Returns
    -------
    list
        One zero-argument callable per artist.
    """
    resolved: list = []

    def at(index: int):
        def name():
            if not resolved:
                resolved.append(resolve())
            names = resolved[0]
            return names[index] if index < len(names) else None

        return name

    return [at(index) for index in range(count)]


def _name_or_own_label(name, ax: Axes, artist):
    """
    A curve's legend name, or its own label when the legend shows it.

    The name the colour match gives the curves of one call wins. It gives
    none to a call that drew one curve, which is how a chart of several
    ``kdeplot(data, label=...)`` calls is drawn: the label each was given
    names it then (:func:`~maidr.util.legend_names.own_label`). Handed to the
    layer through ``functools.partial``, so it is resolved at render, as
    ``name`` is.

    Parameters
    ----------
    name : callable
        The deferred colour-match name, from :func:`deferred_names`.
    ax : Axes
        The axes drawn on, for its legend.
    artist : Artist
        The curve or band, whose label is read.

    Returns
    -------
    str or None
        The name, or ``None``.
    """
    return name() or own_label(ax, artist)


def _register_smooth(
    ax: Axes | None,
    instance,
    args,
    kwargs,
    faceted: bool = False,
    before_lines: set | frozenset = frozenset(),
    before_fills: set | frozenset = frozenset(),
) -> None:
    """
    Register the KDE curves this call drew on one axes as SMOOTH layers.

    Split out of :func:`kde` so ``seaborn.displot(kind="kde")`` can reuse it.
    ``displot`` does not import ``kdeplot`` -- it drives
    ``_DistributionPlotter`` directly -- so its panels reached neither name
    ``wrap_seaborn`` patches and were left to the line patch, which typed them
    ``line`` where the axes-level function gives ``smooth`` (#446). A fitted
    curve is not a series of observations, and `smooth` is the type that says
    so.

    Only what *this call* drew, not everything on the axes. The sweep used to
    take every line and every band it found, so a second ``kdeplot`` on the
    same axes registered the first call's curve again -- and for a filled
    one moved the band's gid onto the new layer, leaving the first layer
    selecting a group no artist carried -- while a caller's own ``ax.plot``
    was re-announced as a fitted curve and a ``fill_between`` as the smooth
    of its outline (#711). The before/after snapshot is the answer
    ``maidr/patch/regplot.py`` gave the same problem (#451): whatever was
    on the axes beforehand already belongs to whichever call drew it.

    Parameters
    ----------
    ax : Axes or None
        The axes to read. ``None`` is a no-op, so a caller that could not
        resolve one does nothing rather than guessing.
    instance, args, kwargs
        Forwarded to :func:`maidr.patch.common.common` unchanged.
    faceted : bool
        Whether this panel is one of several, which is what lets a panel
        holding a single curve still be named (#608).
    before_lines, before_fills : set or frozenset
        The lines and collections already on the axes before the call drew,
        which are skipped. Empty by default, which is right for ``displot``:
        its panels are fresh, so everything on them is its own.
    """
    if ax is not None:
        # The Line2D curves this call drew, deduplicated by their data
        lines = [
            line
            for line in ax.get_lines()
            if isinstance(line, Line2D) and line not in before_lines
        ]
        curves = list(unique_lines_by_xy(lines))
        for kde_line, name in zip(
            curves,
            deferred_names(lambda: _curve_names(ax, curves, faceted), len(curves)),
        ):
            if kde_line.get_gid() is None:
                gid = f"maidr-{uuid.uuid4()}"
                kde_line.set_gid(gid)
            common(
                PlotType.SMOOTH,
                lambda *a, **k: ax,
                instance,
                args,
                dict(
                    kwargs,
                    regression_line=kde_line,
                    # A density shades no interval around its curve.
                    **{
                        GROUP_NAME: partial(_name_or_own_label, name, ax, kde_line),
                        DRAWN_BANDS: (),
                    },
                ),
            )
        # The PolyCollection bands this call drew, each read as its boundary
        fills = [
            c
            for c in ax.collections
            if isinstance(c, PolyCollection) and c not in before_fills
        ]
        for poly, fill_name in zip(
            fills, deferred_names(lambda: _fill_names(ax, fills, faceted), len(fills))
        ):
            if poly.get_paths():
                path = poly.get_paths()[0]
                boundary = path.vertices
                # Defensive: ensure boundary is a numpy array
                boundary = np.asarray(boundary)
                kde_line = Line2D(boundary[:, 0], boundary[:, 1])
                gid = f"maidr-{uuid.uuid4()}"
                kde_line.set_gid(gid)
                poly.set_gid(gid)  # Assign gid to PolyCollection group
                common(
                    PlotType.SMOOTH,
                    lambda *a, **k: ax,
                    instance,
                    args,
                    dict(
                        kwargs,
                        regression_line=kde_line,
                        poly_gid=gid,
                        is_polycollection=True,
                        **{
                            GROUP_NAME: partial(
                                _name_or_own_label, fill_name, ax, poly
                            ),
                            DRAWN_BANDS: (),
                        },
                    ),
                )


def kde(wrapped, instance, args, kwargs) -> Axes | Line2D | PolyCollection:
    """
    Patch for seaborn.kdeplot: register the curves, or the field, that it drew.

    A univariate density is one or more curves and registers as ``smooth``. A
    bivariate one is a scalar field drawn as iso-value curves and registers as
    ``contour``; see :func:`_register_field` for why that has to happen here.
    A filled bivariate one draws bands, and registers as the ``contour`` of
    the same grid's level curves; see ``maidr/patch/filled_density.py``.
    """
    target = prospective_axes(kwargs)
    before = _contour_sets_of(target)
    # The artists themselves rather than their ids, for the reason
    # `maidr/patch/regplot.py` gives: an id is only unique while its object
    # is, and holding the artist keeps it so. Sets, because membership is
    # asked once per artist drawn.
    before_lines = set(target.lines) if target is not None else set()
    before_fills = set(target.collections) if target is not None else set()

    with ContextManager.set_internal_context(), recording() as filled:
        plot = _draw_quietly(wrapped, args, kwargs)
    ax = plot if isinstance(plot, Axes) else getattr(plot, "axes", None)
    _register_field(ax, before)
    register_filled(filled, _set_names())
    _register_smooth(
        ax,
        instance,
        args,
        kwargs,
        before_lines=before_lines,
        before_fills=before_fills,
    )
    return plot


def sns_distribution_density(wrapped, instance, args, kwargs):
    """
    Register the KDE panels ``seaborn.displot(kind="kde")`` draws.

    The same gap the histogram half of #446 describes, one method along:
    ``displot`` drives ``_DistributionPlotter`` rather than importing
    ``kdeplot``, so its curves were seen only by the line patch and typed
    ``line``. Measured against the axes-level function on the same data::

        sns.kdeplot(df, x="v")              -> smooth
        sns.displot(df, x="v", kind="kde")  -> line

    ``kdeplot`` sets the internal context around its own call, so this
    declines when it is the one driving and no panel registers twice.

    One call covers the whole grid, so every panel is registered rather than
    only ``plotter.ax`` -- see :func:`maidr.patch.common.plotter_axes` for why
    that matters.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    with ContextManager.set_internal_context():
        drawn = _draw_quietly(wrapped, args, kwargs)

    # One legend for the whole grid, so a panel holding one curve holds one
    # of several and the name that says which is worth having (#608).
    panels = plotter_axes(instance)
    faceted = len(panels) > 1
    for ax in panels:
        _register_smooth(ax, instance, args, kwargs, faceted)

    return drawn


def sns_bivariate_density(wrapped, instance, args, kwargs) -> Any:
    """
    Register the bivariate panels ``seaborn.displot(kind="kde")`` draws.

    ``displot`` does not call ``kdeplot``; it drives
    ``_DistributionPlotter.plot_bivariate_density`` itself. Its unfilled
    sets were registered by the ``Axes.contour`` patch alone and its filled
    ones from here, a ``contour`` layer per set. Both read the right curves;
    what neither could know is that the sets of one panel are the levels of
    a ``hue``. Measured on seaborn 0.13.2, with ``fill=True`` and without::

        displot(x=, y=, hue="h", kind="kde")   contour, contour   neither named

    Registered from here instead, as :func:`sns_distribution_density`
    registers the univariate panels, each set is named from the legend the
    way ``kdeplot``'s are; see :func:`_set_names`. The internal context kept
    around the draw is what stops the ``Axes.contour`` patch from
    registering the unfilled sets a second time. A ``displot`` without
    ``hue`` reads as it did.

    ``kdeplot`` drives the same method. Its own patch runs first and sets
    the internal context, so this one declines and no set registers twice.
    """
    if ContextManager.is_internal_context():
        return wrapped(*args, **kwargs)

    # Snapshot per axes before the call, as `maidr/patch/histogram.py` does
    # for a bivariate histogram: a set already on a panel is not this call's.
    panels = plotter_axes(instance)
    faceted = len(panels) > 1
    before = {id(ax): _contour_sets_of(ax) for ax in panels}

    with ContextManager.set_internal_context(), recording() as filled:
        drawn = wrapped(*args, **kwargs)

    # Panel by panel in grid order, and set by set in draw order within one.
    # One call draws either lines or bands, so only one of the two finds
    # anything.
    for ax in plotter_axes(instance):
        _register_field(ax, before.get(id(ax), []), faceted)
        register_filled(
            [call for call in filled if getattr(call[0], "axes", None) is ax],
            _set_names(faceted),
        )

    return drawn


@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    # Patch seaborn kdeplot
    wrap_seaborn("kdeplot", kde)

    # And the bivariate plotter method, which `displot` drives without
    # `kdeplot`; see `sns_bivariate_density`.
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter.plot_bivariate_density",
        sns_bivariate_density,
    )

    # And the plotter method beneath it, which is the only thing `displot`
    # drives; see `sns_distribution_density`.
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter.plot_univariate_density",
        sns_distribution_density,
    )
