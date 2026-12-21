"""Read the hue a categorical scatter was grouped by."""

from __future__ import annotations

from typing import Any, Callable, Dict, Tuple

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.collections import PathCollection

from maidr.core.context_manager import ContextManager
from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.maidr_plot import GROUP_NAME
from maidr.core.plot.scatterplot import (
    DRAWN_POINTS,
    GROUP_LABEL,
    HUE_GROUP,
    POINT_GROUPS,
    _rgba,
)
from maidr.patch._seaborn_version import when_seaborn_imported
from maidr.patch.common import _draw_quietly, plotter_axes
from maidr.util.mixin import LineExtractorMixin


def _point_colors(collection: PathCollection) -> list:
    """
    One color per point.

    ``get_facecolor`` answers a row per point on every collection seaborn
    colors by hue -- it assigns them in one ``set_facecolors`` call over the
    panel's rows -- and no rows at all on the empty collections a faceted grid
    leaves where a panel holds none of a category. Measured across strip,
    swarm, dodged, faceted, translucent and unfilled-marker charts: the two
    counts agree every time.

    The mismatch below is therefore not a live path but where this stops if
    that ever changes. Zipping a shorter list over the points would name each
    point after whichever color fell opposite it, which is a grouping made
    up rather than read; answering ``None`` per point makes the caller decline
    the panel instead.
    ``test_seaborn_gives_every_point_its_own_color`` pins the agreement, so
    the seaborn release that ends it turns a test red rather than this branch
    silently load-bearing.

    The rows are converted per *distinct* row rather than per point. The
    collection holds one color per hue level, repeated down the panel, so
    50,000 points are a handful of colors -- and ``to_rgba`` on every one of
    them was over a second on a chart that size (#718). The same row gets the
    same conversion either way, ``None`` included, so what comes back is
    identical; only the number of calls changes.

    Parameters
    ----------
    collection : PathCollection
        The points.

    Returns
    -------
    list
        One rounded RGBA per drawn point, ``None`` where a row names no
        color or where the rows do not correspond to the points at all.
    """
    rows = np.asarray(collection.get_facecolor())
    count = len(np.asarray(collection.get_offsets()))
    if len(rows) != count:
        return [None] * count
    distinct, inverse = np.unique(rows, axis=0, return_inverse=True)
    named = [_rgba(row) for row in distinct]
    # numpy 2.0 shapes the inverse `(n, 1)` for `axis=0`; later releases and
    # earlier ones give `(n,)`. Ravelled so it indexes either way.
    return [named[index] for index in np.asarray(inverse).ravel()]


def _hue_colors(plotter: Any) -> dict | None:
    """
    Each hue level's name against the color seaborn drew it in.

    Read off the plotter's own ``_hue_map`` rather than off the legend, and
    that is the point of doing this here at all. The legend is the only
    source the ``Axes.scatter`` patch has, and for these charts it has two
    problems: a faceted ``catplot`` has no per-panel legend -- the grid's is
    built afterwards, at the figure -- and a panel holding only one of the
    levels could not be named from a legend anyway, since one color matched
    against a swatch is a guess. The plotter knows the mapping outright.

    Keyed by the three color channels, not by four. ``alpha=`` scales the
    drawn points' opacity and leaves the mapping's alone -- measured,
    ``stripplot(hue=..., alpha=.4)`` draws ``(0.12, 0.47, 0.71, 0.4)`` against
    a lookup entry of ``(0.12, 0.47, 0.71, 1.0)`` -- and what identifies a
    level is its hue rather than how transparently it was drawn. Two levels
    that differ *only* in opacity would collide, so that is the one case this
    declines on.

    Declined too when the mapping is numeric. Seaborn builds a lookup entry
    per distinct value there, so a continuous ``hue=`` on eighteen rows offers
    eighteen "levels" -- a color *scale*, not a grouping, and one layer per
    point is not a reading of it. ``hue_groups`` declines the same chart for
    the same reason, one step further down.

    Parameters
    ----------
    plotter : Any
        The seaborn plotter the wrapped method is bound to.

    Returns
    -------
    dict or None
        RGB to level name, or ``None`` for a chart with no hue grouping to
        read.
    """
    hue_map = getattr(plotter, "_hue_map", None)
    if getattr(hue_map, "map_type", None) != "categorical":
        return None

    lookup = getattr(hue_map, "lookup_table", None) or {}
    if len(lookup) < 2:
        return None

    named: dict = {}
    for level, color in lookup.items():
        rgba = _rgba(color)
        if rgba is None:
            return None
        named[rgba[:3]] = str(level)
    return named if len(named) == len(lookup) else None


def _hue_levels(
    plotter: Any, drawn: list
) -> list[tuple[str, list[list[int]]]] | None:
    """
    One ``(name, members)`` group per hue level present among these points.

    ``members`` holds a list of offsets per collection, positionally paired
    with ``drawn``, which is the shape :data:`POINT_GROUPS` takes: seaborn draws
    a categorical scatter as one collection per category, so a level spans
    every collection that holds a point of it.

    A level the panel does not hold is absent rather than empty -- a faceted
    ``catplot`` puts each level in whichever panels its rows fall in -- and a
    panel holding one level still gets that level named, because knowing
    which one it is is the whole of what was missing.

    Returns ``None`` the moment a point cannot be placed, which leaves the
    caller reading the chart the way it read it before there was a hue to
    find. A point no level claims means the colors are not the grouping, and
    a partly-named chart is worse than an unnamed one.

    Parameters
    ----------
    plotter : Any
        The seaborn plotter the wrapped method is bound to.
    drawn : list of PathCollection
        The collections this call added to one panel, in drawing order.

    Returns
    -------
    list of (str, list of list of int) or None
        The groups in the plotter's own level order, or ``None``.
    """
    named = _hue_colors(plotter)
    if named is None:
        return None

    members: Dict[str, list] = {}
    for part, collection in enumerate(drawn):
        for index, color in enumerate(_point_colors(collection)):
            if color is None:
                return None
            name = named.get(color[:3])
            if name is None:
                return None
            members.setdefault(name, [[] for _ in drawn])[part].append(index)

    if not members:
        return None

    # The plotter's level order, which is the order seaborn's own legend is
    # written in and the order #502 settled a grouped layer's layers on.
    hue_map = getattr(plotter, "_hue_map", None)
    order = [str(level) for level in getattr(hue_map, "levels", None) or []]
    return sorted(
        members.items(),
        key=lambda group: order.index(group[0]) if group[0] in order else len(order),
    )


def _collection_category(
    ax: Axes,
    collection: PathCollection,
    ticks: dict[str, dict[float, str]] | None = None,
) -> str | None:
    """
    The one category a collection's points all sit in, where there is one.

    A strip or swarm drawn without a hue gets a collection per category, and
    every point in it belongs to that category -- so the name is read off the
    points rather than matched by color, which is what makes this different
    from the hue path above. Both axes are asked, because ``x='g', y='v'``
    puts the names on x and ``y='g', x='v'`` puts them on y, and asking about
    one alone was itself the #353 defect.

    The tick lookup is the same pair ``ScatterPlot`` uses for a point's own
    ``xLabel`` -- `_category_tick_labels` is empty on a numeric axis, which is
    what stops a measurement being renamed after whichever tick it fell
    nearest, and `_named_coordinate` rounds, which recovers the name of a
    group a ``dodge`` shifted aside.

    More than one name means the collection is not one category's -- a hue
    level spanning them all -- and it is left unnamed rather than named after
    whichever it drew first.

    Parameters
    ----------
    ax : Axes
        The panel drawn on.
    collection : PathCollection
        The points.
    ticks : dict, optional
        Each axis's tick names, filled in as they are first read and shared
        between the collections of one panel. A strip plot draws one
        collection per category, so reading them afresh for each laid every
        tick out once per category -- quadratic in the categories, and most
        of a 300-category strip plot's drawing time.

    Returns
    -------
    str or None
        The category, or ``None`` when the collection spans several or the
        axes name none.
    """
    if ticks is None:
        ticks = {}
    # An empty collection -- the one a faceted panel gets for a category it
    # holds none of -- comes back shaped (0, 2), measured, so the column
    # below is an empty array rather than an index error, and the set it
    # builds is empty. It falls out at the count check with the rest.
    offsets = np.asarray(collection.get_offsets())

    for axis, column in (("x", 0), ("y", 1)):
        if axis not in ticks:
            ticks[axis] = LineExtractorMixin._category_tick_labels(ax, axis)
        names = {
            LineExtractorMixin._named_coordinate(float(value), ticks[axis])
            for value in offsets[:, column]
        }
        if len(names) != 1:
            continue
        name = names.pop()
        # A numeric axis answers with the coordinate rather than a name --
        # `_named_coordinate` guarantees it, so that a measurement cannot be
        # renamed after whichever tick it fell nearest -- and this is where
        # that answer is declined.
        if isinstance(name, str):
            return name
    return None


def _added(ax: Axes, before: set) -> list:
    """
    The collections this call put on one panel, in drawing order.

    Parameters
    ----------
    ax : Axes
        One panel.
    before : set
        ``id`` of every collection the panel already held.

    Returns
    -------
    list of PathCollection
        Possibly empty, which makes the caller skip the panel.
    """
    return [
        artist
        for artist in ax.collections
        if isinstance(artist, PathCollection) and id(artist) not in before
    ]


def _repeats_the_categories(levels: list[tuple[str, list[list[int]]]]) -> bool:
    """
    Whether each hue level is exactly one category's points.

    Parameters
    ----------
    levels : list of (str, list of list of int)
        What :func:`_hue_levels` answered: per level, its offsets in each
        collection, and seaborn draws one collection per category.

    Returns
    -------
    bool
        ``True`` when every level holds points of one collection only and
        no two levels share a collection.

    Examples
    --------
    >>> _repeats_the_categories([("a", [[0, 1], []]), ("b", [[], [0, 1]])])
    True
    >>> _repeats_the_categories([("u", [[0], [0]]), ("v", [[1], [1]])])
    False
    """
    held: list[int] = []
    for _, members in levels:
        own = [at for at, offsets in enumerate(members) if len(offsets)]
        if len(own) != 1:
            return False
        held.extend(own)
    return len(set(held)) == len(held)


def sns_categorical_points(
    wrapped: Callable, instance: Any, args: Tuple[Any, ...], kwargs: Dict[str, Any]
) -> Any:
    """
    Register the strip and swarm panels seaborn draws, hue and all.

    One registrar for both, and for ``sns.catplot`` with them: ``catplot``
    drives ``_CategoricalPlotter`` directly and imports neither public
    function, so a patch on the functions reaches two of the three ways in
    and a patch here reaches all of them -- the same reason
    ``maidr/patch/barplot.py`` wraps ``plot_bars``.

    The reading has to happen *after* the method rather than under it, and
    that is the defect this fixes (#586). ``plot_strips`` colors its points
    by hue and builds its legend as its last two acts::

        points = ax.scatter(...)
        if "hue" in self.variables:
            points.set_facecolors(self._hue_map(sub_data["hue"]))
        ...
        self._configure_legend(...)

    so the ``Axes.scatter`` patch, which registered these charts until now,
    was asked for the grouping before either existed -- measured, one uniform
    color and no legend at every one of the three calls. It declined both
    times and the chart came out with its hue dropped: identical, point for
    point, to the same call without one.

    Drawing inside the internal context is what moves the decision here. The
    ``Axes.scatter`` calls made under it draw and register nothing, and every
    panel is registered below instead.

    The layers a panel gets:

    - **One for every hue level together**, spanning the categories, each
      point naming its level on ``zGroup`` and the layer carrying the hue
      variable and the legend's order under ``scatterGroups``. That is what
      ``seaborn.scatterplot(hue=...)`` emits for the same frame, and
      maidr.js reads the whole chart and a view per level from it
      (xability/maidr#1938).
    - **A hue level each**, named by the level and carrying the hue variable
      on ``z``, where the levels are the categories over again; see
      :func:`_repeats_the_categories`.
    - **A collection each, unnamed**, for a chart with no hue to read --
      which is one layer per category, exactly what #426 settled these charts
      on and what ``tests/core/plot/test_scatter_own_collection.py`` pins.

    Parameters
    ----------
    wrapped : Callable
        ``_CategoricalPlotter.plot_strips`` or ``.plot_swarms``.
    instance : Any
        The plotter, for its axes and its hue mapping.
    args : tuple
        Positional arguments seaborn passed.
    kwargs : dict
        Keyword arguments seaborn passed.

    Returns
    -------
    Any
        Whatever the wrapped method returned.

    Examples
    --------
    >>> # One layer of eighteen points, each naming its hue level on
    >>> # `zGroup`, categories on `xLabel`.
    >>> sns.stripplot(data=df, x="cat", y="val", hue="hue")

    >>> # Three unnamed layers, one per category, as before.
    >>> sns.swarmplot(data=df, x="cat", y="val")
    """
    if ContextManager.is_internal_context():
        return _draw_quietly(wrapped, args, kwargs)

    # Asked once. The panels a plotter draws into are fixed before it draws
    # -- `plotter.ax` for one axes, the grid's for a faceted call -- so the
    # snapshot and the reading below are of the same list.
    panels = plotter_axes(instance)
    before = {id(artist) for ax in panels for artist in ax.collections}

    with ContextManager.set_internal_context():
        drawn = _draw_quietly(wrapped, args, kwargs)

    for ax in panels:
        added = _added(ax, before)
        if not added:
            continue

        levels = _hue_levels(instance, added)
        if levels is None:
            ticks: dict[str, dict[float, str]] = {}
            for collection in added:
                # Named by the category it holds, which is on its own points.
                # Without it a reader switching layers heard "point plot"
                # three times, on a chart whose layers are the categories --
                # while the same call with a `hue=` that changes nothing
                # about the split named all three (#662).
                category = _collection_category(ax, collection, ticks)
                extra = {GROUP_NAME: category} if category else {}
                FigureManager.create_maidr(
                    ax, PlotType.SCATTER, **{DRAWN_POINTS: collection, **extra}
                )
            continue

        # The plotter's own record of which column the hue came from. A
        # `catplot` panel has no legend to read the variable's name off --
        # the grid builds one at the figure, afterwards -- and neither has a
        # chart drawn `legend=False`.
        label = (getattr(instance, "variables", None) or {}).get("hue")

        # A hue that only repeats the categories -- `hue=` naming the
        # category column, or a wide-form frame, whose columns are both --
        # cuts the chart where the categories already do. Each level is then
        # a layer, as each category is with no hue at all: a second name on
        # every point, saying again which category it is in, is not a
        # grouping to hear.
        if _repeats_the_categories(levels):
            for name, members in levels:
                FigureManager.create_maidr(
                    ax,
                    PlotType.SCATTER,
                    **{
                        DRAWN_POINTS: added,
                        HUE_GROUP: (name, members),
                        GROUP_LABEL: label,
                    },
                )
            continue

        # One layer holding every level, each point naming its own: maidr.js
        # reads the levels from it, an instrument and a view each, with the
        # whole chart first (xability/maidr#1938).
        #
        # The legend it carries is the plotter's whole one, a level this
        # panel holds no point of included. maidr.js gives a level its
        # instrument by its place in that list, so a panel listing only what
        # it holds would play one level on two instruments across a grid.
        held = dict(levels)
        hue_map = getattr(instance, "_hue_map", None)
        order = [str(level) for level in getattr(hue_map, "levels", None) or []]
        levels = [
            (name, held.pop(name, [[] for _ in added])) for name in order
        ] + list(held.items())
        FigureManager.create_maidr(
            ax,
            PlotType.SCATTER,
            **{
                DRAWN_POINTS: added,
                POINT_GROUPS: levels,
                GROUP_LABEL: label,
            },
        )

    return drawn


# The plotter methods `seaborn.stripplot`, `seaborn.swarmplot` and
# `sns.catplot(kind="strip"/"swarm")` all drive. Wrapped by module path rather
# than by importing the private class, matching how `maidr/patch/barplot.py`
# reaches `_CategoricalPlotter`.
@when_seaborn_imported
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    wrapt.wrap_function_wrapper(
        "seaborn.categorical",
        "_CategoricalPlotter.plot_strips",
        sns_categorical_points,
    )
    wrapt.wrap_function_wrapper(
        "seaborn.categorical",
        "_CategoricalPlotter.plot_swarms",
        sns_categorical_points,
    )
