"""Which plotly histograms are binned on one grid, and that grid.

Plotly.js does not bin each histogram trace on its own. Its
``histogram/cross_trace_defaults.js`` puts every ``histogram``,
``histogram2d`` and ``histogram2dcontour`` trace, along each direction it
bins, into a *bin group*, and ``calcAllAutoBins`` works the grid out once from
the samples of every trace in the group together. The groups are, from the
bundle the ``plotly`` wheel ships:

- 1-D histograms on one subplot with one orientation, under any ``barmode``
  but ``overlay``, form one group (keyed by the subplot's axes, with matched
  axes counting as one; by ``alignmentgroup`` under ``barmode="group"``),
  named by the first trace's ``bingroup`` when it has one;
- every other 1-D histogram joins the group its ``bingroup`` names, or is
  alone when it names none;
- a 2-D histogram joins, along x, the group its ``xbingroup`` names, or
  ``bingroup + "__x"``, or is alone; the same along y;
- a trace joins a group only when its axis is of the group's type.

``plotly.express`` names those groups: ``px.histogram`` gives every trace
``bingroup="x"`` and ``px.density_heatmap`` / ``px.density_contour`` give
theirs ``xbingroup="x"`` and ``ybingroup="y"``. So the facets of a faceted
chart, and the colours of ``barmode="overlay"``, are binned on one grid.
Measured in Chromium on ``px.density_heatmap(frame, x, y, facet_col=...)``:
plotly drew facet "a" on two columns 5 wide, ``[[3, 0], [1, 1], [0, 0]]``,
where binning facet "a" alone gave three columns 2 wide.

The group's ``start``, ``end``, ``size`` and ``nbins`` are each the first
value a member names. A trace then has a window of its own on that grid:
where the group's start was named, or the trace names one, its bins start at
the grid line at or below its own start (or its smallest value); where the
group's end was named, or the trace names one, they stop at its own end (or
its largest value). Measured: with ``xbins.start=3.3`` on the second of two
traces, the first is binned from -1.7, five below; with ``xbins.end=4`` on the
first, a value of 6 sitting on a grid line at the top of the second trace is
dropped.

A trace that is ``visible=False`` takes no part -- measured, its ``xbins`` do
not reach the group -- while a ``"legendonly"`` one does: its samples are in
the pool though its bars are not drawn.
"""

from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np

from maidr.plotly.date_bins import date_bin_edges, instants, placed_unread
from maidr.plotly.histogram import (
    as_numeric,
    binned_axis,
    compute_bin_edges,
    is_temporal_sample,
    paired_arrays,
)
from maidr.plotly.histogram2d import extended_edges, paired_samples
from maidr.plotly.plotly_plot import as_list

_logger = logging.getLogger(__name__)

#: The traces plotly bins in groups.
_BINNED_TYPES = ("histogram", "histogram2d", "histogram2dcontour")

#: The two-dimensional ones, which bin along both directions.
_TWO_D = ("histogram2d", "histogram2dcontour")

#: The parts of a ``bins`` spec a group takes from its first member naming
#: each, in plotly's order.
_SPEC_KEYS = ("start", "end", "size")

#: Plotly's ``tickFirst`` widens the range it is handed by this share of a
#: bin before rounding up to the grid.
_TICK_FIRST_SLACK = 1e-4

#: Plotly steps bins while a bin's start is below the end; a start within
#: this share of a bin of the end is taken as on it.
_BIN_COUNT_TOLERANCE = 1e-9


class _Group:
    """One bin group: its members, each a trace and a direction, in order."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.members: list[tuple[dict, str]] = []
        # Whether the group has said why it is not read; each member asks.
        self.warned = False


class BinGroups:
    """The bin groups of one figure, and the edges each member is binned on.

    Parameters
    ----------
    data : list of dict
        Every trace of the figure, hidden ones included, in plotly's order.
    layout : dict
        The figure's layout.
    barmode : str
        The ``barmode`` plotly draws the figure with.
    """

    def __init__(self, data: list[dict], layout: dict, barmode: str) -> None:
        self._layout = layout
        self._groups: dict[str, _Group] = {}
        self._group_of: dict[tuple[int, str], _Group] = {}
        self._edges: dict[tuple[int, str], np.ndarray | None] = {}
        self._match = _match_labels(layout)
        self._build(
            [
                trace
                for trace in data
                if trace.get("type") in _BINNED_TYPES
                and trace.get("visible") is not False
            ],
            barmode,
        )

    def _axis_group(self, axis_id: str) -> str:
        """An axis as plotly's ``getAxisGroup`` names it: its match group's."""
        return self._match.get(axis_id, axis_id)

    def _build(self, traces: list[dict], barmode: str) -> None:
        """Group the traces as ``cross_trace_defaults.js`` does."""
        must_match: dict[str, list[dict]] = {}
        alone: list[dict] = []
        for trace in traces:
            key = ""
            if trace.get("type") == "histogram":
                direction = binned_axis(trace)
                orientation = "v" if direction == "x" else "h"
                if barmode == "group" and trace.get("alignmentgroup"):
                    axis = trace.get(f"{direction}axis") or direction
                    key = self._axis_group(axis) + orientation
                if not key and barmode != "overlay":
                    key = (
                        self._axis_group(trace.get("xaxis") or "x")
                        + self._axis_group(trace.get("yaxis") or "y")
                        + direction
                    )
            if key:
                must_match.setdefault(key, []).append(trace)
            else:
                alone.append(trace)

        for key, matched in must_match.items():
            if len(matched) == 1:
                alone.append(matched[0])
                continue
            name = _name(matched[0].get("bingroup")) or key
            for trace in matched:
                self._join(trace, name, binned_axis(trace))

        for trace in alone:
            named = _name(trace.get("bingroup"))
            if trace.get("type") in _TWO_D:
                for direction in ("x", "y"):
                    own = trace.get(f"{direction}bingroup")
                    if isinstance(own, str):
                        name = own
                    else:
                        name = f"{named}__{direction}" if named else ""
                    self._join(trace, name, direction)
            else:
                self._join(trace, named, binned_axis(trace))

    def _join(self, trace: dict, name: str, direction: str) -> None:
        """Put *trace* in the group *name*, or alone where it cannot join."""
        alone = f"{id(trace)}__{direction}"
        kind = _axis_kind(trace, direction, self._layout)
        group = self._groups.get(name) if name else None
        if group is None or group.kind != kind:
            name = name if name and group is None else alone
            group = self._groups[name] = _Group(kind)
        group.members.append((trace, direction))
        self._group_of[(id(trace), direction)] = group

    def shared_edges(self, trace: dict, direction: str) -> np.ndarray | None:
        """The edges plotly bins *trace* on along *direction*, from its group.

        Parameters
        ----------
        trace : dict
            A histogram-family trace of the figure.
        direction : str
            ``"x"`` or ``"y"``.

        Returns
        -------
        numpy.ndarray or None
            None when the trace is binned on its own samples alone -- it is
            the only member of its group, or its axis is one this does not
            bin jointly (a category or log axis) -- so the reader bins it as
            before. Otherwise its edges, empty when there is no grid to read:
            nothing to bin, or a grid over dates whose members' windows
            differ, which is not ported.
        """
        key = (id(trace), direction)
        if key not in self._edges:
            self._edges[key] = self._member_edges(trace, direction)
        return self._edges[key]

    def _member_edges(self, trace: dict, direction: str) -> np.ndarray | None:
        group = self._group_of.get((id(trace), direction))
        if group is None or len(group.members) < 2:
            return None
        if group.kind not in ("linear", "date"):
            return None
        dates = group.kind == "date"
        nothing = np.array([])

        samples: list[np.ndarray] = []
        own_sample = np.empty(0)
        for member, member_direction in group.members:
            sample = _sample(member, member_direction, self._layout)
            if sample is None:
                return nothing
            samples.append(sample)
            if member is trace and member_direction == direction:
                own_sample = sample
        pooled = np.concatenate(samples)

        spec, nbins = _group_spec(group.members)
        two_d = any(member.get("type") in _TWO_D for member, _ in group.members)
        contour = any(
            member.get("type") == "histogram2dcontour" for member, _ in group.members
        )
        own = _bins(trace, direction)

        if dates:
            # A window of its own on a grid of dates is placed by plotly's
            # date ticks, and where depends on the reader's time zone (see
            # `PlotlyGroupedHistogramPlot._shared_date_edges`). The group is
            # declined whole where any member would have one, as a stack is:
            # its members are drawn on one grid. A contour's extension is not
            # ported for dates either.
            if contour or any(
                key in spec and _bins(member, member_direction).get(key) != spec[key]
                for member, member_direction in group.members
                for key in ("start", "end")
            ):
                if not group.warned:
                    _logger.warning(
                        "maidr: histograms over dates name a bin start on some "
                        "traces only, or an end; plotly bins them by the "
                        "reader's time zone, so they are not read."
                    )
                    group.warned = True
                return nothing
            edges = date_bin_edges(pooled, spec, nbins, is_2d=two_d)
            return edges if edges.size >= 2 else nothing

        edges = compute_bin_edges(pooled, spec, nbins, is_2d=two_d)
        if contour:
            edges = extended_edges(edges, spec)
        if edges.size < 2:
            return nothing
        return _window(edges, spec, own, own_sample)


def _window(edges: np.ndarray, spec: dict, own: dict, sample: np.ndarray) -> np.ndarray:
    """One member's bins on its group's grid, as ``calcAllAutoBins`` cuts them.

    Parameters
    ----------
    edges : numpy.ndarray
        The group's edges.
    spec : dict
        The group's ``start``/``end``/``size``, where a member named them.
    own : dict
        The member's own ``bins``.
    sample : numpy.ndarray
        The member's own sample along the binned direction.

    Returns
    -------
    numpy.ndarray
        The member's edges. A member with no sample has nothing to place
        on them, and is given the group's, so that a stack keeps its slot.
    """
    finite = sample[np.isfinite(sample)]
    if not finite.size:
        return edges
    size = float(edges[1] - edges[0])
    start = float(edges[0])
    end = float(spec["end"]) if "end" in spec else float(edges[-1])

    # Counted in bins from the group's first edge, so an edge two members
    # share is the same number in both.
    first = 0
    if "start" in spec or own.get("start") is not None:
        low = float(own["start"]) if own.get("start") is not None else finite.min()
        if low != start:
            # Plotly's `tickFirst` on a range from `low` one bin wide, then
            # one bin back when that lands above `low`.
            first = math.ceil((low - size * _TICK_FIRST_SLACK - start) / size)
            if start + size * first > low:
                first -= 1

    if "end" in spec or own.get("end") is not None:
        end = float(own["end"]) if own.get("end") is not None else finite.max()

    count = math.ceil((end - (start + size * first)) / size - _BIN_COUNT_TOLERANCE)
    if count <= 0:
        return np.array([])
    # The group's own edges where the window runs over them, so a member
    # with no window of its own is binned on exactly the group's edges.
    steps = np.arange(first, first + count + 1)
    inside = (steps >= 0) & (steps < edges.size)
    return np.where(
        inside, edges[np.clip(steps, 0, edges.size - 1)], start + size * steps
    )


def _bins(trace: dict, direction: str) -> dict:
    """A trace's own ``xbins``/``ybins`` along *direction*, or an empty spec."""
    bins = trace.get(f"{direction}bins")
    return bins if isinstance(bins, dict) else {}


def _group_spec(members: list[tuple[dict, str]]) -> tuple[dict, int | None]:
    """The group's ``bins`` and ``nbins``, each from the first member naming it.

    A ``size`` written at all, even as 0, discards every ``nbins``, as in
    :func:`~maidr.plotly.histogram.compute_bin_edges`; an ``nbins`` of 0 is
    plotly's default and no hint.
    """
    spec: dict[str, Any] = {}
    for key in _SPEC_KEYS:
        for trace, direction in members:
            value = _bins(trace, direction).get(key)
            if value is not None:
                spec[key] = value
                break
    nbins = None
    if "size" not in spec:
        for trace, direction in members:
            if trace.get(f"nbins{direction}") is not None:
                nbins = trace.get(f"nbins{direction}") or None
                break
    return spec, nbins


def _sample(trace: dict, direction: str, layout: dict) -> np.ndarray | None:
    """The values *trace* adds to its group's pool, as its own reader bins them.

    None when a date in it is one this does not read, which would leave out of
    the pool a value plotly bins with.
    """
    dates = _axis_kind(trace, direction, layout) == "date"
    if trace.get("type") in _TWO_D:
        # Both axes are read, each as its own type, since a sample is a pair.
        both = (
            _axis_kind(trace, "x", layout) == "date",
            _axis_kind(trace, "y", layout) == "date",
        )
        sampled = paired_samples(trace, both)
        if sampled is None:
            # Either a date not read or no pair with both coordinates; only
            # the first leaves plotly binning a value that is not pooled here.
            return _unread_or_empty(trace, both)
        return _grid_values(sampled, direction)

    values, _ = paired_arrays(trace, direction)
    if values is None:
        return np.empty(0)
    if not dates:
        return as_numeric(values)
    read = instants(values)
    calendar = trace.get(f"{direction}calendar")
    if placed_unread(values, read) or calendar not in (None, "gregorian"):
        return None
    return read


def _grid_values(sampled: tuple, direction: str) -> np.ndarray:
    """The values one axis of a 2-D trace is binned from, as its reader bins
    them alone: every value with a partner in the other array, blanks
    included."""
    grid_x, grid_y = sampled[4], sampled[5]
    return grid_x if direction == "x" else grid_y


def _unread_or_empty(trace: dict, dates: tuple[bool, bool]) -> np.ndarray | None:
    """None where a 2-D trace holds a date this does not read, else nothing."""
    for letter, on_dates in zip(("x", "y"), dates):
        if not on_dates:
            continue
        given = as_list(trace.get(letter))
        calendar = trace.get(f"{letter}calendar")
        if placed_unread(given, instants(given)) or calendar not in (
            None,
            "gregorian",
        ):
            return None
    return np.empty(0)


def _axis_kind(trace: dict, direction: str, layout: dict) -> str:
    """The type of the axis *trace* bins along: linear, date, or another."""
    axis_id = trace.get(f"{direction}axis") or direction
    axis = layout.get(f"{direction}axis{axis_id[1:]}")
    declared = axis.get("type") if isinstance(axis, dict) else None
    values = trace.get(direction)
    if is_temporal_sample(values, declared):
        return "date"
    if declared not in (None, "-", "linear"):
        return str(declared)
    try:
        np.array(as_list(values), dtype=float)
    except (TypeError, ValueError):
        return "category"
    return "linear"


def _match_labels(layout: dict) -> dict[str, str]:
    """Each axis id that ``matches`` another, mapped to its match group's.

    Plotly keys the bin group of a stack by ``getAxisGroup``, which names
    every axis of one ``matches`` group alike.
    """
    parent: dict[str, str] = {}

    def root(axis_id: str) -> str:
        while parent.get(axis_id, axis_id) != axis_id:
            axis_id = parent[axis_id]
        return axis_id

    for key, axis in layout.items():
        if not isinstance(axis, dict) or not key.startswith(("xaxis", "yaxis")):
            continue
        target = axis.get("matches")
        if not isinstance(target, str) or target[:1] != key[:1]:
            continue
        axis_id = key[0] + key[5:]
        low, high = root(axis_id), root(target)
        if low != high:
            parent[low] = high

    return {
        axis_id: "match:" + root(axis_id) for axis_id in {*parent, *parent.values()}
    }


def _name(value: Any) -> str:
    """A ``bingroup`` as plotly coerces it: a string, or none."""
    return value if isinstance(value, str) else ""
