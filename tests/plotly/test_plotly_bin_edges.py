"""A binned bar or cell carries its bin's edges for maidr.js to word (#1040).

A stacked, grouped or normalized plotly histogram names each bar's bin, and a
``histogram2d`` each column and row, as ``0 through 2`` written in Python:
English whatever language the reader reads in, and a date in it ISO. maidr.js
5.0.0 words such a bin itself where it is given the edges -- ``xMin`` and
``xMax`` (``yMin``/``yMax`` on its side) on a bar, ``xEdges`` and ``yEdges``
on a heatmap -- in the reader's language, each edge in the axis's format.
The text stays, for a release before 5.0.0, and the two must name the same
bin.
"""

from __future__ import annotations

import pytest

pytest.importorskip("plotly")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.plotly.bin_names import edge_name, range_name  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

A = [0.5, 1, 1.5, 2.5, 3, 4.5]
B = [1, 2.2, 3.5, 3.7]


def _layer(fig) -> dict:
    (row,) = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    (cell,) = row
    (layer,) = cell["layers"]
    return layer


def _stack(binned: str, **layout) -> go.Figure:
    bins = {f"{binned}bins": {"size": 2}}
    return go.Figure(
        [
            go.Histogram(**{binned: A}, name="a", **bins),
            go.Histogram(**{binned: B}, name="b", **bins),
        ],
        layout={"barmode": "stack", **layout},
    )


@pytest.mark.parametrize("barmode", ["stack", "group", "relative"])
def test_each_bar_carries_the_edges_its_text_names(barmode):
    layer = _layer(_stack("x", barmode=barmode))

    for series in layer["data"]:
        for point in series:
            low, high = point["xMin"], point["xMax"]
            assert point["x"] == range_name(edge_name(low), edge_name(high))
    assert [(p["xMin"], p["xMax"]) for p in layer["data"][0]] == [
        (0, 2),
        (2, 4),
        (4, 6),
    ]


def test_a_cell_padded_to_the_layers_bins_carries_its_edges_too():
    # B draws no bar at 4 through 6; its row is padded to the layer's bins,
    # and the padded cell names its bin as the drawn ones do.
    layer = _layer(_stack("x"))

    padded = layer["data"][1][-1]
    assert (padded["y"], padded["xMin"], padded["xMax"]) == (0, 4, 6)
    assert padded["x"] == "4 through 6"


def test_a_normalized_stack_keeps_its_edges():
    layer = _layer(_stack("x", barnorm="percent"))

    assert [(p["xMin"], p["xMax"]) for p in layer["data"][0]] == [
        (0, 2),
        (2, 4),
        (4, 6),
    ]


def test_a_stack_on_its_side_gives_its_edges_on_y():
    layer = _layer(_stack("y"))

    assert layer["orientation"] == "horz"
    for series in layer["data"]:
        for point in series:
            assert "xMin" not in point and "xMax" not in point
            assert point["y"] == range_name(
                edge_name(point["yMin"]), edge_name(point["yMax"])
            )


def test_an_edge_is_the_number_its_text_names_not_a_float_tail():
    # 0.1 + 0.1 + 0.1 is 0.30000000000000004; the text says 0.3, and so must
    # the edge, or the two name different bins.
    values = [0.05, 0.15, 0.25, 0.35]
    fig = go.Figure(
        [
            go.Histogram(x=values, name="a", xbins={"start": 0, "size": 0.1}),
            go.Histogram(x=values[1:], name="b", xbins={"start": 0, "size": 0.1}),
        ],
        layout={"barmode": "stack"},
    )
    layer = _layer(fig)

    edges = [p["xMin"] for p in layer["data"][0]] + [layer["data"][0][-1]["xMax"]]
    assert edges == [0, 0.1, 0.2, 0.3, 0.4]


def test_a_binned_axis_keeps_no_number_format():
    # A release before 5.0.0 reads the text, which a number format has no
    # number in; 5.0.0 reads the edges in the reader's own number format.
    layer = _layer(_stack("x", xaxis={"tickformat": ".1f"}))

    assert "format" not in layer["axes"]["x"]


def test_a_histogram2d_gives_its_columns_and_rows_edges():
    layer = _layer(
        go.Figure(
            go.Histogram2d(x=A + B, y=B + A, xbins={"size": 2}, ybins={"size": 2})
        )
    )
    data = layer["data"]

    assert data["xEdges"] == [0, 2, 4, 6]
    # Rows top first, as the labels run.
    assert data["yEdges"] == [6, 4, 2, 0]
    for labels, edges in ((data["x"], data["xEdges"]), (data["y"], data["yEdges"])):
        assert len(edges) == len(labels) + 1
        for index, label in enumerate(labels):
            low, high = sorted(edges[index : index + 2])
            assert label == range_name(edge_name(low), edge_name(high))


def test_a_reversed_x_axis_turns_its_edges_over_with_its_labels():
    layer = _layer(
        go.Figure(
            go.Histogram2d(x=A + B, y=B + A, xbins={"size": 2}, ybins={"size": 2}),
            layout={"xaxis": {"autorange": "reversed"}},
        )
    )

    assert layer["data"]["xEdges"] == [6, 4, 2, 0]
    assert layer["data"]["x"][0] == "4 through 6"


def test_a_histogram2d_over_dates_gives_its_edges_as_dates():
    when = pd.date_range("2024-01-01 08:10", periods=12, freq="25min")
    layer = _layer(
        go.Figure(go.Histogram2d(x=when, y=np.arange(12), ybins={"size": 5}))
    )
    data = layer["data"]

    hours = [pd.Timestamp(edge, unit="ms").strftime("%H:%M") for edge in data["xEdges"]]
    assert hours == ["08:00", "10:00", "12:00", "14:00"]
    assert data["x"][0] == "2024-01-01 08:00 through 2024-01-01 10:00"
    assert layer["axes"]["x"]["format"]["type"] == "date"
    assert layer["axes"]["x"]["format"]["dateOptions"]["timeZone"] == "UTC"
    assert "format" not in layer["axes"]["y"]
