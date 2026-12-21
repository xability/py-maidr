"""An uneven ``pcolorfast`` names its cells at the centres drawn (#993).

``pcolorfast(x, y, C)`` with unevenly spaced edges draws a ``PcolorImage``,
and its cells were named by dividing the image's extent evenly. Measured
before this fix, edges ``x = [0, 1, 3, 4, 7]`` and ``y = [0, 2, 3, 6]``:

=========================  ==========================  ==================
                           announced                   centre of the cell
=========================  ==========================  ==================
columns, left to right     0.875, 2.625, 4.375, 6.125  0.5, 2, 3.5, 5.5
rows, top first            5, 3, 1                     4.5, 2.5, 1
=========================  ==========================  ==================

``PcolorImage`` keeps its edges (``_Ax``, ``_Ay``; no public getter in
matplotlib 3.9.4 or 3.11.2), sorted increasing with the array turned round to
match, while ``get_extent()`` keeps the caller's order. So decreasing edges
were read the wrong way round too: the order rules of #985 and #989 read
which end column 0 and row 0 are drawn at from the extent, and the array
held is the other way round. Both now come from the held edges. The image is
not outlined -- maidr.js divides an ``<image>`` evenly -- as before.

Where the held edges cannot be read, the cells are named by index, and the
order comes from the lower and upper ends of the extent rather than from its
order, since the array is held increasing either way.
"""

from __future__ import annotations

import json

import numpy as np
import pytest

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402

import maidr  # noqa: E402, F401  (installs the patches)
from maidr.core.figure_manager import FigureManager  # noqa: E402

#: A 3 x 4 grid of distinct values, row 0 first.
GRID = 100 + np.arange(12.0).reshape(3, 4)
X = np.array([0.0, 1.0, 3.0, 4.0, 7.0])
Y = np.array([0.0, 2.0, 3.0, 6.0])

#: Centres of the cells, lowest first.
X_NAMES = ["0.5", "2", "3.5", "5.5"]
Y_NAMES = ["1", "2.5", "4.5"]


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _only(figure) -> dict:
    schema = json.loads(json.dumps(FigureManager.get_maidr(figure)._flatten_maidr()))
    (layer,) = [
        layer
        for row in schema["subplots"]
        for cell in row
        for layer in cell["layers"]
        if layer["type"] == "heat"
    ]
    return layer


@pytest.mark.parametrize(
    "draw, points, x, y",
    [
        # (draw, the emitted grid given GRID, x names, y names)
        (
            lambda ax: ax.pcolorfast(X, Y, GRID),
            GRID[::-1],
            X_NAMES,
            Y_NAMES[::-1],
        ),
        (
            lambda ax: (ax.pcolorfast(X, Y, GRID), ax.invert_xaxis()),
            GRID[::-1, ::-1],
            X_NAMES[::-1],
            Y_NAMES[::-1],
        ),
        (
            lambda ax: (ax.pcolorfast(X, Y, GRID), ax.invert_yaxis()),
            GRID,
            X_NAMES,
            Y_NAMES,
        ),
        (
            lambda ax: (
                ax.pcolorfast(X, Y, GRID),
                ax.invert_xaxis(),
                ax.invert_yaxis(),
            ),
            GRID[:, ::-1],
            X_NAMES[::-1],
            Y_NAMES,
        ),
        # Decreasing edges: matplotlib sets the limits in the caller's order,
        # so column 0 (x 7..4) is drawn on the left and row 0 (y 6..3) at the
        # bottom, and the image holds both turned round. Read from the
        # extent, these came out the wrong way round.
        (
            lambda ax: ax.pcolorfast(X[::-1], Y, GRID),
            GRID[::-1],
            X_NAMES[::-1],
            Y_NAMES[::-1],
        ),
        (
            lambda ax: ax.pcolorfast(X, Y[::-1], GRID),
            GRID[::-1],
            X_NAMES,
            Y_NAMES,
        ),
        (
            lambda ax: ax.pcolorfast(X[::-1], Y[::-1], GRID),
            GRID[::-1],
            X_NAMES[::-1],
            Y_NAMES,
        ),
    ],
    ids=[
        "upright",
        "x inverted",
        "y inverted",
        "both inverted",
        "decreasing x edges",
        "decreasing y edges",
        "decreasing x and y edges",
    ],
)
def test_an_uneven_grid_is_named_at_the_centres_of_its_cells(draw, points, x, y):
    figure, ax = plt.subplots()
    draw(ax)

    layer = _only(figure)

    assert layer["data"] == {"points": points.tolist(), "x": x, "y": y}
    # Not outlined: maidr.js divides an image evenly, which these cells are not.
    assert "selectors" not in layer


def test_the_names_match_a_mesh_drawn_from_the_same_edges():
    """Same edges, same grid, same names and cells, however it is drawn."""
    fast_figure, fast_ax = plt.subplots()
    fast_ax.pcolorfast(X, Y, GRID)
    mesh_figure, mesh_ax = plt.subplots()
    mesh_ax.pcolormesh(X, Y, GRID)

    assert _only(fast_figure)["data"] == _only(mesh_figure)["data"]


@pytest.mark.parametrize(
    "draw, x, y",
    [
        (
            lambda ax: ax.pcolorfast(np.arange(5.0), np.arange(4.0), GRID),
            ["0.5", "1.5", "2.5", "3.5"],
            ["2.5", "1.5", "0.5"],
        ),
        (lambda ax: ax.pcolorfast(GRID), ["0.5", "1.5", "2.5", "3.5"], None),
        (lambda ax: ax.imshow(GRID), ["0", "1", "2", "3"], ["0", "1", "2"]),
        (
            lambda ax: ax.pcolormesh(GRID),
            ["0.5", "1.5", "2.5", "3.5"],
            ["2.5", "1.5", "0.5"],
        ),
        (
            lambda ax: sns.heatmap(GRID, ax=ax),
            ["0", "1", "2", "3"],
            ["0", "1", "2"],
        ),
    ],
    ids=[
        "even pcolorfast(x, y, C)",
        "pcolorfast(C)",
        "imshow",
        "pcolormesh",
        "heatmap",
    ],
)
def test_even_grids_are_named_as_before(draw, x, y):
    figure, ax = plt.subplots()
    draw(ax)

    data = _only(figure)["data"]

    assert data["x"] == x
    if y is not None:
        assert data["y"] == y


def test_an_image_whose_edges_cannot_be_read_names_its_cells_by_index():
    """Without the held edges the cells cannot be located. They are named by
    their index in the array, one name per cell, as a mesh whose cells
    cannot be located is -- not at an even division of the extent, which is
    the defect #993 is about, and not by the axis ticks, which gave 8 x and
    7 y names for this 3 x 4 grid."""
    figure, ax = plt.subplots()
    image = ax.pcolorfast(X, Y, GRID)
    del image._Ax
    del image._Ay

    data = _only(figure)["data"]

    assert data["x"] == ["0", "1", "2", "3"]
    # Top row first as drawn: array row 2 is at the top.
    assert data["y"] == ["2", "1", "0"]
    assert len(data["x"]) == GRID.shape[1]
    assert len(data["y"]) == GRID.shape[0]
    assert data["points"] == GRID[::-1].tolist()


def test_matplotlib_still_keeps_the_edges_where_they_are_read():
    """A canary. ``PcolorImage`` has no public getter for its edges, so
    ``_held_edges`` reads the private ``_Ax`` and ``_Ay``. Should a future
    matplotlib rename or drop them, the names would quietly fall back to
    indices; this test exists so that shows up as a failure instead."""
    from matplotlib.image import PcolorImage

    figure, ax = plt.subplots()
    image = ax.pcolorfast(X[::-1], Y[::-1], GRID)

    assert type(image) is PcolorImage
    assert np.array_equal(image._Ax, np.sort(X))
    assert np.array_equal(image._Ay, np.sort(Y))


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.pcolorfast(X, Y, GRID),
        lambda ax: (ax.pcolorfast(X, Y, GRID), ax.invert_xaxis(), ax.invert_yaxis()),
        lambda ax: ax.pcolorfast(X[::-1], Y, GRID),
        lambda ax: ax.pcolorfast(X, Y[::-1], GRID),
        lambda ax: ax.pcolorfast(X[::-1], Y[::-1], GRID),
    ],
    ids=["upright", "both inverted", "decreasing x", "decreasing y", "decreasing both"],
)
def test_each_cell_is_drawn_with_its_value_where_it_is_named(draw):
    """Checked against the pixels: at the point a cell's names give, the
    picture has that cell's colour, and the cells run left to right and top
    to bottom on the page.

    Drawn under matplotlib's default style, not whatever the process has set:
    a style with ``axes.grid`` on strokes grid lines across the picture, and
    a line at a tick that is also a cell's centre (x = 2 here) is the pixel
    read. ``mplfinance.plot`` leaves such a style in ``rcParams`` -- white
    grid lines and the ``Greys`` colour map -- and the white line read as the
    lightest cell. ``tests/conftest.py`` now restores ``rcParams`` after every
    test, so another test's style no longer reaches this one; the context
    stays because a ``matplotlibrc`` with ``axes.grid`` on would do the same.
    """
    with plt.style.context("default"):
        figure, ax = plt.subplots()
        image = draw(ax)
        image = image[0] if isinstance(image, tuple) else image
        figure.canvas.draw()
    data = _only(figure)["data"]
    pixels = np.asarray(figure.canvas.buffer_rgba())[..., :3] / 255
    height = pixels.shape[0]
    values = GRID.ravel()
    colours = image.cmap(image.norm(values))[:, :3]

    centres = np.array(
        [
            [ax.transData.transform((float(x), float(y))) for x in data["x"]]
            for y in data["y"]
        ]
    )
    for (r, c), value in np.ndenumerate(np.array(data["points"])):
        px, py = centres[r, c]
        drawn = pixels[int(height - py), int(px)]
        assert values[np.argmin(np.abs(colours - drawn).sum(axis=1))] == value
    # Display x grows rightwards and y upwards.
    assert np.all(np.diff(centres[:, :, 0], axis=1) > 0)
    assert np.all(np.diff(centres[:, :, 1], axis=0) < 0)


def _drawn_grid(figure, ax, image) -> list:
    """The values the picture shows, top row first, each row left to right.

    Read from the pixels at the centre of each cell, located from the edges
    the grid was drawn with, so it says nothing about the order maidr reads.
    """
    figure.canvas.draw()
    pixels = np.asarray(figure.canvas.buffer_rgba())[..., :3] / 255
    height = pixels.shape[0]
    values = GRID.ravel()
    colours = image.cmap(image.norm(values))[:, :3]
    cells = []
    for y in (Y[:-1] + Y[1:]) / 2:
        for x in (X[:-1] + X[1:]) / 2:
            px, py = ax.transData.transform((x, y))
            drawn = pixels[int(height - py), int(px)]
            cells.append((-py, px, values[np.argmin(np.abs(colours - drawn).sum(1))]))
    cells.sort()
    columns = len(X) - 1
    return [
        [float(value) for _, _, value in cells[start : start + columns]]
        for start in range(0, len(cells), columns)
    ]


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: ax.pcolorfast(X, Y, GRID),
        lambda ax: ax.pcolorfast(X[::-1], Y, GRID),
        lambda ax: ax.pcolorfast(X, Y[::-1], GRID),
        lambda ax: ax.pcolorfast(X[::-1], Y[::-1], GRID),
        lambda ax: (ax.pcolorfast(X, Y, GRID), ax.invert_xaxis(), ax.invert_yaxis()),
        lambda ax: (
            ax.pcolorfast(X[::-1], Y[::-1], GRID),
            ax.invert_xaxis(),
            ax.invert_yaxis(),
        ),
    ],
    ids=[
        "upright",
        "decreasing x",
        "decreasing y",
        "decreasing both",
        "both inverted",
        "decreasing both, both inverted",
    ],
)
def test_an_image_whose_edges_cannot_be_read_keeps_the_order_drawn(draw):
    """Without the held edges the order still comes out as drawn.

    The direction used to be read from the extent, which keeps the caller's
    order while the array is held increasing. Measured before this fix on
    matplotlib 3.9.4 and 3.11.2: decreasing x, decreasing y, both, and both
    with the axes inverted came out with the columns, the rows or both the
    wrong way round. ``PcolorImage.set_data`` sorts the edges increasing and
    turns the array to match, so row 0 is at the lowest y edge and column 0
    at the lowest x edge, whichever order the caller gave; the lowest and
    highest ends of the extent say where those are.
    """
    with plt.style.context("default"):
        figure, ax = plt.subplots()
        image = draw(ax)
        image = image[0] if isinstance(image, tuple) else image
        drawn = _drawn_grid(figure, ax, image)
    # Drawing needs the edges; reading is what this test is about.
    del image._Ax
    del image._Ay

    data = _only(figure)["data"]

    assert data["points"] == drawn
    # The index names pair each value with its cell of the array.
    held = np.asarray(image.get_array())
    assert data["points"] == [
        [float(held[int(row), int(column)]) for column in data["x"]]
        for row in data["y"]
    ]


def test_the_held_edges_and_the_extent_give_the_same_order():
    """With the edges and without, one grid in one order."""
    figures = []
    for readable in (True, False):
        figure, ax = plt.subplots()
        image = ax.pcolorfast(X[::-1], Y[::-1], GRID)
        if not readable:
            del image._Ax
            del image._Ay
        figures.append(figure)

    with_edges, without = (_only(figure)["data"] for figure in figures)

    assert with_edges["points"] == without["points"]
