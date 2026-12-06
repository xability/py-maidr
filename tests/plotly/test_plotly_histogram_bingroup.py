"""Histograms that share a plotly bin group are read on the group's grid.

Plotly.js bins the traces of one bin group over their samples together (see
``maidr/plotly/bin_groups.py``). ``plotly.express`` puts the facets of
``px.histogram``, ``px.density_heatmap`` and ``px.density_contour``, and the
colours of ``barmode="overlay"``, into one group. Each trace used to be binned
on its own samples, so a facet was announced on bins the chart does not draw.

The values pinned here were read off plotly's own ``gd.calcdata`` in Chromium,
with the plotly.js the installed package ships;
``tests/browser/test_plotly_histogram_bingroup.py`` holds more cases to it.
"""

from __future__ import annotations

import logging

import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

FRAME = pd.DataFrame(
    {
        "x": [1, 1.2, 3.1, 3.3, 5, 5.1, 2, 9, 9.5, 2.2],
        "y": [1, 2, 1, 1.5, 2, 3, 1, 4, 4.2, 1.1],
        "f": list("aaaaabbbbb"),
    }
)

A = [1, 1.2, 3.1, 3.3, 5]
B = [5.1, 2, 9, 9.5, 2.2, 8]


def _layers(fig: go.Figure) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _bars(layer: dict) -> list[tuple[float, float]]:
    return [(round(p["x"], 6), p["y"]) for p in layer["data"] if p["y"]]


def _overlaid(first: dict | None = None, second: dict | None = None) -> go.Figure:
    return go.Figure(
        [
            go.Histogram(x=A, bingroup="g", **(first or {})),
            go.Histogram(x=B, bingroup="g", **(second or {})),
        ],
        layout={"barmode": "overlay"},
    )


class TestFacets:
    def test_density_heatmap_facets_share_one_grid(self):
        # Plotly: x edges [0, 5, 10], y edges [0, 2, 4, 6] in both facets,
        # facet "a" [[3, 0], [1, 1], [0, 0]] bottom row first. Binned alone,
        # facet "a" was three columns 2 wide, [[1, 0, 1], [1, 2, 0], ...].
        first, second = _layers(px.density_heatmap(FRAME, x="x", y="y", facet_col="f"))

        assert first["data"]["x"] == ["0 through 5", "5 through 10"]
        assert first["data"]["y"] == ["4 through 6", "2 through 4", "0 through 2"]
        assert first["data"]["points"] == [[0, 0], [1, 1], [3, 0]]
        assert second["data"]["x"] == ["0 through 5", "5 through 10"]
        assert second["data"]["points"] == [[0, 2], [0, 1], [2, 0]]

    def test_histogram_facets_share_one_grid(self):
        # Plotly: two bins 5 wide in each facet. Facet "a" alone autobins to
        # three bins 2 wide.
        first, second = _layers(px.histogram(FRAME, x="x", facet_col="f"))

        assert first["type"] == second["type"] == PlotType.HIST
        assert _bars(first) == [(2.5, 4), (7.5, 1)]
        assert (first["data"][0]["xMin"], first["data"][0]["xMax"]) == (0, 5)
        assert _bars(second) == [(2.5, 2), (7.5, 3)]

    def test_density_contour_facets_share_one_grid(self):
        fig = px.density_contour(FRAME, x="x", y="y", facet_col="f")
        first, second = PlotlyMaidr(fig)._plots

        _, x_first, y_first = first._binned()
        _, x_second, y_second = second._binned()
        assert list(x_first) == list(x_second)
        assert list(y_first) == list(y_second)


class TestOneBingroup:
    def test_overlaid_colours_share_one_grid(self):
        first, second = _layers(
            px.histogram(FRAME, x="x", color="f", barmode="overlay")
        )

        assert _bars(first) == [(2.5, 4), (7.5, 1)]
        assert _bars(second) == [(2.5, 2), (7.5, 3)]

    def test_a_start_on_one_trace_moves_the_grid_of_both(self):
        # Plotly: the second trace's start, 3.3, anchors the grid; the first
        # is binned from -1.7, the grid line below its smallest value, and
        # the second drops its 2 and 2.2, which sit below its start.
        first, second = _layers(_overlaid(second={"xbins": {"start": 3.3}}))

        assert _bars(first) == [(0.8, 3), (5.8, 2)]
        assert _bars(second) == [(5.8, 2), (10.8, 2)]

    def test_an_end_on_one_trace_closes_the_others_at_their_largest_value(self):
        # Plotly: the second trace's bins stop at its own largest value, 6,
        # which sits on a grid line, so the 6 is dropped.
        fig = go.Figure(
            [
                go.Histogram(x=[1, 2, 3], bingroup="g", xbins={"end": 4, "size": 2}),
                go.Histogram(x=[0.5, 3, 6], bingroup="g"),
            ],
            layout={"barmode": "overlay"},
        )
        first, second = _layers(fig)

        assert _bars(first) == [(1, 1), (3, 2)]
        assert _bars(second) == [(1, 1), (3, 1)]

    def test_a_legend_only_trace_is_pooled_but_not_read(self):
        # Plotly pools the hidden-from-the-chart trace's samples: the first
        # trace is binned 5 wide, as with the second shown.
        (layer,) = _layers(_overlaid(second={"visible": "legendonly"}))

        assert _bars(layer) == [(2.5, 4), (7.5, 1)]

    def test_a_trace_that_is_not_visible_takes_no_part(self):
        # Plotly: its samples are not pooled and its `xbins` do not reach the
        # group, so the first trace is binned 2 wide on its own.
        (layer,) = _layers(_overlaid(second={"visible": False, "xbins": {"size": 1}}))

        assert _bars(layer) == [(1, 2), (3, 2), (5, 1)]

    def test_overlaid_traces_without_a_bingroup_are_binned_alone(self):
        overlaid = go.Figure(
            [go.Histogram(x=A), go.Histogram(x=B)], layout={"barmode": "overlay"}
        )
        first, second = _layers(overlaid)

        assert first["data"] == _layers(go.Figure(go.Histogram(x=A)))[0]["data"]
        assert second["data"] == _layers(go.Figure(go.Histogram(x=B)))[0]["data"]

    def test_a_categorical_group_reads_as_before(self):
        frame = pd.DataFrame({"g": list("pqrpqp"), "f": list("aaabbb")})
        first, second = _layers(px.histogram(frame, x="g", facet_col="f"))

        assert first["type"] == second["type"] == PlotType.BAR
        assert first["data"] == [
            {"x": "p", "y": 1},
            {"x": "q", "y": 1},
            {"x": "r", "y": 1},
        ]


def test_dates_whose_traces_name_different_starts_are_declined(caplog):
    # Where plotly puts the bins of the trace naming no start depends on the
    # reader's time zone; see `PlotlyGroupedHistogramPlot._shared_date_edges`.
    days = ["2024-01-01", "2024-01-03", "2024-01-09"]
    fig = go.Figure(
        [
            go.Histogram(x=days, bingroup="g", xbins={"start": "2023-12-31"}),
            go.Histogram(x=days, bingroup="g"),
        ],
        layout={"barmode": "overlay"},
    )

    with caplog.at_level(logging.WARNING):
        assert _layers(fig) == []
    assert caplog.text.count("bin start on some traces only") == 1


def test_a_stack_over_months_reads_as_its_own_traces_bin_it():
    # A grid of months is not one width; the stack's bins are matched by
    # their edges. Read through the bin groups, the layer is the one the
    # stack's own traces give.
    from maidr.plotly.grouped_histogram import PlotlyGroupedHistogramPlot

    days = pd.Timestamp("2023-01-01") + pd.to_timedelta(
        [0, 40, 75, 130, 200, 260, 300, 390, 420, 500, 610, 690], unit="D"
    )
    fig = go.Figure(
        [go.Histogram(x=days[:6], name="a"), go.Histogram(x=days[6:], name="b")]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    traces = fig.to_dict()["data"]
    alone = PlotlyGroupedHistogramPlot(traces, {}, PlotType.STACKED).render()
    assert layer["type"] == PlotType.STACKED
    assert layer["data"] == alone["data"]
    assert len(layer["data"][0]) > 1


def test_a_stack_names_each_bar_by_its_bin_on_the_traces_windows():
    # The windows of the start-on-the-second case above, stacked: each row
    # runs over the layer's bins, named by their ranges, and each bar is
    # named for the bin plotly draws it at.
    fig = go.Figure(
        [go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b", xbins={"start": 3.3})]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    names = ["-1.7 through 3.3", "3.3 through 8.3", "8.3 through 13.3"]
    first, second = layer["data"]
    assert [(p["x"], p["y"]) for p in first] == list(zip(names, [3, 2, 0]))
    assert [(p["x"], p["y"]) for p in second] == list(zip(names, [0, 2, 2]))
