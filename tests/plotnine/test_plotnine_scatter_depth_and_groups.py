"""A ``geom_point``'s third variable: its group and its measurement.

maidr.js 5.2 reads a point's numeric ``z`` as distance and its ``zGroup`` as
the category it belongs to, giving each category an instrument and a view of
its own (xability/maidr#1938). plotnine keeps the values each aesthetic was
given beside the colours and sizes it drew them as, so both are read exactly:
the legend's names in the legend's order, and the measurement in the data's
own units. Each reading is pinned here, with the order of the points held to
the order of the markers the selector matches.
"""

from __future__ import annotations

import json
import re
import warnings

import numpy as np
import pandas as pd
import pytest

plotnine = pytest.importorskip("plotnine")

from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402
from plotnine import (  # noqa: E402
    aes,
    facet_wrap,
    geom_point,
    ggplot,
    labs,
    scale_color_continuous,
    scale_color_discrete,
    scale_color_identity,
    scale_size_continuous,
)

from maidr.plotnine import PlotnineMaidr  # noqa: E402

#: Rows in no group's order, a legend order that is not alphabetical, and
#: values no two points share, so a point is known by any one of them.
POINTS = pd.DataFrame(
    {
        "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        "y": [3.0, 1.0, 4.0, 1.5, 5.0, 9.0],
        "team": pd.Categorical(
            ["bay", "cape", "inlet", "bay", "cape", "inlet"],
            categories=["inlet", "bay", "cape"],
        ),
        "kind": ["u", "v", "u", "v", "u", "v"],
        "depth": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "mass": [1.0, 10.0, 100.0, 1000.0, 10.0, 100.0],
        "paint": ["red", "blue", "red", "blue", "red", "blue"],
    }
)


def _read(plot) -> tuple[list[dict], etree._Element]:
    """Render ``plot`` once; return its layers and the SVG that embeds them."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        html = str(PlotnineMaidr(plot).render(use_cdn=False))
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None, "no chart was rendered"
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    schema = json.loads(root.get("maidr"))
    layers = [
        layer for row in schema["subplots"] for cell in row for layer in cell["layers"]
    ]
    for layer in layers:
        # Nothing maidr.js would read as a number that is not one.
        json.dumps(layer, allow_nan=False)
    return layers, root


def _only(plot) -> dict:
    (layer,) = _read(plot)[0]
    return layer


def _centres(root, selector: str) -> np.ndarray:
    """Where each marker the selector matches was drawn, in document order."""
    centres = []
    for mark in CSSSelector(selector)(root):
        if mark.tag == "use":
            centres.append((float(mark.get("x")), float(mark.get("y"))))
        else:
            numbers = re.findall(r"-?\d+\.?\d*(?:e-?\d+)?", mark.get("d"))
            xy = np.asarray(numbers, dtype=float).reshape(-1, 2)
            centres.append(tuple((xy.min(axis=0) + xy.max(axis=0)) / 2))
    return np.asarray(centres)


def _miss(layer: dict, root) -> float:
    """
    How far the matched markers are from the layer's points, in order.

    maidr.js outlines the n-th marker the selector matches for the n-th
    point. On linear axes the markers are a straight-line image of the
    points, so the worst residual of that fit is ~0 exactly when the two are
    in one order.
    """
    marks = _centres(root, layer["selectors"])
    assert len(marks) == len(layer["data"]), "not one marker for every point"
    worst = 0.0
    for key, drawn in (("x", marks[:, 0]), ("y", marks[:, 1])):
        values = [point[key] for point in layer["data"]]
        design = np.column_stack([values, np.ones(len(values))])
        fit = np.linalg.lstsq(design, drawn, rcond=None)[0]
        worst = max(worst, float(np.abs(design @ fit - drawn).max()))
    return worst


# --------------------------------------------------------------------------
# Groups
# --------------------------------------------------------------------------


@pytest.mark.parametrize("aesthetic", ["color", "colour", "fill", "shape"])
def test_a_discrete_aesthetic_names_each_points_group(aesthetic):
    plot = ggplot(POINTS, aes("x", "y", **{aesthetic: "team"})) + geom_point()
    layers, root = _read(plot)
    (layer,) = layers

    assert layer["type"] == "point"
    # The legend's title and its order, which is the categories' own.
    assert layer["scatterGroups"] == {
        "label": "team",
        "levels": ["inlet", "bay", "cape"],
    }
    by_x = {point["x"]: point["zGroup"] for point in layer["data"]}
    assert by_x == dict(zip(POINTS["x"], POINTS["team"]))
    # A group is no measurement: `z` is left for a number.
    assert all("z" not in point for point in layer["data"])
    assert "z" not in layer["axes"]
    assert _miss(layer, root) < 0.01


def test_points_drawn_a_scatter_per_shape_are_read_in_the_order_drawn():
    """plotnine draws one collection per shape, in the order of the shapes."""
    plot = ggplot(POINTS, aes("x", "y", shape="team")) + geom_point()
    layers, root = _read(plot)
    (layer,) = layers

    assert layer["selectors"].count("> path") == 3
    assert [point["x"] for point in layer["data"]] != list(POINTS["x"])
    assert sorted(point["x"] for point in layer["data"]) == list(POINTS["x"])
    assert _miss(layer, root) < 0.01


def test_the_groups_are_titled_and_named_as_the_legend_shows_them():
    plot = (
        ggplot(POINTS, aes("x", "y", color="team"))
        + geom_point()
        + labs(color="Survey team")
    )
    assert _only(plot)["scatterGroups"]["label"] == "Survey team"

    renamed = plot + scale_color_discrete(
        name="Crew", labels=["Inlet crew", "Bay crew", "Cape crew"]
    )
    layer = _only(renamed)
    assert layer["scatterGroups"] == {
        "label": "Crew",
        "levels": ["Inlet crew", "Bay crew", "Cape crew"],
    }
    assert [p["zGroup"] for p in layer["data"]][:3] == [
        "Bay crew",
        "Cape crew",
        "Inlet crew",
    ]


def test_colour_names_the_group_before_shape_does():
    plot = ggplot(POINTS, aes("x", "y", color="team", shape="kind")) + geom_point()
    layers, root = _read(plot)
    (layer,) = layers

    assert layer["scatterGroups"]["label"] == "team"
    by_x = {point["x"]: point["zGroup"] for point in layer["data"]}
    assert by_x == dict(zip(POINTS["x"], POINTS["team"]))
    assert _miss(layer, root) < 0.01


def test_every_facet_panel_carries_the_whole_legend():
    """A level keeps its place, and so its instrument, on every panel."""
    plot = (
        ggplot(POINTS, aes("x", "y", color="team", size="depth"))
        + geom_point()
        + facet_wrap("kind")
    )
    layers, root = _read(plot)

    assert [layer["type"] for layer in layers] == ["point", "point"]
    assert [layer["title"] for layer in layers] == ["kind = u", "kind = v"]
    for layer, kind in zip(layers, ("u", "v")):
        rows = POINTS[POINTS["kind"] == kind]
        assert layer["scatterGroups"] == {
            "label": "team",
            "levels": ["inlet", "bay", "cape"],
        }
        assert layer["axes"]["z"] == {"label": "depth"}
        assert [(p["x"], p["z"], p["zGroup"]) for p in layer["data"]] == list(
            zip(rows["x"], rows["depth"], rows["team"])
        )
        assert _miss(layer, root) < 0.01


def test_a_point_of_no_group_says_nothing_of_it():
    frame = POINTS.assign(team=["bay", None, "inlet", "bay", None, "inlet"])
    layer = _only(ggplot(frame, aes("x", "y", color="team")) + geom_point())

    assert layer["scatterGroups"]["levels"] == ["bay", "inlet"]
    assert [p.get("zGroup") for p in layer["data"]] == [
        "bay",
        None,
        "inlet",
        "bay",
        None,
        "inlet",
    ]
    assert all("zGroup" not in p for p in layer["data"] if p["x"] in (2.0, 5.0))


# --------------------------------------------------------------------------
# Depth
# --------------------------------------------------------------------------


@pytest.mark.parametrize("aesthetic", ["color", "fill", "size"])
def test_a_continuous_aesthetic_is_the_points_measurement(aesthetic):
    plot = (
        ggplot(POINTS, aes("x", "y", **{aesthetic: "depth"}))
        + geom_point()
        + labs(**{aesthetic: "Depth (m)"})
    )
    layers, root = _read(plot)
    (layer,) = layers

    assert layer["axes"]["z"] == {"label": "Depth (m)"}
    # The data's own values, not the colours or the marker sizes drawn.
    assert [point["z"] for point in layer["data"]] == list(POINTS["depth"])
    assert "scatterGroups" not in layer
    assert all("zGroup" not in point for point in layer["data"])
    assert _miss(layer, root) < 0.01


def test_colour_is_the_measurement_before_size_is():
    plot = ggplot(POINTS, aes("x", "y", color="depth", size="mass")) + geom_point()
    layer = _only(plot)

    assert layer["axes"]["z"] == {"label": "depth"}
    assert [point["z"] for point in layer["data"]] == list(POINTS["depth"])


def test_a_group_and_a_measurement_are_read_together():
    plot = (
        ggplot(POINTS, aes("x", "y", color="team", size="depth"))
        + geom_point()
        + labs(color="Team", size="Depth (m)")
    )
    layers, root = _read(plot)
    (layer,) = layers

    assert layer["axes"]["z"] == {"label": "Depth (m)"}
    assert layer["scatterGroups"] == {
        "label": "Team",
        "levels": ["inlet", "bay", "cape"],
    }
    assert [(p["x"], p["z"], p["zGroup"]) for p in layer["data"]] == list(
        zip(POINTS["x"], POINTS["depth"], POINTS["team"])
    )
    assert _miss(layer, root) < 0.01


@pytest.mark.parametrize(
    "scale",
    [
        scale_color_continuous(trans="log10", name="Mass (kg)"),
        scale_size_continuous(trans="log10", name="Mass (kg)"),
    ],
)
def test_a_transformed_scale_is_read_in_the_datas_units(scale):
    """The legend of a log scale shows 1000, not 3."""
    (aesthetic,) = scale.aesthetics[:1]
    plot = ggplot(POINTS, aes("x", "y", **{aesthetic: "mass"})) + geom_point() + scale
    layer = _only(plot)

    assert layer["axes"]["z"] == {"label": "Mass (kg)"}
    assert [p["z"] for p in layer["data"]] == pytest.approx(list(POINTS["mass"]))


def test_a_row_plotnine_drops_takes_its_point_and_shifts_no_other():
    """A missing size is no marker: plotnine removes the row before it draws."""
    frame = POINTS.assign(depth=[10.0, np.nan, 30.0, 40.0, 50.0, 60.0])
    plot = ggplot(frame, aes("x", "y", color="team", size="depth")) + geom_point()
    layers, root = _read(plot)
    (layer,) = layers

    kept = frame.dropna(subset=["depth"])
    assert [(p["x"], p["z"], p["zGroup"]) for p in layer["data"]] == list(
        zip(kept["x"], kept["depth"], kept["team"])
    )
    assert _miss(layer, root) < 0.01


def test_a_missing_measurement_is_left_out_not_written_as_null():
    """A missing fill still draws its point, in the scale's ``na_value``."""
    frame = POINTS.assign(depth=[10.0, np.nan, 30.0, 40.0, 50.0, 60.0])
    layers, root = _read(ggplot(frame, aes("x", "y", fill="depth")) + geom_point())
    (layer,) = layers

    assert [point.get("z") for point in layer["data"]] == [
        10.0,
        None,
        30.0,
        40.0,
        50.0,
        60.0,
    ]
    assert "z" not in layer["data"][1]
    assert _miss(layer, root) < 0.01


# --------------------------------------------------------------------------
# What adds nothing
# --------------------------------------------------------------------------


def test_a_style_set_outside_aes_adds_nothing():
    plot = ggplot(POINTS, aes("x", "y")) + geom_point(color="red", size=4, shape="s")
    layer = _only(plot)

    assert set(layer["axes"]) == {"x", "y"}
    assert "scatterGroups" not in layer
    assert all(set(point) == {"x", "y"} for point in layer["data"])


def test_an_identity_scale_is_a_paint_and_names_no_group():
    plot = (
        ggplot(POINTS, aes("x", "y", color="paint"))
        + geom_point()
        + scale_color_identity()
    )
    layer = _only(plot)

    assert "scatterGroups" not in layer
    assert all(set(point) == {"x", "y"} for point in layer["data"])
