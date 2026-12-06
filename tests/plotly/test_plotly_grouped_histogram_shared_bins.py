"""Every trace of a stacked or grouped histogram has a cell at every bin (#1006).

Plotly draws each trace's bars from its own first bin with something in it
to its own last, and none at a bin ``avg``, ``min`` or ``max`` has no
answer for. The reader cut each series the same way, and maidr.js moves
between the series of a stack by place, not by bin: Down from the second
trace's bar at 5 read the first trace's bar at 3.

Each row now runs over the same bins, each bin named by its range (#1007). A bin a trace draws no bar at holds 0
where plotly counts nothing there and a gap where its ``histfunc`` has no
answer, and the cells are named one by one, ``None`` where no bar is drawn.
``tests/browser/test_plotly_grouped_histogram_shared_bins.py`` walks them.
"""

from __future__ import annotations

import pytest

pytest.importorskip("plotly")

import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: Plotly bins these in width 2: A draws bars at 1, 3, 5 and 7 (holding 2,
#: 1, 0 and 1), B at 3 and 5 (holding 3 and 1). Measured in Chromium.
A = [1.1, 1.2, 2.5, 6.5]
B = [2.2, 3.3, 3.4, 4.1]

PREFIX = ".subplot.xy .barlayer .trace.bars"


def _layers(fig) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _cell(group: int, bar: int) -> str:
    return f"{PREFIX}:nth-of-type({group}) .point:nth-of-type({bar}) > path"


def _rows(layer: dict) -> list[list[tuple]]:
    return [
        [(point[MaidrKey.X.value], point[MaidrKey.Y.value]) for point in series]
        for series in layer["data"]
    ]


@pytest.mark.parametrize(
    ("barmode", "plot_type"),
    [("stack", PlotType.STACKED), ("group", PlotType.DODGED)],
)
def test_every_trace_has_a_cell_at_every_bin(barmode, plot_type):
    fig = go.Figure(
        [go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b")]
    ).update_layout(barmode=barmode)
    (layer,) = _layers(fig)

    assert layer["type"] is plot_type
    assert _rows(layer) == [
        [
            ("0 through 2", 2),
            ("2 through 4", 1),
            ("4 through 6", 0),
            ("6 through 8", 1),
        ],
        [
            ("0 through 2", 0),
            ("2 through 4", 3),
            ("4 through 6", 1),
            ("6 through 8", 0),
        ],
    ]
    assert layer["selectors"] == [
        [_cell(1, 1), _cell(1, 2), _cell(1, 3), _cell(1, 4)],
        [None, _cell(2, 1), _cell(2, 2), None],
    ]


def test_a_bin_with_no_answer_is_a_gap():
    # `avg` has no answer for a bin nothing landed in; plotly draws no bar.
    fig = go.Figure(
        [
            go.Histogram(x=A, y=[1, 2, 3, 4], histfunc="avg", name="a"),
            go.Histogram(x=B, y=[1, 2, 3, 4], histfunc="avg", name="b"),
        ]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    assert _rows(layer) == [
        [
            ("0 through 2", 1.5),
            ("2 through 4", 3),
            ("4 through 6", None),
            ("6 through 8", 4),
        ],
        [
            ("0 through 2", None),
            ("2 through 4", 2),
            ("4 through 6", 4),
            ("6 through 8", None),
        ],
    ]
    assert layer["selectors"] == [
        [_cell(1, 1), _cell(1, 2), None, _cell(1, 3)],
        [None, _cell(2, 1), _cell(2, 2), None],
    ]


def test_a_stack_on_its_side_is_padded_alike():
    fig = go.Figure(
        [go.Histogram(y=A, name="a"), go.Histogram(y=B, name="b")]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    assert [[(p["y"], p["x"]) for p in series] for series in layer["data"]] == [
        [
            ("0 through 2", 2),
            ("2 through 4", 1),
            ("4 through 6", 0),
            ("6 through 8", 1),
        ],
        [
            ("0 through 2", 0),
            ("2 through 4", 3),
            ("4 through 6", 1),
            ("6 through 8", 0),
        ],
    ]


def test_shares_are_taken_over_the_same_bins():
    fig = go.Figure(
        [go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b")]
    ).update_layout(barmode="stack", barnorm="percent")
    (layer,) = _layers(fig)

    assert layer["type"] is PlotType.NORMALIZED
    assert _rows(layer) == [
        [
            ("0 through 2", 100),
            ("2 through 4", 25),
            ("4 through 6", 0),
            ("6 through 8", 100),
        ],
        [
            ("0 through 2", 0),
            ("2 through 4", 75),
            ("4 through 6", 100),
            ("6 through 8", 0),
        ],
    ]


def test_traces_drawn_at_the_same_bins_keep_one_selector():
    fig = go.Figure(
        [
            go.Histogram(x=[1.1, 3.3, 5.5], name="a"),
            go.Histogram(x=[1.2, 3.4, 5.1], name="b"),
        ]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    assert layer["selectors"] == f"{PREFIX} .point > path"


def test_a_bar_trace_in_the_same_layer_is_not_named():
    # A `go.Bar` draws into the same `barlayer`, first: the one selector
    # named its bars too.
    fig = go.Figure(
        [
            go.Bar(x=[1, 3], y=[1, 2], name="bar"),
            go.Histogram(x=[1.1, 3.3, 5.5], name="a"),
            go.Histogram(x=[1.2, 3.4, 5.1], name="b"),
        ]
    ).update_layout(barmode="stack")
    layer = next(layer for layer in _layers(fig) if layer["type"] is PlotType.STACKED)

    assert layer["selectors"] == [
        [_cell(2, 1), _cell(2, 2), _cell(2, 3)],
        [_cell(3, 1), _cell(3, 2), _cell(3, 3)],
    ]
