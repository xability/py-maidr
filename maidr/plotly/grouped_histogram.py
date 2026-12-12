"""Multiple plotly histogram traces that share a subplot, and a bin grid.

Plotly stacks or dodges histogram traces on one axis pair exactly as it does
bar traces, and bins them **jointly**: the grid is computed once from every
trace's values together, and each trace is then binned on it. Reading each
trace on a grid of its own announced bins the chart never draws (#394).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import numpy as np

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType
from maidr.plotly.barnorm import barnorm_scale, stack_shares
from maidr.plotly.date_bins import (
    date_bin_assignment,
    date_bin_edges,
    date_options,
    instants,
    placed_unread,
)
from maidr.plotly.histogram import (
    _UNDEFINED_WHEN_EMPTY,
    _occupied_span,
    aggregate_bins,
    apply_histnorm,
    as_numeric,
    binned_axis,
    compute_bin_edges,
    is_temporal_sample,
    paired_arrays,
)
from maidr.plotly.bin_names import (
    date_edge_names,
    edge_name,
    edge_value,
    range_name,
)
from maidr.plotly.plotly_plot import PlotlyPlot

if TYPE_CHECKING:
    from maidr.plotly.bin_groups import BinGroups

_logger = logging.getLogger(__name__)


def is_histogram_trace(trace: dict) -> bool:
    """Whether *trace* is a histogram."""
    return trace.get("type") == "histogram"


def group_bin_spec(traces: list[dict], binned: str) -> tuple[dict | None, int | None]:
    """The bin spec governing a group, from whichever trace carries one.

    Not "the first trace's spec". Measured: with ``xbins=dict(size=3)`` on the
    *second* of two traces, plotly resolves the first trace's spec to
    ``{start: 0, end: 6}`` and the second's to ``{size: 3}``, and bins **both**
    at width 3 -- output identical to putting the same spec on the first
    trace, and different from the width 2 the pair autobins to.

    Parameters
    ----------
    traces : list[dict]
        The group's histogram traces, in declaration order.
    binned : str
        ``"x"`` or ``"y"``, the axis being binned.

    Returns
    -------
    tuple[dict | None, int | None]
        The ``bins`` dict and the ``nbins`` hint, each from the first trace
        that supplies one.
    """
    bins: dict | None = None
    nbins: int | None = None
    for trace in traces:
        if bins is None:
            bins = trace.get(f"{binned}bins") or None
        if nbins is None:
            nbins = trace.get(f"nbins{binned}")
    return bins, nbins


class PlotlyGroupedHistogramPlot(PlotlyPlot):
    """Histogram traces plotly draws as one stack or one dodged group.

    Emits the same ``list[list[dict]]`` shape as
    :class:`~maidr.plotly.grouped_bar.PlotlyGroupedBarPlot`: one inner list per
    trace, each item carrying ``x`` (the bin's range, ``0 through 2``),
    ``xMin`` and ``xMax`` (its edges), ``z`` (the trace's name) and ``y`` (its
    value); on a horizontal layer the bin is ``y``, ``yMin`` and ``yMax``. The plot type decides how the core reads them, and
    is worked out from ``barmode``/``barnorm`` by
    :meth:`~maidr.plotly.plotly_maidr.PlotlyMaidr._extract_plots`, the same way
    it is for bars.

    Merging also settles the highlight. Left as separate layers, every
    histogram in a subplot emitted the identical selector -- ``.trace.bars
    .point > path`` matches every bar in the panel -- so each layer
    highlighted its neighbours' bars as well as its own. One layer holding
    every series is what that selector actually describes.
    """

    def __init__(
        self,
        traces: list[dict],
        layout: dict,
        plot_type: PlotType,
        layer_positions: list[int] | None = None,
        *,
        bin_groups: BinGroups | None = None,
        **kwargs: str,
    ) -> None:
        # The figure's bin groups. Plotly's group for a stack can be wider
        # than the stack -- the stacks of every facet of a faceted
        # `px.histogram`, and a `"legendonly"` trace -- and then the grid
        # comes from all of it; see `maidr.plotly.bin_groups`.
        self._bin_groups = bin_groups
        # The first trace stands for the group when the base class needs a
        # title or an axis pair, as the grouped bar and multi-box layers do.
        super().__init__(traces[0], layout, plot_type, **kwargs)
        self._traces = traces
        # Each trace's zero-based place among the subplot's `.trace.bars`
        # groups, which bars and histograms share; its own place in the group
        # where not given.
        self._layer_positions = layer_positions or list(range(len(traces)))
        # Which of plotly's bars each cell of the layer is, per trace: its
        # place among the trace's drawn bars, or None where the trace draws
        # none. Set by `_extract_plot_data` where the traces' bars do not all
        # stand at the same bins; None otherwise.
        self._drawn: list[list[int | None]] | None = None
        # Whether `_aligned` padded any trace's row.
        self._padded = False
        self._binned = binned_axis(traces[0])
        # Whether the group has said why it is not read; it is read twice.
        self._warned = False
        # How the bin edges are read as dates, where they are dates. Set by
        # `_extract_plot_data`, which `render` runs before the axes.
        self._date_options: dict | None = None

    @property
    def _horizontal(self) -> bool:
        return self._binned == "y"

    def render(self) -> dict:
        """Add ``orientation`` to the base schema, and match the layout to it.

        The key was declared here all along; the points never followed it.
        `_extract_plot_data` builds every point bin-in-``x`` and count-in-``y``
        -- the vertical arrangement -- whichever way the chart is drawn, so a
        horizontal layer declared ``"horz"`` over a payload that says the
        opposite. The core then read ``point.x`` as the magnitude and pitched
        the *bin's position* instead of its count, which is a number belonging
        to nothing (#482).

        Swapped here rather than in `_extract_plot_data` so that every step
        there is written against the one arrangement. Doing it at the emit
        boundary keeps every internal step
        written against the one arrangement and leaves this the only place
        that knows about the other -- and it takes the swap and the key from
        one ``self._horizontal`` answer, so the two cannot drift apart again.

        `PlotlyHistogramPlot` does the same for a single histogram; a grouped
        one emits ``stacked_bar`` / ``dodged_bar``, so it is in the bar family
        and reads by the same rule.
        """
        schema = super().render()
        schema[MaidrKey.ORIENTATION] = "horz" if self._horizontal else "vert"
        if self._horizontal:
            schema[MaidrKey.DATA] = [
                [self._swapped(point) for point in series]
                for series in schema[MaidrKey.DATA]
            ]
        return schema

    def _extract_axes_data(self) -> dict:
        """The axes, the binned one read as dates where the bins are dates.

        A bar's bin is given as written text and as its edges (see
        :meth:`_named_by_range`). A format the layout gives the binned axis
        is not kept: a release before maidr.js 5.0.0 reads the text, which a
        number format has no number in. Where the bins are dates, the edges
        are epoch milliseconds of the wall-clock time, and the axis is given
        the date format a single histogram's is, read in UTC; a release that
        reads the text leaves it as written, since it is no date.
        """
        axes = super()._extract_axes_data()
        binned = MaidrKey.Y if self._horizontal else MaidrKey.X
        axes[binned].pop(MaidrKey.FORMAT, None)
        if self._date_options is not None:
            axes[binned][MaidrKey.FORMAT] = {
                "type": "date",
                "dateOptions": dict(self._date_options),
            }
        return axes

    @staticmethod
    def _swapped(point: dict) -> dict:
        """One point with its ``x`` and ``y`` exchanged, other fields kept.

        The bin's edges move with it, ``xMin``/``xMax`` to ``yMin``/``yMax``.
        """
        swapped = {
            **point,
            MaidrKey.X.value: point[MaidrKey.Y.value],
            MaidrKey.Y.value: point[MaidrKey.X.value],
        }
        for vertical, horizontal in (
            (MaidrKey.X_MIN.value, MaidrKey.Y_MIN.value),
            (MaidrKey.X_MAX.value, MaidrKey.Y_MAX.value),
        ):
            if vertical in swapped:
                swapped[horizontal] = swapped.pop(vertical)
        return swapped

    def _get_selector(self) -> str | list[list[str | None]]:
        """Address the bars, one selector for all or one per cell.

        One selector is enough where the subplot's bars are these traces'
        alone and every trace draws a bar at every bin of the layer: maidr.js
        pairs the bars with the cells in order. Otherwise the cells are named
        one by one, a ``None`` cell where the trace draws no bar -- the grid
        shape maidr.js reads for a segmented layer, as
        :class:`PlotlyGroupedBarPlot` emits it. Where the traces' bars stand
        at different bins, the cells are padded to the same bins first (see
        :meth:`_aligned`). Where a bar trace shares the subplot, it draws
        into the same ``barlayer``, and the one selector named its bars too:
        measured, the first histogram's first bin was outlined on the bar
        trace's bar beneath it.
        """
        prefix = f"{self._subplot_css_prefix()}.barlayer .trace.bars"
        alone = self._layer_positions == list(range(len(self._traces)))
        if self._drawn is None or (alone and not self._padded):
            return f"{prefix} .point > path"
        return [
            [
                None
                if place is None
                else f"{prefix}:nth-of-type({position + 1}) "
                f".point:nth-of-type({place + 1}) > path"
                for place in row
            ]
            for position, row in zip(self._layer_positions, self._drawn)
        ]

    def _shared_edges(self, samples: list[np.ndarray]) -> np.ndarray | None:
        """One grid, from every trace's values together.

        The union is what makes this joint rather than per-trace: fed the two
        samples of ``px.histogram(frame, x="v", color="h")`` separately the
        existing port returns widths of 0.2 and 1.0, and fed their union it
        returns plotly's own ``size=1, start=-2, end=12``.
        """
        pooled = np.concatenate([s for s in samples if s.size])
        if not pooled.size:
            return None
        bins, nbins = group_bin_spec(self._traces, self._binned)
        edges = compute_bin_edges(pooled, bins, nbins)
        # Fewer than two edges is no grid: a negative width, a window past
        # the data, or a pool of nothing but blanks. The single-trace path
        # reads that as no layer, and so does this, rather than handing an
        # empty grid to the counting and raising out of it (#699).
        return edges if edges.size >= 2 else None

    def _shared_date_edges(self, samples: list[np.ndarray]) -> np.ndarray | None:
        """One grid of dates, from every trace's dates together.

        The same pooling as :meth:`_shared_edges`, on plotly's date binning.
        A blank stays in the pool as ``nan``, as plotly counts it in the
        sample size the width is worked out from.

        No grid where the traces do not all name the same ``start``. Plotly
        then bins the traces that name none from a start of its own, and
        where it puts it depends on the reader's time zone: measured with a
        ``start`` on the first of two traces, the second trace's first bin
        is drawn in America/Chicago and not in Asia/Seoul.
        """
        starts = {
            str((trace.get(f"{self._binned}bins") or {}).get("start"))
            for trace, sample in zip(self._traces, samples)
            if sample.size
        }
        if len(starts) > 1:
            if not self._warned:
                _logger.warning(
                    "maidr: histograms over dates name a bin start on some "
                    "traces only; plotly bins them by the reader's time zone, "
                    "so they are not read."
                )
                self._warned = True
            return None
        pooled = np.concatenate([s for s in samples if s.size] or [np.empty(0)])
        bins, nbins = group_bin_spec(self._traces, self._binned)
        edges = date_bin_edges(pooled, bins, nbins)
        return edges if edges.size >= 2 else None

    def _group_edges(self) -> list[np.ndarray] | None:
        """Each trace's edges from the figure's bin groups, or None.

        None when the reader was handed no bin groups, or when any trace
        bins alone; the stack is then binned on its own traces' samples.
        Each trace has its own window on the one grid, so the edges can
        differ in where they start and stop but not in where they fall.
        """
        if self._bin_groups is None:
            return None
        found = [
            self._bin_groups.shared_edges(trace, self._binned) for trace in self._traces
        ]
        if any(edges is None for edges in found):
            return None
        return [edges for edges in found if edges is not None]

    def over_dates(self) -> bool:
        """
        Whether plotly bins this group along a date axis.

        Such a group is binned as plotly bins dates (see
        :mod:`maidr.plotly.date_bins`), on one grid for every trace. Where
        that cannot be done as plotly does it, the group forms no layer, and
        is not read one trace at a time either: each trace would be binned
        on a grid of its own, where plotly bins them on one.

        Returns
        -------
        bool
            True when any trace's sample is one plotly puts on a date axis.
        """
        axis_name = self._yaxis_name if self._binned == "y" else self._xaxis_name
        axis = self._layout.get(axis_name)
        axis_type = axis.get("type") if isinstance(axis, dict) else None
        return any(
            is_temporal_sample(trace.get(self._binned), axis_type)
            for trace in self._traces
        )

    def _extract_plot_data(self) -> list[list[dict]]:
        dates = self.over_dates()
        samples: list[np.ndarray] = []
        values: list[list | None] = []
        for trace in self._traces:
            sample, other = paired_arrays(trace, self._binned)
            if sample is None:
                samples.append(np.empty(0))
                values.append(None)
                continue
            if dates:
                read = instants(sample)
                # A date this does not read the way plotly does -- a
                # two-digit year, a number, a calendar other than the
                # Gregorian one -- would be left out of a count plotly makes
                # with it. Declining the group as a whole, since every trace
                # of it is binned on the one grid.
                calendar = trace.get(f"{self._binned}calendar")
                if placed_unread(sample, read) or calendar not in (None, "gregorian"):
                    return []
                samples.append(read)
                values.append(other)
                continue
            try:
                samples.append(np.array(sample, dtype=float))
            except (ValueError, TypeError):
                # A categorical group is drawn as a count bar chart rather
                # than binned, and is a different layer shape entirely. The
                # factory handles those one trace at a time; declining here
                # leaves them to it rather than half-describing them.
                return []
            values.append(other)

        grouped = self._group_edges()
        if grouped is not None:
            if any(edges.size < 2 for edges in grouped):
                return []
            edges_of = grouped
            # The layer's bins, which `_aligned` pads every row to: each
            # trace's window lies on the one grid, so together they are it.
            edges = _spanned(grouped)
            if edges is None:
                return []
        else:
            edges = (
                self._shared_date_edges(samples)
                if dates
                else self._shared_edges(samples)
            )
            if edges is None:
                return []
            edges_of = [edges] * len(self._traces)
        assign = date_bin_assignment if dates else _bin_assignment

        histfunc = self._traces[0].get("histfunc") or "count"
        histnorm = self._traces[0].get("histnorm")
        drop_empty = histfunc in _UNDEFINED_WHEN_EMPTY and not histnorm

        # Each point's bin, by its index in the grid, kept beside the points
        # from where the bins are counted: the steps below match bins across
        # the series and name them by it.
        data: list[list[dict]] = []
        bins: list[list[int]] = []
        # Where each edge sits in the layer's grid: a trace binned on a
        # window of its own counts its bins from the window's first edge.
        place_of = {float(edge): place for place, edge in enumerate(edges)}
        for trace, sample, other, own in zip(self._traces, samples, values, edges_of):
            widths = np.diff(own)
            offset = place_of[float(own[0])]
            # Counted off the assignment rather than `np.histogram`, which
            # closes its final bin where the assignment does not: a value on
            # a shared window's `end` was dropped by one path and folded into
            # the last bin by the other. Measured on two traces sharing
            # `xbins=dict(start=0, end=6, size=2)`: plotly draws the top bin
            # holding two.
            assignment = assign(sample, own)
            counts = np.bincount(assignment[assignment >= 0], minlength=len(widths))
            first, last = _occupied_span(counts)
            if first is None:
                # A trace with nothing in the grid still holds a place in the
                # group, so the series' names stay paired with their data.
                data.append([])
                bins.append([])
                continue

            if other is None or histfunc == "count":
                measured, present = counts.astype(float), counts > 0
            else:
                measured, present = aggregate_bins(
                    assignment,
                    as_numeric(other),
                    len(counts),
                    histfunc,
                )

            bar_values = apply_histnorm(measured, widths, histnorm)
            fill = str(trace.get("name", ""))

            series: list[dict] = []
            held: list[int] = []
            for index in range(first, last + 1):
                if drop_empty and not present[index]:
                    continue
                value = float(bar_values[index])
                series.append(
                    {
                        MaidrKey.Z.value: fill,
                        MaidrKey.Y.value: (
                            int(value) if value == int(value) else value
                        ),
                    }
                )
                held.append(index + offset)
            data.append(series)
            bins.append(held)

        data, bins = self._aligned(data, bins, drop_empty)
        data = self._normalized(data, bins)
        if dates:
            self._date_options = date_options(edges)
        return self._named_by_range(data, bins, edges, dates)

    @staticmethod
    def _named_by_range(
        data: list[list[dict]],
        bins: list[list[int]],
        edges: np.ndarray,
        dates: bool,
    ) -> list[list[dict]]:
        """Name each bar's bin by the range it covers, not by its centre.

        A bar counts everything from one edge of its bin to the next, and
        plotly's own hover names it so: ``(0 - 1.9, 2)`` for the first bar
        of a group binned in width 2. Read at its centre it was ``X is 1``,
        one value, with nothing to say how wide the bin is.

        The bin is given two ways (see :mod:`maidr.plotly.bin_names`). Its
        edges, ``xMin`` and ``xMax``, which maidr.js 5.0.0 and later word as
        it words a single histogram's bin, in the reader's language and the
        axis's format. And its range as text in ``x``, for a release before
        that, which has no such fields on a stacked or grouped layer: ``0
        through 2``, or ISO dates, ``2024-01-01 08:00 through 2024-01-01
        09:00``, the edges written as a ``histogram2d``'s are. Not with a
        dash: at a screen reader's default punctuation level ``0 – 2`` is
        often spoken ``0 2``.

        Parameters
        ----------
        data : list of list of dict
            The rows, their points without an ``x`` yet.
        bins : list of list of int
            Each point's bin, by its index in the grid.
        edges : numpy.ndarray
            The layer's bin edges.
        dates : bool
            Whether the edges are dates.

        Returns
        -------
        list of list of dict
            *data*, each point given its ``x``, ``xMin`` and ``xMax``.
        """
        names = date_edge_names(edges) if dates else [edge_name(e) for e in edges]
        values = [edge_value(edge, dates) for edge in edges]
        for series, held in zip(data, bins):
            for point, index in zip(series, held):
                point[MaidrKey.X.value] = range_name(names[index], names[index + 1])
                point[MaidrKey.X_MIN.value] = values[index]
                point[MaidrKey.X_MAX.value] = values[index + 1]
        return data

    def _aligned(
        self, data: list[list[dict]], bins: list[list[int]], drop_empty: bool
    ) -> tuple[list[list[dict]], list[list[int]]]:
        """Give every trace a cell at every bin of the layer.

        Plotly draws each trace's bars from its own first bin with something
        in it to its own last, and none at a bin ``avg``, ``min`` or ``max``
        has no answer for. maidr.js moves between the series of a stack by
        place, not by bin, so where those spans differ, Up from one trace's
        bar read the other trace's bar at another bin, and the stack's total
        added bars of different bins together. Measured in Chromium on two
        traces over bins 1, 3, 5, 7 and 3, 5: Down from the second trace's
        bar at 5 read the first trace's at 3.

        Each trace's row runs over the same bins, from the first bin any
        trace draws to the last. A bin the trace draws no bar at holds 0
        where plotly counts or sums nothing there, and ``None`` -- a gap --
        where its ``histfunc`` has no answer. :attr:`_drawn` records which
        of the trace's bars each cell is, for :meth:`_get_selector`.

        Parameters
        ----------
        data : list of list of dict
            Each trace's drawn bars, in bin order.
        bins : list of list of int
            Each bar's bin, by its index in the grid.
        drop_empty : bool
            Whether an empty bin has no answer under the layer's
            ``histfunc``.

        Returns
        -------
        tuple
            The rows and each cell's bin; both unchanged where every trace
            draws a bar at every bin between the first and the last.
        """
        held = [index for row in bins for index in row]
        if not held:
            self._drawn = None
            return data, bins
        span = list(range(min(held), max(held) + 1))
        self._padded = not all(row == span for row in bins)
        if not self._padded:
            self._drawn = [list(range(len(row))) for row in bins]
            return data, bins

        rows: list[list[dict]] = []
        self._drawn = []
        for trace, series, row in zip(self._traces, data, bins):
            at = {index: place for place, index in enumerate(row)}
            fill = str(trace.get("name", ""))
            cells: list[dict] = []
            for index in span:
                place = at.get(index)
                value = (
                    series[place][MaidrKey.Y.value]
                    if place is not None
                    else (None if drop_empty else 0)
                )
                cells.append({MaidrKey.Z.value: fill, MaidrKey.Y.value: value})
            rows.append(cells)
            self._drawn.append([at.get(index) for index in span])
        return rows, [span for _ in rows]

    def _normalized(
        self, data: list[list[dict]], bins: list[list[int]]
    ) -> list[list[dict]]:
        """Rescale each bin to a common total when ``barnorm`` says to.

        Applied to the bar values rather than the raw counts, so it composes
        with ``histnorm`` in plotly's own order -- ``histnorm`` first, then
        the stack rescaled. Bins are matched by their index in the group's
        one grid.

        The bar path does the same thing through the same helper; see
        :mod:`maidr.plotly.barnorm` for why the two must move together.
        """
        scale = barnorm_scale(self._layout.get("barnorm"))
        if scale is None or self.type != PlotType.NORMALIZED:
            return data

        pairs = [
            [(index, point[MaidrKey.Y.value]) for point, index in zip(series, held)]
            for series, held in zip(data, bins)
        ]
        shares = stack_shares(pairs, self._layout.get("barmode"), scale)
        for series, series_shares in zip(data, shares):
            for point, share in zip(series, series_shares):
                point[MaidrKey.Y.value] = share
        return data


def _spanned(edges_of: list[np.ndarray]) -> np.ndarray | None:
    """The edges of every bin from the first trace's window to the last's.

    Each window is cut from one grid by :mod:`maidr.plotly.bin_groups`, an
    edge two windows share being the same number in both, so the bins of
    the layer are the windows' bins together. None where they leave a gap
    -- a run between two edges that is no trace's bin -- which is not one
    run of bins to pad the rows to. A grid of months is not one width, so
    bins are matched by their edges rather than by a step.
    """
    bins = {
        (float(low), float(high))
        for edges in edges_of
        for low, high in zip(edges[:-1], edges[1:])
    }
    spanned = np.unique(np.concatenate(edges_of))
    if spanned.size < 2:
        return None
    if any(
        (float(low), float(high)) not in bins
        for low, high in zip(spanned[:-1], spanned[1:])
    ):
        return None
    return spanned


def _bin_assignment(arr: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Which bin each observation falls in, or ``-1`` for none.

    The same convention :meth:`PlotlyHistogramPlot._bin_assignment` uses, so a
    grouped layer and a single one cannot disagree about where a value sits.
    """
    from maidr.plotly.histogram import PlotlyHistogramPlot

    return PlotlyHistogramPlot._bin_assignment(arr, edges)
