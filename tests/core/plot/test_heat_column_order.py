"""A heat layer's columns are emitted left to right as drawn (#989).

The column counterpart of #985 (``test_heat_row_order.py``). maidr.js reads a
heat layer's columns and ``data.x`` left to right as drawn; py-maidr emitted
them in the artist's order, the order the x values increase. Measured before
this fix, ``data.x`` and where the first column is drawn:

==========================================  ====================  ========
call                                        ``data.x``            column 0
==========================================  ====================  ========
``imshow(z)``                               0, 1, 2, 3            left
``imshow(z)`` + ``invert_xaxis()``          0, 1, 2, 3            right
``pcolormesh`` / ``pcolor`` /               0.5, 1.5, 2.5, 3.5    right
``pcolorfast`` + ``invert_xaxis()``
``sns.heatmap`` + ``invert_xaxis()``        a, b, c, d            right
``hist2d`` + ``invert_xaxis()``             lowest bin first      right
``pcolormesh([4, 3, 2, 1, 0], y, z)``       3.5, 2.5, 1.5, 0.5    right
``imshow(z, extent=(4, 0, 3, 0))``          3.5, 2.5, 1.5, 0.5    left
Bokeh ``image``, ``Range1d(3, 0)`` x        0.5, 1.5, 2.5         right
Plotly ``autorange="reversed"`` x           c, b, a               left
plotnine ``scale_x_reverse()``              2, 1                  left
==========================================  ====================  ========

The columns (and the x names) are now turned over when the artist's column 0
is drawn to the right of its last, read through the artist's transform, and a
mesh's cell paths are put in the emitted order, rows and columns both. The
keyboard and the outline are measured in a browser by
``tests/browser/test_heat_column_order.py``.
"""

from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("lxml")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402

#: A 3 x 4 grid of distinct values, row 0 first.
GRID = 100 + np.arange(12.0).reshape(3, 4)

#: Decreasing x edges for the same grid, on an upright x axis.
X_DOWN = np.array([4.0, 3.0, 2.0, 1.0, 0.0])
Y_EDGES = np.arange(4.0)


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _heat_layers(figure) -> list[dict]:
    schema = json.loads(json.dumps(FigureManager.get_maidr(figure)._flatten_maidr()))
    return [
        layer
        for row in schema["subplots"]
        for cell in row
        for layer in cell["layers"]
        if layer["type"] == "heat"
    ]


def _only(figure) -> dict:
    (layer,) = _heat_layers(figure)
    return layer["data"]


def _rendered(figure) -> tuple[dict, etree._Element]:
    """Render once; the heat layer the page carries and the SVG."""
    html = maidr.render(figure)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S).group(0)
    root = etree.fromstring(svg.encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    schema = json.loads(root.get("maidr"))
    (layer,) = [
        layer
        for row in schema["subplots"]
        for cell in row
        for layer in cell["layers"]
        if layer["type"] == "heat"
    ]
    return layer, root


def _centre(path) -> tuple[float, float]:
    """The centre of a cell's path, in the SVG's units (y grows down)."""
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.get("d"))]
    xs, ys = numbers[0::2], numbers[1::2]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


# --- the columns, as drawn -------------------------------------------------


@pytest.mark.parametrize(
    "draw, rows, names",
    [
        # (draw, the emitted grid given GRID, the emitted x names)
        (
            lambda ax: (ax.imshow(GRID), ax.invert_xaxis()),
            GRID[:, ::-1],
            ["3", "2", "1", "0"],
        ),
        (
            lambda ax: (ax.pcolormesh(GRID), ax.invert_xaxis()),
            GRID[::-1, ::-1],
            ["3.5", "2.5", "1.5", "0.5"],
        ),
        (
            lambda ax: (ax.pcolor(GRID), ax.invert_xaxis()),
            GRID[::-1, ::-1],
            ["3.5", "2.5", "1.5", "0.5"],
        ),
        (
            lambda ax: (ax.pcolorfast(GRID), ax.invert_xaxis()),
            GRID[::-1, ::-1],
            ["3.5", "2.5", "1.5", "0.5"],
        ),
        (
            lambda ax: (
                sns.heatmap(pd.DataFrame(GRID, columns=list("abcd")), ax=ax),
                ax.invert_xaxis(),
            ),
            GRID[:, ::-1],
            ["d", "c", "b", "a"],
        ),
        # Decided by what is drawn, not by the axis: an upright x axis whose
        # mesh runs from x = 4 down to 0 draws its column 0 on the right.
        (
            lambda ax: ax.pcolormesh(X_DOWN, Y_EDGES, GRID),
            GRID[::-1, ::-1],
            ["0.5", "1.5", "2.5", "3.5"],
        ),
        # Both axes turned over.
        (
            lambda ax: (ax.imshow(GRID), ax.invert_xaxis(), ax.invert_yaxis()),
            GRID[::-1, ::-1],
            ["3", "2", "1", "0"],
        ),
        (
            lambda ax: (ax.pcolormesh(GRID), ax.invert_xaxis(), ax.invert_yaxis()),
            GRID[:, ::-1],
            ["3.5", "2.5", "1.5", "0.5"],
        ),
    ],
    ids=[
        "imshow+invert_xaxis",
        "pcolormesh+invert_xaxis",
        "pcolor+invert_xaxis",
        "pcolorfast+invert_xaxis",
        "sns.heatmap+invert_xaxis",
        "pcolormesh decreasing x edges",
        "imshow both inverted",
        "pcolormesh both inverted",
    ],
)
def test_a_grid_whose_first_column_is_drawn_right_is_turned_round(draw, rows, names):
    figure, ax = plt.subplots()
    draw(ax)

    data = _only(figure)

    assert data["points"] == rows.tolist()
    assert data["x"] == names


def test_hist2d_on_an_inverted_x_axis_reads_its_bins_left_first():
    # Counts by bin, from the lowest x and y: row y = 0.5 is [1, 1, 0] and
    # row y = 1.5 is [0, 1, 1]. Emitted top row first, each row left first.
    figure, ax = plt.subplots()
    ax.hist2d(
        [0.5, 1.5, 1.5, 2.5], [0.5, 0.5, 1.5, 1.5], bins=[[0, 1, 2, 3], [0, 1, 2]]
    )
    ax.invert_xaxis()

    assert _only(figure) == {
        "points": [[1.0, 1.0, 0.0], [0.0, 1.0, 1.0]],
        "x": ["2.5", "1.5", "0.5"],
        "y": ["1.5", "0.5"],
    }


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.imshow(GRID),
        lambda ax: (ax.pcolormesh(GRID), ax.invert_yaxis()),
        lambda ax: sns.heatmap(GRID, ax=ax),
        # The extent runs from x = 4 to 0 and imshow inverts the axis to
        # match, so column 0 is still drawn on the left.
        lambda ax: ax.imshow(GRID, extent=(4, 0, 3, 0)),
    ],
    ids=["imshow", "pcolormesh+invert_yaxis", "sns.heatmap", "imshow extent 4..0"],
)
def test_a_grid_drawn_left_first_keeps_its_columns(draw):
    figure, ax = plt.subplots()
    draw(ax)

    assert _only(figure)["points"] == GRID.tolist()


def test_a_clustermap_turned_round_names_its_columns_with_them():
    # The clustermap patch names every column itself (`name_cells`), in the
    # artist's order; the names turn round with the columns.
    frame = pd.DataFrame(GRID, index=list("abc"), columns=list("ABCD"))
    grid = sns.clustermap(frame)
    rows = grid.dendrogram_row.reordered_ind
    columns = grid.dendrogram_col.reordered_ind
    grid.ax_heatmap.invert_xaxis()

    data = _only(grid.figure)

    assert data["points"] == GRID[rows][:, columns[::-1]].tolist()
    assert data["x"] == [frame.columns[i] for i in columns[::-1]]


# --- the cells the selector resolves to --------------------------------------


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: (ax.pcolormesh(GRID), ax.invert_xaxis()),
        lambda ax: ax.pcolormesh(X_DOWN, Y_EDGES, GRID),
        lambda ax: (ax.pcolormesh(GRID), ax.invert_xaxis(), ax.invert_yaxis()),
        lambda ax: (ax.pcolor(GRID), ax.invert_xaxis()),
        lambda ax: (sns.heatmap(GRID, ax=ax), ax.invert_xaxis()),
        lambda ax: ax.pcolormesh(GRID),
    ],
    ids=[
        "pcolormesh+invert_xaxis",
        "pcolormesh decreasing x edges",
        "pcolormesh both inverted",
        "pcolor+invert_xaxis",
        "sns.heatmap+invert_xaxis",
        "pcolormesh",
    ],
)
def test_the_kth_path_is_the_kth_cell_as_emitted(draw):
    """maidr.js pairs the k-th path with cell k of ``points`` read row by
    row, so the paths run top row first and each row left to right, whichever
    of the two was turned over."""
    figure, ax = plt.subplots()
    draw(ax)

    layer, root = _rendered(figure)
    rows = len(layer["data"]["points"])
    columns = len(layer["data"]["points"][0])
    found = CSSSelector(layer["selectors"])(root)

    assert len(found) == rows * columns
    centres = np.array([_centre(path) for path in found]).reshape(rows, columns, 2)
    # SVG x grows rightwards and y downwards.
    assert np.all(np.diff(centres[:, :, 0], axis=1) > 0)
    assert np.all(np.diff(centres[:, :, 1], axis=0) > 0)


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: (ax.imshow(GRID), ax.invert_xaxis())[0],
        lambda ax: (ax.imshow(GRID), ax.invert_xaxis(), ax.invert_yaxis())[0],
    ],
    ids=["inverted x", "both inverted"],
)
def test_an_image_turned_round_is_outlined(draw):
    figure, ax = plt.subplots()
    image = draw(ax)

    layer, root = _rendered(figure)

    found = CSSSelector(layer["selectors"])(root)
    assert [element.tag for element in found] == ["image"]
    assert found[0].get("id") == image.get_gid()


# --- other emitters ----------------------------------------------------------


def _bokeh_heat(**ranges) -> dict:
    pytest.importorskip("bokeh")
    from bokeh.plotting import figure

    from maidr.bokeh.bokeh_maidr import BokehMaidr

    p = figure(**ranges)
    p.image(
        image=[np.array([[1, 2, 3], [4, 5, 6]])],
        x=0,
        y=10,
        dw=3,
        dh=2,
        palette="Viridis256",
    )
    (layer,) = [
        layer
        for row in json.loads(json.dumps(BokehMaidr(p)._flatten_maidr()))["subplots"]
        for cell in row
        for layer in cell["layers"]
    ]
    return layer["data"]


def test_a_bokeh_image_on_a_flipped_x_range_reads_left_first():
    # `Range1d(3, 0)` draws x = 3 at the left. Before #989 the column at
    # x = 0.5, drawn at the right, came first.
    pytest.importorskip("bokeh")
    from bokeh.models import DataRange1d, Range1d

    expected = {
        "x": ["2.5", "1.5", "0.5"],
        "y": ["11.5", "10.5"],
        "points": [[6, 5, 4], [3, 2, 1]],
    }
    assert _bokeh_heat(x_range=Range1d(3, 0)) == expected
    assert _bokeh_heat(x_range=DataRange1d(flipped=True)) == expected


def test_a_bokeh_image_flipped_both_ways_reads_from_the_top_left():
    pytest.importorskip("bokeh")
    from bokeh.models import Range1d

    assert _bokeh_heat(x_range=Range1d(3, 0), y_range=Range1d(12, 10)) == {
        "x": ["2.5", "1.5", "0.5"],
        "y": ["10.5", "11.5"],
        "points": [[3, 2, 1], [6, 5, 4]],
    }


def test_plotly_on_a_reversed_x_axis_was_already_left_first():
    # Handled by the Plotly emitter itself (#489); pinned so it stays so.
    go = pytest.importorskip("plotly.graph_objects")
    from maidr.plotly.plotly_maidr import PlotlyMaidr

    fig = go.Figure(
        go.Heatmap(z=[[1, 2, 3], [4, 5, 6]], x=["a", "b", "c"], y=["r0", "r1"]),
        layout={"xaxis": {"autorange": "reversed"}},
    )
    (layer,) = PlotlyMaidr(fig)._flatten_maidr()["subplots"][0][0]["layers"]

    assert layer["data"]["x"] == ["c", "b", "a"]
    assert layer["data"]["points"][0] == [6.0, 5.0, 4.0]


def test_plotnine_with_a_reversed_x_scale_was_already_left_first():
    pytest.importorskip("plotnine")
    from plotnine import aes, geom_tile, ggplot, scale_x_reverse

    from maidr.plotnine.plotnine_maidr import PlotnineMaidr

    tiles = pd.DataFrame({"a": [1, 1, 2, 2], "b": [1, 2, 1, 2], "z": [1, 2, 3, 4]})
    plot = ggplot(tiles, aes("a", "b", fill="z")) + geom_tile() + scale_x_reverse()
    html = str(PlotnineMaidr(plot).render(use_cdn=False))
    svg = re.search(r"<svg.*?</svg>", html, re.S).group(0)
    schema = json.loads(etree.fromstring(svg.encode()).get("maidr"))
    (layer,) = [
        layer
        for row in schema["subplots"]
        for cell in row
        for layer in cell["layers"]
        if layer["type"] == "heat"
    ]

    # x = 2 is drawn on the left of a reversed scale.
    assert layer["data"]["x"] == [2.0, 1.0]
    assert layer["data"]["points"] == [[4.0, 2.0], [3.0, 1.0]]
