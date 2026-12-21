"""A Bokeh scatter's third variable: a measurement, a category, or both.

maidr.js 5.2 (xability/maidr#1938) hears a numeric ``z`` on a point as
distance and gives each ``zGroup`` an instrument and a view of its own. The
Bokeh document keeps the columns a colour mapper, a size or a legend read,
so each point is given the value its own source row holds.
"""

from __future__ import annotations

import json
import warnings

import pytest

pytest.importorskip("bokeh")

from bokeh.models import (  # noqa: E402
    CDSView,
    ColorBar,
    ColumnDataSource,
    IndexFilter,
    LinearColorMapper,
    LogColorMapper,
)
from bokeh.plotting import figure  # noqa: E402
from bokeh.transform import factor_cmap, linear_cmap, transform  # noqa: E402

from maidr.bokeh.bokeh_maidr import BokehMaidr  # noqa: E402

NAN = float("nan")
PALETTE = ["red", "green", "blue"]


def _source(**extra) -> ColumnDataSource:
    """Six rows; the fourth has no ``y`` and is never drawn."""
    return ColumnDataSource(
        {
            "x": [1, 2, 3, 4, 5, 6],
            "y": [2, 5, 3, NAN, 7, 1],
            "team": ["bay", "cape", "bay", "inlet", "cape", "inlet"],
            "mass": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
            "paint": ["red", "blue", "red", "green", "blue", "green"],
            **extra,
        }
    )


def _read(model) -> tuple[list[dict], dict]:
    """The layers as the page receives them, and the highlight map."""
    built = BokehMaidr(model)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # ``allow_nan=False``: a bare NaN is not JSON and stops the page.
        schema = json.loads(json.dumps(built._flatten_maidr(), allow_nan=False))
    layers = [
        layer
        for row_ in schema["subplots"]
        for cell in row_
        for layer in cell["layers"]
    ]
    return layers, built._highlight_map({})


def _only(model) -> dict:
    layers, _ = _read(model)
    assert len(layers) == 1, layers
    return layers[0]


def _column(layer: dict, key: str) -> list:
    return [point.get(key) for point in layer["data"]]


class TestGroups:
    def test_a_legend_group_names_each_point_s_group(self):
        p = figure()
        p.scatter(
            "x", "y", source=_source(), legend_group="team",
            color=factor_cmap("team", PALETTE, ["bay", "cape", "inlet"]),
        )
        layer = _only(p)
        assert layer["type"] == "point"
        assert layer["scatterGroups"] == {
            "label": "team",
            "levels": ["bay", "cape", "inlet"],
        }
        assert layer["axes"]["z"] == {"label": "team"}
        # The fourth row is not drawn, and takes its group with it.
        assert layer["data"] == [
            {"x": 1, "y": 2, "zGroup": "bay"},
            {"x": 2, "y": 5, "zGroup": "cape"},
            {"x": 3, "y": 3, "zGroup": "bay"},
            {"x": 5, "y": 7, "zGroup": "cape"},
            {"x": 6, "y": 1, "zGroup": "inlet"},
        ]
        assert "name" not in layer

    def test_a_legend_group_is_found_without_a_colour_mapper(self):
        p = figure()
        p.scatter("x", "y", source=_source(), legend_group="team", color="paint")
        layer = _only(p)
        assert layer["scatterGroups"]["label"] == "team"
        assert _column(layer, "zGroup") == ["bay", "cape", "bay", "cape", "inlet"]

    def test_a_legend_field_is_read_in_the_order_the_legend_lists_it(self):
        p = figure()
        p.scatter("x", "y", source=_source(team=list("cbacba")), legend_field="team")
        layer = _only(p)
        # BokehJS lists a field's values as they first occur in the source.
        assert layer["scatterGroups"] == {"label": "team", "levels": ["c", "b", "a"]}
        assert _column(layer, "zGroup") == ["c", "b", "a", "b", "a"]

    def test_the_legend_s_title_names_the_variable(self):
        p = figure()
        p.scatter("x", "y", source=_source(), legend_field="team")
        p.legend.title = "Survey team"
        layer = _only(p)
        assert layer["scatterGroups"]["label"] == "Survey team"
        assert layer["axes"]["z"] == {"label": "Survey team"}

    def test_a_categorical_colour_mapper_groups_without_a_legend(self):
        p = figure()
        p.scatter(
            "x", "y", source=_source(),
            color=factor_cmap("team", PALETTE, ["inlet", "bay", "cape"]),
        )
        layer = _only(p)
        assert layer["scatterGroups"] == {
            "label": "team",
            "levels": ["inlet", "bay", "cape"],
        }
        assert _column(layer, "zGroup") == ["bay", "cape", "bay", "cape", "inlet"]

    def test_a_level_no_drawn_point_has_is_left_out(self):
        p = figure()
        p.scatter(
            "x", "y", source=_source(team=list("aabcbb")), legend_field="team",
        )
        # ``c`` is only on the row with no ``y``.
        assert _only(p)["scatterGroups"]["levels"] == ["a", "b"]

    def test_one_group_is_not_a_grouping(self):
        p = figure()
        p.scatter("x", "y", source=_source(team=["bay"] * 6), legend_group="team")
        layer = _only(p)
        assert "scatterGroups" not in layer
        assert "z" not in layer["axes"]
        assert all(set(point) == {"x", "y"} for point in layer["data"])

    def test_a_view_filter_keeps_each_point_with_its_own_row(self):
        p = figure()
        renderer = p.scatter(
            "x", "y", source=_source(), legend_field="team", size="mass",
            view=CDSView(filter=IndexFilter([5, 3, 1, 0])),
        )
        layers, highlight = _read(p)
        (layer,) = layers
        assert layer["data"] == [
            {"x": 1, "y": 2, "z": 10.0, "zGroup": "bay"},
            {"x": 2, "y": 5, "z": 20.0, "zGroup": "cape"},
            {"x": 6, "y": 1, "z": 60.0, "zGroup": "inlet"},
        ]
        # maidr.js names a point by its index into ``data``, in a group's
        # view as in the whole cloud; the page turns that into a source row.
        assert highlight[layer["id"]] == {
            "kind": "points",
            "points": [[renderer.id, 0], [renderer.id, 1], [renderer.id, 5]],
        }


class TestLegendLabelSeries:
    def _plot(self):
        p = figure()
        renderers = [
            p.scatter([1, 3], [2, 3], legend_label="bay", color="red"),
            p.scatter([2, NAN, 5], [5, 6, 7], legend_label="cape", color="blue"),
            p.scatter([6], [1], legend_label="inlet", color="green"),
        ]
        return p, renderers

    def test_one_scatter_per_legend_label_is_one_grouped_layer(self):
        p, renderers = self._plot()
        layers, highlight = _read(p)
        (layer,) = layers
        assert layer["scatterGroups"] == {"levels": ["bay", "cape", "inlet"]}
        assert "z" not in layer["axes"]
        assert "name" not in layer
        assert layer["data"] == [
            {"x": 1, "y": 2, "zGroup": "bay"},
            {"x": 3, "y": 3, "zGroup": "bay"},
            {"x": 2, "y": 5, "zGroup": "cape"},
            {"x": 5, "y": 7, "zGroup": "cape"},
            {"x": 6, "y": 1, "zGroup": "inlet"},
        ]
        bay, cape, inlet = (r.id for r in renderers)
        # Each index names the renderer and source row that drew the point.
        assert highlight[layer["id"]] == {
            "kind": "points",
            "points": [[bay, 0], [bay, 1], [cape, 0], [cape, 2], [inlet, 0]],
        }

    def test_the_legend_s_title_names_the_series(self):
        p, _ = self._plot()
        p.legend.title = "Team"
        layer = _only(p)
        assert layer["scatterGroups"] == {
            "label": "Team",
            "levels": ["bay", "cape", "inlet"],
        }
        assert layer["axes"]["z"] == {"label": "Team"}

    def test_series_sized_by_the_same_column_keep_their_measurement(self):
        p = figure()
        for team in ("bay", "cape"):
            source = ColumnDataSource({"x": [1, 2], "y": [3, 4], "mass": [5.0, 9.0]})
            p.scatter("x", "y", source=source, size="mass", legend_label=team)
        layer = _only(p)
        assert layer["axes"]["z"] == {"label": "mass"}
        assert _column(layer, "z") == [5.0, 9.0, 5.0, 9.0]
        assert _column(layer, "zGroup") == ["bay", "bay", "cape", "cape"]

    def test_series_that_disagree_about_the_measurement_carry_none(self):
        p = figure()
        source = ColumnDataSource({"x": [1, 2], "y": [3, 4], "mass": [5.0, 9.0]})
        p.scatter("x", "y", source=source, size="mass", legend_label="bay")
        p.scatter([3, 4], [1, 2], legend_label="cape")
        layer = _only(p)
        assert "z" not in layer["axes"]
        assert _column(layer, "z") == [None] * 4
        assert layer["scatterGroups"] == {"levels": ["bay", "cape"]}

    def test_one_labelled_scatter_is_still_a_named_layer(self):
        p = figure()
        p.scatter([1, 2], [3, 4], legend_label="observed")
        p.scatter([1, 2], [4, 5])
        layers, _ = _read(p)
        assert [layer.get("name") for layer in layers] == ["observed", None]
        assert all("scatterGroups" not in layer for layer in layers)

    def test_scatters_on_different_ranges_are_not_merged(self):
        from bokeh.models import LinearAxis, Range1d

        p = figure()
        p.extra_y_ranges = {"other": Range1d(0, 100)}
        p.add_layout(LinearAxis(y_range_name="other"), "right")
        p.scatter([1, 2], [3, 4], legend_label="left")
        p.scatter([1, 2], [30, 40], legend_label="right", y_range_name="other")
        layers, _ = _read(p)
        assert [layer.get("name") for layer in layers] == ["left", "right"]


class TestDepth:
    def test_a_continuous_colour_is_read_as_the_column_s_own_values(self):
        p = figure()
        p.scatter(
            "x", "y", source=_source(),
            color=linear_cmap("mass", "Viridis256", 10, 60),
        )
        layer = _only(p)
        assert layer["axes"]["z"] == {"label": "mass"}
        assert _column(layer, "z") == [10.0, 20.0, 30.0, 50.0, 60.0]
        assert "scatterGroups" not in layer

    @pytest.mark.parametrize("mapper_type", [LinearColorMapper, LogColorMapper])
    def test_a_colour_bar_s_title_names_the_measurement(self, mapper_type):
        mapper = mapper_type(palette="Viridis256", low=10, high=60)
        p = figure()
        p.scatter("x", "y", source=_source(), color=transform("mass", mapper))
        p.add_layout(ColorBar(color_mapper=mapper, title="Mass (g)"), "right")
        layer = _only(p)
        assert layer["axes"]["z"] == {"label": "Mass (g)"}
        # The numbers the source holds, not a logarithm or a colour.
        assert _column(layer, "z") == [10.0, 20.0, 30.0, 50.0, 60.0]

    @pytest.mark.parametrize("glyph, prop", [("scatter", "size"), ("circle", "radius")])
    def test_a_size_column_is_read_when_its_values_differ(self, glyph, prop):
        p = figure()
        getattr(p, glyph)("x", "y", source=_source(), **{prop: "mass"})
        layer = _only(p)
        assert layer["axes"]["z"] == {"label": "mass"}
        assert _column(layer, "z") == [10.0, 20.0, 30.0, 50.0, 60.0]

    def test_a_colour_is_read_before_a_size(self):
        p = figure()
        p.scatter(
            "x", "y", source=_source(depth=[1, 2, 3, 4, 5, 6]), size="depth",
            color=linear_cmap("mass", "Viridis256", 10, 60),
        )
        layer = _only(p)
        assert layer["axes"]["z"] == {"label": "mass"}
        assert _column(layer, "z") == [10.0, 20.0, 30.0, 50.0, 60.0]

    @pytest.mark.parametrize(
        "styling",
        [
            {"size": 12},
            {"color": "paint"},
            {"size": "same"},
            {"color": "navy", "size": 4},
        ],
        ids=["fixed-size", "colour-names", "one-size", "fixed-both"],
    )
    def test_a_style_that_is_not_a_measurement_adds_nothing(self, styling):
        p = figure()
        p.scatter("x", "y", source=_source(same=[8.0] * 6), **styling)
        layer = _only(p)
        assert set(layer["axes"]) == {"x", "y"}
        assert "scatterGroups" not in layer
        assert all(set(point) == {"x", "y"} for point in layer["data"])

    def test_a_point_with_no_measurement_carries_no_z(self):
        p = figure()
        p.scatter(
            "x", "y", size="mass",
            source=_source(mass=[10.0, NAN, 30.0, 40.0, None, 60.0]),
        )
        layer = _only(p)
        assert layer["data"] == [
            {"x": 1, "y": 2, "z": 10.0},
            {"x": 2, "y": 5},
            {"x": 3, "y": 3, "z": 30.0},
            {"x": 5, "y": 7},
            {"x": 6, "y": 1, "z": 60.0},
        ]

    def test_groups_and_a_measurement_travel_together(self):
        p = figure()
        p.scatter(
            "x", "y", source=_source(), size="mass", legend_group="team",
            color=factor_cmap("team", PALETTE, ["bay", "cape", "inlet"]),
        )
        layer = _only(p)
        # ``z`` names the measurement; the grouping is named on its legend.
        assert layer["axes"]["z"] == {"label": "mass"}
        assert layer["scatterGroups"] == {
            "label": "team",
            "levels": ["bay", "cape", "inlet"],
        }
        assert layer["data"] == [
            {"x": 1, "y": 2, "z": 10.0, "zGroup": "bay"},
            {"x": 2, "y": 5, "z": 20.0, "zGroup": "cape"},
            {"x": 3, "y": 3, "z": 30.0, "zGroup": "bay"},
            {"x": 5, "y": 7, "z": 50.0, "zGroup": "cape"},
            {"x": 6, "y": 1, "z": 60.0, "zGroup": "inlet"},
        ]

    def test_a_date_axis_is_grouped_and_measured_the_same_way(self):
        import pandas as pd

        dates = list(pd.date_range("2024-01-01", periods=6))
        p = figure(x_axis_type="datetime")
        p.scatter(
            "x", "y", source=_source(x=dates), size="mass", legend_field="team",
        )
        layer = _only(p)
        assert _column(layer, "x")[0].startswith("2024-01-01")
        assert _column(layer, "z") == [10.0, 20.0, 30.0, 50.0, 60.0]
        assert _column(layer, "zGroup") == ["bay", "cape", "bay", "cape", "inlet"]
