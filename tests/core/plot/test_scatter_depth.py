"""A scatter's numeric third value is read as ``z`` (xability/maidr#1938).

maidr.js 5.2 sounds a point's numeric ``z`` as distance -- the smallest
value close, larger ones softer and further into the room -- and reads the
number itself on the point. A bubble chart's sizes and a color scale's
values are that third value, and until now neither left the figure: the
points were announced as ``x`` and ``y`` alone.

What is asserted throughout is that ``z`` is the number the *call was
given*, never what it was drawn as. A color resolved to RGBA or a seaborn
size mapped to points squared is a paint, and a reader told a paint has been
told nothing; where only the paint can be had, no ``z`` is emitted.
"""

from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import seaborn as sns  # noqa: E402
import seaborn.objects as so  # noqa: E402

from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402

FRAME = pd.DataFrame(
    {
        "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        "y": [3.0, 1.0, 4.0, 1.0, 5.0, 9.0],
        "team": ["bay", "cape", "bay", "cape", "bay", "cape"],
        "depth": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "temp": [0.5, 1.5, 2.5, 3.5, 4.5, 5.5],
    }
)


@pytest.fixture(autouse=True)
def _close_figures():
    """Close every figure a test opened, so state cannot leak between them."""
    yield
    plt.close("all")


def _point_layer(fig) -> dict:
    """
    The one ``point`` layer a figure registered.

    Parameters
    ----------
    fig : matplotlib.figure.Figure
        The figure to read.

    Returns
    -------
    dict
        The layer, as it is written into the page.
    """
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    layers = [
        layer
        for row in grid
        for cell in row
        for layer in cell["layers"]
        if layer[MaidrKey.TYPE] == PlotType.SCATTER
    ]
    assert len(layers) == 1
    # What a browser parses, so a bare NaN fails here as it would there.
    return json.loads(json.dumps(layers[0], allow_nan=False))


def _z(layer: dict) -> list:
    """Each point's ``z``, ``None`` where it has none."""
    return [point.get("z") for point in layer["data"]]


def test_a_color_array_is_read_with_its_colorbar_s_label():
    """``c=`` numbers stay on the collection, and the colorbar names them."""
    fig, ax = plt.subplots()
    points = ax.scatter(FRAME["x"], FRAME["y"], c=FRAME["depth"])
    # Added after the points registered: the label is read at render.
    fig.colorbar(points, label="Depth (m)")

    layer = _point_layer(fig)

    assert _z(layer) == list(FRAME["depth"])
    assert layer["axes"]["z"] == {"label": "Depth (m)"}
    assert "scatterGroups" not in layer


def test_a_color_array_is_named_by_the_title_of_its_legend():
    """``legend_elements`` stands in for a colorbar where values are few."""
    fig, ax = plt.subplots()
    points = ax.scatter(FRAME["x"], FRAME["y"], c=[-1, 0, 0, 1, 1, 1])
    ax.legend(*points.legend_elements(), title="Cluster")

    assert _point_layer(fig)["axes"]["z"]["label"] == "Cluster"


def test_a_legend_of_the_sizes_does_not_name_the_colors():
    """The title belongs to the colors only if the swatches are the points'."""
    fig, ax = plt.subplots()
    points = ax.scatter(FRAME["x"], FRAME["y"], c=FRAME["temp"], s=FRAME["depth"])
    ax.legend(*points.legend_elements(prop="sizes"), title="Depth")

    assert _point_layer(fig)["axes"]["z"]["label"] == "Color"


def test_a_color_array_without_a_colorbar_is_still_read():
    fig, ax = plt.subplots()
    ax.scatter(FRAME["x"], FRAME["y"], c=FRAME["depth"])

    layer = _point_layer(fig)

    assert _z(layer) == list(FRAME["depth"])
    assert layer["axes"]["z"] == {"label": "Color"}


def test_bubble_sizes_are_read_when_they_differ():
    fig, ax = plt.subplots()
    ax.scatter(FRAME["x"], FRAME["y"], s=FRAME["depth"])

    layer = _point_layer(fig)

    assert _z(layer) == list(FRAME["depth"])
    assert layer["axes"]["z"] == {"label": "Size"}


def test_a_color_array_is_read_before_the_sizes():
    """One ``z`` a point: the color scale's, which a colorbar can name."""
    fig, ax = plt.subplots()
    ax.scatter(FRAME["x"], FRAME["y"], c=FRAME["temp"], s=FRAME["depth"])

    assert _z(_point_layer(fig)) == list(FRAME["temp"])


@pytest.mark.parametrize(
    "styling",
    [
        {},
        {"s": 40},
        {"s": [40] * len(FRAME)},
        {"c": "tab:blue"},
        {"c": ["r", "g", "b", "r", "g", "b"]},
        {"c": np.linspace(0, 1, len(FRAME) * 4).reshape(-1, 4)},
    ],
    ids=["plain", "one size", "equal sizes", "one color", "color names", "rgba rows"],
)
def test_a_style_that_is_not_a_measurement_adds_nothing(styling):
    """A constant size and a color given as a color are paints, not data."""
    fig, ax = plt.subplots()
    ax.scatter(FRAME["x"], FRAME["y"], **styling)

    layer = _point_layer(fig)

    assert all(set(point) == {"x", "y"} for point in layer["data"])
    assert "z" not in layer["axes"]


def test_a_point_with_no_measurement_carries_no_z():
    """
    Absent, not ``NaN``: a bare ``NaN`` is not JSON, and stops the chart.

    The point itself is kept, which takes ``plotnonfinite``: without it
    matplotlib does not draw a point whose color value is missing at all.
    """
    depth = FRAME["depth"].copy()
    depth[2] = np.nan
    fig, ax = plt.subplots()
    ax.scatter(FRAME["x"], FRAME["y"], c=depth, plotnonfinite=True)

    layer = _point_layer(fig)

    assert len(layer["data"]) == len(FRAME)
    assert _z(layer) == [10.0, 20.0, None, 40.0, 50.0, 60.0]
    assert "z" not in layer["data"][2]


def test_an_undrawn_point_takes_its_measurement_with_it():
    """``z`` is paired by offset, so a gap in ``x`` shifts nothing."""
    x = FRAME["x"].copy()
    x[1] = np.nan
    fig, ax = plt.subplots()
    ax.scatter(x, FRAME["y"], s=FRAME["depth"])

    layer = _point_layer(fig)

    assert [point["x"] for point in layer["data"]] == [1.0, 3.0, 4.0, 5.0, 6.0]
    assert _z(layer) == [10.0, 30.0, 40.0, 50.0, 60.0]


def test_seaborn_size_is_read_from_the_call_not_from_the_marker_areas():
    """
    seaborn draws ``size=`` as an area between two bounds it chose.

    Those areas are on the collection and the numbers they stand for are
    not, so the numbers are taken from the call -- once its ``x`` and ``y``
    are seen to be the points drawn.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", size="depth")

    layer = _point_layer(ax.figure)

    drawn = ax.collections[0].get_sizes().tolist()
    assert _z(layer) == list(FRAME["depth"])
    assert _z(layer) != drawn
    assert layer["axes"]["z"] == {"label": "depth"}


def test_a_numeric_seaborn_hue_is_read_as_the_scale_it_is():
    """
    A color scale, where the legend samples it rather than listing it.

    Twelve values, so seaborn's legend shows round numbers along the scale
    and most points match none of them. (Given a handful of distinct
    numbers it lists each one, and they are read as the groups the legend
    then shows; ``tests/core/plot/test_scatter_hue_groups.py``.)
    """
    rng = np.random.default_rng(1938)
    frame = pd.DataFrame(
        {
            "x": np.arange(12.0),
            "y": rng.normal(size=12),
            "temp": rng.normal(15.0, 4.0, 12),
        }
    )
    ax = sns.scatterplot(data=frame, x="x", y="y", hue="temp")

    layer = _point_layer(ax.figure)

    assert _z(layer) == list(frame["temp"])
    assert layer["axes"]["z"] == {"label": "temp"}
    assert "scatterGroups" not in layer


def test_groups_and_a_measurement_travel_together():
    """
    Color for the team, size for the depth: an instrument and a distance.

    ``z`` and ``axes.z`` are the measurement's; the team is on ``zGroup``
    and named under ``scatterGroups``, which is where maidr.js looks for a
    grouping's name once ``z`` is a number.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="team", size="depth")

    layer = _point_layer(ax.figure)

    assert _z(layer) == list(FRAME["depth"])
    assert [point["zGroup"] for point in layer["data"]] == list(FRAME["team"])
    assert layer["axes"]["z"] == {"label": "depth"}
    assert layer["scatterGroups"] == {"label": "team", "levels": ["bay", "cape"]}


def test_seaborn_vectors_are_read_as_columns_are():
    ax = sns.scatterplot(
        x=FRAME["x"].to_numpy(), y=FRAME["y"].to_numpy(), size=FRAME["depth"]
    )

    layer = _point_layer(ax.figure)

    assert _z(layer) == list(FRAME["depth"])
    assert layer["axes"]["z"] == {"label": "depth"}


def test_a_row_seaborn_leaves_out_takes_its_measurement_with_it():
    """seaborn drops a row missing any variable; the rest stay in step."""
    frame = FRAME.copy()
    frame.loc[1, "depth"] = np.nan
    frame.loc[4, "y"] = np.nan

    ax = sns.scatterplot(data=frame, x="x", y="y", size="depth")

    layer = _point_layer(ax.figure)

    assert [point["x"] for point in layer["data"]] == [1.0, 3.0, 4.0, 6.0]
    assert _z(layer) == [10.0, 30.0, 40.0, 60.0]


def test_a_seaborn_call_that_does_not_line_up_is_read_without_z():
    """
    A name on the x axis: the drawn positions are slots, not the column.

    Nothing then says row *n* is point *n*, and a measurement on the wrong
    point is worse than none.
    """
    frame = FRAME.assign(x=list("abcdef"))

    ax = sns.scatterplot(data=frame, x="x", y="y", size="depth")

    layer = _point_layer(ax.figure)

    assert len(layer["data"]) == len(frame)
    assert _z(layer) == [None] * len(frame)
    assert "z" not in layer["axes"]


def test_a_categorical_seaborn_size_is_not_a_measurement():
    ax = sns.scatterplot(data=FRAME, x="x", y="y", size="team")

    layer = _point_layer(ax.figure)

    assert _z(layer) == [None] * len(FRAME)
    assert "z" not in layer["axes"]


def test_a_seaborn_objects_point_size_is_not_read_off_the_marks():
    """``so.Dot(pointsize=)`` reaches the layer as mapped areas only."""
    plot = so.Plot(FRAME, x="x", y="y", pointsize="depth").add(so.Dot())
    fig = plt.figure()
    plot.on(fig).plot()

    layer = _point_layer(fig)

    assert _z(layer) == [None] * len(FRAME)


def test_a_point_matplotlib_leaves_out_for_its_color_is_left_out_here():
    """
    ``scatter`` does not draw a point whose ``c=`` is missing.

    It masks the position and keeps the number under the mask, so read
    through the mask the layer held a point with no marker, one more than
    its selector matches.
    """
    depth = FRAME["depth"].copy()
    depth[2] = np.nan
    fig, ax = plt.subplots()
    ax.scatter(FRAME["x"], FRAME["y"], c=depth)

    layer = _point_layer(fig)

    assert [point["x"] for point in layer["data"]] == [1.0, 2.0, 4.0, 5.0, 6.0]
    assert _z(layer) == [10.0, 20.0, 40.0, 50.0, 60.0]


def test_a_vector_indexed_another_way_is_not_paired_by_position():
    """seaborn pairs vectors by index; rows read by position would be wrong."""
    ax = sns.scatterplot(
        x=FRAME["x"], y=FRAME["y"], size=FRAME["depth"].sort_values(ascending=False)
    )

    layer = _point_layer(ax.figure)

    assert _z(layer) == [None] * len(FRAME)


def test_relplot_s_made_up_column_names_are_not_announced():
    """``relplot`` calls the size column ``_size``; the reader is not told so."""
    grid = sns.relplot(data=FRAME, x="x", y="y", size="depth")

    layer = _point_layer(grid.figure)

    assert _z(layer) == list(FRAME["depth"])
    assert layer["axes"]["z"] == {"label": "Size"}


def test_plotnine_s_mapped_sizes_are_not_read_off_the_marks():
    """``import maidr`` alone reads a plotnine chart through ``Axes.scatter``."""
    plotnine = pytest.importorskip("plotnine")

    chart = plotnine.ggplot(FRAME, plotnine.aes("x", "y", size="depth"))
    fig = (chart + plotnine.geom_point()).draw()

    layer = _point_layer(fig)

    assert len(layer["data"]) == len(FRAME)
    assert _z(layer) == [None] * len(FRAME)


def test_a_dropped_row_keeps_groups_and_measurements_in_step():
    """A grouped chart with a row seaborn leaves out: both stay on their points."""
    frame = FRAME.copy()
    frame.loc[2, "depth"] = np.nan

    ax = sns.scatterplot(data=frame, x="x", y="y", hue="team", size="depth")

    layer = _point_layer(ax.figure)
    kept = frame.drop(index=2)

    assert [point["x"] for point in layer["data"]] == list(kept["x"])
    assert _z(layer) == list(kept["depth"])
    assert [point["zGroup"] for point in layer["data"]] == list(kept["team"])
