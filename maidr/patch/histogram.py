from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

import wrapt

import numpy as np
from matplotlib.axes import Axes
from matplotlib.collections import PolyCollection, PolyQuadMesh, QuadMesh
from matplotlib.container import BarContainer
from matplotlib.patches import Polygon
from matplotlib.lines import Line2D
import uuid

from maidr.core.context_manager import ContextManager
from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.heatmap import DRAWN_GRID
from maidr.core.plot.histogram import DRAWN_BARS
from maidr.core.plot.maidr_plot import GROUP_NAME
from maidr.core.plot.outlined_histogram import OUTLINE_HORIZONTAL, OUTLINE_LINE
from maidr.core.plot.outlined_histogram import reads as outline_reads
from maidr.core.plot.regplot import DRAWN_BANDS
from maidr.core.plot.scatterplot import _rgba
from maidr.core.plot.step_histogram import STEP_COUNTS, STEP_EDGES, STEP_ORIENTATION
from maidr.core.plot.stepped_histogram import reads as _reads_outline
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import (
    _draw_quietly,
    common,
    plotter_axes,
    prospective_axes,
    wrap_seaborn,
)
from maidr.patch.kdeplot import (
    _curve_names,
    _names_for_panel,
    deferred_names,
)
from maidr.util.mesh_names import mesh_names


@wrapt.patch_function_wrapper(Axes, "hist")
def mpl_hist(
    wrapped, _, args, kwargs
) -> tuple[
    np.ndarray | list[np.ndarray],
    np.ndarray,
    BarContainer | Polygon | list[BarContainer | Polygon],
]:
    """
    Patch matplotlib Axes.hist to register HIST layer for MAIDR.
    """
    # Don't proceed if the call is made internally by the patched function.
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # Set the internal context to avoid cyclic processing.
    with ContextManager.set_internal_context():
        # Patch `ax.hist()`.
        n, bins, plot = _draw_quietly(wrapped, args, kwargs)

    # Extract the histogram data points for MAIDR from the plots.
    ax = FigureManager.get_axes(plot)
    # One layer per dataset, each handed the container it was drawn as.
    #
    # `Axes.hist` returns a *list* of containers whenever it was given a list
    # of datasets, and reading one of them would announce one distribution and
    # drop the rest -- so a two-dataset call is two layers, which is what
    # `sns.histplot(hue=...)` gets from the scatter split of #544 and what a
    # reader moving between them expects.
    #
    # A `barstacked` call is read the same way, and measured rather than
    # assumed: each container's bar *heights* are still its own dataset's
    # counts, and the stacking lives in the bars' `bottom`. So the counts
    # announced are right either way; only the fact that they are stacked is
    # not said, which is the reading `stacked_bar` would add.
    #
    containers = _drawn_containers(plot)
    if containers:
        for container in containers:
            FigureManager.create_maidr(ax, PlotType.HIST, **{DRAWN_BARS: container})
        # All three values, as matplotlib returns them and as the step branch
        # below does. This branch used to return the bars alone, so every
        # caller that unpacks them -- `n, bins, patches = ax.hist(x)`, and
        # pandas' `Series.plot.hist()` -- raised `ValueError`, and with three
        # bins it unpacked three `Rectangle`s instead.
        return n, bins, plot

    # No container to read means `histtype="step"` or `"stepfilled"`, which
    # draw a `Polygon` per dataset. Nothing has to be recovered from the
    # outline: `n` and `bins` above *are* the counts and the edges, so they
    # are handed over and `StepHistPlot` reads them (#555).
    #
    # One layer per dataset here too, for the same reason the container branch
    # emits one: a multi-dataset call returns a list of count arrays, and
    # reading one would announce a single distribution and drop the rest.
    for counts in _step_counts(n):
        FigureManager.create_maidr(
            ax,
            PlotType.HIST,
            **{
                STEP_COUNTS: counts,
                STEP_EDGES: bins,
                # Read from the caller's kwargs because the `Polygon` a step
                # histtype draws records nothing about it, unlike the
                # `BarContainer` the bar histtypes leave.
                STEP_ORIENTATION: kwargs.get("orientation"),
            },
        )

    # Return to the caller.
    return n, bins, plot


def _step_counts(n: Any) -> list:
    """
    The per-dataset count arrays one ``Axes.hist`` call produced.

    ``n`` is a flat array of counts for a single dataset and a list of them
    for several, which is the same shape split the third return value has --
    so the two branches of the patch stay symmetrical rather than one of them
    quietly reading only the first distribution.

    Told apart by the *elements* rather than by the container's type: both
    forms are array-like, and both have a length. A first element that is
    itself a sequence is what says the call was given several datasets.

    Parameters
    ----------
    n : Any
        The first element of what ``Axes.hist`` returned.

    Returns
    -------
    list
        One count array per dataset, possibly empty.
    """
    counts = list(n) if n is not None and len(n) else []
    if counts and hasattr(counts[0], "__len__"):
        return counts
    return [counts] if counts else []


def _drawn_containers(plot: Any) -> list:
    """
    The bar containers one ``Axes.hist`` call drew, in dataset order.

    ``Axes.hist`` returns its third value in three shapes and the caller's
    arguments do not say which: a single ``BarContainer`` for one dataset, a
    list of them for several, and a list of ``Polygon`` lists for the two step
    histtypes, which create no container at all. Asked of the return value
    rather than of the axes, so a call registers exactly what it drew and
    never a neighbour's bars.

    Parameters
    ----------
    plot : Any
        The third element of what ``Axes.hist`` returned.

    Returns
    -------
    list
        Every ``BarContainer`` this call drew, possibly empty.
    """
    if isinstance(plot, BarContainer):
        return [plot]
    if isinstance(plot, (list, tuple)):
        return [entry for entry in plot if isinstance(entry, BarContainer)]
    return []


def _containers_of(ax: Axes | None) -> list:
    """
    The containers an axes holds right now, kept by reference.

    The objects themselves rather than their ``id()``s, and that is not
    incidental. An id is only unique while its object is alive, so a snapshot
    of ids could be matched by an unrelated container that happened to be
    allocated at a freed address -- which would make a genuinely new histogram
    look pre-existing and be declined. Holding the list keeps every one of
    them alive for the comparison.

    A ``set`` would be wrong for a second reason: ``BarContainer`` extends
    ``tuple``, so it hashes by value, and two equal containers would collapse
    into one.
    """
    return list(getattr(ax, "containers", ()) or ())


def _new_bar_containers(ax: Axes | None, before: list) -> list[BarContainer]:
    """
    The bar containers a call just added to an axes, in draw order.

    Compared by identity against the snapshot. Not because value comparison
    would be wrong -- measured, two containers over identical data compare
    **unequal**, because ``BarContainer`` extends ``tuple`` over ``Rectangle``
    artists and those compare by identity -- but because "is this the same
    object" is the question actually being asked, and it cannot become wrong
    if matplotlib ever gives the container value semantics.

    **All** of them, which is the correction #558 records. A call that adds
    several is a hue-grouped ``histplot``, and this used to answer with the
    first on the reasoning that the groups share one binning so the choice was
    unobservable. The *edges* are shared. The counts are not -- measured, two
    groups over one binning gave ``[0, 4, 10, 9, 5]`` and ``[1, 11, 8, 8, 4]``
    -- so answering with one announced one distribution and left the other
    drawn but unspoken, which is the defect #553 fixed for ``ax.hist([a, b])``
    and #527 for two ``ax.bar`` calls.

    Parameters
    ----------
    ax : Axes or None
        The axes drawn on.
    before : list
        The containers the axes held before the call, by reference.

    Returns
    -------
    list of BarContainer
        The containers this call added, possibly none.
    """
    return [
        container
        for container in (getattr(ax, "containers", ()) or ())
        if isinstance(container, BarContainer)
        and not any(container is seen for seen in before)
    ]


def _group_names(
    ax: Axes | None, containers: list, faceted: bool = False
) -> list[str | None]:
    """
    Name each container from the legend swatch drawn in its color.

    A ``histplot(hue=...)`` draws one container per group, every bar of it in
    that group's color, and the legend names those colors -- so the same
    match ``scatterplot.hue_groups`` makes point by point works container by
    container, one level up. The helpers are imported rather than reimplemented
    for that reason.

    Not by position. Measured on seaborn 0.13.2, the legend runs the *exact
    reverse* of the draw order -- ``['y', 'x']`` against containers drawn
    ``x, y``, and ``['z', 'x', 'y']`` against ``y, x, z`` -- so pairing them
    off in order gives every layer somebody else's name. Reading the legend
    backwards would agree on those charts, and is not what this does: the
    reversal is nothing seaborn documents, and a legend carrying entries that
    are not group swatches would still have to be declined rather than
    counted.

    Every reason to decline is a reason to leave the layers unnamed rather
    than to name them wrongly:

    - **No legend.** ``legend=False`` suppresses it, and a chart with a single
      distribution never had one. Nothing names the colors.
    - **A container no swatch claims.** Nothing to call it.
    - **Two names for one color.** A swatch that means two things cannot name
      the group a container belongs to.

    A single container is left unnamed whatever the legend says: one
    distribution needs nothing to tell it apart from, and a name there would
    read as though the chart held more.

    Unless it is one panel of a grid, where those two stop being the same
    thing -- the figure holds several distributions and this panel holds one
    of them, so the name is worth having and the legend has it. `faceted`
    says which case this is; see :func:`~maidr.util.legend_names.names_for_panel`
    for why the panel count decides it rather than where the legend was hung
    (#608).

    The match itself is ``kdeplot._names_for_panel``, which is the same one this
    used to make inline against ``_named_colors`` plus a second pass this
    lacked. That pass is not a nicety here: a ``pairplot(hue=...)`` draws its
    bars translucent and builds its figure legend from **opaque** swatches --
    measured, bars at alpha 0.5 against swatches at 1.0, identical hues -- so
    an RGBA comparison named nothing and every diagonal panel stayed
    anonymous (#561). Comparing the three color channels alone, guarded on
    the drawn colors already being distinct without their alpha, names them.

    Parameters
    ----------
    ax : Axes or None
        The axes drawn on, for its legend.
    containers : list
        The containers this call drew, in draw order.
    faceted : bool
        Whether this panel is one of several.

    Returns
    -------
    list of str or None
        One entry per container, naming it or ``None``.
    """
    if ax is None:
        return [None] * len(containers)

    return _names_for_panel(ax, [_container_color(c) for c in containers], faceted)


def _container_color(container) -> tuple[float, ...] | None:
    """
    The one color a container's bars are drawn in, if they share one.

    Parameters
    ----------
    container : BarContainer
        The bars.

    Returns
    -------
    tuple of float or None
        The rounded RGBA every bar shares, or ``None`` when they differ or
        there are no bars.
    """
    colors = {_rgba(patch.get_facecolor()) for patch in container}
    if len(colors) != 1:
        return None
    return colors.pop()


def _drew_bars(plot: Any, before: list) -> bool:
    """
    Whether *this call* drew a histogram made of bars.

    `sns.histplot(x=..., y=...)` is a **2D** histogram: seaborn draws it as a
    ``QuadMesh`` of joint counts, not as bars. `hist` promises one bin per bar
    with a count, which such a layer has neither of -- so registering it
    promises a reading nothing can produce, and extraction then took the whole
    figure down with it. `sns.jointplot(kind="hist")` produced no HTML at all,
    and so did any supported chart that happened to share the axes (#388).

    Asked of the artists rather than of the arguments, because "did this draw
    bars" is the question the extractor actually needs answered, and a `y=`
    keyword is seaborn's spelling of it rather than the thing itself.

    Asked of the containers *this call added* rather than of everything on the
    axes, which is the difference between declining and lying. An axes that
    already holds bars -- `sns.barplot(ax=ax)` first, then a bivariate
    `histplot(ax=ax)` -- would otherwise answer True for someone else's
    artists, and `extract_container` returns the first container on the axes,
    so the `hist` layer would describe the *barplot's* bars with bin edges
    invented for them:

        registered: ['bar', 'hist']
          bar   [{'x': 'a', 'y': 8.67}, ...]
          hist  [{'y': 8.67, 'xMin': -0.4, 'xMax': 0.4}, ...]

    Right numbers, wrong chart, and nothing raised -- which is worse than the
    crash this function was added to prevent.

    Parameters
    ----------
    plot : Any
        Whatever the patched call returned.
    before : list
        The containers the axes held before the call, by reference.

    Returns
    -------
    bool
        True when this call added at least one ``BarContainer``.
    """
    try:
        ax = FigureManager.get_axes(plot)
    except StopIteration:  # pragma: no cover - an artist with no axes on it
        # `get_axes` walks a container's children with a bare `next()`, so an
        # artist it cannot resolve raises rather than returning. Declining is
        # the gentler answer and loses nothing: `common` would call the same
        # function a line below and raise the same way.
        return False
    if ax is None or not ax.containers:
        return False
    return bool(_new_bar_containers(ax, before))


def _meshes_of(ax: Axes | None) -> list:
    """
    The mesh artists already on an axes.

    Both mesh classes, not only the one seaborn currently draws through.
    Measured on seaborn 0.13.2, a bivariate ``histplot`` reaches
    ``Axes.pcolormesh`` and so produces a ``QuadMesh`` -- but naming only that
    would tie this to a seaborn internal, and the failure if it ever moved to
    ``Axes.pcolor`` would be the silent one this whole change exists to
    remove: the mesh would go unrecognized, the call would decline as before,
    and the chart would be quiet again. ``PolyQuadMesh`` costs nothing to
    accept and is a heatmap by the same argument.

    Held as a list of the artists themselves rather than of their ids, for the
    reason ``_containers_of`` gives: an id compared after the object it named
    was freed can be matched by an unrelated artist allocated at the same
    address.

    Parameters
    ----------
    ax : Axes or None
        The axes to look at, or None when it does not exist yet.

    Returns
    -------
    list
        The meshes on it, in draw order.
    """
    return [
        artist
        for artist in (getattr(ax, "collections", ()) or ())
        if isinstance(artist, (QuadMesh, PolyQuadMesh))
    ]


#: The exact types a stepped or filled histogram outline arrives as.
#:
#: seaborn draws ``element="step"`` and ``element="poly"`` through
#: ``Axes.fill_between``, and matplotlib 3.10 gave that method a
#: ``PolyCollection`` subclass of its own. So the same chart is a plain
#: ``PolyCollection`` on 3.9 and a ``FillBetweenPolyCollection`` on 3.10 and
#: later -- measured, identically shaped either way: five bins give 25
#: vertices as a step and 13 as a polygon on both.
#:
#: Named as exact types rather than matched with ``isinstance(artist,
#: PolyCollection)``, because the *other* subclasses are other charts:
#: ``PolyQuadMesh`` is a heatmap and has its own reading, and ``Quiver`` and
#: ``Barbs`` are vector fields that a histogram reader would announce as a
#: distribution over nothing.
_OUTLINE_TYPES: tuple[type, ...] = (PolyCollection,)

try:  # pragma: no cover - depends on the installed matplotlib
    from matplotlib.collections import FillBetweenPolyCollection

    _OUTLINE_TYPES += (FillBetweenPolyCollection,)
except ImportError:
    pass


def _outlines_of(ax: Axes | None) -> list:
    """
    The closed outlines already on an axes.

    ``PolyCollection`` is what ``element="step"`` and ``element="poly"`` draw
    a histogram as, and what a violin, a `fill_between` band and a hexbin
    lattice are drawn as too -- which is exactly why the comparison below is
    against what *this call* added rather than against everything present.

    Held as the artists themselves rather than as their ids, for the reason
    ``_containers_of`` gives.

    Parameters
    ----------
    ax : Axes or None
        The axes to look at, or None when it does not exist yet.

    Returns
    -------
    list
        The outlines on it, in draw order.
    """
    return [
        artist
        for artist in (getattr(ax, "collections", ()) or ())
        if type(artist) in _OUTLINE_TYPES
    ]


def _face_color(outline: PolyCollection):
    """
    The one color a filled outline was drawn in, if it has one.

    Its **face**, which is what carries the hue. By default the edge carries
    it too -- measured, the two agree but for the translucency the face and
    the legend swatch share -- so either would name the groups, the edge
    through `_names_for`'s alpha-insensitive pass. `edgecolor=` is what
    separates them: it is the caller's to set, and setting it once colors
    *every* group's edge alike::

        histplot(hue="g", element="step")                    edges (1.0, .50, .05) / (.12, .47, .71)
        histplot(hue="g", element="step", edgecolor="black") edges (0, 0, 0) / (0, 0, 0)

    Two groups drawn one color name nothing, and a chart outlined in black
    is an ordinary chart rather than a strange one. The face is untouched by
    it, so it is what this reads.

    Parameters
    ----------
    outline : PolyCollection
        The outline seaborn drew.

    Returns
    -------
    tuple of float or None
        The rounded RGBA of the collection's first row, or ``None`` when it
        holds no rows or that row names no color.

        The first row *is* the color here rather than a sample of several:
        seaborn draws one outline per series and colors it in one call, so
        the collection carries a single face. Said rather than checked, since
        a uniformity test over one row could not fail.
    """
    rows = np.asarray(outline.get_facecolor())
    return _rgba(rows[0]) if len(rows) else None


def _drew_outlines(ax: Axes | None, before: list) -> list:
    """
    The outlines *this call* added, if any.

    ``sns.histplot(element="step")`` and ``element="poly"`` draw the same
    distribution ``element="bars"`` does, as one closed outline per series
    rather than as a row of bars. Neither ``_drew_bars`` nor ``_drew_mesh``
    sees one, so the call declined and the chart went out silent -- the third
    branch of the decline #522 fixed for the bivariate mesh, and measured::

        element=bars   containers=[BarContainer]     -> ['hist']
        element=step   collections=[PolyCollection]  -> nothing
        element=poly   collections=[PolyCollection]  -> nothing

    One outline per series, so a ``hue`` gives one layer per level: each is an
    independent histogram over the same bins, which is what `hist` describes.

    Parameters
    ----------
    ax : Axes or None
        The axes the call drew on.
    before : list
        The outlines that were on it beforehand.

    Returns
    -------
    list
        The outlines this call added *and* can read, in draw order. An uneven
        ``poly`` is left out here rather than registered and then refused: a
        layer whose data comes back empty is a row the core has to navigate
        into and cannot announce (#421).
    """
    seen = {id(outline) for outline in before}
    return [
        outline
        for outline in _outlines_of(ax)
        if id(outline) not in seen and _reads_outline(outline)
    ]


def _lines_of(ax: Axes | None) -> list:
    """
    The lines already on an axes, for a before-and-after comparison.

    Parameters
    ----------
    ax : Axes or None
        The axes about to be drawn on, where the caller named one.

    Returns
    -------
    list
        The `Line2D` artists present, or empty.
    """
    if ax is None:
        return []
    return list(getattr(ax, "lines", ()) or ())


def _asked_for_horizontal(kwargs: dict) -> bool:
    """
    Whether the caller asked ``histplot`` for a distribution up the y axis.

    ``x`` and ``y`` are keyword-only on ``seaborn.histplot``, so a named axis
    is here whichever way it was spelled -- ``histplot(df, y="v")`` and
    ``histplot(y=series)`` alike -- and a call naming neither is the
    univariate default, which runs along x.

    A ``y`` is therefore the whole question. Naming *both* makes a bivariate
    histogram, and that never reaches here: measured, it draws no ``Line2D``
    at all -- one ``QuadMesh``, read as a heatmap -- so there is no outline
    for an orientation to be wanted for.

    Asked because an outline's drawing cannot always answer it; see
    :data:`~maidr.core.plot.outlined_histogram.OUTLINE_HORIZONTAL` for the
    shape that made it necessary.

    Parameters
    ----------
    kwargs : dict
        The keyword arguments the caller passed.

    Returns
    -------
    bool
        True for a horizontal distribution.
    """
    return kwargs.get("y") is not None


def _drew_outline_lines(
    ax: Axes | None, before: list, kde: bool, horizontal: bool
) -> list:
    """
    The unfilled outlines this call added, if it added any it can tell apart.

    ``fill=False`` makes ``element="step"`` and ``element="poly"`` draw a
    ``Line2D`` where the filled spelling draws a ``PolyCollection``, and a
    ``hue`` draws one per group. Compared against a snapshot rather than swept
    for, so a line already on the axes is not claimed.

    The care here is telling an outline from a ``kde=True`` overlay, which is
    also a ``Line2D`` this call added. Measured on seaborn 0.13.2, the two
    interleave -- ``[outline, kde, outline, kde]`` for two groups -- so
    neither "the first half" nor "the last one" separates them.

    What does separate them is the drawstyle, for one of the two elements. A
    stepped outline is ``steps-post`` (or ``steps-pre`` drawn sideways) and a
    density is never stepped, so ``element="step"`` is decided outright. A
    ``poly`` outline and a density are both ``"default"`` and differ only in
    how many vertices they happen to have -- 4 against 200 here, but
    ``gridsize=`` moves the second and the bin count moves the first, so a
    threshold between them would be a guess.

    So a ``poly`` outline is read only when the call asked for no density.
    That leaves ``element="poly", fill=False, kde=True`` unread, which is
    narrower than the silence it replaces and is a decline rather than a
    density announced as a distribution.

    That is this function's answer when asked with ``kde=True``. Its caller,
    :func:`_register_outlined_panel`, asks with ``kde=False`` and the
    densities already listed in ``before`` whenever
    :func:`_densities_by_support` identified them, and then both elements
    are read.

    Parameters
    ----------
    ax : Axes or None
        The axes drawn on.
    before : list
        The lines present beforehand.
    kde : bool
        Whether the caller asked for a density overlay.
    horizontal : bool
        Whether the caller asked for a distribution up the y axis, which is
        what decides an outline whose drawing reads either way.

    Returns
    -------
    list
        The outlines this call drew, in draw order.
    """
    if ax is None:
        return []
    seen = {id(line) for line in before}
    added = [line for line in (getattr(ax, "lines", ()) or ()) if id(line) not in seen]
    return [
        line
        for line in added
        if outline_reads(line, horizontal)
        and (not kde or str(line.get_drawstyle()).startswith("steps"))
    ]


def _drew_mesh(ax: Axes | None, before: list) -> bool:
    """
    Whether *this call* drew a mesh of joint counts.

    Asked the same way ``_drew_bars`` asks its question, and for the same
    reason: an axes that already held a heatmap -- ``sns.heatmap(ax=ax)``
    first, then a bivariate ``histplot(ax=ax)`` -- would otherwise have
    someone else's mesh claimed as this call's.

    Parameters
    ----------
    ax : Axes or None
        The axes the call drew on.
    before : list
        The meshes that were on it beforehand.

    Returns
    -------
    bool
        True when a mesh appeared that was not there before.
    """
    seen = {id(mesh) for mesh in before}
    return any(id(mesh) not in seen for mesh in _meshes_of(ax))


def _new_meshes(ax: Axes | None, before: list) -> list:
    """
    The meshes a call just added to an axes, in draw order.

    Compared by identity against the snapshot, which holds the artists
    themselves; see ``_containers_of`` for why not their ids.

    Parameters
    ----------
    ax : Axes or None
        The axes drawn on.
    before : list
        The meshes the axes held before the call, by reference.

    Returns
    -------
    list
        The meshes this call added, possibly none.
    """
    return [mesh for mesh in _meshes_of(ax) if not any(mesh is seen for seen in before)]


def _register_meshes(
    ax: Axes | None, before: list, faceted: bool = False, **optional: Any
) -> None:
    """
    Register one ``heat`` layer per mesh this call drew on one axes.

    A bivariate ``histplot`` draws one ``QuadMesh`` of joint counts, and with
    ``hue=`` one per level, all on the same bins. Measured on seaborn 0.13.2
    for two levels over an 8 x 8 grid::

        ax.collections   [QuadMesh (25 bins filled), QuadMesh (31 bins filled)]

    One layer used to be registered for the call, without saying which mesh
    it was for, so ``HeatPlot`` searched the axes and read the first mesh on
    it: the first level's 25 counts were announced as the chart and the
    second level's 31 were not read. The same search made a second bivariate
    ``histplot`` on one axes read the first call's mesh, and a ``histplot``
    drawn over an ``ax.pcolormesh`` read that mesh.

    Each layer is now handed its own mesh, so it reads that mesh's counts and
    its selector names that mesh's cells. A call that drew one mesh reads as
    it did.

    Each layer carries its level's name where the legend gives one; see
    :func:`~maidr.util.mesh_names.mesh_names`. Resolved at render, because a
    ``pairplot`` builds its legend after every panel is drawn.

    Parameters
    ----------
    ax : Axes or None
        The axes the call drew on.
    before : list
        The meshes that were on it beforehand, which are not this call's.
    faceted : bool
        Whether this panel is one of several; see
        :func:`~maidr.util.legend_names.names_for_panel`.
    **optional
        ``HeatPlot``'s own keywords, given to every layer: ``z_label``, what
        a cell holds, for ``axes.z``; and ``fmt``. Left out, a layer keeps
        ``HeatPlot``'s defaults.
    """
    drawn = _new_meshes(ax, before)
    names = deferred_names(lambda: mesh_names(ax, drawn, faceted), len(drawn))
    for mesh, name in zip(drawn, names):
        FigureManager.create_maidr(
            ax, PlotType.HEAT, **optional, **{DRAWN_GRID: mesh, GROUP_NAME: name}
        )


def _asked_for_bivariate(kwargs: dict) -> bool:
    """
    Whether the caller asked ``histplot`` for a joint distribution.

    ``x`` and ``y`` are keyword-only on ``seaborn.histplot`` (see
    :func:`_asked_for_horizontal`), and naming both is what makes the call
    bivariate: measured, it draws meshes and no bars.

    Parameters
    ----------
    kwargs : dict
        The keyword arguments the caller passed.

    Returns
    -------
    bool
        True when both ``x`` and ``y`` were given.
    """
    return kwargs.get("x") is not None and kwargs.get("y") is not None


def _lift_heat_keywords(kwargs: dict) -> dict:
    """
    Take MAIDR's two heatmap keywords out of a call before seaborn draws it.

    ``z_label`` and ``fmt`` are read by ``HeatPlot`` and known to neither
    seaborn nor matplotlib. seaborn forwards a keyword it does not know to
    ``Axes.pcolormesh``, whose patch takes both out -- but not inside the
    internal context a seaborn patch draws in, where the mesh is handed
    them and raises. Measured on seaborn 0.13.2 before this was called from
    ``sns_hist``::

        displot(x=, y=, z_label="n")    axes.z labelled "n"
        histplot(x=, y=, z_label="n")   AttributeError: QuadMesh.set() got
                                        an unexpected keyword argument 'z_label'

    Parameters
    ----------
    kwargs : dict
        The call's keyword arguments. The two keys are **popped**.

    Returns
    -------
    dict
        Whichever of the two the caller passed, for the layers.
    """
    return {key: kwargs.pop(key) for key in ("z_label", "fmt") if key in kwargs}


def _stat_of(kwargs: dict) -> str | None:
    """
    The statistic a bivariate plotter call was asked for.

    ``histplot`` and ``displot`` both hand
    ``_DistributionPlotter.plot_bivariate_histogram`` the estimator's
    arguments as the keyword ``estimate_kws``, and its ``stat`` is what the
    cells hold. Measured on seaborn 0.13.2 through ``displot``: ``"count"``
    when the caller names none, otherwise the caller's own string.

    Parameters
    ----------
    kwargs : dict
        The keyword arguments the plotter method was called with.

    Returns
    -------
    str or None
        The statistic, or ``None`` when the call does not say -- a seaborn
        that passes it another way -- which leaves ``HeatPlot``'s default
        label rather than a guessed one.
    """
    estimate = kwargs.get("estimate_kws")
    stat = estimate.get("stat") if isinstance(estimate, dict) else None
    return stat if isinstance(stat, str) else None


def sns_hist(wrapped, instance, args, kwargs) -> Axes:
    """
    Patch seaborn.histplot to register HIST and (if kde=True) SMOOTH layers for MAIDR.

    A bivariate histogram is left unregistered rather than read wrongly; see
    `_drew_bars`.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    prospective = prospective_axes(kwargs)
    before = _containers_of(prospective)
    meshes = _meshes_of(prospective)
    outlines = _outlines_of(prospective)
    lines = _lines_of(prospective)
    # A bivariate call's `z_label=` and `fmt=`, taken out before the draw as
    # `displot`'s are, so the two spellings take the same keywords. Left in
    # place on a univariate call, which has no `z` to label and raises on
    # them as it did.
    heat_keywords = _lift_heat_keywords(kwargs) if _asked_for_bivariate(kwargs) else {}

    with _collecting_supports() as supports, ContextManager.set_internal_context():
        drawn = _draw_quietly(wrapped, args, kwargs)

    if not _drew_bars(drawn, before):
        # A bivariate histogram, which draws a `QuadMesh` of joint counts.
        # Declining `hist` for it is right -- see `_drew_bars` -- but declining
        # it is not the same as leaving the chart silent. Seaborn reaches the
        # mesh through `Axes.pcolormesh`, which is patched and would register
        # `heat` on its own; the internal context set above suppressed that
        # registration so this function could make its own, and then this
        # function declined. So make the one the chart is owed here.
        #
        # `sns.displot(x=..., y=...)` reads as `heat` today for no better
        # reason than that it is unpatched, so the inner call runs outside the
        # context -- which is what made the same figure readable through one
        # spelling and silent through the other (#522).
        axes = FigureManager.get_axes(drawn)
        horizontal = _asked_for_horizontal(kwargs)
        if _register_outlined_panel(
            axes,
            outlines,
            lines,
            bool(kwargs.get("kde", False)),
            horizontal,
            densities=_densities_by_support(
                [axes], {id(axes): lines}, supports, horizontal
            ),
        ):
            return drawn
        if _drew_mesh(axes, meshes):
            # Named from `stat` rather than hardcoded, because it is what the
            # cells actually hold: the default is a count, but
            # `stat="density"` or `"probability"` makes them something else,
            # and a reader hearing "count" for a density has been told the
            # wrong thing about every cell. `HexbinPlot` labels its own `z`
            # the same way and for the same reason.
            #
            # One layer per mesh, each handed its own: a `hue` draws one per
            # level. See `_register_meshes`.
            #
            # The caller's own `z_label=` wins over the stat.
            _register_meshes(
                axes,
                meshes,
                **{"z_label": str(kwargs.get("stat", "count")), **heat_keywords},
            )
        return drawn

    # Register the histogram as HIST as before, naming the container this
    # call drew. Passed through `kwargs` the way the SMOOTH registration below
    # passes `regression_line`. Without it the layer searches the axes and
    # every histogram on one axes resolves to the first -- a `histplot` drawn
    # beside an `ax.hist()` announced the matplotlib call's bins.
    #
    # Looked up on the *drawn* axes rather than the prospective one, which is
    # None whenever the caller did not pass `ax=`. `before` is then empty and
    # every container reads as new, but the answer is still the newest one,
    # which is still this call's.
    drawn_axes = FigureManager.get_axes(drawn)
    # One layer per container, because a `hue` draws one container per group
    # and reading a single one announced one distribution while leaving the
    # rest drawn and unspoken (#558). `common` registers one layer, so the
    # first group goes through it -- keeping the orientation and axis handling
    # every histogram has always had -- and the rest are registered beside it.
    containers = _new_bar_containers(drawn_axes, before)
    names = deferred_names(
        lambda: _group_names(drawn_axes, containers), len(containers)
    )
    ax = common(
        PlotType.HIST,
        lambda *a, **k: drawn,
        instance,
        args,
        dict(kwargs, **{DRAWN_BARS: containers[0], GROUP_NAME: names[0]}),
    )
    for container, name in zip(containers[1:], names[1:]):
        FigureManager.create_maidr(
            drawn_axes, PlotType.HIST, **{DRAWN_BARS: container, GROUP_NAME: name}
        )
    # Only register KDE overlay as SMOOTH if kde=True was set
    kde_enabled = kwargs.get("kde", False)
    if kde_enabled:
        # Find the KDE line(s) and register as SMOOTH
        axes = ax if isinstance(ax, Axes) else getattr(ax, "axes", None)
        if axes is not None:
            # The overlay is drawn one curve per hue group too, so it is named
            # the same way the bars beneath it are -- otherwise a chart with
            # both would announce two named histograms and two anonymous
            # curves over the same axis (#558).
            #
            # Only the lines this call drew, against the snapshot taken before
            # the draw, as `displot` reads its panels (`_drew_density_lines`).
            # Over bars the plotter reaches `Axes.plot` for the densities and
            # nothing else, so every line it added is one. The sweep this
            # replaces took every line on the axes: a caller's `ax.plot` or
            # `ax.axvline` drawn first was registered as a density curve, and
            # so were a `regplot` fit and an earlier `histplot(kde=True)`'s
            # curves, each read a second time.
            curves = _drew_density_lines(axes, lines)
            for line, name in zip(curves, _curve_names(axes, curves)):
                if line.get_gid() is None:
                    gid = f"maidr-{uuid.uuid4()}"
                    line.set_gid(gid)
                common(
                    PlotType.SMOOTH,
                    lambda *a, **k: axes,
                    instance,
                    args,
                    # A density shades no interval around its curve.
                    dict(
                        kwargs,
                        regression_line=line,
                        **{GROUP_NAME: name, DRAWN_BANDS: ()},
                    ),
                )
    return ax


def _register_outlines(
    ax: Axes | None,
    outlines: list,
    lines: list,
    kde: bool,
    horizontal: bool,
    faceted: bool = False,
) -> bool:
    """
    Register the panel's distribution when it was drawn as an outline.

    ``element="step"`` and ``element="poly"`` draw a ``PolyCollection`` when
    filled and a bare ``Line2D`` when not, so a panel with either holds no
    ``BarContainer`` and the bar registrar above passes over it. Through
    ``histplot`` both are read; through ``displot`` neither was, and the
    figure produced no HTML at all -- measured on seaborn 0.13.2::

        histplot(x="v", element="step")               hist
        histplot(x="v", element="step", fill=False)   hist
        displot(x="v", element="step")                nothing
        displot(x="v", element="step", fill=False)    nothing

    ``element="bars"`` was the only spelling ``displot`` read (#590). The
    readings themselves already existed -- this is the branch that reaches
    them, the same two ``sns_hist`` has.

    Named from the legend by color, as everything else here is: the filled
    outline from its face, the unfilled one from the line's color.

    Parameters
    ----------
    ax : Axes
        One panel.
    outlines : list
        The filled outlines the panel held beforehand.
    lines : list
        The lines the panel held beforehand.
    kde : bool
        Whether the caller asked for a density overlay, which is what makes a
        ``poly`` outline unreadable -- see :func:`_drew_outline_lines`.
    horizontal : bool
        Whether the distribution runs up the y axis.

    Returns
    -------
    bool
        Whether it registered anything, which is the caller's signal to stop
        looking for another shape on this panel.
    """
    # `element="step"` / `"poly"`: the same distribution drawn as one closed
    # outline per series instead of a row of bars. Named from the legend by
    # color, the way the bars are, and deferred for the reason
    # `_curve_names` gives: a `pairplot`'s legend does not exist until every
    # panel has been drawn (#561).
    drew = _drew_outlines(ax, outlines)
    if drew:
        names = deferred_names(
            lambda: _names_for_panel(ax, [_face_color(one) for one in drew], faceted),
            len(drew),
        )
        for outline, name in zip(drew, names):
            FigureManager.create_maidr(
                ax, PlotType.HIST, collection=outline, **{GROUP_NAME: name}
            )
        return True

    # The same two elements drawn `fill=False`: seaborn swaps the collection
    # for a bare `Line2D`, so the branch above finds nothing (#583).
    outlined = _drew_outline_lines(ax, lines, kde, horizontal)
    if not outlined:
        return False

    names = deferred_names(
        lambda: _names_for_panel(
            ax, [_rgba(one.get_color()) for one in outlined], faceted
        ),
        len(outlined),
    )
    for line, name in zip(outlined, names):
        FigureManager.create_maidr(
            ax,
            PlotType.HIST,
            **{
                OUTLINE_LINE: line,
                OUTLINE_HORIZONTAL: horizontal,
                GROUP_NAME: name,
            },
        )
    return True


def _drew_density_lines(ax: Axes | None, before: list) -> list:
    """
    The ``Line2D`` artists this call added to one panel.

    On a panel that drew ``element="bars"`` these are the ``kde=True``
    curves and nothing else. There the plotter reaches ``Axes.plot`` only
    for the density -- the bars are ``Rectangle`` patches -- so every
    ``Line2D`` the call added is a density curve, one per hue level that has
    one. The same holds over a *filled* ``step`` or ``poly`` outline, which
    is a ``PolyCollection``. Measured on seaborn 0.13.2::

        displot(x=, kde=True)                      1 container, 1 line
        displot(x=, hue=, kde=True), three levels  3 containers, 3 lines
        displot(x=, kde=False)                     1 container, 0 lines

    An unfilled ``step`` or ``poly`` outline is a ``Line2D`` too, so on
    those panels the answer holds outlines and densities both, and
    :func:`_densities_by_support` says which are which.

    Compared by identity against the snapshot, so a line the panel already
    held is not claimed.

    Parameters
    ----------
    ax : Axes or None
        One panel.
    before : list
        The lines the panel held before the call, by reference.

    Returns
    -------
    list
        The ``Line2D`` artists this call added, in draw order.
    """
    return [
        line
        for line in _lines_of(ax)
        if isinstance(line, Line2D) and not any(line is seen for seen in before)
    ]


def _register_density_overlay(ax: Axes, before: list, faceted: bool) -> None:
    """
    Register the ``kde=True`` curves over one panel's bars as SMOOTH layers.

    ``histplot(kde=True)`` registers its overlay in ``sns_hist``. ``displot``
    never calls ``histplot``, so the curve it drew was on the axes with no
    layer for it -- measured on the same data::

        histplot(x=, kde=True)   hist, smooth
        displot(x=, kde=True)    hist

    This makes the registration ``sns_hist`` makes: one SMOOTH layer per
    curve, after the panel's HIST layers, the line handed over as
    ``regression_line`` and tagged with a gid for its selector.

    Each curve is named from the legend swatch of its color, as the bars
    beneath it are (:func:`~maidr.patch.kdeplot._curve_names`). The names are
    deferred to render, because a grid's legend is read then. The resolver
    closes over this call's own ``ax`` and ``curves``, and the caller makes
    one call per panel, so each panel is asked for its own names. Built
    inside the caller's loop instead, it would close over the loop variables
    and resolve every panel against the last one (#591).

    Parameters
    ----------
    ax : Axes
        One panel that drew bars.
    before : list
        The lines the panel held before the call, by reference.
    faceted : bool
        Whether this panel is one of several, which lets a panel holding a
        single curve still be named (#608).
    """
    _register_density_curves(ax, _drew_density_lines(ax, before), faceted)


def _register_density_curves(ax: Axes, curves: list, faceted: bool) -> None:
    """
    Register the given density curves of one panel as SMOOTH layers.

    The registration :func:`_register_density_overlay` describes, for a
    caller that already knows which lines are the densities.

    Parameters
    ----------
    ax : Axes
        One panel.
    curves : list
        The density ``Line2D`` artists this call drew on it, in draw order.
    faceted : bool
        Whether this panel is one of several.
    """
    names = deferred_names(lambda: _curve_names(ax, curves, faceted), len(curves))
    for line, name in zip(curves, names):
        if line.get_gid() is None:
            line.set_gid(f"maidr-{uuid.uuid4()}")
        FigureManager.create_maidr(
            ax,
            PlotType.SMOOTH,
            regression_line=line,
            **{GROUP_NAME: name, DRAWN_BANDS: ()},
        )


#: The density supports seaborn computes while a patched histogram call
#: draws: ``None`` outside such a call, otherwise a list that gains one entry
#: per ``_compute_univariate_density`` call. See :func:`_densities_by_support`.
_DENSITY_SUPPORTS: ContextVar = ContextVar("maidr_density_supports", default=None)


@contextmanager
def _collecting_supports() -> Iterator[list]:
    """
    Collect the density supports seaborn computes inside the ``with`` block.

    Yields
    ------
    list
        Empty until seaborn computes densities. Each computation appends one
        entry: the list of supports it returned, one per density, or ``None``
        when they could not be read.
    """
    collected: list = []
    token = _DENSITY_SUPPORTS.set(collected)
    try:
        yield collected
    finally:
        _DENSITY_SUPPORTS.reset(token)


def _supports_of(densities: Any) -> list | None:
    """
    The support of each density ``_compute_univariate_density`` returned.

    seaborn returns a dict of ``pandas.Series``, one per hue level and facet
    that has a density, indexed by the positions the density was evaluated
    at. Those positions are what it then hands to ``Axes.plot``.

    Parameters
    ----------
    densities : Any
        What the plotter method returned.

    Returns
    -------
    list or None
        One float array per density, or ``None`` when the return value is
        not the shape described above.
    """
    try:
        return [np.asarray(curve.index, dtype=float) for curve in densities.values()]
    except (AttributeError, TypeError, ValueError):
        return None


def sns_distribution_supports(wrapped, instance, args, kwargs) -> Any:
    """
    Record the supports of the densities a histogram's ``kde=True`` computes.

    Wraps ``_DistributionPlotter._compute_univariate_density`` and returns
    what it returns, unchanged. While :func:`_collecting_supports` is active
    -- inside ``sns_hist`` and ``sns_distribution_hist`` -- the supports are
    appended to its list. ``kdeplot`` and ``displot(kind="kde")`` reach the
    same method with no collector active, and nothing is recorded.
    """
    densities = wrapped(*args, **kwargs)
    collected = _DENSITY_SUPPORTS.get()
    if collected is not None:
        collected.append(_supports_of(densities))
    return densities


@when_seaborn_imported
def _patch_density_supports(_seaborn: Any) -> None:
    """Wrap the density computation; see :func:`sns_distribution_supports`."""
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter._compute_univariate_density",
        sns_distribution_supports,
    )


def _lies_on_a_support(line: Line2D, supports: list, horizontal: bool) -> bool:
    """
    Whether a line's positions along the data axis are one of the supports.

    Compared exactly: seaborn passes the support itself to ``Axes.plot``, so
    a density line carries the same floats.

    Parameters
    ----------
    line : Line2D
        A line the call added.
    supports : list
        The float arrays seaborn evaluated its densities at.
    horizontal : bool
        Whether the distribution runs up the y axis, where the support is
        the line's y data.

    Returns
    -------
    bool
        True when the positions equal a support, element for element.
    """
    data = line.get_ydata(orig=False) if horizontal else line.get_xdata(orig=False)
    try:
        positions = np.asarray(data, dtype=float)
    except (TypeError, ValueError):
        return False
    return any(np.array_equal(positions, support) for support in supports)


def _densities_by_support(
    panels: list, before: dict, collected: list, horizontal: bool
) -> dict | None:
    """
    The density curves one histogram call drew, panel by panel, if certain.

    Needed where the outline is a ``Line2D`` too: ``fill=False`` with
    ``element="step"`` or ``"poly"``. Nothing on the drawn lines separates
    the two for certain. Measured on seaborn 0.13.2::

        element="poly", fill=False, kde=True
          outline   drawstyle default,    8 vertices, the group's color
          density   drawstyle default,  200 vertices, the group's color
        ... kde_kws={"gridsize": 8}
          density   drawstyle default,    8 vertices
        element="step", fill=False, kde=True, line_kws={"drawstyle": "steps-post"}
          outline   drawstyle steps-post
          density   drawstyle steps-post

    So the vertex count and the drawstyle are both the caller's to move, and
    a density passes :func:`~maidr.core.plot.outlined_histogram.reads` as an
    evenly spaced outline does. The draw order (outline, then its density)
    would separate them only if every group had a density, and a group of
    one observation has none.

    What is certain is where seaborn evaluated each density. It computes
    them once per call, and the positions it evaluated at are the positions
    it plots. So a line the call added is a density when its positions along
    the data axis equal one of those supports.

    Declined, by returning ``None``, unless the whole call is accounted for:

    - the computation was seen exactly once and its supports were readable;
    - the lines found number exactly the densities computed. seaborn draws
      one line per density, so fewer means a curve was redrawn on another
      grid (``multiple="stack"`` with ``common_bins=False``), and more means
      an outline lies exactly on a support.

    Parameters
    ----------
    panels : list
        Every axes the call drew on.
    before : dict
        The lines each axes held before the call, keyed by ``id(ax)``.
    collected : list
        What :func:`_collecting_supports` gathered during the call.
    horizontal : bool
        Whether the distribution runs up the y axis.

    Returns
    -------
    dict or None
        The density lines of each panel in draw order, keyed by ``id(ax)``,
        or ``None`` when they cannot be told apart for certain. A call with
        ``kde=False`` computes nothing and is ``None`` too.
    """
    if len(collected) != 1 or collected[0] is None:
        return None
    supports = collected[0]
    found = {
        id(ax): [
            line
            for line in _drew_density_lines(ax, before.get(id(ax), []))
            if _lies_on_a_support(line, supports, horizontal)
        ]
        for ax in panels
    }
    if sum(len(lines) for lines in found.values()) != len(supports):
        return None
    return found


def _register_outlined_panel(
    ax: Axes | None,
    outlines: list,
    lines: list,
    kde: bool,
    horizontal: bool,
    faceted: bool = False,
    densities: dict | None = None,
) -> bool:
    """
    Register an outlined panel's distribution and the densities over it.

    :func:`_register_outlines`, then one SMOOTH layer per ``kde=True`` curve,
    after the panel's HIST layers, as the bars path registers them. Before,
    both spellings registered the histogram and no curve -- measured::

        histplot(element="step", kde=True)               hist
        histplot(element="poly", kde=True)               hist
        histplot(element="step", fill=False, kde=True)   hist
        histplot(element="poly", fill=False, kde=True)   nothing

    and ``displot`` the same. Which lines are the densities:

    - **Filled.** The outline is a ``PolyCollection``, and seaborn reaches
      ``Axes.plot`` only for the density, so every ``Line2D`` the call added
      is one.
    - **Unfilled.** The outline is a ``Line2D`` too, so the densities are
      the ones :func:`_densities_by_support` found. The outlines are then
      looked for among the remaining lines with no density left to confuse
      them with, which is what lets ``element="poly"`` be read beside a
      density, and keeps a density drawn ``steps-post`` from being read as a
      second histogram.

    Where the densities are not certain, the unfilled panel is registered as
    it was: ``step`` outlines by drawstyle, ``poly`` not at all, no curve.

    A curve is registered only beside a histogram that was. A panel whose
    outline cannot be read (a ``poly`` over uneven bins) registers nothing.

    Parameters
    ----------
    ax : Axes or None
        One panel.
    outlines : list
        The filled outlines the panel held beforehand.
    lines : list
        The lines the panel held beforehand.
    kde : bool
        Whether the caller asked for a density overlay.
    horizontal : bool
        Whether the distribution runs up the y axis.
    faceted : bool
        Whether this panel is one of several.
    densities : dict or None
        What :func:`_densities_by_support` returned for this call.

    Returns
    -------
    bool
        Whether a histogram was registered, as :func:`_register_outlines`
        returns it.
    """
    if ax is None or not kde:
        return _register_outlines(ax, outlines, lines, kde, horizontal, faceted)

    if _drew_outlines(ax, outlines):
        curves = _drew_density_lines(ax, lines)
        registered = _register_outlines(ax, outlines, lines, kde, horizontal, faceted)
    elif densities is None:
        return _register_outlines(ax, outlines, lines, kde, horizontal, faceted)
    else:
        # The densities are handed over as lines already accounted for, so
        # the outline search skips them and need not allow for a density.
        curves = densities.get(id(ax), [])
        registered = _register_outlines(
            ax, outlines, lines + curves, False, horizontal, faceted
        )

    if registered:
        _register_density_curves(ax, curves, faceted)
    return registered


def sns_distribution_hist(wrapped, instance, args, kwargs) -> Any:
    """
    Register the panels ``seaborn.displot`` draws, which reach no other patch.

    ``displot`` does not import ``histplot`` -- it drives
    ``_DistributionPlotter`` directly -- so neither name ``wrap_seaborn``
    patches is ever bound, and the panel was seen only by ``Axes.bar``. That
    cannot know it is drawing a histogram, so a distribution arrived as a
    **dodged bar chart** with its bin edges gone (#446)::

        sns.displot(df, x="v", bins=3)
          dodged_bar   {'x': '-1.61082', 'z': '_container0', 'y': 9.0}
        sns.histplot(df, x="v", bins=3)
          hist         {'y': 9.0, 'x': -1.6108, 'xMin': -2.3250, 'xMax': -0.8966, ...}

    Three losses at once: the type names a chart that compares groups side by
    side; `xMin`/`xMax` are gone, so the bin *center* is announced as though
    it were the bar's label, a precise number that is neither an observation
    nor a boundary; and `z` -- the name a reader hears to tell series apart --
    carried ``_container0``, maidr's own internal identifier for a
    ``BarContainer``.

    Patching the plotter method rather than ``displot`` covers ``histplot``
    too, since both drive it. ``histplot``'s own patch runs first and sets the
    internal context, so this one declines and no panel registers twice --
    the recursion guard the box and boxen patches already rely on.

    Each panel is asked separately whether *it* drew bars, so a bivariate
    histogram keeps declining for the reason ``_drew_bars`` gives: seaborn
    draws that as a ``QuadMesh`` of joint counts, and `hist` promises one bin
    per bar with a count, which such a layer has neither of.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # Snapshot per axes before the call, so a panel that already held bars --
    # someone else's `barplot` on the same axes -- is not claimed as this
    # histogram's. The panels themselves exist by now, faceted or not
    # (measured: one for a plain `displot`, two for `col=`), and hold nothing,
    # since `displot` builds its own grid. Kept anyway, and mirrored below for
    # the other two shapes: one ownership rule for every artist a panel can
    # arrive with beats three, and the day a plotter is handed a used axes it
    # is the only thing standing between declining and lying. No test covers
    # it and none can while that holds -- a mutation emptying the snapshot
    # passes the suite, which is recorded here rather than left to be
    # rediscovered.
    panels = plotter_axes(instance)
    # Whether a lone artist on a panel is a lone artist in the *chart*. A
    # `col=`/`row=` grid draws several panels and one legend for all of them,
    # so a panel holding one group holds one of several -- and the name that
    # says which is worth having (#608). Read once, before the draw, because
    # it is a property of the grid rather than of what any panel drew.
    faceted = len(panels) > 1
    before = {id(ax): _containers_of(ax) for ax in panels}
    # The other two shapes a panel can arrive in. Snapshotted the same way and
    # for the same reason: an axes that already held an outline is not this
    # call's to claim.
    outlines = {id(ax): _outlines_of(ax) for ax in panels}
    lines = {id(ax): _lines_of(ax) for ax in panels}

    with _collecting_supports() as supports, ContextManager.set_internal_context():
        drawn = _draw_quietly(wrapped, args, kwargs)

    # Which axis the distribution runs along, off the plotter rather than off
    # the caller's keywords -- `displot` forwards neither `x` nor `y` to this
    # method. Measured, `data_variable` is 'x' or 'y' for every spelling.
    # Only the unfilled outline needs it; see `OUTLINE_HORIZONTAL`.
    horizontal = getattr(instance, "data_variable", "x") == "y"
    kde = bool(kwargs.get("kde", False))
    # Which lines are densities, asked once for the whole grid because the
    # check that makes the answer certain counts every panel's lines against
    # every support seaborn computed. Used by the outline panels only.
    densities = _densities_by_support(
        plotter_axes(instance), lines, supports, horizontal
    )

    for ax in plotter_axes(instance):
        seen = before.get(id(ax), [])
        if not _drew_bars(ax, seen):
            _register_outlined_panel(
                ax,
                outlines.get(id(ax), []),
                lines.get(id(ax), []),
                kde,
                horizontal,
                faceted,
                densities,
            )
            continue
        # One layer per group here too; `displot(hue=...)` reaches only this
        # site, so leaving it reading the first container would fix the defect
        # for `histplot` and not for the figure-level spelling of the same
        # chart -- the asymmetry #522 and #446 were both about.
        containers = _new_bar_containers(ax, seen)
        # `ax` and `containers` bound here rather than closed over. The
        # resolver runs at *render* -- that is what `deferred_names` is for --
        # by which time this loop has finished and both names hold the last
        # panel's values, so every panel resolved against that one panel.
        # Measured on `displot(hue=..., col=...)` over a grid whose panels
        # hold different groups: three layers, all `None`, because the last
        # panel held a single container and a lone artist is exactly what
        # `names_for` declined. Asked panel by panel the same figure gave
        # `['b', 'a']` and `[None]` (#591) -- the `[None]` since lifted by
        # #608, which is what `faceted` carries.
        for container, name in zip(
            containers,
            deferred_names(
                lambda ax=ax, containers=containers: _group_names(
                    ax, containers, faceted
                ),
                len(containers),
            ),
        ):
            FigureManager.create_maidr(
                ax, PlotType.HIST, **{DRAWN_BARS: container, GROUP_NAME: name}
            )
        # The density overlay, after the bars it is drawn over, as
        # `sns_hist` registers it. A panel drawn as an outline registers its
        # curves in `_register_outlined_panel` above.
        if kde:
            _register_density_overlay(ax, lines.get(id(ax), []), faceted)

    return drawn


def sns_distribution_hist2d(wrapped, instance, args, kwargs) -> Any:
    """
    Register the meshes a bivariate ``seaborn.displot`` draws, a layer each.

    ``displot(x=, y=)`` drives ``_DistributionPlotter.plot_bivariate_histogram``
    without going through ``histplot``, so its meshes were registered by the
    ``Axes.pcolormesh`` patch alone, one ``heat`` layer per mesh. That patch
    hands each layer its own mesh, so the counts were right; what it cannot
    know is that the meshes of one panel are the levels of a ``hue``.
    Measured on seaborn 0.13.2::

        displot(x=, y=, hue="h")   heat, heat   neither named

    Two layers over one grid with nothing to tell them apart. Registered from
    here instead, each mesh is named from the legend the plotter builds
    before it returns -- a figure legend, on the ``FacetGrid`` -- the way
    :func:`_register_meshes` names ``histplot``'s.

    ``histplot`` drives the same method. Its own patch runs first and sets
    the internal context, so this one declines and no mesh registers twice.

    ``axes.z`` is labelled with the statistic the cells hold, as
    ``histplot`` labels the same cells. The ``pcolormesh`` patch could not
    know it, so these layers carried ``HeatPlot``'s default whatever was
    asked for. Measured on seaborn 0.13.2, for each of ``stat="count"``,
    ``"frequency"``, ``"probability"``, ``"proportion"``, ``"percent"`` and
    ``"density"``::

        histplot(x=, y=, stat=s)   axes.z labelled s
        displot(x=, y=, stat=s)    axes.z labelled "Z"

    so a density was labelled "Z". The plotter is told the statistic
    (:func:`_stat_of`), and it is the label unless the caller passed
    ``z_label=``. Nothing else in the layer changes.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # MAIDR's two heatmap keywords, given to the layers as the `pcolormesh`
    # patch gave them; see `_lift_heat_keywords`.
    optional = _lift_heat_keywords(kwargs)
    stat = _stat_of(kwargs)
    if stat is not None:
        optional.setdefault("z_label", stat)

    # Snapshot per axes before the call, as `sns_distribution_hist` does and
    # for the reason it gives: a mesh already on a panel is not this call's.
    panels = plotter_axes(instance)
    faceted = len(panels) > 1
    before = {id(ax): _meshes_of(ax) for ax in panels}

    # The context also keeps the inner `pcolormesh` calls from registering,
    # which is what makes this the one registration for each mesh.
    with ContextManager.set_internal_context():
        drawn = _draw_quietly(wrapped, args, kwargs)

    # Panel by panel in grid order, and mesh by mesh in draw order within one.
    for ax in plotter_axes(instance):
        _register_meshes(ax, before.get(id(ax), []), faceted, **optional)

    return drawn


@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    # Patch seaborn function at both names it answers to; see `wrap_seaborn`.
    wrap_seaborn("histplot", sns_hist)

    # And the plotter class beneath them, which is the only thing `displot`
    # drives. Wrapped by module path rather than by importing the private
    # class, matching how `maidr/patch/boxplot.py` reaches
    # `_CategoricalPlotter`.
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter.plot_univariate_histogram",
        sns_distribution_hist,
    )

    # The bivariate method beside it, for the same reason.
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter.plot_bivariate_histogram",
        sns_distribution_hist2d,
    )
