from __future__ import annotations

import uuid

import numpy as np
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection

from maidr.core.enum import MaidrKey, PlotType
from maidr.core.plot import MaidrPlot
from maidr.util.grid_axes import bounds_along, one_row_around

#: Key the patch hands this layer the ``LineCollection`` its own call drew
#: under. Named like ``eventplot.DRAWN_EVENTS`` and read the same way: the
#: layer is told which artist it reads rather than sweeping the axes for one,
#: which is the distinction #426 was about.
DRAWN_RUG = "_maidr_rug"

#: Key carrying the name to announce the layer under, when there is one.
RUG_LABEL = "_maidr_rug_label"

#: Key the patch hands one hue group over under: a ``(name, members)`` pair
#: naming the group and listing the segments of :data:`DRAWN_RUG` that belong
#: to it. Absent for an ungrouped rug, which is the chart this layer has
#: always read and still reads unchanged.
#:
#: The split is made in the patch rather than here for the reason
#: :func:`maidr.patch.scatterplot.scatter` gives: a layer *is* one entry in
#: the schema, and seaborn draws a hue-grouped rug as one ``LineCollection``
#: carrying a color per tick, so one artist has to become several layers.
RUG_GROUP = "_maidr_rug_group"

#: Key the patch hands over what :func:`read_rug` made of :data:`DRAWN_RUG`,
#: having read it to decide whether to register the layer at all. Reading
#: segments is the slow half of drawing a large rug, and a hue split built a
#: layer per level that read the same collection again each time.
RUG_READ = "_maidr_rug_read"

#: A tick matplotlib drew, as opposed to the copy maidr.js adds beside it to
#: outline it; see :meth:`RugPlot._get_selector`.
DRAWN_TICK = "path:not([data-maidr-owned])"

#: What the layer's constant axis is called when the chart does not say.
#: A rug's ticks sit in a strip against the frame rather than at a measured
#: height, so the coordinate across the tick names the strip, not a value.
RUG_AXIS_LABEL = "Rug"


def read_rug(collection) -> tuple[list, bool] | None:
    """
    The positions a rug marks, and which axis they lie along.

    A rug tick is a segment held constant on the axis carrying the data and
    stretched across the other, so the *constant* coordinate is the
    observation and the stretch is the tick's height. Measured on seaborn
    0.13.2::

        sns.rugplot(x=[10.251, ...])
        [[10.251, 0.0], [10.251, 0.025]]

    Parameters
    ----------
    collection : LineCollection or None
        The artist the call drew.

    Returns
    -------
    tuple of (list of float, bool) or None
        The positions in draw order, and True when they lie along x. ``None``
        when this is not a rug: a collection whose segments are not all held
        constant on exactly one axis marks no single set of positions, and
        the whole layer is declined rather than part of it read, so a chart
        is never announced as a subset of itself.
    """
    if not isinstance(collection, LineCollection):
        return None

    segments = collection.get_segments()
    if not segments:
        return None

    # Every segment a finite pair of ends, or the whole rug is declined.
    # Checked for shape first and then stacked, so the comparisons below run
    # over arrays rather than tick by tick.
    if any(np.shape(segment) != (2, 2) for segment in segments):
        return None
    ends = np.asarray(segments, dtype=float)
    if not np.all(np.isfinite(ends)):
        return None

    level_x = bool(np.all(ends[:, 0, 0] == ends[:, 1, 0]))
    level_y = bool(np.all(ends[:, 0, 1] == ends[:, 1, 1]))

    # Exactly one, not "x first": a tick of zero height is constant on both
    # and marks nothing, and a sloped segment is constant on neither.
    #
    # The zero-height case is reachable -- `rugplot(height=0)` gives every
    # segment two identical ends, measured as `[[1.0, 0.0], [1.0, 0.0]]` --
    # and is declined along with the rest. A rug whose ticks have no length
    # draws nothing a sighted reader can see either, so announcing its
    # positions would describe a chart that is not on the screen.
    #
    # Compared exactly rather than within a tolerance because matplotlib
    # duplicates the one float for the constant coordinate rather than
    # recomputing it, so the two ends are the same value and not merely a
    # rounding apart.
    if level_x == level_y:
        return None

    axis = 0 if level_x else 1
    return ends[:, 0, axis].tolist(), level_x


class RugPlot(MaidrPlot):
    """
    A seaborn rug plot, read as the observations it marks.

    A rug draws one short tick per observation against the frame, showing
    where the raw data actually fell. Every tick is the same length --
    ``height`` is one number for the whole call -- so the height is decoration
    and only the position is data, the reason
    :class:`~maidr.core.plot.eventplot.EventPlot` gives about an event plot's
    ticks.

    Emitted as ``rug`` rather than as a scatter. Both readings carry the same
    points, ``{x, 0}`` for a rug along x; what differs is what the frontend
    maps pitch to. A scatter pitches ``y``, which across a rug's ticks is the
    constant, so every tick played the bottom note (xability/maidr#1132). The
    rug trace pitches the position on the marked axis, pans with it, and
    renders the observation count per bin as braille.

    Where it differs from an event plot is the coordinate across the tick.
    An event plot's rows sit at ``lineoffsets``, which is a real place on a
    real axis and worth announcing; a rug's ticks sit in a strip against the
    frame at a fraction of the axes height, which is not a measurement of
    anything. So that axis is named :data:`RUG_AXIS_LABEL` rather than left
    carrying the chart's own label -- a rug drawn over a ``kdeplot`` would
    otherwise announce every observation as "Density 0", which is a number
    the chart does not show.

    A rug is routinely drawn *beside* another layer, and it registers its own
    layer there rather than being declined as a duplicate. That is the
    opposite call to the one xability/maidr#1124 made for Vega-Lite text
    overlays, and for a reason: those labels sit **on** the marks they
    duplicate, whereas a rug occupies its own strip and, next to a density
    curve or a histogram, is the only thing in the figure stating where the
    observations actually are. It is named so a reader can tell the two
    apart, which is what xability/maidr#828 added ``name`` for.
    """

    def __init__(self, ax: Axes, **kwargs) -> None:
        super().__init__(ax, PlotType.RUG)

        collection = kwargs.get(DRAWN_RUG, None)
        self._collection = (
            collection if isinstance(collection, LineCollection) else None
        )
        self._label = kwargs.get(RUG_LABEL, None)

        # The hue group this layer reads, when the patch found one. `None`
        # means the layer reads every tick the collection holds, which is
        # what an ungrouped rug has always done.
        group = kwargs.get(RUG_GROUP, None)
        self._group_name = group[0] if group else None
        self._group_members = list(group[1]) if group else None

        # Read once, here, rather than again per render. Two reasons, and
        # the first is correctness: `MaidrPlot.render()` builds the *axes*
        # payload before the data, so an orientation settled in
        # `_extract_plot_data` is still the default when
        # `_extract_axes_data` reads it -- measured, a `rugplot(y=...)` then
        # named the y axis "Rug" and left the observations it carries
        # labeled "X". The second is that `render()` can run more than once
        # for a layer, and the collection cannot change underneath it, so
        # revalidating every segment each time buys nothing.
        read = kwargs.get(RUG_READ, None)
        if read is None:
            read = read_rug(self._collection)
        self._positions, self._along_x = (
            (list(read[0]), read[1]) if read is not None else ([], True)
        )

        # Kept to the group's own ticks, and their places among the drawn
        # ones kept with them: the selector numbers by segment, so a layer
        # that filtered its positions without remembering where they came
        # from would highlight the first N ticks of the rug rather than its
        # own -- the failure nothing announced can see (xability/maidr#814).
        self._drawn = list(range(len(self._positions)))
        if self._group_members is not None:
            members = set(self._group_members)
            kept = [index for index in self._drawn if index in members]
            self._positions = [self._positions[index] for index in kept]
            self._drawn = kept

        # Assigned here rather than relied upon, for the reason `EventPlot`
        # and `HexbinPlot` give: matplotlib stamps a gid at *draw* time and
        # the schema is built first, so reading it later finds `None` and the
        # layer ships announcing correctly and highlighting nothing.
        if self._collection is not None and self._collection.get_gid() is None:
            self._collection.set_gid(f"maidr-{uuid.uuid4()}")

    def render(self) -> dict:
        """
        The base schema, plus its orientation and the name it is announced under.

        ``MaidrLayer.name`` is what xability/maidr#828 added so two layers of
        a kind can be told apart, which is exactly where a reader stands with
        a rug drawn beside a scatter of the same variable.
        """
        schema = super().render()
        # Which axis the observations lie along: the frontend reads a vertical
        # rug's positions off `x` and a horizontal one's off `y`, and ignores
        # the other field.
        schema[MaidrKey.ORIENTATION] = "vert" if self._along_x else "horz"
        name = self._group_name or self._label
        if name:
            schema[MaidrKey.NAME] = name
        return schema

    def _extract_plot_data(self) -> list[dict]:
        """
        The marked observations, as points on the axis they lie along.

        Returns
        -------
        list of dict
            One point per tick, in the order the collection holds them.
        """
        # The coordinate across the tick is the strip the rug occupies, not a
        # height the chart measured, so it is emitted as a constant rather
        # than as the tick's own base -- which is a fraction of the axes and
        # would read as data at whatever scale the other axis happens to use.
        if self._along_x:
            return [
                {MaidrKey.X: position, MaidrKey.Y: 0} for position in self._positions
            ]
        return [{MaidrKey.X: 0, MaidrKey.Y: position} for position in self._positions]

    def _extract_axes_data(self) -> dict:
        """
        Name the axes, calling the strip the ticks sit in what it is.

        The axis carrying the observations keeps the chart's own label. The
        one across the ticks is renamed even when the caller labeled it,
        unlike ``EventPlot``'s "Row" which only fills a blank: a rug over a
        ``kdeplot`` has a real "Density" label on that axis, and every point
        this layer emits sits at 0 rather than at any density.
        """
        axes_data = super()._extract_axes_data()
        along = MaidrKey.X if self._along_x else MaidrKey.Y
        across = MaidrKey.Y if self._along_x else MaidrKey.X
        # Bounds on the marked axis are what the frontend's rug trace reads
        # its pitch range and its braille bins off: `min`/`max` scale the
        # pitch when they cover the data, and `tickStep` sets the bin width,
        # so the braille strip -- the observation count per bin, four
        # observations at 1, 2, 3 and 9 over a 0-10 axis giving `2 1 0 1` --
        # lines up with the ticks the chart draws. Without them the trace
        # falls back to the data's span and `ceil(sqrt(n))` equal bins
        # (xability/maidr#1132, #1264).
        #
        # The strip across the ticks keeps its one-row bounds from when the
        # layer was read as a scatter's grid. The rug trace does not read
        # that axis, so they change nothing it announces.
        bounds = bounds_along(self.ax, self._along_x)
        if bounds is not None:
            low, high, step = bounds
            axes_data[along] = self._axis_config(
                label=axes_data[along].get(MaidrKey.LABEL),
                min=low,
                max=high,
                tick_step=step,
            )
            # One row deep, because that is what a rug is: every entry sits at
            # the same place across the ticks. A finer step buys a second row
            # of zeroes -- measured, `tickStep` 0.5 gives
            # `[[2, 1, 0, 1], [0, 0, 0, 0]]` -- which is a row of the surface
            # spent saying nothing.
            strip_low, strip_high, strip_step = one_row_around(0.0)
            axes_data[across] = self._axis_config(
                label=RUG_AXIS_LABEL,
                min=strip_low,
                max=strip_high,
                tick_step=strip_step,
            )
        else:
            axes_data[across] = self._axis_config(label=RUG_AXIS_LABEL)

        # A grouped layer names the grouping *variable* on z, the way the
        # scatter and line layers do: `z` says what the split is by, `name`
        # says which side of it this layer is.
        #
        # Read off whichever legend named the groups, which is not always
        # this axes' own: the patch names them through `legend_of`, and that
        # falls back to a lone figure-level legend for a panel carrying
        # none. Asking `ax.get_legend()` alone left the layers named `a` and
        # `b` with no `z` on that path -- each saying which side of a
        # grouping it was without the chart ever saying what the grouping
        # was.
        #
        # This called `title_of` directly because `_legend_title` used to
        # ask the axes alone and would have reintroduced exactly that. It no
        # longer does (#672), so the inherited method is the one to use and
        # there is no second call site to keep in step.
        if self._group_members is not None:
            z_label = self._legend_title()
            if z_label:
                axes_data[MaidrKey.Z] = self._axis_config(label=z_label)

        return axes_data

    def _get_selector(self) -> str | list[str]:
        """
        Address each tick by the element matplotlib drew for it.

        One ``<g>`` carrying one ``<path>`` per segment, in draw order, which
        is the order the points were emitted in -- so a tick has an element
        of its own and the two lists line up without numbering either.

        The empty case hands back ``[]`` rather than ``""`` to match
        :meth:`~maidr.core.plot.eventplot.EventPlot._get_selector`, the
        sibling this class is shaped after. Not reachable through the patch,
        which only registers a layer for a collection it has read.
        """
        if self._collection is None or self._collection.get_gid() is None:
            return []

        gid = self._collection.get_gid()
        if self._group_members is None:
            return f"g[id='{gid}'] > path"

        # A grouped layer cannot use the whole-collection selector: the
        # collection holds every group's ticks, so it would light the whole
        # rug up for a layer announcing half of it. Numbered by segment,
        # which is what the `<path>` children are written in.
        #
        # Counted among the paths matplotlib drew, not among every `<path>`.
        # maidr.js outlines a tick with a copy of its `<path>` marked
        # `data-maidr-owned`, placed straight after it in the same `<g>`,
        # and makes those copies layer by layer. A later group's
        # `path:nth-of-type(n)` was then resolved in a `<g>` that already
        # held the earlier group's copies. Measured in Chromium on six ticks
        # over two groups, `rugplot(hue=)` and `displot(hue=, rug=True)`
        # alike: the second group announced 1.2, 8.1 and 9 and outlined the
        # ticks at 2.2, 9 and 3. The first group was right, which is all
        # `tests/browser/test_rug_highlight.py` walked.
        #
        # In the exported SVG, which holds no copy, the two forms name the
        # same element.
        return [
            f"g[id='{gid}'] > :nth-child({index + 1} of {DRAWN_TICK})"
            for index in self._drawn
        ]
