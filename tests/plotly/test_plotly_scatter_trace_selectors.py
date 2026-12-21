"""A plotly scatter layer's selector names its own trace's markers.

Every scatter layer used to name ``.trace.scatter .point``, which matches
every marker on its subplot, so with ``px.scatter(..., color=...)`` each
layer resolved to the markers of every colour. Measured in Chromium on three
colours of 2, 3 and 2 markers: each layer's selector found 7. A layer now
names its trace's group in the subplot's ``scatterlayer`` by the position
plotly draws it at, counted as a line's is: every scatter-family trace that
draws, lines and markers alike, ``scattergl`` and empty traces left out.

``tests/browser/test_plotly_scatter_trace_selectors.py`` resolves these
against plotly.js and drives the outline with the shipped bundle.
"""

from __future__ import annotations

import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402
from maidr.plotly.plotly_plot_factory import PlotlyPlotFactory  # noqa: E402

FRAME = pd.DataFrame(
    {"x": [1, 2, 3, 4, 5, 6, 7], "y": [3, 1, 4, 1, 5, 9, 2], "c": list("aabbbcc")}
)


def _layers(fig: go.Figure) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _scatter_selectors(fig: go.Figure) -> list[str]:
    # A layer with nothing to highlight carries no `selectors` at all.
    return [
        layer.get("selectors", "")
        for layer in _layers(fig)
        if layer["type"] == PlotType.SCATTER
    ]


def _nth(k: int, prefix: str = ".subplot.xy ") -> str:
    return f"{prefix}.scatterlayer > .trace.scatter:nth-child({k}) .point"


def test_each_colour_names_its_own_trace():
    # The colours of one legend are one layer (maidr.js 5.2 splits it into a
    # view per colour itself), so the layer names each colour's group in
    # turn: a selector list resolves in document order, which is trace order.
    fig = px.scatter(FRAME, x="x", y="y", color="c")

    assert _scatter_selectors(fig) == [", ".join([_nth(1), _nth(2), _nth(3)])]


def test_go_scatter_traces_are_numbered_in_order():
    fig = go.Figure(
        [
            go.Scatter(x=[1, 2], y=[1, 2], mode="markers"),
            go.Scatter(x=[1, 2], y=[2, 1], mode="markers"),
        ]
    )

    assert _scatter_selectors(fig) == [_nth(1), _nth(2)]


def test_line_traces_take_their_place_in_the_count():
    # A lines-only and a lines-and-markers trace each draw a group in the
    # `scatterlayer`, so the markers after them are the 2nd, 3rd and 5th.
    fig = go.Figure(
        [
            go.Scatter(x=[1, 2, 3], y=[1, 2, 3], mode="lines"),
            go.Scatter(x=[1, 2], y=[3, 1], mode="markers"),
            go.Scatter(x=[1, 2, 3, 4], y=[2, 2, 2, 2], mode="markers"),
            go.Scatter(x=[1, 2], y=[5, 5], mode="lines+markers"),
            go.Scatter(x=[3, 4], y=[4, 6], mode="markers"),
        ]
    )

    assert _scatter_selectors(fig) == [_nth(2), _nth(3), _nth(5)]
    (line,) = [layer for layer in _layers(fig) if layer["type"] == PlotType.LINE]
    assert line["selectors"] == [
        ".subplot.xy .scatterlayer > .trace.scatter:nth-child(1) path.js-line",
        ".subplot.xy .scatterlayer > .trace.scatter:nth-child(4) path.js-line",
    ]


def test_traces_plotly_does_not_draw_take_no_place():
    # A hidden trace and an empty one get no group; a `scattergl` trace is
    # painted to the canvas and gets no group in the `scatterlayer`.
    fig = go.Figure(
        [
            go.Scatter(x=[1, 2], y=[1, 2], mode="markers", visible=False),
            go.Scatter(x=[], y=[], mode="markers"),
            go.Scattergl(x=[1, 2], y=[2, 1], mode="markers"),
            go.Scatter(x=[1, 2], y=[3, 3], mode="markers"),
        ]
    )

    assert _scatter_selectors(fig) == ["", _nth(1)]


def test_a_facet_numbers_from_one_in_its_own_subplot():
    fig = px.scatter(FRAME, x="x", y="y", color="c", facet_col="c")

    assert _scatter_selectors(fig) == [
        _nth(1),
        _nth(1, ".subplot.x2y2 "),
        _nth(1, ".subplot.x3y3 "),
    ]


def test_the_points_are_read_as_before():
    fig = px.scatter(FRAME, x="x", y="y", color="c")

    # The same points in the same order, in one layer, each naming its colour.
    assert [layer["data"] for layer in _layers(fig)] == [
        [
            {"x": 1, "y": 3, "zGroup": "a"},
            {"x": 2, "y": 1, "zGroup": "a"},
            {"x": 3, "y": 4, "zGroup": "b"},
            {"x": 4, "y": 1, "zGroup": "b"},
            {"x": 5, "y": 5, "zGroup": "b"},
            {"x": 6, "y": 9, "zGroup": "c"},
            {"x": 7, "y": 2, "zGroup": "c"},
        ]
    ]


def test_the_factory_that_sees_one_trace_keeps_the_subplot_wide_selector():
    # It cannot know what else is on the subplot; the selector it builds is
    # right when the trace is the only one, as before.
    plot = PlotlyPlotFactory.create(
        go.Scatter(x=[1, 2], y=[1, 2], mode="markers").to_plotly_json(),
        {},
        xaxis_name="xaxis",
        yaxis_name="yaxis",
    )

    assert plot._get_selector() == ".subplot.xy .trace.scatter .point"
