"""A heat layer is emitted top row first as it is drawn (#985).

maidr.js reads ``data.points`` and ``data.y`` of a ``heat`` layer top row
first, and reverses both so that its own row 0 is the bottom of the grid and
ArrowUp moves up the chart (``src/model/heatmap.ts``). py-maidr emitted the
rows in the order the artist holds them, which is the order the y values
increase. Measured before this fix, first emitted ``y`` and the y axis:

====================================  =====================  ========
call                                  ``data.y`` starts       inverted
====================================  =====================  ========
``sns.histplot(x=, y=)``              lowest bin first        no
``sns.displot`` / ``jointplot`` /     lowest bin first        no
``pairplot(kind="hist")``
``plt.hist2d``                        lowest bin first        no
``ax.pcolormesh`` / ``pcolor`` /      0.5, 1.5, 2.5           no
``pcolorfast``
``ax.imshow(origin="lower")``         0, 1, 2                 no
``ax.imshow()`` / ``matshow`` /       0, 1, 2                 yes
``spy``
``sns.heatmap`` / ``clustermap``      first label first       yes
``ax.specgram``                       highest frequency       no
====================================  =====================  ========

So every grid on an upright axis was read upside down. The rows (and the y
names) are now turned over when the artist's row 0 is drawn below its last
row, read through the artist's transform rather than from the call, and a
mesh's cell paths are turned over by row in the SVG so the ``k``-th path is
still cell ``k``. The keyboard and the outline are measured in a browser by
``tests/browser/test_heat_row_order.py``.
"""

from __future__ import annotations

import io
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

#: Points on a 3 x 2 grid of unit cells, the cell in row ``r`` (from y = 0)
#: and column ``c`` holding ``1 + 2 r + c`` of them, so every count is one
#: cell's.
_XS, _YS = [], []
for _r in range(3):
    for _c in range(2):
        _XS += [_c + 0.5] * (1 + 2 * _r + _c)
        _YS += [_r + 0.5] * (1 + 2 * _r + _c)
CORNERS = pd.DataFrame({"x": _XS, "y": _YS})

#: Their counts as drawn, top row first.
COUNTS_TOP_FIRST = [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]

BINS = {"bins": (2, 3), "binrange": ((0, 2), (0, 3))}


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


def _plain_svg(figure) -> etree._Element:
    """What matplotlib writes for the figure, without maidr's render."""
    buffer = io.StringIO()
    figure.savefig(buffer, format="svg")
    root = etree.fromstring(buffer.getvalue().encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _centre(path) -> tuple[float, float]:
    """The centre of a cell's path, in the SVG's units (y grows down)."""
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.get("d"))]
    xs, ys = numbers[0::2], numbers[1::2]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


# --- the rows, as drawn ----------------------------------------------------


def test_a_bivariate_histplot_is_read_top_row_first():
    ax = sns.histplot(CORNERS, x="x", y="y", **BINS)

    data = _only(ax.figure)

    assert data["points"] == COUNTS_TOP_FIRST
    assert data["y"] == ["2.5", "1.5", "0.5"]
    assert data["x"] == ["0.5", "1.5"]


@pytest.mark.parametrize(
    "draw",
    [
        lambda: sns.displot(CORNERS, x="x", y="y", **BINS).figure,
        lambda: sns.jointplot(
            CORNERS, x="x", y="y", kind="hist", joint_kws=BINS
        ).figure,
    ],
    ids=["displot", "jointplot(kind=hist)"],
)
def test_the_figure_level_spellings_read_the_same_way(draw):
    assert _only(draw()) == {
        "points": COUNTS_TOP_FIRST,
        "x": ["0.5", "1.5"],
        "y": ["2.5", "1.5", "0.5"],
    }


def test_a_hist_pairplot_reads_its_off_diagonal_grids_top_row_first():
    grid = sns.pairplot(CORNERS, kind="hist")

    layers = _heat_layers(grid.figure)

    assert len(layers) == 2
    for layer in layers:
        names = [float(name) for name in layer["data"]["y"]]
        assert names == sorted(names, reverse=True)


def test_hist2d_is_read_top_row_first():
    figure, ax = plt.subplots()
    ax.hist2d(CORNERS["x"], CORNERS["y"], bins=[[0, 1, 2], [0, 1, 2, 3]])

    assert _only(figure) == {
        "points": COUNTS_TOP_FIRST,
        "x": ["0.5", "1.5"],
        "y": ["2.5", "1.5", "0.5"],
    }


@pytest.mark.parametrize(
    "draw, names",
    [
        (lambda ax: ax.pcolormesh(GRID), ["2.5", "1.5", "0.5"]),
        (lambda ax: ax.pcolor(GRID), ["2.5", "1.5", "0.5"]),
        (lambda ax: ax.pcolorfast(GRID), ["2.5", "1.5", "0.5"]),
        (lambda ax: ax.imshow(GRID, origin="lower"), ["2", "1", "0"]),
        # Turned over by the axis rather than by `origin`: decided from where
        # the rows are drawn, not from the call.
        (lambda ax: (ax.imshow(GRID), ax.invert_yaxis()), ["2", "1", "0"]),
        (lambda ax: (ax.pcolormesh(GRID), ax.set_yscale("log")), ["2.5", "1.5", "0.5"]),
    ],
    ids=[
        "pcolormesh",
        "pcolor",
        "pcolorfast",
        "imshow(origin=lower)",
        "imshow+invert_yaxis",
        "pcolormesh on a log axis",
    ],
)
def test_a_grid_on_an_upright_axis_is_turned_over(draw, names):
    figure, ax = plt.subplots()
    draw(ax)

    data = _only(figure)

    assert data["points"] == GRID[::-1].tolist()
    assert data["y"] == names


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: sns.heatmap(GRID, ax=ax),
        lambda ax: ax.imshow(GRID),
        lambda ax: ax.matshow(GRID),
        lambda ax: (ax.pcolormesh(GRID), ax.invert_yaxis()),
        lambda ax: (ax.imshow(GRID, origin="lower"), ax.invert_yaxis()),
    ],
    ids=[
        "sns.heatmap",
        "imshow",
        "matshow",
        "pcolormesh+invert_yaxis",
        "imshow(origin=lower)+invert_yaxis",
    ],
)
def test_a_grid_drawn_top_row_first_is_read_as_before(draw):
    figure, ax = plt.subplots()
    draw(ax)

    assert _only(figure)["points"] == GRID.tolist()


def test_a_clustermap_is_read_as_before():
    frame = pd.DataFrame(GRID, index=list("abc"), columns=list("ABCD"))
    grid = sns.clustermap(frame)
    order = grid.dendrogram_row.reordered_ind

    data = _only(grid.figure)

    assert data["points"] == GRID[order].tolist()
    assert data["y"] == [frame.index[i] for i in order]


def test_spy_is_read_as_before():
    figure, ax = plt.subplots()
    ax.spy(GRID > 105)

    assert _only(figure)["points"] == (GRID > 105).astype(float).tolist()


def test_a_spectrogram_already_drawn_top_first_is_not_turned_over():
    # `specgram` hands `imshow` its rows highest frequency first, drawn at the
    # top of an upright axis -- the one upright grid that was right already.
    figure, ax = plt.subplots()
    ax.specgram(np.random.default_rng(0).normal(size=512), NFFT=64, noverlap=32)

    names = [float(name) for name in _only(figure)["y"]]

    assert names == sorted(names, reverse=True)


def test_an_uneven_pcolorfast_names_its_rows_where_they_are_drawn():
    # Uneven edges give a `PcolorImage`, which reports `origin="upper"` but
    # draws row 0 against the first y edge. Its rows were named from the top
    # while its values ran from the bottom; both now run from the top.
    figure, ax = plt.subplots()
    ax.pcolorfast(np.array([0.0, 1.0, 3.0]), np.array([0.0, 1.0, 5.0]), GRID[:2, :2])

    data = _only(figure)

    assert data["points"] == GRID[1::-1, :2].tolist()
    assert data["y"][0] > data["y"][1]


def test_one_call_registers_one_layer():
    ax = sns.histplot(CORNERS, x="x", y="y", **BINS)

    assert [plot.type.value for plot in FigureManager.get_maidr(ax.figure).plots] == [
        "heat"
    ]


# --- the cells the selector resolves to --------------------------------------


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.pcolormesh(GRID),
        lambda ax: ax.pcolor(GRID),
        lambda ax: sns.histplot(CORNERS, x="x", y="y", ax=ax, **BINS),
        lambda ax: sns.heatmap(GRID, ax=ax),
    ],
    ids=["pcolormesh", "pcolor", "histplot", "sns.heatmap"],
)
def test_the_kth_path_is_the_kth_cell_as_emitted(draw):
    """maidr.js pairs the k-th path with cell k of ``points``, row by row,
    so the paths have to run top row first too, each row left to right."""
    figure, ax = plt.subplots()
    draw(ax)

    layer, root = _rendered(figure)
    rows = len(layer["data"]["points"])
    columns = len(layer["data"]["points"][0])
    found = CSSSelector(layer["selectors"])(root)

    assert len(found) == rows * columns
    centres = np.array([_centre(path) for path in found]).reshape(rows, columns, 2)
    # SVG y grows downwards: each row lower than the one before it.
    assert np.all(np.diff(centres[:, 0, 1]) > 0)
    assert np.all(np.diff(centres[0, :, 0]) > 0)


def test_a_mesh_turned_over_draws_the_same_picture():
    """Only the order of the paths changes: the same cells, filled the same."""
    figure, ax = plt.subplots()
    ax.pcolormesh(GRID)
    plain = _plain_svg(figure)

    _, root = _rendered(figure)
    mesh = root.xpath("//g[@maidr]")[0]

    def cells(group):
        return sorted(
            (round(x, 2), round(y, 2), path.get("style"))
            for path in group.iter("path")
            for x, y in [_centre(path)]
        )

    (plain_mesh,) = [
        group
        for group in plain.iter("g")
        if (group.get("id") or "").startswith("QuadMesh")
    ]
    assert cells(mesh) == cells(plain_mesh)


def test_a_mesh_whose_paths_are_not_one_per_cell_is_left_as_drawn():
    """``pcolor`` leaves a masked cell out of the SVG, so its paths are not
    one per cell and maidr.js does not pair them with the grid; the order
    they were written in is kept rather than turned over on a guess."""
    figure, ax = plt.subplots()
    masked = np.ma.masked_where(GRID == 101, GRID)
    mesh = ax.pcolor(masked)

    layer, root = _rendered(figure)
    found = CSSSelector(layer["selectors"])(root)

    if len(found) == GRID.size:
        pytest.skip("this matplotlib writes every cell of a masked pcolor")
    ys = [_centre(path)[1] for path in found]
    # As matplotlib wrote them: row 0 (the bottom, largest SVG y) first.
    assert ys == sorted(ys, reverse=True)
    assert mesh.get_gid() is not None


# --- Bokeh -------------------------------------------------------------------


def _bokeh_heat(y_range=None) -> dict:
    pytest.importorskip("bokeh")
    from bokeh.plotting import figure

    from maidr.bokeh.bokeh_maidr import BokehMaidr

    p = figure() if y_range is None else figure(y_range=y_range)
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


def test_a_bokeh_image_on_an_upright_range_is_read_as_before():
    assert _bokeh_heat() == {
        "x": ["0.5", "1.5", "2.5"],
        "y": ["11.5", "10.5"],
        "points": [[4, 5, 6], [1, 2, 3]],
    }


def test_a_bokeh_image_on_a_flipped_range_is_read_top_row_first():
    # `Range1d(12, 10)` draws y = 10 at the top. Before #985 the row at
    # y = 11.5, drawn at the bottom, came first.
    pytest.importorskip("bokeh")
    from bokeh.models import DataRange1d, Range1d

    expected = {
        "x": ["0.5", "1.5", "2.5"],
        "y": ["10.5", "11.5"],
        "points": [[1, 2, 3], [4, 5, 6]],
    }
    assert _bokeh_heat(Range1d(12, 10)) == expected
    assert _bokeh_heat(DataRange1d(flipped=True)) == expected
