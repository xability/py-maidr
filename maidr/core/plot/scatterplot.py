from __future__ import annotations

import bisect
import uuid

import numpy as np
import numpy.ma as ma
from matplotlib.axes import Axes
from matplotlib.collections import Collection, PathCollection
from matplotlib.colors import to_rgba
from numpy.typing import ArrayLike

from maidr.core.enum import MaidrKey, PlotType
from maidr.core.plot import MaidrPlot
from maidr.core.plot.maidr_plot import group_name_of
from maidr.exception import ExtractionError
from maidr.util.artist_label import series_name
from maidr.util.drawn_selector import nth_drawn
from maidr.util.grid_axes import tick_step
from maidr.util.hue_groups import grouped_by_name
from maidr.util.mixin import CollectionExtractorMixin, LineExtractorMixin


#: The keyword a patch hands this layer the collections its own call drew
#: under -- one ``PathCollection``, or a list of them where a layer spans
#: several. Named once and imported at both ends rather than spelled twice:
#: ``kwargs.get`` falls back to sweeping the axes on a mismatch, so a typo
#: would not raise -- it would quietly restore the behavior #426 removed.
#:
#: Lives here rather than beside ``common.drawn_as`` because ``maidr.patch``
#: imports ``maidr.core`` and not the other way about.
DRAWN_POINTS = "_maidr_points"

#: The keyword a patch hands one hue group to this layer under: a
#: ``(name, members)`` pair naming the group and listing, **per collection of**
#: ``DRAWN_POINTS`` **and in the same order**, the offsets that belong to it.
#: One collection is one entry; the list is not flattened, because an offset
#: means nothing without the collection it indexes. Absent for an ungrouped
#: scatter, which is the chart this layer has always read and still reads
#: unchanged.
HUE_GROUP = "_maidr_hue_group"

#: The keyword a patch hands the grouping *variable's* name under, for the
#: charts whose legend cannot be asked for it. Only ever a fallback: the
#: legend's title is read first and wins, because it is what the chart shows.
#:
#: Three charts need it, and all three are ones the legend cannot answer for.
#: ``sns.catplot`` builds its legend at the *figure* after the panels are
#: drawn; ``legend=False`` suppresses it outright; and a ``hue=`` that repeats
#: the ``x`` variable makes seaborn draw one with no title at all. Each still
#: has a grouping, and a group named "x" with nothing saying what "x" is a
#: kind of is half a reading.
GROUP_LABEL = "_maidr_group_label"

#: The keyword a patch hands *every* group of its points to one layer under:
#: ``[(name, members), ...]`` in legend order, each ``members`` the shape
#: :data:`HUE_GROUP` takes -- one collection of offsets per collection of
#: ``DRAWN_POINTS``. The layer then reads every point and names each one's
#: group on the point (``zGroup``), with the legend's order under
#: ``scatterGroups``. maidr.js 5.2 gives such a layer an instrument per group
#: and offers the whole cloud and one view per group from the one layer
#: (xability/maidr#1938), which is what a layer per group could not: there
#: was no whole cloud to return to, and nothing to hear the groups apart by.
POINT_GROUPS = "_maidr_point_groups"

#: The keyword a patch hands a layer its points' third, *numeric* value under,
#: which maidr.js 5.2 sounds as distance. Either ``True`` -- read it off the
#: one collection drawn, see :func:`drawn_depth` -- or a ``(label, values)``
#: pair, one value per offset of that collection, for the charts whose artist
#: holds only what the value was *drawn as*.
POINT_DEPTH = "_maidr_point_depth"

#: How closely two colors must agree to be the same color. Both sides come
#: from the same palette object -- the legend handle is built from the swatch
#: the points were colored with -- so they agree exactly today; the rounding
#: is there so a future round trip through a hex string or a float32 buffer
#: does not silently turn one group into none.
_COLOR_TOLERANCE = 6

#: A point's keys as plain strings, for the points read in bulk.
#:
#: The JSON is the same whichever spelling a dict is keyed by: ``MaidrKey`` is
#: a ``str`` enum, so a member hashes, compares and serializes exactly as its
#: value does. What differs is the garbage collector. An enum member is an
#: object the collector tracks, so a dict holding one as a key is tracked as
#: well, and every point of a large scatter then sat in the heap each full
#: collection walks for the rest of the render. A dict of plain strings and
#: floats is not tracked at all. ``HistPlot`` keys its points the same way.
_X = MaidrKey.X.value
_Y = MaidrKey.Y.value
_Z = MaidrKey.Z.value
_Z_GROUP = MaidrKey.Z_GROUP.value


def drawn_offsets(plot: PathCollection) -> np.ndarray:
    """
    A collection's offsets, ``nan`` where matplotlib draws no marker.

    A masked offset is not drawn -- the collection fills it with ``nan``
    before it paints -- but the number under the mask is still there, and
    finite. ``Axes.scatter`` masks the position of every point whose ``c=``
    or ``s=`` is missing, so ``scatter(x, y, c=[1, nan, 3])`` holds three
    finite positions and draws two markers. Read through the mask, the
    middle point was announced with no marker to outline, and the layer
    held one point more than its selector matched.

    Parameters
    ----------
    plot : PathCollection
        The collection to read.

    Returns
    -------
    ndarray, shape (N, 2)
        The offsets as floats.
    """
    offsets = ma.asarray(plot.get_offsets(), dtype=float)
    return np.asarray(ma.filled(offsets, np.nan), dtype=float).reshape(-1, 2)


def drawn_depth(plot: PathCollection) -> tuple[str, np.ndarray] | None:
    """
    The numeric third value ``Axes.scatter`` drew a collection's points with.

    ``c=`` first: an array of numbers put through a colormap stays on the
    collection as it was given (``get_array``), and its colorbar, where the
    chart has one, names it, or else the title of a legend of its colors.
    Then ``s=``, when the marker areas differ -- a bubble chart -- which are
    the numbers the call was given as well. Both
    are what the *call* was handed, never a rendered paint: a color already
    resolved to RGBA, or a size every point shares, says nothing.

    Read when the schema is built rather than when the call returns, so a
    colorbar or legend added after the points still names them.

    Parameters
    ----------
    plot : PathCollection
        The collection ``Axes.scatter`` returned.

    Returns
    -------
    tuple of (str, ndarray) or None
        What the value is called and one float per offset, ``nan`` where a
        point has none, or ``None`` when the points carry no third value.
    """
    offsets = plot.get_offsets()
    count = 0 if offsets is None else len(offsets)
    if not count:
        return None

    mapped = plot.get_array()
    if mapped is not None and np.size(mapped) == count:
        try:
            values = np.asarray(
                ma.filled(ma.asarray(mapped, dtype=float), np.nan), dtype=float
            ).ravel()
        except (TypeError, ValueError):
            values = None
        if values is not None and np.isfinite(values).any():
            colorbar = getattr(plot, "colorbar", None)
            bar = getattr(colorbar, "ax", None)
            label = ""
            if bar is not None:
                label = bar.get_ylabel() or bar.get_xlabel()
            return label or _color_legend_title(plot, values) or "Color", values

    sizes = np.asarray(ma.filled(ma.asarray(plot.get_sizes(), dtype=float), np.nan))
    sizes = sizes.ravel()
    if len(sizes) == count and count > 1:
        finite = sizes[np.isfinite(sizes)]
        if len(finite) and finite.min() != finite.max():
            return "Size", sizes
    return None


def _rgba(color) -> tuple[float, ...] | None:
    """
    One color as a rounded RGBA tuple, or ``None`` when it is not one.

    Parameters
    ----------
    color : Any
        Anything matplotlib accepts as a color, or anything at all: a
        legend handle's color is whatever the artist was given, and for a
        legend *section header* seaborn gives ``'w'`` on a markerless line.

    Returns
    -------
    tuple of float or None
        The rounded RGBA, or ``None`` when the value names no color.
    """
    try:
        return tuple(np.round(to_rgba(color), _COLOR_TOLERANCE))
    except (ValueError, TypeError):
        return None


def _handle_color(handle) -> tuple[float, ...] | None:
    """
    The color a legend handle draws its swatch in.

    ``seaborn`` builds scatter legend handles as ``Line2D`` markers rather
    than as collections, so the color is on ``get_color``; the marker face
    is asked first for the handle types that carry it there instead.

    Parameters
    ----------
    handle : matplotlib.artist.Artist
        One entry from ``legend.legend_handles``.

    Returns
    -------
    tuple of float or None
        The rounded RGBA, or ``None`` when the handle names no single color.
    """
    for getter in ("get_markerfacecolor", "get_facecolor", "get_color"):
        read = getattr(handle, getter, None)
        if read is None:
            continue
        color = _rgba(read())
        if color is not None:
            return color
    return None


def _named_colors(legend, drawn: set[tuple[float, ...]]) -> dict | None:
    """
    Map each color the legend names to the name it gives it.

    Only colors that are *also* on the points count. That one condition does
    all the discriminating, and it is measured rather than guessed at::

        sns.scatterplot(..., hue='g', style='s')

    gives seven legend entries -- two section headers drawn ``'w'`` with no
    marker, two hue swatches in the palette colors, and three style markers
    all drawn in the neutral ``'.2'``. Only the two hue swatches appear among
    the point colors, so keeping those is exactly the hue split, without this
    having to know anything about how seaborn lays a legend out.

    Parameters
    ----------
    legend : matplotlib.legend.Legend
        The axes' legend.
    drawn : set of tuple
        The distinct colors the points were drawn in.

    Returns
    -------
    dict or None
        Color to name, in legend order, or ``None`` when two names claim one
        color -- a ``style=`` legend does that, and a swatch that means two
        things cannot name the group a point belongs to.
    """
    named: dict[tuple[float, ...], str] = {}
    for handle, text in zip(legend.legend_handles, legend.get_texts()):
        color = _handle_color(handle)
        if color is None or color not in drawn:
            continue
        name = text.get_text()
        if named.get(color, name) != name:
            return None
        named[color] = name
    return named


def _color_legend_title(plot: PathCollection, values: np.ndarray) -> str:
    """
    The title of the legend that says what a collection's colors stand for.

    ``ax.legend(*points.legend_elements(), title="Cluster")`` names the third
    value where there is no colorbar to. A legend of anything else, such as
    the sizes, shares no color with the points and names nothing.

    Parameters
    ----------
    plot : PathCollection
        The collection ``Axes.scatter`` returned.
    values : ndarray
        The numbers its colors were mapped from.

    Returns
    -------
    str
        The title, or an empty string when no legend names the colors.
    """
    legend = plot.axes.get_legend() if plot.axes is not None else None
    if legend is None:
        return ""
    finite = np.unique(values[np.isfinite(values)])
    drawn = {tuple(np.round(rgba, _COLOR_TOLERANCE)) for rgba in plot.to_rgba(finite)}
    return legend.get_title().get_text() if _named_colors(legend, drawn) else ""


def _collections(given) -> list[PathCollection]:
    """
    The collections a patch handed this layer, in the order it drew them.

    Either spelling is read: ``Axes.scatter`` has one collection to give and
    gives it, while a patch whose layer spans several -- a hue group over
    ``seaborn``'s one-collection-per-category strip plot (#586) -- gives the
    list. Everything below works in the list, so a single collection becomes
    a list of one here rather than a second path through the layer.

    Filtered by type rather than trusted, for the reason the one-collection
    form was: ``seaborn.scatterplot`` is patched through the same wrapper and
    returns an ``Axes``, not a collection. An empty answer falls back to
    sweeping the axes, which is right for that call and for that call alone.

    Parameters
    ----------
    given : Any
        Whatever arrived under :data:`DRAWN_POINTS`.

    Returns
    -------
    list of PathCollection
        Possibly empty, which is the caller's signal to sweep instead.
    """
    if isinstance(given, PathCollection):
        return [given]
    if isinstance(given, (list, tuple)):
        return [part for part in given if isinstance(part, PathCollection)]
    return []


def hue_groups(
    ax: Axes, collection: Collection
) -> list[tuple[str, list[int]]] | None:
    """
    The hue groups a scatter was drawn with, or ``None`` when it has none.

    ``seaborn`` draws a hue-grouped scatter as **one** ``PathCollection``
    carrying a color per point, not one collection per group, so the grouping
    survives only in those colors and in the legend that names them. Read
    together they give it back exactly: every point's color is one of the
    legend's swatches, and each swatch carries its group's name.

    Reading those colors off the collection is the whole of what is specific
    to the artist, and :func:`drawn_colors` is the whole of that -- a
    ``so.Dash()`` draws the same grouping as an unfilled ``LineCollection``
    and is read here too (#680). Every reason to decline is
    :func:`groups_from_colors`', which a bar layer reaches from a
    ``BarContainer`` and must be told the same (#599, #617).

    Parameters
    ----------
    ax : Axes
        The axes drawn on, for its legend.
    collection : Collection
        The marks. A ``PathCollection`` of points, or the
        ``LineCollection`` of ticks a dash mark draws.

    Returns
    -------
    list of (str, list of int) or None
        One entry per group in legend order, naming it and listing the
        collection offsets that belong to it, or ``None`` for a scatter that
        is not grouped.
    """
    return groups_from_colors(ax, rgba_rows(drawn_colors(collection)))


def rgba_rows(rows: ArrayLike) -> list[tuple[float, ...] | None]:
    """
    :func:`_rgba` of every row, worked out once per distinct row.

    A grouped chart draws thousands of marks in a handful of colors, and
    :func:`_rgba` goes through ``to_rgba`` -- tens of microseconds a call, and
    uncached for an array -- so converting row by row was nearly the whole
    cost of drawing a 100k-point ``hue=`` scatter. The answer depends on the
    row's values alone, so rows that are the same bytes share it; the strip
    plot's ``_point_colors`` has read its colors this way since it was
    written.

    Bytes rather than values, so ``-0.0`` and ``0.0`` stay two rows and each
    gets exactly the answer it got on its own. A row holding a NaN is read on
    its own as well: a NaN never equals itself, so two such rows were two
    colors, and one shared tuple would make them one.

    Parameters
    ----------
    rows : array-like
        One RGBA row per mark.

    Returns
    -------
    list of (tuple of float or None)
        ``[_rgba(row) for row in rows]``, in the same order.
    """
    rows = np.asarray(rows)
    if (
        rows.ndim != 2
        or len(rows) < 2
        or rows.dtype.kind != "f"
        or not np.isfinite(rows).all()
    ):
        return [_rgba(row) for row in rows]
    rows = np.ascontiguousarray(rows)
    keys = rows.view(np.dtype((np.void, rows.dtype.itemsize * rows.shape[1])))
    _, first, inverse = np.unique(keys.ravel(), return_index=True, return_inverse=True)
    named = [_rgba(rows[index]) for index in first.tolist()]
    return [named[index] for index in np.asarray(inverse).ravel().tolist()]


def drawn_colors(collection: Collection) -> np.ndarray:
    """
    The colors a collection drew its marks in.

    Face colors where the artist has them and edge colors otherwise, which
    is a fact about the artist rather than about the chart -- and so belongs
    beside :func:`hue_groups`, whose whole job is the part that is specific
    to the artist.

    A ``PathCollection``'s markers are filled; a ``LineCollection``'s ticks
    are not. Measured on a color-split ``so.Dash()`` over two levels::

        get_facecolors()   (0, 4)     <- empty
        get_edgecolors()   (40, 4)

    So asking for faces alone read nothing off a chart whose colors were all
    there, one attribute over: the split was declined and the reader was
    handed one anonymous layer of forty ticks (#680).

    Parameters
    ----------
    collection : Collection
        The artist to read.

    Returns
    -------
    ndarray
        One RGBA row per mark, or however many the artist was given.
    """
    faces = np.asarray(collection.get_facecolors())
    if len(faces):
        return faces
    return np.asarray(collection.get_edgecolors())


def groups_from_colors(ax: Axes, colors: list) -> list[tuple[str, list[int]]] | None:
    """
    The groups a legend names among one layer's drawn colors.

    Everything :func:`hue_groups` does after reading a collection's drawn
    colors, which is everything that is not about the artist. A bar layer
    asks the same question of a ``BarContainer``'s patches
    (:func:`maidr.core.plot.barplot.bar_groups`) and must get the same answer,
    including the declines -- three implementations of one rule had begun to
    drift once already (#599), and this is where the second caller arrived.

    Everything here is a reason to decline, and each has a chart behind it:

    - **One color for the whole layer.** A collection reports a single
      color row when every mark shares one, which is what an ungrouped
      scatter and a ``style=``-only scatter both produce; a bar drawn without
      ``color=`` arrives one-long the same way.
    - **No legend.** ``legend=False`` suppresses it, and a manual
      ``ax.scatter(c=[...])`` never had one. The colors are still there but
      nothing names them, and groups called "1" and "2" are not an improvement
      on one cloud.

      Read at registration, which is to say the instant the drawing call
      returns. A legend built afterwards -- ``ax.scatter(c=[...])`` followed
      by ``ax.legend(handles=[...])`` -- does not exist yet and the chart is
      read as one layer, even though the same axes would split if asked a
      line later. seaborn builds its legend inside the call, so its charts
      are unaffected.

    Two more declines are :func:`~maidr.util.hue_groups.grouped_by_name`'s
    rather than this function's, and its docstring carries the charts behind
    them: a point no swatch claims, and fewer than two groups. They live
    there because the rug split reaches the same two from a different artist.

    Parameters
    ----------
    ax : Axes
        The axes drawn on, for its legend.
    colors : list
        One rounded RGBA per drawn thing, in draw order, as :func:`_rgba`
        gives them. A ``None`` among them declines the split.

    Returns
    -------
    list of (str, list of int) or None
        One entry per group in legend order, naming it and listing the
        positions that belong to it, or ``None`` when the layer is not
        grouped.
    """
    if len(colors) < 2 or any(color is None for color in colors):
        return None

    # `legend_of` rather than `ax.get_legend()`, which is what this asked
    # before. The two answer the same question -- which legend names this
    # axes' colors -- and answering it twice, differently, in one module is
    # the drift #599 extracted `legend_names` to end. The wider answer also
    # reads a lone *figure* legend (#561) and a lone shared-axis sibling's
    # (#610), which is where `seaborn.objects` puts the only legend a
    # `so.Plot(color=...)` has.
    #
    # Imported here rather than at module scope because `legend_names` reads
    # `_handle_color` from this module, so the two would import each other.
    from maidr.util.legend_names import legend_of

    legend = legend_of(ax)
    if legend is None:
        return None

    named = _named_colors(legend, set(colors))
    if named is None or len(named) < 2:
        return None

    # `named` was built in legend order, so its values are the order #502
    # settled a grouped layer's layers on. The grouping itself, and the two
    # declines that go with it, are `grouped_by_name`'s -- shared with the rug
    # split, which reaches the same three decisions from a different artist.
    return grouped_by_name(
        [named.get(color) for color in colors], list(named.values())
    )


class ScatterPlot(MaidrPlot, CollectionExtractorMixin, LineExtractorMixin):
    def __init__(self, ax: Axes, **kwargs) -> None:
        super().__init__(ax, PlotType.SCATTER)
        # The collections this layer's own call drew, when the patch could
        # say. Empty falls back to the first collection on the axes, which is
        # the right answer only while a layer *is* one collection.
        #
        # A list rather than one, because a hue group is not always confined
        # to a single collection: seaborn draws a categorical scatter as one
        # collection per *category*, so a group that spans the categories --
        # which is what a hue level is -- spans the collections with them
        # (#586). `Axes.scatter` hands over the one collection it drew and
        # takes the one-entry path through everything below.
        self._own_points = _collections(kwargs.get(DRAWN_POINTS, None))

        # The hue group this layer reads, when the patch found one: one set of
        # offsets per collection, positionally paired with `_own_points`.
        # `None` means the layer reads every point there is, which is what an
        # ungrouped scatter has always done.
        group = kwargs.get(HUE_GROUP, None)
        # `HUE_GROUP` where the patch split one collection between levels and
        # so had to say *which points*; `GROUP_NAME` where the whole layer is
        # one group and only the name is in question. A `regplot` is the
        # second: `lmplot(hue=...)` calls it once per level, so its scatter is
        # that level entire and there is nothing to filter (#612). Opted into
        # here rather than read by `MaidrPlot`; see `GROUP_NAME` for why that
        # is per class, and `render` for the callable form a `FacetGrid`
        # needs.
        self._group_name = group[0] if group else group_name_of(kwargs)
        # And where neither said, the collection's own label -- the name
        # matplotlib's legend shows for it. Two `ax.scatter(label=...)` calls
        # are two layers no hue split or patch names, so without this a
        # reader got two identical unnamed `point` layers for a chart whose
        # legend tells them apart. Read the way the line layer reads a
        # line's: `series_name` answers "" for the `_child0` / `_nolegend_`
        # labels matplotlib made up, so an unlabeled scatter stays unnamed.
        if not self._group_name and len(self._own_points) == 1:
            self._group_name = series_name(self._own_points[0]) or None
        self._group_label = str(kwargs.get(GROUP_LABEL, "") or "")
        self._group_members = [set(members) for members in group[1]] if group else None

        # Every group of the layer's points, when the patch handed them over
        # whole: the legend's order, and for each collection the name of the
        # group each offset belongs to. Unlike `HUE_GROUP` nothing is
        # filtered -- the layer reads every point, and says on each which
        # group it is in.
        groups = kwargs.get(POINT_GROUPS, None)
        self._levels: list[str] | None = None
        self._group_of: list[dict[int, str]] = []
        if groups:
            self._levels = [str(name) for name, _ in groups]
            self._group_of = [{} for _ in self._own_points]
            for name, parts in groups:
                for named, members in zip(self._group_of, parts):
                    named.update(dict.fromkeys(members, str(name)))

        # The points' numeric third value, or how to find it; see
        # `POINT_DEPTH`. Only ever read for a layer of one collection: the
        # values are written against that collection's offsets.
        self._depth_source = kwargs.get(POINT_DEPTH, None)

        # A grouped layer addresses its points through each collection's id,
        # so they need one before the SVG is written. Assigned here rather
        # than relied upon, for the reason `HexbinPlot` and `contour.tag`
        # give: matplotlib stamps a gid at *draw* time, and the schema is
        # built first -- so reading it here would find `None` and the layer
        # would ship with an empty selector list, announcing correctly and
        # highlighting nothing.
        #
        # Every group shares the same collections, so the first layer built
        # names them and the rest find the names already there.
        if self._group_members is not None:
            for collection in self._own_points:
                if collection.get_gid() is None:
                    collection.set_gid(f"maidr-{uuid.uuid4()}")

        # Where each emitted point sits among the drawn ones -- which
        # collection, and which position within it -- filled in by extraction
        # and read by `_get_selector`. `render()` builds `data` before
        # `selectors`, so the order is guaranteed rather than lucky -- and a
        # selector list built from a stale one would highlight the previous
        # group's points, which is the failure nothing announced can see
        # (xability/maidr#814).
        self._drawn_positions: list[tuple[int, int]] = []

    def render(self) -> dict:
        """
        The base schema, plus the name of the group this layer reads.

        ``MaidrLayer.name`` is the field xability/maidr#828 added so that two
        layers of a kind can be told apart -- which is exactly the position a
        split scatter puts a reader in. Without it the chart offers three
        ``point`` layers and no way to know which is which.

        Distinct from ``title``, which every layer of a figure carries and
        which names the *chart*.

        A callable is resolved here rather than at registration, which is what
        an ``lmplot`` needs: ``FacetGrid.add_legend()`` runs after every panel
        is drawn, so the legend that names the colors does not exist when the
        layer registers (#561, #612).
        """
        schema = super().render()
        name = self._group_name() if callable(self._group_name) else self._group_name
        if name:
            schema[MaidrKey.NAME] = name
        if self._levels:
            # The legend, for maidr.js to order the groups' instruments and
            # views by. `label` names the variable the groups are levels of,
            # here rather than on `axes.z` alone because `z` names the
            # measurement when the points carry one of those as well.
            legend: dict = {MaidrKey.LEVELS: list(self._levels)}
            label = self._legend_title() or self._group_label
            if label:
                legend = {MaidrKey.LABEL: label, **legend}
            schema[MaidrKey.SCATTER_GROUPS] = legend
        return schema

    def _depth(self) -> tuple[str, np.ndarray] | None:
        """
        The numeric third value of this layer's points, and what it is called.

        Returns
        -------
        tuple of (str, ndarray) or None
            The label and one float per offset of the layer's one collection,
            or ``None`` when the points have no such value, or the layer
            spans several collections.
        """
        source = self._depth_source
        if source is None or source is False or len(self._own_points) != 1:
            return None
        plot = self._own_points[0]
        if source is True:
            return drawn_depth(plot)

        label, given = source
        try:
            values = np.asarray(given, dtype=float).ravel()
        except (TypeError, ValueError):
            return None
        offsets = plot.get_offsets()
        if offsets is None or len(values) != len(offsets):
            return None
        if not np.isfinite(values).any():
            return None
        return str(label or "Z"), values

    def _get_selector(self) -> str | list[str]:
        """
        Address this layer's points, whether or not it is one group of several.

        An ungrouped scatter keeps the selector it has always had. matplotlib
        writes a uniformly styled collection as one ``<g>`` holding every
        ``<use>``, so one selector matching them all is both correct and in
        document order.

        A hue-grouped one cannot use it: the collections hold every group's
        points, so that selector would light up the whole chart for a layer
        that announces a third of it. Under per-point colors matplotlib
        writes **one ``<g>`` per point** instead -- measured, six points give
        six groups of one ``<use>`` each, and a strip plot's uniformly
        colored dodged collection writes them too, because seaborn colors
        it point by point either way -- so each point has an element of its
        own to name, and the layer names only its own.

        Each position carries the collection it belongs to, so a group that
        spans several addresses each through that collection's own id.

        ``nth-of-type`` rather than ``nth-child``, for the reason
        :class:`~maidr.core.plot.hexbinplot.HexbinPlot` gives: the shared
        marker is written into a ``<defs>`` sibling ahead of the point groups,
        and counting that would shift every point by one.

        Each selector also names the second form matplotlib writes a
        collection in. Its SVG backend only hoists a marker into ``<defs>``
        and places it with ``<use>`` when the marker is reused often enough
        to pay for it (``RendererSVG.draw_path_collection``). A marker that
        varies per point -- seaborn's ``style=`` gives each point its own
        path, ``size=`` and ``Axes.scatter(s=array)`` each point its own
        transform -- is used once, so every point is written as an inline
        ``<path>`` directly under the collection's ``<g>``, with no ``<defs>``
        and no per-point ``<g>``. The ``<use>`` form alone matched nothing
        there: every value announced, nothing outlined. Only one form occurs
        in a given collection, and the optimized form has no ``<path>``
        child (its ``<defs>`` path is a grandchild), so ``path:nth-of-type``
        counts the points and nothing else.

        The inline form is counted among the paths matplotlib drew
        (:func:`~maidr.util.drawn_selector.nth_drawn`). maidr.js resolves one
        layer after another and puts a copy of each point it found straight
        after it, in the same ``<g>``, so the second group's
        ``path:nth-of-type(n)`` counted the first group's copies: measured in
        Chromium on ``scatterplot(hue=, style=)``, four of the second group's
        six points were outlined on the first group's markers. The ``<use>``
        form is left as it is: a ``<use>``'s copy goes inside the point's own
        ``<g>``, so the count of ``<g>`` children never changes.
        """
        if self._group_members is None:
            return ["g[maidr='true'] > g > use, g[maidr='true'] > path"]

        parts = self._own_points or self._swept()
        selectors: list[str] = []
        for part, position in self._drawn_positions:
            gid = parts[part].get_gid() if part < len(parts) else None
            if gid is None:
                return []
            selectors.append(
                f"g[id='{gid}'] > g:nth-of-type({position + 1}) > use, "
                + nth_drawn(f"g[id='{gid}']", position + 1)
            )
        return selectors

    def _extract_axes_data(self) -> dict:
        """Extract axes data as canonical per-axis ``AxisConfig`` objects.

        Always returns per-axis objects with ``label``. When the grid
        navigation preconditions hold (linear scales, uniform ticks, valid
        bounds), ``min``, ``max``, and ``tickStep`` are additionally included
        on both axes. If any precondition fails, those numeric fields are
        omitted on both axes, and maidr.js cuts the grid from the points
        instead; a logarithmic axis carries ``scale: "log"`` for that.
        """
        # Labels (with fallback matching base class behavior).
        x_label = self.ax.get_xlabel()
        if not x_label:
            x_label = self.extract_shared_xlabel(self.ax)
        if not x_label:
            x_label = "X"
        y_label = self.ax.get_ylabel()
        if not y_label:
            y_label = self.extract_shared_ylabel(self.ax)
        if not y_label:
            y_label = "Y"

        # Axis limits.
        x_min, x_max = self.ax.get_xlim()
        y_min, y_max = self.ax.get_ylim()

        # Tick step from major tick intervals.
        x_tick_step = self._compute_tick_step(self.ax.get_xticks())
        y_tick_step = self._compute_tick_step(self.ax.get_yticks())

        # If grid config is invalid, emit bare AxisConfig objects with labels
        # only (no min/max/tickStep). This keeps the canonical per-axis shape.
        # A logarithmic axis says so: maidr.js then cuts the points' range
        # evenly along the axis as drawn, where cells even in value would
        # hold most of the points in the first.
        if not self._is_valid_grid_config(
            x_min, x_max, x_tick_step, y_min, y_max, y_tick_step
        ):
            axes_data = {
                MaidrKey.X: self._axis_config(
                    label=x_label,
                    scale="log" if self.ax.get_xscale() == "log" else None,
                ),
                MaidrKey.Y: self._axis_config(
                    label=y_label,
                    scale="log" if self.ax.get_yscale() == "log" else None,
                ),
            }
        else:
            axes_data = {
                MaidrKey.X: self._axis_config(
                    label=x_label,
                    min=float(x_min),
                    max=float(x_max),
                    tick_step=float(x_tick_step),
                ),
                MaidrKey.Y: self._axis_config(
                    label=y_label,
                    min=float(y_min),
                    max=float(y_max),
                    tick_step=float(y_tick_step),
                ),
            }

        # A grouped layer names the grouping *variable* on z, the way the line
        # and point layers do. The group's own name goes on the layer rather
        # than here: `z` says what the split is by, `name` says which side of
        # it this layer is.
        #
        # The legend's title first, then whatever the patch could name the
        # variable from -- see `GROUP_LABEL` for the three charts that have a
        # grouping and no legend title to read it off.
        #
        # A numeric third value takes `z` before a grouping does: the points
        # then carry the measurement on `z` and the group on `zGroup`, and
        # the grouping variable is named under `scatterGroups` (see
        # `render`).
        depth = self._depth()
        if depth is not None:
            axes_data[MaidrKey.Z] = self._axis_config(label=depth[0])
        elif self._group_members is not None or self._levels:
            z_label = self._legend_title() or self._group_label
            if z_label:
                axes_data[MaidrKey.Z] = self._axis_config(label=z_label)

        return axes_data

    @staticmethod
    def _compute_tick_step(ticks: np.ndarray) -> float | None:
        """Compute tick step from an array of tick positions.

        Delegates to :func:`maidr.util.grid_axes.tick_step`, which is where
        the reading now lives: ``RugPlot`` needs the same answer for the axis
        its ticks stand on, and borrowing this private static across classes
        would couple the two on something that is not a contract. Kept as a
        method so this class's own callers are unchanged.
        """
        return tick_step(ticks)

    def _is_valid_grid_config(
        self,
        x_min: float,
        x_max: float,
        x_tick_step: float | None,
        y_min: float,
        y_max: float,
        y_tick_step: float | None,
    ) -> bool:
        """Validate that all grid navigation parameters are present and sane.

        Checks per the spec:
        - All 6 numeric values present (not None).
        - min < max for both axes.
        - tickStep > 0 for both axes.
        - tickStep <= (max - min) for both axes (at least 1 bin).
        - Both axes use linear scale.
        """
        # Both axes must be linear scale.
        if self.ax.get_xscale() != "linear" or self.ax.get_yscale() != "linear":
            return False

        # All tick steps must be present.
        if x_tick_step is None or y_tick_step is None:
            return False

        # min < max.
        if x_min >= x_max or y_min >= y_max:
            return False

        # tickStep > 0.
        if x_tick_step <= 0 or y_tick_step <= 0:
            return False

        # tickStep <= range (at least 1 bin).
        if x_tick_step > (x_max - x_min) or y_tick_step > (y_max - y_min):
            return False

        return True

    def _swept(self) -> list[PathCollection]:
        """
        The axes' first collection, for a layer whose patch named none.

        A list of one, or an empty list where the axes holds no collection at
        all -- so the callers below read it exactly as they read the ones the
        patch did name.
        """
        found = self.extract_collection(self.ax, PathCollection)
        return [found] if found is not None else []

    def _extract_plot_data(self) -> list[dict]:
        # One pass per collection, in the order the patch drew them, so a
        # group that spans several reads as one series in drawing order. A
        # layer the patch named one collection for -- every scatter before
        # #586 -- makes a single pass and comes out unchanged.
        parts = self._own_points or self._swept()
        if not parts:
            raise ExtractionError(self.type, None)

        members = self._group_members
        if members is None:
            members = [None] * len(parts)

        # Read once for the layer rather than once per collection: a strip
        # plot's hue group spans one collection per category, and on a
        # category axis every read lays every tick out again.
        ticks = (
            self._category_tick_labels(self.ax, "x"),
            self._category_tick_labels(self.ax, "y"),
        )

        depth = self._depth()

        samples: list[dict] = []
        positions: list[tuple[int, int]] = []
        for part, (plot, mine) in enumerate(zip(parts, members)):
            read = self._extract_point_data(plot, mine, ticks)
            if read is None:
                raise ExtractionError(self.type, plot)
            found, drawn = read
            named = self._group_of[part] if part < len(self._group_of) else None
            if depth is not None or named:
                self._describe(found, self._offsets_read(plot, mine), depth, named)
            samples.extend(found)
            positions.extend((part, at) for at in drawn)

        self._drawn_positions = positions
        return samples

    @staticmethod
    def _offsets_read(plot: PathCollection, members: set[int] | None) -> list[int]:
        """
        The offsets :meth:`_extract_point_data` makes a sample of, in order.

        The drawn ones -- both coordinates finite -- that belong to the
        layer's group, which is the one rule both of its readings follow.

        Parameters
        ----------
        plot : PathCollection
            The collection read.
        members : set of int or None
            The offsets of the layer's group, or ``None`` for every offset.

        Returns
        -------
        list of int
            One offset per sample.
        """
        finite = np.isfinite(drawn_offsets(plot)).all(axis=1)
        return [
            at
            for at in np.flatnonzero(finite).tolist()
            if members is None or at in members
        ]

    @staticmethod
    def _describe(
        samples: list[dict],
        offsets: list[int],
        depth: tuple[str, np.ndarray] | None,
        named: dict[int, str] | None,
    ) -> None:
        """
        Put each point's third value and its group on its sample.

        ``z`` is a number or absent, never ``NaN``: a point with no
        measurement is one maidr.js sounds without depth, and a bare ``NaN``
        is not JSON (#427). ``zGroup`` is the legend's name for the group;
        a point no group claims goes without, and maidr.js gives those a
        group of their own.

        Parameters
        ----------
        samples : list of dict
            The samples, changed in place.
        offsets : list of int
            The collection offset each sample was read from.
        depth : tuple of (str, ndarray) or None
            The label and one value per offset of the collection.
        named : dict of int to str or None
            The group of each offset.
        """
        values = depth[1].tolist() if depth is not None else None
        for sample, at in zip(samples, offsets):
            if values is not None and at < len(values):
                value = values[at]
                if value == value and value not in (float("inf"), float("-inf")):
                    sample[_Z] = value
            if named:
                name = named.get(at)
                if name:
                    sample[_Z_GROUP] = name

    def _extract_point_data(
        self,
        plot: PathCollection | None,
        members: set[int] | None,
        ticks: tuple[dict[float, str], dict[float, str]] | None = None,
    ) -> tuple[list[dict], list[int]] | None:
        if plot is None or plot.get_offsets() is None:
            return None

        # Tag the elements for highlighting.
        self._elements.append(plot)

        # Only the points matplotlib actually drew. A marker with a non-finite
        # coordinate is not rendered -- there is nowhere to put it -- so
        # emitting one leaves the layer with more entries than the selector
        # resolves to `<use>` elements, and every point after it is highlighted
        # at its neighbour's marker while the last has none left. That is worse
        # than an absent point: the reader is shown a mark that does not
        # correspond to the value being announced, and nothing says so (#429).
        #
        # It is also what keeps the payload loadable. `json.dumps` writes `NaN`
        # as a bare token, which is legal JavaScript and invalid JSON, and the
        # core parses the SVG's `maidr` attribute with `JSON.parse` -- so one
        # of them stops the chart initializing at all (#427).
        #
        # Unlike a bar, a scatter point has nothing left to announce once its
        # position is gone: a bar keeps its category and reports a missing
        # height, while a marker at no coordinates has neither. Dropping is the
        # whole answer here rather than half of one. A masked entry is not
        # drawn either, whatever number lies under the mask; see
        # `drawn_offsets`.
        if ticks is None:
            ticks = (
                self._category_tick_labels(self.ax, "x"),
                self._category_tick_labels(self.ax, "y"),
            )
        x_ticks, y_ticks = ticks

        # Two indices run here and they are not the same one. `index` is the
        # offset's place in the collection, which is what a hue group's
        # membership list is written in; `position` is its place among the
        # points matplotlib actually *drew*, which is what the SVG is
        # numbered by. Using either for the other's job puts the highlight on
        # a neighbour.
        #
        # No chart that splits makes them differ today, and that is measured
        # rather than assumed: only seaborn produces the per-point colors
        # and the legend a split needs, and seaborn drops non-finite rows
        # before it draws, so its collection holds no gaps for the two to
        # diverge over. `test_seaborn_drops_a_non_finite_row_before_drawing`
        # pins that, and turns red on the release where this arithmetic
        # starts mattering.
        #
        # The tick maps and their sorted slots are the same for every point,
        # so they are read once here rather than once per point: measured on
        # a 100k-point numeric scatter, sorting the two (empty) maps inside
        # the loop was most of the extraction (#715). The finiteness test is
        # one array pass for the same reason, and `drawn_at` is the running
        # count of drawn points up to each offset -- the position the old
        # per-point counter reached -- so an offset's place in the SVG is
        # read off rather than counted up to.
        x_slots = sorted(x_ticks)
        y_slots = sorted(y_ticks)

        offsets = drawn_offsets(plot)
        finite = np.isfinite(offsets).all(axis=1)

        if not x_ticks and not y_ticks:
            read = self._numeric_reading(offsets, finite, members)
            if read is not None:
                return read

        drawn_at = (np.cumsum(finite) - 1).tolist()
        xs = offsets[:, 0].tolist()
        ys = offsets[:, 1].tolist()

        samples: list[dict] = []
        positions: list[int] = []
        for index in np.flatnonzero(finite).tolist():
            if members is not None and index not in members:
                continue
            samples.append(
                self._sample_on(
                    xs[index], ys[index], x_ticks, y_ticks, x_slots, y_slots
                )
            )
            positions.append(drawn_at[index])

        return samples, positions

    @staticmethod
    def _numeric_reading(
        offsets: np.ndarray, finite: np.ndarray, members: set[int] | None
    ) -> tuple[list[dict], list[int]] | None:
        """
        The points on two numeric axes, read in bulk.

        With no slots and no names, :meth:`_sample_on` makes ``{x, y}`` of a
        point exactly as it was drawn, so the drawn points are read off the
        offset columns at once rather than one call per point -- most of a
        large scatter's extraction. Keyed by the plain strings for the
        reason ``_X`` gives. The same points, in the same order, at the same
        drawn positions as the per-point reading below them.

        Parameters
        ----------
        offsets : np.ndarray, shape (N, 2)
            The collection's offsets, as floats.
        finite : np.ndarray, shape (N,)
            Which offsets matplotlib drew.
        members : set of int or None
            The offsets that belong to this layer's group, or ``None`` for
            every offset.

        Returns
        -------
        tuple of (list of dict, list of int) or None
            The samples and each one's place among the drawn points, as
            :meth:`_extract_point_data` returns them.
        """
        index = np.flatnonzero(finite)
        if members is not None:
            index = np.asarray(
                [at for at in index.tolist() if at in members], dtype=np.intp
            )
        drawn = (np.cumsum(finite) - 1)[index].tolist()
        xs = offsets[index, 0].tolist()
        ys = offsets[index, 1].tolist()
        return [{_X: x, _Y: y} for x, y in zip(xs, ys)], drawn

    @classmethod
    def _sample(
        cls,
        x: float,
        y: float,
        x_ticks: dict[float, str],
        y_ticks: dict[float, str],
    ) -> dict:
        """
        One point, positioned on its axis and named after it where it has a name.

        The position and the name are the two halves of the same fix.
        :meth:`_on_axis` stops a rendering artefact being announced as a
        measurement; the name stops the reader being handed a slot index where
        the chart shows a word. Without it a strip plot announced "g is 0"
        against ticks reading ``a``, ``b``, ``c`` (#439).

        The name travels *alongside* the coordinate rather than replacing it,
        because the core sorts on the number, measures distance with it and
        groups columns by it -- ``'a' - 'b'`` is ``NaN``, so a string in ``x``
        would give an unstable sort and a highlight that lands nowhere. That is
        the shape ``ScatterPoint.xLabel`` was added for
        (xability/maidr#927).

        Both axes are asked. A strip plot drawn ``sns.stripplot(df, x='g',
        y='v')`` puts the names on x and ``sns.stripplot(df, y='g', x='v')``
        puts them on y, and asking about x alone was itself the #353 defect.

        Parameters
        ----------
        x, y : float
            The drawn coordinates.
        x_ticks, y_ticks : dict of float to str
            Each axis's tick names, from :meth:`_category_tick_labels`. Empty
            on a numeric axis, which is what keeps a measurement from being
            renamed after whichever tick it falls nearest.

        Returns
        -------
        dict
            The sample, carrying a label only for an axis that has one.
        """
        return cls._sample_on(x, y, x_ticks, y_ticks, sorted(x_ticks), sorted(y_ticks))

    @classmethod
    def _sample_on(
        cls,
        x: float,
        y: float,
        x_ticks: dict[float, str],
        y_ticks: dict[float, str],
        x_slots: list[float],
        y_slots: list[float],
    ) -> dict:
        """
        :meth:`_sample`, given the slots it would otherwise sort itself.

        The one difference is who sorts. A scatter reads thousands of points
        against the same two tick maps, and sorting them afresh for each was
        most of what a large extraction cost (#715); a caller that has the
        slots already hands them in here. :meth:`_sample` stays the
        one-point spelling for the layers that read a handful -- a dash, a
        text label -- so nothing about *what* is announced lives in two
        places.

        Parameters
        ----------
        x, y : float
            The drawn coordinates.
        x_ticks, y_ticks : dict of float to str
            As for :meth:`_sample`.
        x_slots, y_slots : list of float
            ``sorted(x_ticks)`` and ``sorted(y_ticks)``, what
            :meth:`_on_axis` snaps to.

        Returns
        -------
        dict
            The sample, carrying a label only for an axis that has one.
        """
        sample = {
            MaidrKey.X: cls._on_axis(x, x_slots),
            MaidrKey.Y: cls._on_axis(y, y_slots),
        }

        for key, ticks, position in (
            (MaidrKey.X_LABEL, x_ticks, sample[MaidrKey.X]),
            (MaidrKey.Y_LABEL, y_ticks, sample[MaidrKey.Y]),
        ):
            name = ticks.get(position)
            if name:
                sample[key] = name

        return sample

    @staticmethod
    def _on_axis(coordinate: float, slots: list[float]) -> float:
        """
        Where a point sits on its axis, rather than where it was drawn.

        On a category axis the two are not the same. ``sns.stripplot`` scatters
        each point sideways by a random offset so overlapping observations stay
        separable, and ``sns.swarmplot`` runs a packing algorithm to the same
        end. Neither offset is an observation -- both are chosen by the
        renderer, and the jitter is literally random -- but the offset is what
        ``get_offsets`` returns, so it is what was announced. Measured on a
        three-category strip plot::

            {"x": -0.0399..., "y": 0.1257...}
            {"x":  0.0629..., "y": -0.1321...}
            {"x": -0.0739..., "y": 0.6404...}

        against an axis labeled ``g`` whose ticks read ``a``, ``b``, ``c``. A
        reader was given a precise number for a quantity that does not exist,
        where the chart says a name.

        Snapping also restores the chart's shape. ``ScatterTrace`` groups
        points into columns by exact ``x`` equality, so 90 jittered points
        became 90 columns of one point each instead of 3 columns of 30 --
        column navigation stepped through individual observations and never
        through categories.

        This does not put the *name* in the payload: ``ScatterPoint.x`` is
        typed ``number`` in the grammar and the trace subtracts x values to
        sort and to group, so a string there would not survive
        (xability/maidr#927). What it does is stop a rendering artefact being
        reported as a measurement, and put the point on the tick a sighted
        reader sees it against.

        Parameters
        ----------
        coordinate : float
            The drawn coordinate.
        slots : list of float
            Tick coordinates of the category axis, ascending, or empty when
            the axis is numeric.

        Returns
        -------
        float
            The nearest category slot, or the coordinate unchanged on a
            numeric axis -- where the drawn position *is* the value, and
            snapping it would destroy the data.
        """
        if not slots:
            return coordinate

        # `min(slots, key=lambda slot: abs(slot - coordinate))`, found by
        # bisection rather than by measuring every slot: a strip plot over
        # hundreds of categories measured each point against all of them.
        # The distance falls towards the coordinate and rises past it, so
        # the nearest slot is one of the two either side; the walk keeps
        # `min`'s answer when distances tie -- the first such slot.
        right = bisect.bisect_left(slots, coordinate)
        if right == 0:
            return slots[0]
        nearest = right - 1
        best = abs(slots[nearest] - coordinate)
        if right < len(slots) and abs(slots[right] - coordinate) < best:
            return slots[right]
        while nearest > 0 and abs(slots[nearest - 1] - coordinate) == best:
            nearest -= 1
        return slots[nearest]
