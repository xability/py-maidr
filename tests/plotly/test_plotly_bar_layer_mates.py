"""A bar or histogram read alone names its own `.trace.bars` group (#1033).

Plotly draws every bar and histogram trace of a subplot into one
``g.barlayer``. Where another trace draws there too, a layer read from one
trace names its own group, by its place among them; alone, it keeps the
selector it always had. What the selectors find on a drawn chart is
measured in ``tests/browser/test_plotly_bar_layer_mates.py``.
"""

from __future__ import annotations

import pytest

pytest.importorskip("plotly")

import plotly.graph_objects as go  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

PREFIX = ".subplot.xy .barlayer .trace.bars"


def _selectors(fig) -> list:
    layers = PlotlyMaidr(fig)._flatten_maidr()["subplots"][0][0]["layers"]
    return [(layer["type"], layer["selectors"]) for layer in layers]


def test_a_bar_and_a_histogram_each_name_their_own_group():
    fig = go.Figure([go.Bar(x=[1, 3], y=[1, 2]), go.Histogram(x=[1.1, 1.2, 2.5, 6.5])])

    assert _selectors(fig) == [
        ("bar", f"{PREFIX}:nth-of-type(1) .point > path"),
        ("hist", f"{PREFIX}:nth-of-type(2) .point > path"),
    ]


def test_overlaid_bars_each_name_their_own_group():
    fig = go.Figure(
        [go.Bar(x=[1, 3], y=[1, 2]), go.Bar(x=[1, 3], y=[2, 1])]
    ).update_layout(barmode="overlay")

    assert [selector for _, selector in _selectors(fig)] == [
        f"{PREFIX}:nth-of-type(1) .point > path",
        f"{PREFIX}:nth-of-type(2) .point > path",
    ]


def test_a_hidden_trace_takes_no_place():
    # Plotly draws no group for a trace it hides.
    fig = go.Figure(
        [
            go.Bar(x=[1, 3], y=[1, 2], visible="legendonly"),
            go.Bar(x=[1, 3], y=[1, 2]),
            go.Histogram(x=[1.1, 2.5]),
        ]
    )

    # The visible bar is the first group and the histogram the second: the
    # hidden bar shifts neither.
    assert _selectors(fig) == [
        ("bar", f"{PREFIX}:nth-of-type(1) .point > path"),
        ("hist", f"{PREFIX}:nth-of-type(2) .point > path"),
    ]


def test_overlaid_histograms_each_name_their_own_group():
    # #1027: one histogram layer per colour, overlaid.
    fig = go.Figure(
        [go.Histogram(x=[1.1, 2.5], name="a"), go.Histogram(x=[3.3, 4.1], name="b")]
    ).update_layout(barmode="overlay")

    assert [selector for _, selector in _selectors(fig)] == [
        f"{PREFIX}:nth-of-type(1) .point > path",
        f"{PREFIX}:nth-of-type(2) .point > path",
    ]


def test_a_stack_of_bars_after_a_histogram_names_its_own_groups():
    fig = go.Figure(
        [
            go.Histogram(x=[1.1, 2.5]),
            go.Bar(x=[1, 2], y=[1, 2]),
            go.Bar(x=[1, 2], y=[2, 1]),
        ]
    ).update_layout(barmode="stack")
    stack = next(
        selector for kind, selector in _selectors(fig) if kind == "stacked_bar"
    )

    assert stack == [
        [f"{PREFIX}:nth-of-type(2) .point:nth-of-type({i}) > path" for i in (1, 2)],
        [f"{PREFIX}:nth-of-type(3) .point:nth-of-type({i}) > path" for i in (1, 2)],
    ]


@pytest.mark.parametrize(
    "trace",
    [go.Bar(x=[1, 3], y=[1, 2]), go.Histogram(x=[1.1, 2.5])],
    ids=["bar", "histogram"],
)
def test_a_trace_alone_keeps_its_selector(trace):
    ((_, selector),) = _selectors(go.Figure(trace))

    assert selector == f"{PREFIX} .point > path"
