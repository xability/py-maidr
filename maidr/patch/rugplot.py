from __future__ import annotations

import contextvars
import functools
from typing import Any, Callable

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection

from maidr.core.context_manager import ContextManager
from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.rugplot import (
    DRAWN_RUG,
    RUG_AXIS_LABEL,
    RUG_GROUP,
    RUG_LABEL,
    RUG_READ,
    read_rug,
)
from maidr.core.plot.scatterplot import rgba_rows
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import (
    _draw_quietly,
    plotter_axes,
    prospective_axes,
    wrap_seaborn,
)
from maidr.util.hue_groups import grouped_by_name
from maidr.util.legend_names import legend_of, names_for, names_for_panel


#: What kind of hue mapping the rug being drawn was given, recorded by
#: :func:`_note_hue_map` while seaborn draws and read once the draw is done.
#:
#: A ``ContextVar`` rather than a module attribute, matching
#: ``ContextManager``: the patched method is class-wide, so every draw in the
#: process writes here, and ``asyncio.to_thread`` runs a render in a copy of
#: the context so concurrent draws keep their own view.
_HUE_MAP_TYPE: contextvars.ContextVar = contextvars.ContextVar(
    "maidr_rug_hue_map_type", default=None
)


def _note_hue_map(wrapped, instance, args, kwargs):
    """
    Record what kind of hue the rug about to be drawn was given.

    ``seaborn.rugplot`` does not pass its hue mapping to anything the
    function-level patch can see, and the drawn colors cannot answer on
    their own: a **numeric** hue is a color *scale*, and on a small frame
    seaborn's legend samples every value, so every tick matches a swatch and
    the rug would split into one layer per observation -- which is not a
    reading of a scale. Measured on four observations with ``hue=`` a numeric
    column: four legend entries, four groups of one.

    The plotter knows outright. Wrapped only to record it; the drawing is
    left alone, and the registration is still made by :func:`rug` after the
    call returns.

    Parameters
    ----------
    wrapped : Callable
        ``_DistributionPlotter.plot_rug``.
    instance : Any
        The plotter, for its hue mapping.
    args : tuple
        Positional arguments seaborn passed.
    kwargs : dict
        Keyword arguments seaborn passed.

    Returns
    -------
    Any
        Whatever the wrapped method returned.
    """
    hue_map = getattr(instance, "_hue_map", None)
    _HUE_MAP_TYPE.set(getattr(hue_map, "map_type", None))
    return wrapped(*args, **kwargs)


def _hue_groups(ax: Axes, collection: LineCollection, ticks: int) -> list | None:
    """
    The hue groups a rug was drawn with, or ``None`` when it has none.

    ``seaborn`` draws a hue-grouped rug as **one** ``LineCollection`` carrying
    a color per tick, not one collection per group, so the grouping survives
    only in those colors and in the legend that names them -- the shape
    ``scatterplot.hue_groups`` reads point by point, one artist type over.
    Measured on twelve observations over two levels::

        rugplot(x="v")            color rows=1,  unique=1, legend None
        rugplot(x="v", hue="g")   color rows=12, unique=2, legend ['p', 'q']

    Every reason to decline has a chart behind it:

    - **One color for the whole rug.** ``get_colors()`` returns a single row
      when every tick shares a color, which is what an ungrouped rug gives.
      A count that does not match the ticks is the same answer: nothing here
      can say which tick wore which color.
    - **A tick no swatch names.** ``legend=False`` suppresses the legend, and
      the colors alone name nothing -- groups called "1" and "2" are not an
      improvement on one strip.
    - **Fewer than two groups.** Nothing to tell apart.
    - **A hue that is not a grouping.** A numeric ``hue=`` is a color
      *scale*; see :func:`_note_hue_map` for why the colors cannot say so
      themselves and the plotter is asked instead.

    Parameters
    ----------
    ax : Axes
        The axes drawn on, for its legend.
    collection : LineCollection
        The ticks.
    ticks : int
        How many ticks ``read_rug`` found, so the colors can be checked
        against them rather than assumed to correspond.

    Returns
    -------
    list of (str, list of int) or None
        One entry per group in legend order, naming it and listing the
        segments that belong to it, or ``None`` for a rug that is not
        grouped.
    """
    if _HUE_MAP_TYPE.get() != "categorical":
        return None

    colors = rgba_rows(np.asarray(collection.get_colors()))
    if len(colors) != ticks or ticks < 2:
        return None

    # Legend order, which is the order #502 settled a grouped layer's layers
    # on -- seaborn's draw order is not it. The grouping and the two declines
    # that go with it are `grouped_by_name`'s, shared with the scatter split.
    legend = legend_of(ax)
    order = [text.get_text() for text in legend.get_texts()] if legend else []
    return grouped_by_name(names_for(ax, colors), order)


def _panel_hue_groups(
    ax: Axes, collection: LineCollection, ticks: int, faceted: bool = False
) -> list | None:
    """
    The hue groups of a rug ``displot`` drew on one panel, or ``None``.

    :func:`_hue_groups` for the legend a ``displot`` carries, which differs
    from ``rugplot``'s in two measured ways.

    **The swatches are the distribution's, not the rug's.** ``displot`` has
    its histogram, curve or step build the one figure legend and passes
    ``legend=False`` to ``plot_rug``. A histogram's swatch carries the bars'
    opacity and a tick is opaque::

        displot(df, x="x", hue="g", rug=True)
          swatch (0.122, 0.467, 0.706, 0.5)   tick (0.122, 0.467, 0.706, 1.0)

    so an RGBA comparison names nothing (0.75 for ``multiple="stack"``, 0.25
    for ``element="step"`` and a filled ``kind="kde"``). ``names_for`` has a
    second pass over the three color channels for exactly this, guarded on
    the drawn colors being distinct without their alpha. Handed one color per
    tick, as :func:`_hue_groups` hands it, that guard never holds, since every
    level repeats. Here it is handed each *distinct* tick color once, so the
    guard asks what it was written to ask. The exact pass answers the same
    either way, so wherever ``rugplot`` splits, this does.

    **A panel can hold one level of several.** ``displot(hue="g", col="g")``
    draws one level per panel under one legend, and the histogram or curve
    beside the rug is named for it there (``names_for_panel``, #608). The rug
    is named the same way, so the two layers of a panel agree. On a single
    panel a lone level stays one unsplit rug named for its axis, as
    ``rugplot`` leaves it.

    Declined, leaving one rug named for its axis: a hue that is not
    categorical, colors that do not line up with the ticks, and a tick color
    no swatch names. The last covers ``legend=False`` and an unfilled
    histogram, whose swatches have a transparent face (measured
    ``(0, 0, 0, 0)``) and leave its bars unnamed as well.

    Parameters
    ----------
    ax : Axes
        The panel drawn on, for the legend that names its colors.
    collection : LineCollection
        The ticks.
    ticks : int
        How many ticks ``read_rug`` found.
    faceted : bool, default False
        Whether the panel is one of several drawn by the same call.

    Returns
    -------
    list of (str, list of int) or None
        One entry per group in legend order, naming it and listing the
        segments that belong to it, or ``None`` for a rug that is not
        grouped.
    """
    if _HUE_MAP_TYPE.get() != "categorical":
        return None

    colors = rgba_rows(np.asarray(collection.get_colors()))
    if len(colors) != ticks:
        return None

    distinct = list(dict.fromkeys(colors))
    named = dict(zip(distinct, names_for_panel(ax, distinct, faceted)))
    names = [named[color] for color in colors]
    if any(name is None for name in names):
        return None
    if faceted and len(distinct) == 1:
        return [(names[0], list(range(ticks)))]

    legend = legend_of(ax)
    order = [text.get_text() for text in legend.get_texts()] if legend else []
    return grouped_by_name(names, order)


def _collections_of(ax: Axes | None) -> list:
    """
    The collections already on an axes.

    Held as the artists themselves rather than as their ids, for the reason
    ``maidr/patch/histogram.py``'s ``_containers_of`` gives: an id compared
    after the object it named was freed can be matched by an unrelated artist
    allocated at the same address.

    Parameters
    ----------
    ax : Axes, optional
        The axes about to be drawn on, when it could be resolved.

    Returns
    -------
    list
        The collections present before the call.
    """
    return list(ax.collections) if ax is not None else []


def _drawn_by_this_call(ax: Axes | None, before: list) -> list:
    """
    The collections this call added, in the order it added them.

    Parameters
    ----------
    ax : Axes, optional
        The axes drawn on.
    before : list
        What ``_collections_of`` saw beforehand.

    Returns
    -------
    list
        The new collections.
    """
    if ax is None:
        return []
    seen = [id(collection) for collection in before]
    return [collection for collection in ax.collections if id(collection) not in seen]


def _name_for(ax: Axes, along_x: bool) -> str:
    """
    What to announce the rug layer as.

    A rug is routinely drawn beside something else, and one call can draw two
    -- ``rugplot(x=..., y=...)`` marks both margins. So the layers need
    telling apart, which is what ``MaidrLayer.name`` is for
    (xability/maidr#828).

    Taken from the label on the axis the observations lie along, because
    seaborn sets it to the column being marked and that is the name a reader
    would use for them. Falls back to :data:`RUG_AXIS_LABEL` for a rug drawn
    from bare arrays, where the chart never learned a name.

    That holds when the rug's own call set the label, which is the ordinary
    case. It does not when something *else* labeled the axis first and the
    rug marks values of its own: measured, a `scatterplot(x="value")`
    followed by `rugplot(x=[7.0, 8.0])` names the rug "value", after the
    column the scatter drew rather than anything the rug marks. Accepted
    rather than worked around -- the artist carries no record of the column
    it came from, so the alternative is to name nothing at all, and a name
    off the shared axis is still the axis these ticks stand on. The layer's
    *data* is unaffected either way; only what it is announced as.

    Parameters
    ----------
    ax : Axes
        The axes drawn on.
    along_x : bool
        Whether the observations lie along x.

    Returns
    -------
    str
        The layer's name.
    """
    named = ax.get_xlabel() if along_x else ax.get_ylabel()
    return named or RUG_AXIS_LABEL


def rug(wrapped, instance, args, kwargs) -> Axes:
    """
    Draw a patched ``seaborn.rugplot`` and register the margins it marked.

    A rug draws one short tick per observation against the frame. It drew a
    plain ``LineCollection`` that nothing read, so a figure whose only layer
    was a rug fell back to a picture, and a rug beside a density curve left
    the raw observations -- the one thing the curve does not state -- unread
    (#250).

    One layer per collection, not one per call: ``rugplot(x=..., y=...)``
    marks two margins and hands back one collection for each, and merging
    them would announce a single series whose positions come off two
    different axes.

    The collections are found by taking a before-and-after snapshot of the
    axes rather than by sweeping it afterwards, which is the distinction
    #426 was about -- a rug drawn over a scatter would otherwise read the
    scatter's collection as its own.

    Parameters
    ----------
    wrapped : Callable
        ``seaborn.rugplot``.
    instance : Any
        Unused; seaborn's rugplot is a module-level function.
    args, kwargs : Any
        As passed by the caller.

    Returns
    -------
    Axes
        Whatever ``rugplot`` returned.
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    ax = prospective_axes(kwargs)
    before = _collections_of(ax)

    # Cleared before the draw and restored after it, so a rug drawn without a
    # hue is never read against the mapping of one drawn earlier.
    token = _HUE_MAP_TYPE.set(None)
    try:
        with ContextManager.set_internal_context():
            drawn = _draw_quietly(wrapped, args, kwargs)
        return _register(ax, drawn, before)
    finally:
        _HUE_MAP_TYPE.reset(token)


def _register(
    ax: Axes | None,
    drawn,
    before: list,
    groups_of: Callable[[Axes, LineCollection, int], list | None] = _hue_groups,
):
    """
    Register a layer for each rug the call drew, split by hue where it has one.

    Split out of :func:`rug` so the hue mapping it reads is reset on every
    path out, including the early returns below.

    Parameters
    ----------
    ax : Axes, optional
        The axes resolved before the draw, when there was one.
    drawn : Any
        Whatever ``seaborn.rugplot`` returned.
    before : list
        The collections the axes held beforehand.
    groups_of : callable, default :func:`_hue_groups`
        What splits a rug by hue, called as ``groups_of(ax, collection,
        ticks)``. ``rugplot`` is read by the default;
        :func:`sns_distribution_rug` passes :func:`_panel_hue_groups`.

    Returns
    -------
    Any
        ``drawn``, unchanged.
    """

    if ax is None:
        ax = drawn if isinstance(drawn, Axes) else None
    if ax is None:
        return drawn

    for collection in _drawn_by_this_call(ax, before):
        if not isinstance(collection, LineCollection):
            continue
        read = read_rug(collection)
        if read is None:
            # Not a set of ticks held constant on one axis, so it marks no
            # single set of positions. Declined here, before anything is
            # registered, rather than raised at extraction -- a layer that
            # refuses while the schema is built takes the whole figure with
            # it, which is the defect #564 was about.
            continue
        shared = {
            DRAWN_RUG: collection,
            RUG_LABEL: _name_for(ax, read[1]),
            # Read once, here; every layer below would otherwise read it again.
            RUG_READ: read,
        }
        groups = groups_of(ax, collection, len(read[0]))
        if groups is None:
            FigureManager.create_maidr(ax, PlotType.RUG, **shared)
            continue

        # One layer per level, each reading its own ticks. Split here rather
        # than in the layer because a layer *is* one entry in the schema, and
        # this is one artist -- the same reason `scatterplot.scatter` splits
        # a hue-grouped scatter in its patch (#544, #597).
        for group in groups:
            FigureManager.create_maidr(
                ax, PlotType.RUG, **dict(shared, **{RUG_GROUP: group})
            )

    return drawn


def _a_reader_is_waiting() -> bool:
    """
    Whether a reader has cleared the hue record and not yet put it back.

    :func:`rug` and :func:`sns_distribution_rug` both ``set`` the record to
    ``None`` before their draw and ``reset`` it after. Between the two the
    variable is present in the current context; outside them it is absent,
    because ``reset`` on a variable that was unset removes it again
    (measured: ``var in copy_context()`` is False, True after ``set(None)``,
    False after the ``reset``). The value cannot tell the two apart, since
    the cleared record and the default are both ``None``.

    Asked by the plotter-level wrapper when another patch is driving. A
    record made with no reader waiting would stay set after the call: measured
    before this check, ``displot(hue=..., rug=True)`` inside an internal
    context left ``'categorical'`` behind.

    Returns
    -------
    bool
        True between a reader's ``set`` and its ``reset``.
    """
    return _HUE_MAP_TYPE in contextvars.copy_context()


def sns_distribution_rug(wrapped, instance, args, kwargs) -> Any:
    """
    Register the rugs ``seaborn.displot(rug=True)`` draws.

    ``displot`` does not call ``rugplot``. It calls
    ``_DistributionPlotter.plot_rug`` on its own plotter, so :func:`rug`
    never ran and the ticks were drawn and left unread. Measured on seaborn
    0.13.2, with the rug's ``LineCollection`` on every panel each time::

        sns.kdeplot(df, x="x"); sns.rugplot(df, x="x")   smooth, rug
        sns.displot(df, x="x", rug=True)                  hist
        sns.displot(df, x="x", kind="kde", rug=True)      smooth
        sns.displot(df, x="x", kind="ecdf", rug=True)     step
        sns.displot(df, x="x", y="y", rug=True)           heat

    The same gap ``sns_distribution_hist`` and ``sns_distribution_density``
    close for the distribution itself, one method along, and closed the same
    way: this wraps the plotter method both spellings reach.

    ``rugplot`` sets the internal context around its own call, so this
    declines when ``rugplot`` is the one driving and only records the hue
    mapping for it, which is all the wrapper here did before. Under an
    internal context with no reader waiting (:func:`_a_reader_is_waiting`)
    it records nothing, so nothing is left set. That keeps
    ``rugplot``, ``JointGrid.plot_marginals(sns.rugplot)`` and
    ``FacetGrid.map(sns.rugplot, ...)`` at one layer per rug.

    One call covers the whole grid (:func:`maidr.patch.common.plotter_axes`),
    so every panel is snapshotted before the draw and read after it, and a
    panel is handed only the collections this call added to it. The layers
    are the ones :func:`_register` makes for ``rugplot``: one per margin, so
    a bivariate ``displot`` gives one along x and one along y; named for the
    axis label ``plot_rug`` has set by the time it returns; split by a
    categorical hue against the legend. That legend is the one the
    distribution's own plotter method built on the figure before ``plot_rug``
    ran, which is why the split is :func:`_panel_hue_groups`' rather than
    :func:`_hue_groups`'. A ``displot(hue=..., legend=False)`` has no legend
    anywhere and its rug is one layer, as ``rugplot(hue=..., legend=False)``
    is.

    Registered while the loop runs rather than through a resolver that runs
    at render, so no name here closes over the loop's ``ax`` -- the hazard
    the comment in ``sns_distribution_hist`` describes for
    ``deferred_names``.

    The rug registers after the distribution because ``displot`` draws it
    after, so it follows the histogram, curve, step or mesh in the panel's
    layers.

    Parameters
    ----------
    wrapped : Callable
        ``_DistributionPlotter.plot_rug``.
    instance : Any
        The plotter, for its panels and its hue mapping.
    args : tuple
        Positional arguments seaborn passed.
    kwargs : dict
        Keyword arguments seaborn passed.

    Returns
    -------
    Any
        Whatever the wrapped method returned.
    """
    if ContextManager.is_internal_context():
        # Another patch is driving and owns the registration. When that is
        # `rug`, it reads the mapping recorded here once its call returns,
        # and resets it. Under any other internal context nothing will read
        # the record or reset it, so none is made.
        if not _a_reader_is_waiting():
            return wrapped(*args, **kwargs)
        return _note_hue_map(wrapped, instance, args, kwargs)

    panels = plotter_axes(instance)
    # A lone hue level on a panel is one of several in the chart only when
    # there are several panels; see `_panel_hue_groups`.
    groups_of = functools.partial(_panel_hue_groups, faceted=len(panels) > 1)
    before = [(ax, _collections_of(ax)) for ax in panels]

    # Cleared before the draw and restored after it, as `rug` does, so this
    # rug is read against its own plotter's mapping and the next draw does
    # not inherit it.
    token = _HUE_MAP_TYPE.set(None)
    try:
        with ContextManager.set_internal_context():
            # `_note_hue_map` records the mapping, then draws.
            noted = (wrapped, instance, args, kwargs)
            drawn = _draw_quietly(_note_hue_map, noted, {})
        for ax, seen in before:
            _register(ax, None, seen, groups_of)
        return drawn
    finally:
        _HUE_MAP_TYPE.reset(token)


@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    wrap_seaborn("rugplot", rug)

    # And the plotter method beneath it: read for the one thing the drawn
    # colors cannot say (see `_note_hue_map`), and the only thing `displot`
    # drives (see `sns_distribution_rug`). Wrapped by module path rather
    # than by importing the private class, matching how
    # `maidr/patch/boxplot.py` reaches `_CategoricalPlotter`.
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter.plot_rug",
        sns_distribution_rug,
    )
