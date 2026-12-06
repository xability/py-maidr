from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from maidr.core.enum.maidr_key import MaidrKey
from maidr.plotly.date_bins import (
    ONE_DAY,
    ONE_MIN,
    date_bin_assignment,
    date_bin_edges,
    instants,
    placed_unread,
)
from maidr.plotly.heatmap import PlotlyHeatmapPlot
from maidr.plotly.histogram import (
    apply_histnorm,
    as_numeric,
    compute_bin_edges,
    is_temporal_sample,
)
from maidr.plotly.plotly_plot import as_list

if TYPE_CHECKING:
    from maidr.plotly.bin_groups import BinGroups

#: What separates a bin's two edges when it is named.
#:
#: A bin's label is its coordinate *range*, not its index or its center: "a
#: count of 4" says nothing without "between -2.2 and -1.1", and the range is
#: what a sighted reader takes off the axis. r-maidr settled the same question
#: the same way for `geom_bin_2d` (xability/r-maidr#136).
_RANGE_SEPARATOR = " – "

#: How many significant figures a bin edge is named to. Plotly's automatic
#: widths are 1/2/5x10ⁿ, so an edge is usually short already; this only keeps
#: an explicit ``size`` of 0.1 from reaching the reader as
#: ``0.30000000000000004``.
_EDGE_FIGURES = 6

#: What the cells hold, said plainly, when the author named no color bar.
#: ``histnorm`` decides the units when it is set -- measured, a ``histfunc``
#: of ``sum`` under ``histnorm="percent"`` still totals 100 -- so it wins over
#: the aggregate, and the aggregate wins over the default count.
_HISTNORM_NAMES = {
    "percent": "Percent",
    "probability": "Probability",
    "density": "Density",
    "probability density": "Probability density",
}
_HISTFUNC_NAMES = {
    "sum": "Sum",
    "avg": "Average",
    "min": "Minimum",
    "max": "Maximum",
}

#: ``histfunc`` values that reduce a second array rather than counting rows.
_AGGREGATING = frozenset(_HISTFUNC_NAMES)

#: Of those, the ones with no answer for a cell nothing landed in. Measured:
#: ``count`` and ``sum`` put a **0** there and plotly paints the cell, while
#: ``avg``/``min``/``max`` put ``NaN`` and plotly leaves it unpainted. So an
#: empty cell is emitted as ``None`` under these three -- there is no number
#: to announce -- and as ``0`` under the other two, which is what the chart
#: shows.
_UNDEFINED_WHEN_EMPTY = frozenset({"avg", "min", "max"})


class PlotlyHistogram2dPlot(PlotlyHeatmapPlot):
    """Extract data from a Plotly ``histogram2d`` trace.

    A two-dimensional histogram **is** a heatmap -- a rectangular grid of
    cells, each carrying a number -- which is why this extends
    :class:`~maidr.plotly.heatmap.PlotlyHeatmapPlot` and why the two share a
    selector: measured in Chromium, a ``histogram2d`` draws a single
    ``<image>`` into its subplot's ``heatmaplayer``, exactly as a
    ``go.Heatmap`` does.

    What differs is where the grid comes from. A heatmap is handed one; a
    ``histogram2d`` carries raw samples and lets plotly bin them in the
    browser, so reading it means binning them here on the same rule. That
    rule is the one py-maidr already matches for a one-dimensional histogram,
    with a single change: plotly bins a 2-D axis more coarsely, dividing by
    ``n**0.25`` rather than ``n**0.4``. Measured against the browser on eight
    axes across four figures, ``0.4`` matched none and ``0.25`` matched all
    eight.

    Sharing the selector shares its numbering: plotly appends one
    ``<g class="hm">`` per image-drawing trace to the subplot's
    ``heatmaplayer`` in declaration order, counting heatmaps and 2-D
    histograms together, so both kinds take their position from
    :func:`~maidr.plotly.candlestick.layer_position` over the same group
    (#647).
    """

    def __init__(
        self,
        trace: dict,
        layout: dict,
        *,
        bin_groups: BinGroups | None = None,
        **kwargs: Any,
    ) -> None:
        """
        Parameters
        ----------
        trace : dict
            A plotly ``histogram2d`` trace dictionary.
        layout : dict
            The figure's layout dictionary.
        bin_groups : BinGroups, optional
            The figure's bin groups. An axis this trace shares a bin group
            along is binned on the grid plotly works out from every member;
            see :mod:`maidr.plotly.bin_groups`.
        **kwargs : Any
            ``layer_position`` and the subplot's axis names, as
            :class:`~maidr.plotly.heatmap.PlotlyHeatmapPlot` takes them.
        """
        self._bin_groups = bin_groups
        super().__init__(trace, layout, **kwargs)

    def _extract_plot_data(self) -> dict:
        """Bin the samples and read the grid as a heatmap's.

        Returns
        -------
        dict
            ``{"points": [[...]], "x": [...], "y": [...]}`` with the rows
            top-first, which is the schema's order and what the core turns
            over again so its own row 0 is the bottom of the drawing.
            Empty when there is nothing to bin, which leaves the figure with
            no layer rather than an empty one (#636).
        """
        grid = _binned_grid(
            self._trace, self._dates(), shared_grid(self._bin_groups, self._trace)
        )
        if grid is None:
            return {}

        counts, x_labels, y_labels = grid

        # The schema's rows run top-first and the core reverses them, so the
        # bottom-first grid built above turns over -- unless the y axis is
        # drawn reversed and already counts from the top (#487). The columns
        # start at the left and turn over only when the x axis does (#489).
        # Both mirror `PlotlyHeatmapPlot`, whose grid this becomes.
        if not self._axis_runs_backwards(self._yaxis_name):
            counts.reverse()
            y_labels = list(reversed(y_labels))
        if self._axis_runs_backwards(self._xaxis_name):
            counts = [list(reversed(row)) for row in counts]
            x_labels = list(reversed(x_labels))

        return {
            MaidrKey.POINTS: counts,
            MaidrKey.X: x_labels,
            MaidrKey.Y: y_labels,
        }

    def _dates(self) -> tuple[bool, bool]:
        """Whether plotly bins the x and the y samples along a date axis."""
        found = []
        for letter, axis_name in (("x", self._xaxis_name), ("y", self._yaxis_name)):
            axis = self._layout.get(axis_name)
            axis_type = axis.get("type") if isinstance(axis, dict) else None
            found.append(is_temporal_sample(self._trace.get(letter), axis_type))
        return found[0], found[1]

    def _extract_axes_data(self) -> dict:
        """Name the third axis for what the cells actually hold.

        The parent emits a ``z`` only when the author titled the color bar,
        which is right for a heatmap: its numbers are the author's and only
        they can say what they are. A ``histogram2d``'s numbers are computed,
        so their name is known here -- and leaving it unsaid would announce
        a grid of bare numbers with no word for what they count.

        The author's color bar title still wins where there is one.
        """
        axes = super()._extract_axes_data()
        axes.setdefault(MaidrKey.Z, self._axis_config(label=cell_name(self._trace)))
        return axes


def cell_name(trace: dict) -> str:
    """What one cell measures: the normalization, the aggregate, or a count.

    Shared with the contour reading of the same binning, whose *levels* are
    the same numbers -- see
    :class:`~maidr.plotly.histogram2dcontour.PlotlyHistogram2dContourPlot`.
    """
    histnorm = trace.get("histnorm")
    if histnorm in _HISTNORM_NAMES:
        return _HISTNORM_NAMES[histnorm]
    if _reduces_values(trace):
        return _HISTFUNC_NAMES[str(trace.get("histfunc"))]
    return "Count"


def is_histogram2d_trace(trace: dict) -> bool:
    """Report whether a trace is a two-dimensional histogram."""
    return trace.get("type") == "histogram2d"


def shared_grid(
    bin_groups: BinGroups | None, trace: dict
) -> tuple[np.ndarray | None, np.ndarray | None]:
    """The x and the y edges a 2-D histogram's bin groups put it on.

    Parameters
    ----------
    bin_groups : BinGroups or None
        The figure's bin groups, if the reader was handed them.
    trace : dict
        One ``histogram2d`` or ``histogram2dcontour`` trace.

    Returns
    -------
    tuple
        Per axis, the shared edges, or None where the trace bins alone.
    """
    if bin_groups is None:
        return None, None
    return bin_groups.shared_edges(trace, "x"), bin_groups.shared_edges(trace, "y")


def _binned_grid(
    trace: dict,
    dates: tuple[bool, bool] = (False, False),
    shared: tuple[np.ndarray | None, np.ndarray | None] = (None, None),
) -> tuple[list[list], list[str], list[str]] | None:
    """Bin a trace's samples and name each bin by the range it covers.

    Parameters
    ----------
    trace : dict
        One ``histogram2d`` trace.
    dates : tuple of bool
        Whether the x and the y samples are on a date axis.
    shared : tuple, optional
        Edges from the trace's bin groups; see :func:`binned_cells`.

    Returns
    -------
    tuple or None
        ``(counts, x_labels, y_labels)`` with ``counts`` **bottom-first**,
        matching plotly's own ``calcdata``. None when there is nothing to
        bin -- see :func:`binned_cells`.
    """
    binned = binned_cells(trace, dates=dates, shared=shared)
    if binned is None:
        return None

    counts, x_edges, y_edges = binned
    return counts, _bin_labels(x_edges, dates[0]), _bin_labels(y_edges, dates[1])


def _bin_labels(edges: np.ndarray, dates: bool) -> list[str]:
    """Name each bin of one axis by the range it covers."""
    if not dates:
        return [_bin_label(edges, index) for index in range(len(edges) - 1)]
    named = _date_edges(edges)
    return [
        f"{named[index]}{_RANGE_SEPARATOR}{named[index + 1]}"
        for index in range(len(edges) - 1)
    ]


def _date_edges(edges: np.ndarray) -> list[str]:
    """Write bin edges of dates as the wall-clock times plotly draws them at.

    ISO dates, ``2024-01-02``, where every edge is a midnight; with the
    hour and minute, ``2024-01-02 06:00``, where one is not; and with the
    seconds, or the milliseconds, where an edge needs them. Every edge of an
    axis is written to the same precision, so a range reads evenly.
    """
    if all(float(edge) % ONE_DAY == 0 for edge in edges):
        unit = "D"
    elif all(float(edge) % ONE_MIN == 0 for edge in edges):
        unit = "m"
    elif all(float(edge) % 1000 == 0 for edge in edges):
        unit = "s"
    else:
        unit = "ms"
    return [
        str(
            np.datetime_as_string(
                np.datetime64(round(float(edge) * 1000), "us"), unit=unit
            )
        ).replace("T", " ")
        for edge in edges
    ]


def binned_cells(
    trace: dict,
    *,
    extended: bool = False,
    dates: tuple[bool, bool] = (False, False),
    shared: tuple[np.ndarray | None, np.ndarray | None] = (None, None),
) -> tuple[list[list], np.ndarray, np.ndarray] | None:
    """Bin a trace's samples into the grid plotly draws.

    Parameters
    ----------
    trace : dict
        One ``histogram2d`` or ``histogram2dcontour`` trace.
    extended : bool, optional
        Whether to add the empty bin plotly puts outside each *automatic*
        edge of a ``histogram2dcontour``, so its curves have somewhere to
        close. See :func:`extended_edges`.
    dates : tuple of bool, optional
        Whether the x and the y samples are on a date axis. Such an axis is
        binned as plotly bins dates (see :mod:`maidr.plotly.date_bins`), on
        the instants it places them at. No grid where a sample holds a date
        plotly places and this does not read, nor for a calendar other than
        the Gregorian one, nor with *extended*, which is not ported for
        dates.
    shared : tuple, optional
        The x and the y edges plotly bins this trace on when it shares a
        bin group with other traces (see :mod:`maidr.plotly.bin_groups`),
        or None for an axis binned on this trace's samples alone. Shared
        edges are used as given: a group's extension for a contour is
        already in them.

    Returns
    -------
    tuple or None
        ``(cells, x_edges, y_edges)`` with ``cells`` **bottom-first**,
        matching plotly's own ``calcdata``. None when there is nothing to
        bin: a trace with no samples draws no grid at all -- measured, its
        ``calcdata`` entry carries no ``z`` -- so there is nothing to read.
    """
    if extended and any(dates):
        return None
    sampled = paired_samples(trace, dates)
    if sampled is None:
        return None
    x, y, values, inside, grid_x, grid_y = sampled
    aggregating = _reduces_values(trace)

    x_edges, y_edges = shared
    if x_edges is None:
        x_edges = (date_bin_edges if dates[0] else compute_bin_edges)(
            grid_x, trace.get("xbins"), trace.get("nbinsx"), is_2d=True
        )
        if extended:
            x_edges = extended_edges(x_edges, trace.get("xbins"))
    if y_edges is None:
        y_edges = (date_bin_edges if dates[1] else compute_bin_edges)(
            grid_y, trace.get("ybins"), trace.get("nbinsy"), is_2d=True
        )
        if extended:
            y_edges = extended_edges(y_edges, trace.get("ybins"))
    if len(x_edges) < 2 or len(y_edges) < 2:
        return None

    columns, rows = len(x_edges) - 1, len(y_edges) - 1
    column_of = (date_bin_assignment if dates[0] else _bin_of)(x, x_edges)
    row_of = (date_bin_assignment if dates[1] else _bin_of)(y, y_edges)
    # A sample outside every bin is dropped rather than clipped into an edge
    # one -- measured on an explicit `xbins` with a value past its `end`.
    placed = inside & (column_of >= 0) & (row_of >= 0)

    histfunc = trace.get("histfunc")
    if aggregating and values is not None:
        cells = _aggregate(
            row_of, column_of, placed, values, rows, columns, str(histfunc)
        )
    else:
        # Plotly falls back to counting when an aggregating `histfunc` has no
        # `z` to reduce -- measured, `histfunc="sum"` without one draws the
        # same grid as the default.
        cells = _count(row_of, column_of, placed, rows, columns)
        histfunc = "count"

    histnorm = trace.get("histnorm")
    cells = _normalized(cells, histnorm, x_edges, y_edges)

    return _as_payload(cells, histfunc, histnorm), x_edges, y_edges


def paired_samples(
    trace: dict, dates: tuple[bool, bool] = (False, False)
) -> (
    tuple[np.ndarray, np.ndarray, np.ndarray | None, np.ndarray, np.ndarray, np.ndarray]
    | None
):
    """Read a 2-D histogram's x, y and z, cut to the samples plotly pairs.

    Parameters
    ----------
    trace : dict
        One ``histogram2d`` or ``histogram2dcontour`` trace.
    dates : tuple of bool, optional
        Whether the x and the y samples are on a date axis.

    Returns
    -------
    tuple or None
        ``(x, y, values, inside, grid_x, grid_y)``: the two samples and the
        ``z`` an aggregating ``histfunc`` reduces, all of one length; the mask
        of the samples that have both coordinates; and the x and y values
        each axis's grid is worked out from, blanks included. None when a
        date is one this does not read, or when no sample has both
        coordinates.
    """
    read = []
    for letter, on_dates in zip(("x", "y"), dates):
        given = as_list(trace.get(letter))
        if not on_dates:
            read.append(as_numeric(given))
            continue
        sample = instants(given)
        calendar = trace.get(f"{letter}calendar")
        if placed_unread(given, sample) or calendar not in (None, "gregorian"):
            return None
        read.append(sample)
    x, y = read

    # A sample is an x, a y, and -- when a `histfunc` reduces them -- a z, so
    # the shortest of those decides how many samples there are. Measured both
    # ways: with `histfunc="avg"` and a `z` two long against four x and y,
    # plotly uses **two** samples and leaves the rest of the grid unpainted;
    # with the default `count`, the same short `z` changes nothing and all
    # four are counted. So `z` shortens the pairing only when it is read.
    #
    # Truncating here rather than at the point of use, which is the mistake
    # `paired_arrays` in `histogram.py` documents for the 1-D path: a late
    # truncation raised out of a rendering path for a figure plotly draws
    # without complaint. Here it was a `ValueError` from numpy broadcasting
    # a mask of four against an array of two, which took the whole figure.
    values = _values(trace)
    aggregating = _reduces_values(trace)

    # The grid is worked out from every x and every y that has a partner in
    # the other array, a blank partner included: measured against plotly's
    # own `xbins`/`ybins` over 120 samples with blanks in either array, an
    # axis is binned from its own values, and its blanks count in the sample
    # size the automatic width divides by (see `compute_bin_edges`). Binned
    # from the pairs with both coordinates, 19 of the 120 grids came out
    # other than plotly's. A `z` an aggregate reads does not shorten it:
    # measured over 60 samples, a short `z` leaves plotly's grid as `x` and
    # `y` alone give it, while it does shorten what is counted, below.
    gridded = min(x.size, y.size)
    grid_x, grid_y = x[:gridded], y[:gridded]

    paired = gridded
    if aggregating and values is not None:
        paired = min(paired, values.size)
        values = values[:paired]
    x, y = x[:paired], y[:paired]
    # A sample missing either coordinate is not on the chart. Measured: one
    # `None` among three x values drops that pair rather than placing it
    # anywhere, so counting it would announce a cell one fuller than drawn.
    #
    # This is also what answers a trace with no samples at all: nothing is
    # usable, so nothing is binned. Said once rather than twice, since an
    # empty array and an array of nothing usable are the same chart -- one
    # plotly draws no grid for, its `calcdata` entry carrying no `z`.
    inside = np.isfinite(x) & np.isfinite(y)
    if not inside.any():
        return None
    return x, y, values, inside, grid_x, grid_y


def extended_edges(edges: np.ndarray, bins: Any) -> np.ndarray:
    """Add the empty bin plotly puts outside each automatic edge.

    A ``histogram2dcontour`` bins its samples like a ``histogram2d`` and then
    widens the grid, so the curves at the outermost level have somewhere to
    close instead of running off the edge. Which edges move is not "the
    automatic ones", though it reads that way at first -- plotly.js decides
    it per side, and this is the line, from the bundle this wheel ships::

        S && (
          l.size || (P.start = tickIncrement(P.start, P.size, true)),
          l.end === void 0 && (P.end = tickIncrement(P.end, P.size, false))
        )

    where ``S`` is "this group holds a ``histogram2dcontour``", ``l`` is what
    the author wrote and ``P`` the automatic spec. So:

    - the **low** edge moves down one bin unless the author gave a ``size``
      -- not unless they gave a ``start``;
    - the **high** edge moves up one bin unless the author gave an ``end``.

    An author's own ``start`` still stands, because it overwrites ``P.start``
    afterwards either way. Measured across nine spellings of ``xbins`` and
    five datasets, all agreeing with those three sentences: with only a
    ``size`` named, the low edge stays and the high edge moves; with only an
    ``end``, the reverse.

    Parameters
    ----------
    edges : numpy.ndarray
        The bin edges as a ``histogram2d`` would draw them.
    bins : Any
        The trace's ``xbins``/``ybins``, or None when it named none.

    Returns
    -------
    numpy.ndarray
        The edges, with a bin added at each side that moves.
    """
    if len(edges) < 2:
        return edges

    named = bins if isinstance(bins, dict) else {}
    size = float(edges[1] - edges[0])
    moves_low = not named.get("size") and named.get("start") is None
    low = [edges[0] - size] if moves_low else []
    high = [edges[-1] + size] if named.get("end") is None else []
    return np.array([*low, *edges, *high], dtype=float)


def _values(trace: dict) -> np.ndarray | None:
    """The ``z`` array an aggregating ``histfunc`` reduces, or None."""
    declared = as_list(trace.get("z"))
    return as_numeric(declared) if declared else None


def _reduces_values(trace: dict) -> bool:
    """Whether this trace's ``histfunc`` has a ``z`` to reduce.

    Asked in two places -- to decide what a cell measures and to decide
    whether ``z`` shortens the sample pairing -- so it is one rule rather
    than two that could drift apart.
    """
    return trace.get("histfunc") in _AGGREGATING and bool(as_list(trace.get("z")))


def _bin_of(values: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """Which bin each value falls in, or ``-1`` for one outside every bin.

    Every bin is half-open, ``[lo, hi)``, **including the last** -- measured
    rather than assumed, because the obliging thing to do is fold a value
    sitting exactly on the final edge into the bin below it, and plotly does
    not: with ``xbins`` running to 4, a sample at 4 is dropped, while one at
    an interior edge of 2 counts in ``[2, 4)`` and one at the opening edge of
    0 counts in ``[0, 2)``. Folding it in would announce a cell one fuller
    than the chart draws.
    """
    with np.errstate(invalid="ignore"):
        index = np.digitize(values, edges) - 1
    return np.where((index < 0) | (index >= len(edges) - 1), -1, index)


def _count(
    row_of: np.ndarray,
    column_of: np.ndarray,
    placed: np.ndarray,
    rows: int,
    columns: int,
) -> list[list[float | None]]:
    """How many samples landed in each cell, bottom row first.

    Counted with ``bincount`` over the flattened cell index rather than a
    Python loop over the samples, so the work scales with the *grid* rather
    than with the sample count -- which is the shape the one-dimensional
    `aggregate_bins` already has, and the one that matters on a scatter of a
    hundred thousand points.
    """
    flat = row_of[placed] * columns + column_of[placed]
    tally = np.bincount(flat.astype(int), minlength=rows * columns)
    return [
        [float(tally[row * columns + column]) for column in range(columns)]
        for row in range(rows)
    ]


def _aggregate(
    row_of: np.ndarray,
    column_of: np.ndarray,
    placed: np.ndarray,
    values: np.ndarray,
    rows: int,
    columns: int,
    histfunc: str,
) -> list[list[float | None]]:
    """Reduce each cell's values the way ``histfunc`` does.

    A value that is not a number is not an observation rather than an
    observation of zero, which is what :func:`~maidr.plotly.histogram.as_numeric`
    turns it into and what is dropped here -- the same reading the
    one-dimensional path settled (#405).
    """
    # `values` arrives the same length as `placed`, paired down by the caller.
    usable = placed & np.isfinite(values)
    gathered: dict[tuple[int, int], list[float]] = {}
    for row, column, value in zip(row_of[usable], column_of[usable], values[usable]):
        gathered.setdefault((int(row), int(column)), []).append(float(value))

    reduce = {
        "sum": sum,
        "avg": lambda held: sum(held) / len(held),
        "min": min,
        "max": max,
    }[histfunc]

    cells: list[list[float | None]] = [[None] * columns for _ in range(rows)]
    for (row, column), held in gathered.items():
        cells[row][column] = float(reduce(held))
    return cells


def _normalized(
    cells: list[list[float | None]],
    histnorm: str | None,
    x_edges: np.ndarray,
    y_edges: np.ndarray,
) -> list[list[float | None]]:
    """Rescale the cells the way ``histnorm`` does.

    Only the numbers. A cell holding ``None`` is one nothing landed in, and
    what plotly shows *there* depends on the ``histnorm`` as well as the
    ``histfunc`` -- so it is left as it is and :func:`_as_payload`, which
    knows both, decides. Splitting it that way keeps the two questions apart:
    what a cell's number becomes, and what a cell with no number becomes.

    The one-dimensional rule with the bin's **area** where it uses the bin's
    width -- measured against the browser for all four forms on a grid of
    unequal x and y widths: ``percent`` and ``probability`` divide by the
    grand total, ``density`` by the cell's area, and ``probability density``
    by both.
    """
    if not histnorm:
        return cells

    rows, columns = len(cells), len(cells[0]) if cells else 0
    widths = np.array(
        [
            [
                (x_edges[column + 1] - x_edges[column])
                * (y_edges[row + 1] - y_edges[row])
                for column in range(columns)
            ]
            for row in range(rows)
        ],
        dtype=float,
    )
    held = np.array(
        [[0.0 if value is None else value for value in row] for row in cells],
        dtype=float,
    )
    scaled = apply_histnorm(held.reshape(-1), widths.reshape(-1), histnorm)
    scaled = scaled.reshape(held.shape)

    return [
        [None if cells[row][column] is None else float(scaled[row][column])
         for column in range(columns)]
        for row in range(rows)
    ]


def _as_payload(
    cells: list[list[float | None]], histfunc: str, histnorm: str | None
) -> list[list[float | None]]:
    """Turn a cell nothing landed in into what plotly shows there.

    ``count`` and ``sum`` paint a zero; ``avg``, ``min`` and ``max`` leave the
    cell unpainted, and there is no number to announce for it.

    **Unless a ``histnorm`` is set, which brings the empty cells back as
    zeros.** Measured across all three of those functions and all four norms:
    ``avg`` alone leaves the cell ``NaN``, and ``avg`` with any ``histnorm``
    puts a **0** there. Rescaling evidently runs over the whole grid and does
    not carry the "no answer" marker through, so the composition is not simply
    one step after the other. The one-dimensional path found exactly this and
    says so in `PlotlyHistogramPlot._extract_plot_data`; the same rule, on a
    grid.
    """
    undefined = histfunc in _UNDEFINED_WHEN_EMPTY and not histnorm
    empty: float | None = None if undefined else 0.0
    return [[empty if value is None else value for value in row] for row in cells]


def _bin_label(edges: np.ndarray, index: int) -> str:
    """Name one bin by the range it covers."""
    return (
        f"{_edge(edges[index])}{_RANGE_SEPARATOR}{_edge(edges[index + 1])}"
    )


def _edge(value: Any) -> str:
    """Write one edge without the floating-point tail an exact width leaves."""
    number = float(value)
    if not math.isfinite(number):
        return str(value)
    rounded = float(f"{number:.{_EDGE_FIGURES}g}")
    return str(int(rounded)) if rounded == int(rounded) else str(rounded)
