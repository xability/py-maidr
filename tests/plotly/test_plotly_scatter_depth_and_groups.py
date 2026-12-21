"""A plotly scatter's legend groups and numeric third variable (maidr.js 5.2).

maidr.js 5.2 (xability/maidr#1938) reads two more things from a ``point``
layer. A string ``zGroup`` on a point is its category: from one layer whose
points name two or more, it builds a view of every group and one per group,
gives each group an instrument, and orders them by the layer's
``scatterGroups.levels``. A numeric ``z`` is a measurement, heard as distance
and read on each point, named by ``axes.z.label``.

``px.scatter(..., color=<category>)`` draws one trace per category, which
used to be one layer each. They are now one layer. A numeric array in
``marker.color`` or ``marker.size`` is the measurement.

``tests/browser/test_plotly_scatter_trace_selectors.py`` drives these through
the shipped bundle and holds the outline to the announced point's marker.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("plotly")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

FRAME = pd.DataFrame(
    {
        "x": [1, 2, 3, 4, 5, 6, 7],
        "y": [3, 1, 4, 1, 5, 9, 2],
        "c": list("aabbbcc"),
        "w": [1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5],
        "v": [10, 20, 30, 40, 50, 60, 70],
        "half": ["lo", "lo", "lo", "hi", "hi", "hi", "hi"],
    }
)


def _layers(fig: go.Figure) -> list[dict]:
    schema = PlotlyMaidr(fig)._flatten_maidr()
    # What reaches the page: plain JSON, with nothing JSON cannot hold.
    schema = json.loads(json.dumps(schema, allow_nan=False))
    return [
        layer for row in schema["subplots"] for cell in row for layer in cell["layers"]
    ]


def _points(fig: go.Figure) -> list[dict]:
    return [
        layer for layer in _layers(fig) if layer["type"] == PlotType.SCATTER.value
    ]


def _nth(k: int, prefix: str = ".subplot.xy ") -> str:
    return f"{prefix}.scatterlayer > .trace.scatter:nth-child({k}) .point"


def _markers(name: str | None = None, **kwargs) -> go.Scatter:
    return go.Scatter(x=[1, 2], y=[2, 1], mode="markers", name=name, **kwargs)


# -- groups ----------------------------------------------------------------


def test_the_colours_of_one_legend_are_one_layer():
    (layer,) = _layers(px.scatter(FRAME, x="x", y="y", color="c"))

    assert layer["scatterGroups"] == {"label": "c", "levels": ["a", "b", "c"]}
    assert [point["zGroup"] for point in layer["data"]] == list("aabbbcc")
    assert [point["x"] for point in layer["data"]] == [1, 2, 3, 4, 5, 6, 7]
    assert layer["selectors"] == ", ".join([_nth(1), _nth(2), _nth(3)])
    # A group is not a measurement: nothing is named on `z`.
    assert set(layer["axes"]) == {"x", "y"}
    assert all("z" not in point for point in layer["data"])


def test_named_traces_built_by_hand_are_grouped_and_untitled():
    fig = go.Figure([_markers("north"), _markers("south")])

    (layer,) = _layers(fig)

    # No legend title, so the groups are named and their variable is not.
    assert layer["scatterGroups"] == {"levels": ["north", "south"]}
    assert [point["zGroup"] for point in layer["data"]] == [
        "north",
        "north",
        "south",
        "south",
    ]


def test_the_legend_a_trace_is_listed_in_names_the_groups():
    fig = go.Figure([_markers("north", legend="legend2"), _markers("south")])
    fig.update_layout(legend2={"title": {"text": "<b>Region</b>"}})

    (layer,) = _layers(fig)

    assert layer["scatterGroups"]["label"] == "Region"


@pytest.mark.parametrize(
    "traces",
    [
        pytest.param([_markers("only")], id="one named trace"),
        pytest.param([_markers(), _markers()], id="no names"),
        pytest.param([_markers("a"), _markers("a")], id="one name twice"),
        pytest.param([_markers("a"), _markers(" ")], id="a blank name"),
    ],
)
def test_traces_that_are_not_a_legend_grouping_stay_a_layer_each(traces):
    layers = _layers(go.Figure(traces))

    assert len(layers) == len(traces)
    assert all("scatterGroups" not in layer for layer in layers)
    assert all("zGroup" not in point for layer in layers for point in layer["data"])
    assert [layer["selectors"] for layer in layers] == [
        _nth(k + 1) for k in range(len(traces))
    ]


def test_an_unnamed_trace_beside_a_grouping_keeps_its_own_layer():
    fig = go.Figure([_markers("a"), _markers(), _markers("b")])

    grouped, alone = _layers(fig)

    assert grouped["scatterGroups"] == {"levels": ["a", "b"]}
    assert grouped["selectors"] == ", ".join([_nth(1), _nth(3)])
    assert alone["selectors"] == _nth(2)
    assert "scatterGroups" not in alone


def test_a_point_without_a_position_keeps_the_traces_apart():
    # Plotly draws no marker for it, so the trace has fewer `.point`
    # elements than points; one selector over both traces would hand that
    # shift on to the next trace's markers. Measured in Chromium: 3 markers
    # for 4 points, with `None` and with NaN.
    fig = go.Figure(
        [
            go.Scatter(x=[1, None, 3], y=[1, 2, 3], mode="markers", name="a"),
            go.Scatter(x=[1, 2, 3], y=[3, 2, 1], mode="markers", name="b"),
        ]
    )

    layers = _layers(fig)

    assert [layer["selectors"] for layer in layers] == [_nth(1), _nth(2)]
    assert all("scatterGroups" not in layer for layer in layers)


def test_a_trace_that_draws_no_markers_keeps_the_traces_apart():
    fig = go.Figure(
        [
            _markers("a"),
            go.Scatter(x=[1, 2], y=[1, 2], mode="text", text=["p", "q"], name="b"),
        ]
    )

    assert all("scatterGroups" not in layer for layer in _layers(fig))


def test_webgl_groups_are_one_layer_that_names_no_element():
    fig = px.scatter(FRAME, x="x", y="y", color="c", render_mode="webgl")

    (layer,) = _layers(fig)

    assert layer["scatterGroups"]["levels"] == ["a", "b", "c"]
    assert "selectors" not in layer


def test_svg_and_webgl_traces_are_not_grouped_together():
    fig = go.Figure(
        [_markers("a"), go.Scattergl(x=[1, 2], y=[1, 2], mode="markers", name="b")]
    )

    layers = _layers(fig)

    assert len(layers) == 2
    assert all("scatterGroups" not in layer for layer in layers)


def test_an_animated_figure_keeps_a_layer_per_trace():
    fig = px.scatter(FRAME, x="x", y="y", color="c", animation_frame="half")

    assert all("scatterGroups" not in layer for layer in _layers(fig))


def test_each_facet_groups_its_own_traces_under_the_whole_legend():
    # `lo` holds a and b, `hi` holds b and c. Both list all three levels in
    # legend order, so `b` plays the same instrument in each.
    fig = px.scatter(FRAME, x="x", y="y", color="c", facet_col="half")

    lo, hi = _layers(fig)

    assert [point["zGroup"] for point in lo["data"]] == ["a", "a", "b"]
    assert [point["zGroup"] for point in hi["data"]] == ["b", "b", "c", "c"]
    assert lo["scatterGroups"] == hi["scatterGroups"] == {
        "label": "c",
        "levels": ["a", "b", "c"],
    }
    assert lo["selectors"] == ", ".join([_nth(1), _nth(2)])
    assert hi["selectors"] == ", ".join(
        [_nth(1, ".subplot.x2y2 "), _nth(2, ".subplot.x2y2 ")]
    )


def test_trend_lines_between_the_groups_take_their_place_in_the_count():
    pytest.importorskip("statsmodels")
    fig = px.scatter(FRAME, x="x", y="y", color="c", trendline="ols")

    (layer,) = _points(fig)

    assert layer["selectors"] == ", ".join([_nth(1), _nth(3), _nth(5)])
    assert len(layer["data"]) == 7


def test_the_grid_spans_every_group():
    fig = go.Figure(
        [
            go.Scatter(x=[0, 1], y=[0, 1], mode="markers", name="a"),
            go.Scatter(x=[8, 10], y=[15, 20], mode="markers", name="b"),
        ]
    )
    fig.update_xaxes(dtick=2)
    fig.update_yaxes(dtick=5)

    (layer,) = _layers(fig)

    assert layer["axes"]["x"] == {"label": "X", "min": 0, "max": 10, "tickStep": 2}
    assert layer["axes"]["y"] == {"label": "Y", "min": 0, "max": 20, "tickStep": 5}


# -- a numeric third variable ----------------------------------------------


def test_a_colour_scale_is_the_measurement_named_by_its_colour_bar():
    (layer,) = _layers(px.scatter(FRAME, x="x", y="y", color="w"))

    assert layer["axes"]["z"] == {"label": "w"}
    assert [point["z"] for point in layer["data"]] == list(FRAME["w"])
    assert "scatterGroups" not in layer
    assert all("zGroup" not in point for point in layer["data"])


def test_marker_size_is_the_measurement_named_by_the_hover_template():
    (layer,) = _layers(px.scatter(FRAME, x="x", y="y", size="v"))

    assert layer["axes"]["z"] == {"label": "v"}
    # The data, not the drawn radius: plotly scales by `sizeref` as it draws.
    assert [point["z"] for point in layer["data"]] == list(FRAME["v"])


def test_colour_is_read_before_size():
    (layer,) = _layers(px.scatter(FRAME, x="x", y="y", color="w", size="v"))

    assert layer["axes"]["z"] == {"label": "w"}
    assert [point["z"] for point in layer["data"]] == list(FRAME["w"])


def test_groups_and_a_measurement_are_both_sent():
    (layer,) = _layers(px.scatter(FRAME, x="x", y="y", color="c", size="v"))

    assert layer["axes"]["z"] == {"label": "v"}
    assert layer["scatterGroups"] == {"label": "c", "levels": ["a", "b", "c"]}
    assert layer["data"][0] == {"x": 1, "y": 3, "z": 10, "zGroup": "a"}
    assert layer["data"][-1] == {"x": 7, "y": 2, "z": 70, "zGroup": "c"}


@pytest.mark.parametrize(
    ("marker", "label"),
    [
        pytest.param(
            {"color": [1, 2], "colorbar": {"title": {"text": "Depth (m)"}}},
            "Depth (m)",
            id="the trace's own colour bar",
        ),
        pytest.param(
            {"color": [1, 2], "colorbar": {"title": "Depth (m)"}},
            "Depth (m)",
            id="a colour bar titled with a string",
        ),
        pytest.param({"color": [1, 2]}, "Color", id="an untitled colour scale"),
        pytest.param({"size": [1, 2]}, "Size", id="an unnamed size"),
        pytest.param({"color": np.array([1.0, 2.0])}, "Color", id="a numpy array"),
    ],
)
def test_the_measurement_is_named_from_what_the_chart_shows(marker, label):
    (layer,) = _layers(go.Figure(_markers(marker=marker)))

    assert layer["axes"]["z"] == {"label": label}
    assert [point["z"] for point in layer["data"]] == [1, 2]


def test_a_shared_colour_axis_names_the_measurement():
    fig = go.Figure(_markers(marker={"color": [1, 2], "coloraxis": "coloraxis2"}))
    fig.update_layout(coloraxis2={"colorbar": {"title": {"text": "Salinity"}}})

    (layer,) = _layers(fig)

    assert layer["axes"]["z"] == {"label": "Salinity"}


@pytest.mark.parametrize(
    "marker",
    [
        pytest.param({"size": 12}, id="a constant size"),
        pytest.param({"color": "red"}, id="a colour"),
        pytest.param({"color": ["red", "blue"]}, id="a colour per point"),
        pytest.param({"color": "red", "size": 12}, id="constant colour and size"),
        pytest.param({}, id="no marker styling"),
    ],
)
def test_styling_that_is_not_data_adds_nothing(marker):
    (layer,) = _layers(go.Figure(_markers(marker=marker)))

    assert set(layer["axes"]) == {"x", "y"}
    assert layer["data"] == [{"x": 1, "y": 2}, {"x": 2, "y": 1}]


def test_a_point_with_no_measurement_omits_the_key():
    fig = go.Figure(
        go.Scatter(
            x=[1, 2, 3],
            y=[3, 2, 1],
            mode="markers",
            marker={"color": np.array([0.5, np.nan, np.inf])},
        )
    )

    (layer,) = _layers(fig)

    # Left out, not sent as null: `_layers` would have refused a NaN.
    assert layer["data"] == [
        {"x": 1, "y": 3, "z": 0.5},
        {"x": 2, "y": 2},
        {"x": 3, "y": 1},
    ]


def test_a_group_without_the_measurement_still_joins_the_layer():
    fig = go.Figure(
        [_markers("a", marker={"size": [5, 9]}), _markers("b", marker={"size": 7})]
    )

    (layer,) = _layers(fig)

    assert layer["axes"]["z"] == {"label": "Size"}
    assert layer["data"] == [
        {"x": 1, "y": 2, "z": 5, "zGroup": "a"},
        {"x": 2, "y": 1, "z": 9, "zGroup": "a"},
        {"x": 1, "y": 2, "zGroup": "b"},
        {"x": 2, "y": 1, "zGroup": "b"},
    ]


def test_the_grid_keeps_its_ranges_beside_the_measurement():
    fig = px.scatter(FRAME, x="x", y="y", color="w")
    fig.update_xaxes(dtick=1)
    fig.update_yaxes(dtick=2)

    (layer,) = _layers(fig)

    assert layer["axes"]["x"] == {"label": "x", "min": 1, "max": 7, "tickStep": 1}
    assert layer["axes"]["z"] == {"label": "w"}


# -- a scatterplot matrix ---------------------------------------------------


def test_a_matrix_split_by_colour_is_one_layer_a_panel():
    fig = px.scatter_matrix(FRAME, dimensions=["x", "y"], color="c")

    schema = PlotlyMaidr(fig)._flatten_maidr()
    grid = schema["subplots"]

    assert [[len(cell["layers"]) for cell in row] for row in grid] == [[1, 1], [1, 1]]
    layer = grid[1][0]["layers"][0]
    assert layer["scatterGroups"] == {"label": "c", "levels": ["a", "b", "c"]}
    assert [point["zGroup"] for point in layer["data"]] == list("aabbbcc")
    assert [(point["x"], point["y"]) for point in layer["data"]] == list(
        zip(FRAME["x"], FRAME["y"])
    )
    json.dumps(schema, allow_nan=False)


def test_a_matrix_on_a_colour_scale_carries_the_measurement():
    fig = px.scatter_matrix(FRAME, dimensions=["x", "y"], color="w")

    for layer in _layers(fig):
        assert layer["axes"]["z"] == {"label": "w"}
        assert [point["z"] for point in layer["data"]] == list(FRAME["w"])


def test_matrices_of_different_dimensions_stay_apart():
    fig = go.Figure(
        [
            go.Splom(
                name="a",
                dimensions=[{"label": "p", "values": [1, 2]}],
            ),
            go.Splom(
                name="b",
                dimensions=[{"label": "q", "values": [3, 4]}],
            ),
        ]
    )

    layers = _layers(fig)

    assert len(layers) == 2
    assert all("scatterGroups" not in layer for layer in layers)
