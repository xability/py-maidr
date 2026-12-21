"""Read a plotly violin trace as the `violin_box` + `violin_kde` layer pair.

A violin is announced as two layers, matching the matplotlib path: the box
summarizes the distribution, and the KDE is the shape the chart actually
draws. Every violin on a subplot shares one pair, however many traces they
came from -- the same grouping the browser-side plotly adapter uses.

Plotly computes the density in the browser, so the curve is not in the Python
figure and has to be recomputed. :mod:`maidr.plotly.violin_stats` ports
plotly's own rules for that and is checked against plotly's `calcdata`; see
its docstring for the measured agreement.
"""

from __future__ import annotations

import logging
from typing import Any, NamedTuple

import numpy as np

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType
from maidr.plotly.box import axis_holds_dates, date_axis_format
from maidr.plotly.date_bins import instants, placed_unread
from maidr.plotly.histogram import as_numeric
from maidr.plotly.plotly_plot import PlotlyPlot, as_list
from maidr.plotly.violin_stats import ViolinStats, violin_stats

#: The trace type this module reads.
VIOLIN_TRACE_TYPE = "violin"

#: What plotly calls a horizontal violin: values along x, categories up y.
_HORIZONTAL = "h"

_logger = logging.getLogger(__name__)

#: Places each point of a violin's density curve on the outline plotly drew,
#: for maidr.js to mark it there. Run in the page by the init script, after
#: plotly has drawn and before the payload is attached.
#:
#: maidr.js marks the point being read on a ``violin_kde`` layer with a
#: circle at the point's ``svg_x``/``svg_y``, beside the element its selector
#: names. A point without them is read and not marked, and a layer none of
#: whose points has them is not outlined at all. Plotly lays the chart out in
#: the browser, so the payload Python writes cannot carry them; they are
#: written here, onto the payload, from the drawn chart.
#:
#: Each point goes where plotly puts the vertex of the outline it drew for
#: that point (``traces/violin/plot.js``, read and measured against
#: plotly.js 3.5.0, the copy plotly 6.7.0 ships): the value mapped onto the
#: value axis, and the violin's centre moved by the density over the
#: violin's scale along the other. A violin drawn on both sides holds each
#: position twice, placed on its right (upper) edge and then its left
#: (lower) one; a half violin holds it once, on its one side.
#:
#: A curve is placed only where it is the one plotly drew for that path: as
#: many points as the density plotly bound to the path, edge for edge, at
#: the same values. Otherwise -- a selector naming another violin, a curve
#: computed other than plotly's -- the curve is left without places, so it
#: is read and not outlined, and the page warns once. So is a curve one of
#: whose points the axes place at no finite pixel: a curve marked at some of
#: its points and not at others is not marked at all.
#:
#: When plotly draws the chart again (``plotly_afterplot``: a responsive
#: figure resized, measured with markers left 170 pixels off the outline),
#: the markers maidr.js made are moved to the points' new places, each found
#: by the place it was put at. A curve that cannot be placed again loses its
#: markers, and the page warns once.
PLACE_VIOLINS_JS = r"""
    function maidrPlaceViolins(svg, schema, gd) {
        var plots = gd && gd._fullLayout && gd._fullLayout._plots;
        if (!plots) return;
        var placed = [];
        var doubtful = false;
        var rows = schema.subplots || [];
        for (var r = 0; r < rows.length; r++) {
            for (var c = 0; c < rows[r].length; c++) {
                var layers = rows[r][c].layers || [];
                for (var l = 0; l < layers.length; l++) {
                    var layer = layers[l];
                    if (layer.type !== 'violin_kde') continue;
                    if (!Array.isArray(layer.selectors)) continue;
                    for (var v = 0; v < layer.selectors.length; v++) {
                        var curve = layer.data[v];
                        var path = svg.querySelector(layer.selectors[v]);
                        if (!curve || !path) continue;
                        var places = maidrViolinPlaces(path, curve, plots);
                        if (!places) {
                            doubtful = true;
                            continue;
                        }
                        maidrWritePlaces(curve, places);
                        placed.push({selector: layer.selectors[v], curve: curve});
                    }
                }
            }
        }
        if (doubtful) {
            console.warn('maidr: a violin\'s density curve does not match the '
                + 'one plotly drew; it is read but not outlined.');
        }
        // One listener for the chart, however often this runs; it moves
        // the curves placed last.
        gd.__maidrViolins = placed;
        if (placed.length && gd.on && !gd.__maidrViolinsWatched) {
            gd.__maidrViolinsWatched = true;
            gd.on('plotly_afterplot', function() {
                maidrReplaceViolins(svg, gd, gd.__maidrViolins);
            });
        }
    }

    function maidrWritePlaces(curve, places) {
        for (var p = 0; p < curve.length; p++) {
            curve[p].svg_x = places[p][0];
            curve[p].svg_y = places[p][1];
        }
    }

    // After plotly draws again -- a responsive figure's resize -- the
    // markers maidr.js made at each point are moved to where the point now
    // is. A marker is found by the place it was put at, and every marker is
    // found before any is moved: a point's new place can be another point's
    // old one, and a marker moved there first would be found again. Points
    // that shared a place (a tip's two edges) move their markers together,
    // where they share the new place too. A curve that can no longer be
    // placed loses its markers, and the page warns once; so do markers at a
    // place shared by points that no longer share one.
    var maidrRedrawWarned = false;
    function maidrReplaceViolins(svg, gd, placed) {
        var plots = gd._fullLayout && gd._fullLayout._plots;
        // The svg's, not only the path's group: the marker shown for the
        // point being read is a copy maidr.js puts elsewhere.
        var markers = Array.prototype.slice.call(
            svg.querySelectorAll('circle[data-maidr-owned]'));
        var at = {};
        for (var m = 0; m < markers.length; m++) {
            var key = Number(markers[m].getAttribute('cx')) + ','
                + Number(markers[m].getAttribute('cy'));
            (at[key] = at[key] || []).push(markers[m]);
        }
        var moves = [];
        var dropped = [];
        var doubtful = false;
        for (var i = 0; i < placed.length; i++) {
            var curve = placed[i].curve;
            var path = svg.querySelector(placed[i].selector);
            var places = path && plots
                ? maidrViolinPlaces(path, curve, plots) : null;
            var to = {};
            for (var p = 0; p < curve.length; p++) {
                var from = curve[p].svg_x + ',' + curve[p].svg_y;
                var next = places ? places[p][0] + ',' + places[p][1] : null;
                to[from] = from in to && to[from] !== next ? undefined : next;
            }
            for (var from in to) {
                var found = at[from] || [];
                if (to[from]) {
                    moves.push([found, to[from].split(',')]);
                } else {
                    dropped = dropped.concat(found);
                    doubtful = true;
                }
            }
            if (places) maidrWritePlaces(curve, places);
        }
        for (var k = 0; k < moves.length; k++) {
            for (var n = 0; n < moves[k][0].length; n++) {
                moves[k][0][n].setAttribute('cx', moves[k][1][0]);
                moves[k][0][n].setAttribute('cy', moves[k][1][1]);
            }
        }
        for (var d = 0; d < dropped.length; d++) {
            if (dropped[d].parentNode) dropped[d].parentNode.removeChild(dropped[d]);
        }
        if (doubtful && !maidrRedrawWarned) {
            maidrRedrawWarned = true;
            console.warn('maidr: a violin was drawn again in a way maidr '
                + 'cannot place; its density curve is read but not outlined.');
        }
    }

    // Where each point of one curve is drawn, or null when the curve is not
    // the one plotly drew for the path. A two-sided violin's curve holds
    // each position twice, its right (upper) edge first; a half violin's
    // once.
    function maidrViolinPlaces(path, curve, plots) {
        var drawn = path.__data__;
        var traces = path.parentNode && path.parentNode.__data__;
        var first = traces && traces[0];
        var trace = first && first.trace;
        var t = first && first.t;
        if (!drawn || !drawn.density || !trace || !t) return null;
        var density = drawn.density;
        var edges = trace.side === 'negative' ? [-1]
            : trace.side === 'positive' ? [1] : [1, -1];
        if (!density.length || density.length * edges.length !== curve.length) {
            return null;
        }
        var span = Math.abs(density[density.length - 1].t - density[0].t);
        for (var i = 0; i < curve.length; i++) {
            var at = density[Math.floor(i / edges.length)].t;
            if (!(Math.abs(Number(curve[i].y) - at) <= 1e-6 * span)) {
                return null;
            }
        }
        var axes = plots[trace.xaxis + trace.yaxis];
        var along = axes && axes[t.posLetter + 'axis'];
        var across = axes && axes[t.valLetter + 'axis'];
        var scale = drawn.posDensityScale / t.bdPos;
        if (!along || !across || !(scale > 0)) return null;
        var centre = along.c2l(drawn.pos + t.bPos, true);
        var upright = t.posLetter === 'x';
        var places = [];
        for (var k = 0; k < curve.length; k++) {
            var point = density[Math.floor(k / edges.length)];
            var sign = edges[k % edges.length];
            var position = along.l2p(centre + sign * point.v / scale);
            var value = across.l2p(across.c2l(point.t, true));
            if (!isFinite(position) || !isFinite(value)) return null;
            places.push(upright ? [position, value] : [value, position]);
        }
        return places;
    }
"""


def is_violin_trace(trace: dict) -> bool:
    """
    Return whether *trace* is a plotly violin.

    Parameters
    ----------
    trace : dict
        A plotly trace dictionary.

    Returns
    -------
    bool
        ``True`` for a ``violin`` trace.
    """
    return trace.get("type") == VIOLIN_TRACE_TYPE


class Violin(NamedTuple):
    """One violin: a labeled sample, with selectors for what plotly drew.

    Attributes
    ----------
    label : str
        What the violin is called -- its category, or the trace name when the
        trace draws only one.
    stats : ViolinStats
        The statistics and density curve for this violin's sample.
    kde_selector : str
        Addresses the violin's outline.
    box_selector : str
        Addresses the inner box. Written whether or not this trace draws one:
        the position holds no ``path.box`` otherwise, so the selector finds
        nothing and leaves the violins that do have one alone.
    mean_selector : str or None
        Addresses the mean line, when the trace draws one. ``None`` otherwise,
        which is what keeps the box layer from offering a section for a mark
        that is not on the chart.
    has_box : bool
        Whether this trace draws the inner box. Decides whether the layer
        emits selectors at all -- a layer of violins that drew no boxes has
        nothing to highlight.
    """

    label: str
    stats: ViolinStats
    kde_selector: str
    box_selector: str
    mean_selector: str | None
    has_box: bool
    edges: int = 2


def _grouped(labels: list, values: list) -> list[tuple[str, np.ndarray]]:
    """Split *values* by *labels*, keeping first-appearance order.

    Plotly's default ``categoryorder`` is ``"trace"`` -- categories are drawn
    in the order they first appear rather than sorted -- so grouping any other
    way would pair a violin's numbers with a neighbour's name.
    """
    order: list[str] = []
    buckets: dict[str, list[float]] = {}
    for label, value in zip(labels, values):
        key = str(label)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(value)
    return [(key, np.asarray(buckets[key], dtype=float)) for key in order]


def violins_on_dates(
    traces: list[dict],
    layout: dict,
    axis_names: tuple,
    axis_traces: list[dict] | None = None,
) -> bool:
    """
    Whether plotly reads the violins' samples on a date axis.

    Parameters
    ----------
    traces : list of dict
        The subplot's violin traces.
    layout : dict
        The figure's layout.
    axis_names : tuple
        The layout keys of the subplot's x and y axes.
    axis_traces : list of dict, optional
        Every drawn trace on the subplot, in the figure's order, which plotly
        types an axis from; the violin traces where not given.

    Returns
    -------
    bool
        True when the value axis is a date axis to plotly: declared one, or
        left to plotly and given dates by the first trace with values on it
        (see :func:`~maidr.plotly.histogram.is_temporal_sample`).
    """
    horizontal = traces[0].get("orientation") == _HORIZONTAL
    axis = layout.get(axis_names[0] if horizontal else axis_names[1])
    letter = "x" if horizontal else "y"
    return axis_holds_dates(axis, letter, axis_traces or traces)


def _values(trace: dict) -> list:
    """The trace's samples as it holds them, from its value axis."""
    horizontal = trace.get("orientation") == _HORIZONTAL
    return as_list(trace.get("x" if horizontal else "y"))


def _samples(trace: dict, dates: bool = False) -> list[tuple[str, np.ndarray]]:
    """Return this trace's violins as ``(label, values)`` pairs.

    A violin trace holds several violins when its categories come from an
    array on the position axis, and one otherwise. A sample is a number, or
    on a date axis the instant plotly places a date at (see
    :func:`~maidr.plotly.date_bins.instants`); what plotly reads as neither
    is ``nan``, which the statistics leave out as plotly does.
    """
    horizontal = trace.get("orientation") == _HORIZONTAL
    raw = _values(trace)
    values = list(instants(raw) if dates else as_numeric(raw))
    positions = as_list(trace.get("y" if horizontal else "x"))

    if positions and len(positions) == len(values):
        return _grouped(positions, values)

    # One violin for the whole trace. Named after the trace, which is what
    # plotly writes on the category axis in that case.
    name = trace.get("name")
    label = str(name) if name is not None else ""
    return [(label, np.asarray(values, dtype=float))]


def _span(trace: dict) -> list:
    """The trace's ``span`` as it holds it, two entries, or none."""
    span = trace.get("span")
    if not isinstance(span, (list, tuple)) or len(span) != 2:
        return []
    return list(span)


def _density_options(trace: dict, dates: bool) -> dict[str, Any]:
    """How plotly is told to compute the trace's density, for `violin_stats`.

    The trace's ``bandwidth``, ``spanmode`` and ``span``, as plotly.js reads
    them. Read without them, the curve was one plotly did not draw: other
    positions, other densities, and the page left it unmarked (#1035). A
    ``span`` end is read on the value axis, as a date where the samples are
    dates; an end that is neither is ``nan``, which plotly replaces with
    the soft end.
    """
    span = _span(trace)
    read = None
    if span:
        ends = instants(span) if dates else as_numeric(span)
        read = (float(ends[0]), float(ends[1]))
    bandwidth = trace.get("bandwidth")
    try:
        bandwidth = None if bandwidth is None else float(bandwidth)
    except (TypeError, ValueError):
        bandwidth = None
    spanmode = trace.get("spanmode")
    return {
        "bandwidth": bandwidth,
        "spanmode": spanmode if spanmode in ("soft", "hard", "manual") else None,
        "span": read,
    }


def collect_violins(
    traces: list[dict], prefix: str, dates: bool = False
) -> list[Violin]:
    """
    Flatten a subplot's violin traces into one entry per drawn violin.

    Parameters
    ----------
    traces : list of dict
        The subplot's *drawn* violin traces, in declaration order. A hidden
        trace gets no group in the layer, so passing one would both describe a
        shape the reader cannot see and move everyone else's group index.
    prefix : str
        The CSS prefix scoping selectors to this subplot.
    dates : bool
        Whether the samples are on a date axis, from
        :func:`violins_on_dates`.

    Returns
    -------
    list of Violin
        One entry per violin that has a curve. A sample plotly draws nothing
        for is skipped. None at all, with a warning, where a sample holds a
        date plotly places and this does not read (a two-digit year, a
        number): every violin's place among the drawn ones would be in doubt.
    """
    violins: list[Violin] = []
    if dates and any(
        placed_unread(_values(trace), instants(_values(trace)))
        or placed_unread(_span(trace), instants(_span(trace)))
        for trace in traces
    ):
        _logger.warning(
            "maidr: a violin holds a date maidr cannot place as plotly does; "
            "the violins on its axes are not read."
        )
        return []

    # Plotly drops the group of a trace it drew nothing for, so only traces
    # that render advance the `nth-child` index. Counting every trace instead
    # would slide each later trace's selectors onto its neighbour's group.
    rendered = 0

    for trace in traces:
        samples = _samples(trace, dates)
        density = _density_options(trace, dates)
        computed = [
            (label, violin_stats(values, **density)) for label, values in samples
        ]
        if not any(stats is not None for _, stats in computed):
            continue

        rendered += 1
        group = f"{prefix}.violinlayer > g:nth-child({rendered})"
        has_box = bool((trace.get("box") or {}).get("visible"))
        has_mean = bool((trace.get("meanline") or {}).get("visible"))

        # Plotly draws the mean inside the box as `path.mean`, and as
        # `path.meanline` when there is no box to draw it in -- measured, not
        # assumed. Using one name for both would address nothing in half the
        # figures that ask for a mean line.
        mean_mark = "path.mean" if has_box else "path.meanline"

        # Plotly draws one `path.violin` per category it has numbers for, and
        # omits a category entirely when it has none -- measured: a trace with
        # an all-missing category and a real one puts a single `path.violin`
        # in its group, not two. So the index counts the drawn violins rather
        # than the samples; counting samples pushed every category after a
        # missing one onto a shape that does not exist, and a selector
        # matching nothing loses the highlight silently.
        #
        # `stats is None` is exactly that set: it is returned only for a
        # sample with no finite values, which is the case plotly drops. A
        # sample whose values are all equal keeps its stats, because plotly
        # keeps drawing it.
        drawn = 0

        for label, stats in computed:
            if stats is None:
                continue
            drawn += 1
            nth = drawn
            violins.append(
                Violin(
                    label=label,
                    stats=stats,
                    kde_selector=f"{group} > :nth-child({nth} of path.violin)",
                    box_selector=f"{group} > :nth-child({nth} of path.box)",
                    mean_selector=(
                        f"{group} > :nth-child({nth} of {mean_mark})"
                        if has_mean
                        else None
                    ),
                    has_box=has_box,
                    edges=1 if trace.get("side") in ("positive", "negative") else 2,
                )
            )

    return violins


class _PlotlyViolinLayer(PlotlyPlot):
    """Shared construction for the two halves of a violin.

    Both are built from the same list of violins so the layers cannot fall out
    of step with one another, and both carry the orientation, which decides
    which axis a reader is navigating.
    """

    def __init__(
        self,
        traces: list[dict],
        layout: dict,
        plot_type: PlotType,
        violins: list[Violin],
        dates: bool = False,
        **kwargs: str,
    ) -> None:
        # The first trace stands for the group when the base class needs a
        # title or an axis pair, the way the grouped bar and multi-box layers
        # do it.
        super().__init__(traces[0], layout, plot_type, **kwargs)
        self._violins = violins
        self._horizontal = traces[0].get("orientation") == _HORIZONTAL
        self._dates = dates

    def _extract_axes_data(self) -> dict:
        """The axes, the value axis read as dates where the samples are.

        Both halves read their values in the format the statistics of the
        samples call for, so a position on the curve and a quartile are
        read alike.
        """
        axes = super()._extract_axes_data()
        if self._dates and self._violins:
            summaries = [
                {
                    MaidrKey.MIN.value: v.stats.minimum,
                    MaidrKey.Q1.value: v.stats.q1,
                    MaidrKey.Q2.value: v.stats.median,
                    MaidrKey.Q3.value: v.stats.q3,
                    MaidrKey.MAX.value: v.stats.maximum,
                }
                for v in self._violins
            ]
            value = MaidrKey.X if self._horizontal else MaidrKey.Y
            axes[value][MaidrKey.FORMAT] = date_axis_format(summaries)
        return axes

    def render(self) -> dict:
        """Add ``orientation`` to the base schema."""
        schema = super().render()
        schema[MaidrKey.ORIENTATION] = "horz" if self._horizontal else "vert"
        return schema

    def _ordered(self) -> list[Violin]:
        """The violins in the order a reader moves through them.

        The core reads a horizontal violin plot bottom-to-top, so emitting
        plotly's own order there would pair each row with the wrong name.
        Reversal happens on a fresh list every call rather than in place: a
        list reversed in place would go back to drawn order on every second
        render, and after an even number of renders the selectors and the data
        would disagree -- the failure #354 describes, one list further along.
        """
        if self._horizontal:
            return list(reversed(self._violins))
        return list(self._violins)


class PlotlyViolinBoxPlot(_PlotlyViolinLayer):
    """The box summary drawn inside a plotly violin."""

    def __init__(
        self,
        traces: list[dict],
        layout: dict,
        violins: list[Violin],
        dates: bool = False,
        **kwargs: str,
    ) -> None:
        super().__init__(traces, layout, PlotType.VIOLIN_BOX, violins, dates, **kwargs)

    def _get_selector(self) -> list[dict]:
        """Return one ``BoxSelector`` per violin, or none when no box is drawn.

        A flat list of strings would be the wrong shape: the frontend reads
        ``selectors[i].min``, ``selectors[i].q2`` and so on off an object, so
        a string there addresses nothing at best. `PlotlyBoxPlot` and the
        matplotlib `ViolinBoxPlot` both build the dict for the same reason.

        Every section shares one selector because plotly draws the whole box
        -- whiskers, quartile box and median together -- as a single
        ``path.box``. There is nothing finer to point at, so pointing all of
        them at the box is honest rather than lossy.

        ``mean`` is separate, because plotly draws it as its own path. It
        appears only for the violins whose trace asked for a mean line;
        offering the section otherwise would highlight the box for a mark that
        is not on the chart.

        A layer whose violins drew neither a box nor a mean line has nothing
        to point at, and emits no selectors rather than a set that matches
        nothing. A mean line on its own is enough, though: it is a mark a
        reader can be taken to, and withholding the whole set for want of a
        box would leave it unreachable -- ``box_visible`` is off by default,
        so that is the common case rather than an unusual one.

        Where some violins drew a box and others did not, every violin still
        gets its entry: the ones without simply hold a position no
        ``path.box`` occupies, which leaves their neighbours' indices alone.
        """
        ordered = self._ordered()
        if not any(
            violin.has_box or violin.mean_selector is not None for violin in ordered
        ):
            return []

        selectors = []
        for violin in ordered:
            selector = {
                MaidrKey.LOWER_OUTLIER: [],
                MaidrKey.MIN: violin.box_selector,
                "iq": violin.box_selector,
                MaidrKey.Q2: violin.box_selector,
                MaidrKey.MAX: violin.box_selector,
                MaidrKey.UPPER_OUTLIER: [],
            }
            if violin.mean_selector is not None:
                selector[MaidrKey.MEAN] = violin.mean_selector
            selectors.append(selector)
        return selectors

    def _extract_plot_data(self) -> list[dict]:
        """
        Return one box summary per violin.

        The whiskers are the sample's own extremes rather than a Tukey fence,
        and no outliers are separated out, because that is what a plotly
        violin draws: the KDE curve beside it already covers the tails, so
        splitting points off would announce a distinction the chart does not
        make.
        """
        summaries = []
        for violin in self._ordered():
            stats = violin.stats
            summary: dict[str, Any] = {
                MaidrKey.Z: violin.label,
                MaidrKey.LOWER_OUTLIER: [],
                MaidrKey.MIN: stats.minimum,
                MaidrKey.Q1: stats.q1,
                MaidrKey.Q2: stats.median,
                MaidrKey.Q3: stats.q3,
                MaidrKey.MAX: stats.maximum,
                MaidrKey.UPPER_OUTLIER: [],
            }
            if violin.mean_selector is not None:
                summary[MaidrKey.MEAN] = stats.mean
            summaries.append(summary)
        return summaries


class PlotlyViolinKdePlot(_PlotlyViolinLayer):
    """The density curve a plotly violin is drawn from."""

    def __init__(
        self,
        traces: list[dict],
        layout: dict,
        violins: list[Violin],
        dates: bool = False,
        **kwargs: str,
    ) -> None:
        super().__init__(traces, layout, PlotType.VIOLIN_KDE, violins, dates, **kwargs)

    def _get_selector(self) -> list[str]:
        return [violin.kde_selector for violin in self._ordered()]

    def _extract_plot_data(self) -> list[list[dict]]:
        """
        Return one curve per violin, as ``ViolinKdePoint[][]``.

        One point per position plotly evaluated on each edge plotly draws:
        two for a violin drawn on both sides, the right (or upper) edge first,
        and one for a half violin. Both points of a position carry the same
        value and density, which maidr.js reads as one level (``levelsOf`` in
        its ``ViolinKdeTrace``): the reader hears each value once and the
        page marks it on both edges. With one point per position, a
        two-sided violin was marked on its right edge alone.

        ``svg_x`` / ``svg_y`` are omitted. They are pixel coordinates, and
        plotly lays the chart out in the browser, so Python has no honest
        value for them. maidr.js marks a point only where it has them, so the
        init script writes them onto the payload from the drawn chart before
        attaching it (see :data:`PLACE_VIOLINS_JS`).
        """
        curves = []
        for violin in self._ordered():
            stats = violin.stats
            curves.append(
                [
                    {
                        MaidrKey.X: violin.label,
                        MaidrKey.Y: float(position),
                        "density": float(density),
                    }
                    for position, density in zip(stats.positions, stats.density)
                    for _ in range(violin.edges)
                ]
            )
        return curves
