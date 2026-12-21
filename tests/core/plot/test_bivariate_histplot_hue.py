"""A bivariate ``histplot(hue=...)`` reads one heat layer per hue level.

seaborn draws a bivariate histogram as a ``QuadMesh`` of joint counts, and
with ``hue=`` as one mesh per level on common bins, each in a colormap built
from its level's color. Measured on seaborn 0.13.2 for two levels over an
8 x 8 grid::

    [(type(c).__name__, np.ma.count(c.get_array())) for c in ax.collections]
        -> [('QuadMesh', 25), ('QuadMesh', 31)]

``sns.histplot`` registered one ``heat`` layer for the call without saying
which mesh it was for, so the layer searched the axes and read the first mesh
on it: the first level's 25 counts were announced, unnamed, and the second
level's 31 were not read. Through ``jointplot(kind="hist")`` and
``pairplot(kind="hist")`` it was the same call and the same reading.
``sns.displot`` reaches the plotter without ``histplot``, so the
``Axes.pcolormesh`` patch registered each mesh, with the right counts and no
names.

Each mesh is now one layer that reads its own counts, selects its own cells
and carries its level's name where the legend gives one.
"""

from __future__ import annotations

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
from matplotlib.collections import QuadMesh  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.util import mesh_names as mesh_names_module  # noqa: E402

#: Seven observations on the corners of the unit square, two hue levels.
#: With ``bins=2`` every cell is one corner, so the counts can be written
#: out: ``u`` has two at (0, 0) and one at (1, 1); ``v`` has one at (0, 1),
#: two at (1, 0) and one at (1, 1).
CORNERS = pd.DataFrame(
    {
        "x": [0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 1.0],
        "y": [0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 1.0],
        "h": ["u", "u", "u", "v", "v", "v", "v"],
    }
)

#: The grids ``CORNERS`` gives, top row first as drawn: the row at y = 1
#: first, since the y axis runs up and maidr.js reads a heat layer top row
#: first (#985; they were written bottom row first before). A bin holding
#: nothing is masked by seaborn's default ``thresh=0`` and read as ``None``,
#: as it is without ``hue``.
U_COUNTS = [[None, 1.0], [2.0, None]]
V_COUNTS = [[1.0, 1.0], [None, 2.0]]
ALL_COUNTS = [[1.0, 2.0], [2.0, 2.0]]


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    """Ninety observations, a two-level and a three-level grouping."""
    rng = np.random.default_rng(0)
    n = 90
    return pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "y": rng.normal(size=n),
            "h": rng.choice(["u", "v"], n),
            "g": rng.choice(list("abc"), n),
        }
    )


def _layers(figure) -> list[dict]:
    """Every layer's schema, in the order the figure registered them."""
    return [plot.schema for plot in FigureManager.get_maidr(figure).plots]


def _heat(figure, ax=None) -> list[dict]:
    """The heat layers of a figure, or of one of its axes, in that order."""
    return [
        plot.schema
        for plot in FigureManager.get_maidr(figure).plots
        if plot.schema["type"] == "heat" and (ax is None or plot.ax is ax)
    ]


def _meshes(ax) -> list:
    return [artist for artist in ax.collections if isinstance(artist, QuadMesh)]


def _counts_of(frame: pd.DataFrame, mesh, x: str = "x", y: str = "y") -> list:
    """
    The joint counts of ``frame`` on a mesh's own bins, empty bins as None.

    Counted with numpy from the observations, so it does not depend on what
    seaborn or maidr read. The last bin is closed on both sides, as numpy's
    and seaborn's are. Top row first, as a heat layer is emitted on an upright
    y axis (#985): ``counts.T`` runs up the y axis, so it is turned over.
    """
    coordinates = np.asarray(mesh.get_coordinates())
    x_edges, y_edges = coordinates[0, :, 0], coordinates[:, 0, 1]
    counts, _, _ = np.histogram2d(frame[x], frame[y], bins=(x_edges, y_edges))
    return [[value if value > 0 else None for value in row] for row in counts.T[::-1]]


def _svg(figure):
    html = maidr.render(figure)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


# --- what the call reads ----------------------------------------------------


def test_each_level_is_a_layer_with_its_own_counts():
    """Fails on origin/main, which emitted one layer holding ``U_COUNTS``."""
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2)

    layers = _layers(ax.figure)

    assert [layer["type"] for layer in layers] == ["heat", "heat"]
    assert [layer["name"] for layer in layers] == ["u", "v"]
    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]


def test_the_layers_share_the_bins_and_say_what_a_cell_holds():
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2)

    first, second = _layers(ax.figure)

    assert first["data"]["x"] == second["data"]["x"] == ["0.25", "0.75"]
    # Top row first (#985).
    assert first["data"]["y"] == second["data"]["y"] == ["0.75", "0.25"]
    for layer in (first, second):
        assert layer["axes"] == {
            "x": {"label": "x"},
            "y": {"label": "y"},
            "z": {"label": "count"},
        }
        assert layer["labels"] == {"z": "count"}


def test_the_z_label_follows_stat_on_every_level():
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2, stat="density")

    assert [layer["axes"]["z"] for layer in _layers(ax.figure)] == [
        {"label": "density"},
        {"label": "density"},
    ]


@pytest.mark.parametrize("hue", ["h", "g"])
def test_every_named_layer_holds_the_counts_of_the_level_it_names(hue):
    """The name and the counts are checked against each other, per level."""
    frame = _frame()
    ax = sns.histplot(frame, x="x", y="y", hue=hue)
    meshes = _meshes(ax)
    levels = sorted(frame[hue].unique())

    layers = _layers(ax.figure)

    assert len(layers) == len(meshes) == len(levels)
    assert sorted(layer["name"] for layer in layers) == levels
    for layer, mesh in zip(layers, meshes):
        own = frame[frame[hue] == layer["name"]]
        assert layer["data"]["points"] == _counts_of(own, mesh)


def test_the_layers_are_in_draw_order():
    ax = sns.histplot(_frame(), x="x", y="y", hue="g")

    plots = FigureManager.get_maidr(ax.figure).plots

    assert [plot._own_grid for plot in plots] == _meshes(ax)


# --- names come from the legend ---------------------------------------------


def test_the_names_follow_the_legend_when_the_draw_order_is_reversed():
    """
    ``hue_order`` reverses both the draw order and the legend's order, and
    each layer still holds the counts of the level it is named for.
    """
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2, hue_order=["v", "u"])

    layers = _layers(ax.figure)

    assert [layer["name"] for layer in layers] == ["v", "u"]
    assert [layer["data"]["points"] for layer in layers] == [V_COUNTS, U_COUNTS]


def test_the_names_are_the_legends_and_not_the_draw_orders():
    """
    A legend that lists the swatches in the other order names the same
    meshes: the match is by the colormap each swatch's color gives.
    """
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2)
    handles = list(ax.get_legend().legend_handles)
    ax.legend(handles[::-1], ["second", "first"])

    layers = _layers(ax.figure)

    assert [layer["name"] for layer in layers] == ["first", "second"]
    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]


def test_no_legend_leaves_the_layers_unnamed():
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2, legend=False)

    layers = _layers(ax.figure)

    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]
    assert all("name" not in layer for layer in layers)


def test_two_levels_drawn_in_one_ramp_are_left_unnamed():
    """
    seaborn builds a level's colormap from its color's hue and saturation,
    so two greys give the same ramp -- measured, the two differ by under
    1e-4 in every channel, well inside one 8-bit step. Both swatches then
    claim both meshes, and neither mesh is named.
    """
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2, palette=["0.2", "0.7"])
    first, second = _meshes(ax)
    assert np.allclose(
        first.get_cmap().colors, second.get_cmap().colors, atol=1e-4, rtol=0
    )

    layers = _layers(ax.figure)

    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]
    assert all("name" not in layer for layer in layers)


def test_a_legend_of_other_colors_names_nothing():
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2)
    ax.legend([Patch(facecolor="green"), Patch(facecolor="purple")], ["one", "two"])

    assert all("name" not in layer for layer in _layers(ax.figure))


def test_the_layers_are_unnamed_when_the_ramp_cannot_be_rebuilt(monkeypatch):
    """What a seaborn without ``_cmap_from_color`` would give."""
    monkeypatch.setattr(mesh_names_module, "_seaborn_ramp", lambda: None)
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2)

    layers = _layers(ax.figure)

    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]
    assert all("name" not in layer for layer in layers)


def test_one_level_is_one_unnamed_layer():
    """As a univariate ``histplot`` of one level is: nothing to tell apart."""
    frame = CORNERS.assign(h="only")
    ax = sns.histplot(frame, x="x", y="y", hue="h", bins=2)

    (layer,) = _layers(ax.figure)

    assert layer["data"]["points"] == ALL_COUNTS
    assert "name" not in layer


# --- the reading without hue ------------------------------------------------


def test_the_reading_without_hue_is_what_it_was():
    """Every key of the layer, pinned; only ``id`` is new each run."""
    ax = sns.histplot(CORNERS, x="x", y="y", bins=2)

    (layer,) = _layers(ax.figure)

    assert re.fullmatch(r"[0-9a-f-]{36}", layer.pop("id"))
    assert layer == {
        "type": "heat",
        "title": "",
        "axes": {
            "x": {"label": "x"},
            "y": {"label": "y"},
            "z": {"label": "count"},
        },
        "data": {
            "points": ALL_COUNTS,
            "x": ["0.25", "0.75"],
            # Top row first, as drawn (#985).
            "y": ["0.75", "0.25"],
        },
        # The placeholder the render replaces with the mesh's own group.
        "selectors": "g[maidr='true'] > path",
        "labels": {"z": "count"},
    }


def test_the_selector_without_hue_resolves_to_every_cell():
    ax = sns.histplot(_frame(), x="x", y="y")
    root = _svg(ax.figure)

    (layer,) = _layers(ax.figure)
    cells = [value for row in layer["data"]["points"] for value in row]
    found = CSSSelector(layer["selectors"])(root)

    assert len(found) == len(cells) == 64
    assert ["fill: none" not in (path.get("style") or "") for path in found] == [
        value is not None for value in cells
    ]


def test_a_heatmap_gains_no_name():
    figure, ax = plt.subplots()
    ax.pcolormesh(np.arange(6.0).reshape(2, 3))
    sns.heatmap(np.arange(6.0).reshape(2, 3), ax=figure.add_subplot(2, 2, 4))

    assert all("name" not in layer for layer in _layers(figure))


# --- selectors --------------------------------------------------------------


@pytest.mark.parametrize("hue", ["h", "g"])
def test_each_selector_resolves_to_its_own_meshs_cells(hue):
    """
    One ``<path>`` per cell, in a group of its own per mesh. matplotlib
    writes a masked cell with ``fill: none``, so the filled paths of a layer
    are exactly the cells it reads a count for.
    """
    ax = sns.histplot(_frame(), x="x", y="y", hue=hue)
    figure = ax.figure
    root = _svg(figure)

    matched: list = []
    for layer in _layers(figure):
        cells = [value for row in layer["data"]["points"] for value in row]
        found = CSSSelector(layer["selectors"])(root)
        assert len(found) == len(cells) == 64
        filled = ["fill: none" not in (path.get("style") or "") for path in found]
        assert filled == [value is not None for value in cells]
        matched.extend(found)

    assert len({id(path) for path in matched}) == len(matched)


# --- the same chart through the figure-level functions ----------------------


def test_displot_names_its_levels():
    """
    ``displot`` already emitted one layer per mesh, unnamed.

    Its ``z`` label was pinned here as ``HeatPlot``'s default, "Z", because
    the change that named the levels left it alone. It is the statistic now,
    as ``histplot`` labels the same cells; see
    ``tests/core/plot/test_bivariate_displot_z_label.py``.
    """
    grid = sns.displot(CORNERS, x="x", y="y", hue="h", bins=2)

    layers = _layers(grid.figure)

    assert [layer["type"] for layer in layers] == ["heat", "heat"]
    assert [layer["name"] for layer in layers] == ["u", "v"]
    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]
    assert [layer["axes"]["z"] for layer in layers] == [{"label": "count"}] * 2


def test_displot_without_hue_gains_no_name():
    """The ``z`` label asserted here was "Z"; see the test above."""
    grid = sns.displot(CORNERS, x="x", y="y", bins=2)

    (layer,) = _layers(grid.figure)

    assert layer["data"]["points"] == ALL_COUNTS
    assert layer["axes"]["z"] == {"label": "count"}
    assert "name" not in layer


@pytest.mark.parametrize("hue", [None, "h"])
def test_displot_still_takes_maidrs_heatmap_keywords(hue):
    """
    ``displot`` forwards ``z_label`` and ``fmt`` to ``Axes.pcolormesh``,
    whose patch took them out and gave them to the layer. The plotter patch
    registers the layers now, so it takes them out, and they read as before.
    """
    grid = sns.displot(
        CORNERS, x="x", y="y", hue=hue, bins=2, z_label="observations", fmt=".1f"
    )

    layers = _layers(grid.figure)

    assert len(layers) == (1 if hue is None else 2)
    for layer in layers:
        assert layer["axes"]["z"] == {"label": "observations"}
        assert layer["labels"] == {"z": "observations"}


def test_displot_facets_name_each_panels_levels_in_draw_order():
    frame = _frame()
    grid = sns.displot(frame, x="x", y="y", hue="h", col="g")
    figure = grid.figure

    assert len(_heat(figure)) == 6
    for level, ax in grid.axes_dict.items():
        meshes = _meshes(ax)
        plots = [
            plot for plot in FigureManager.get_maidr(figure).plots if plot.ax is ax
        ]
        assert [plot._own_grid for plot in plots] == meshes
        for plot, mesh in zip(plots, meshes):
            layer = plot.schema
            own = frame[(frame["g"] == level) & (frame["h"] == layer["name"])]
            assert layer["data"]["points"] == _counts_of(own, mesh)
            assert layer["title"] == f"g = {level}"


def test_a_facet_holding_one_level_is_still_named():
    """One mesh on a panel of several is one of the figure's levels."""
    frame = pd.concat(
        [CORNERS.assign(c="both"), CORNERS[CORNERS["h"] == "v"].assign(c="one")]
    )
    grid = sns.displot(frame, x="x", y="y", hue="h", col="c", bins=2)

    names = {
        level: [layer["name"] for layer in _heat(grid.figure, ax)]
        for level, ax in grid.axes_dict.items()
    }

    assert names == {"both": ["u", "v"], "one": ["v"]}


def test_jointplot_reads_both_levels_on_the_joint_panel():
    grid = sns.jointplot(CORNERS, x="x", y="y", hue="h", kind="hist", bins=2)
    figure = grid.figure

    joint = _heat(figure, grid.ax_joint)

    assert [layer["name"] for layer in joint] == ["u", "v"]
    assert [layer["data"]["points"] for layer in joint] == [U_COUNTS, V_COUNTS]
    assert sorted(layer["type"] for layer in _layers(figure)) == [
        "heat",
        "heat",
        "hist",
        "hist",
        "hist",
        "hist",
    ]


def test_pairplot_reads_both_levels_on_every_off_diagonal_panel():
    """
    The legend is built on the figure after every panel is drawn, so the
    names are resolved at render.
    """
    frame = _frame()[["x", "y", "h"]]
    grid = sns.pairplot(frame, kind="hist", hue="h")
    figure = grid.figure

    assert len(_heat(figure)) == 4
    for (row, column), (y, x) in {(0, 1): ("x", "y"), (1, 0): ("y", "x")}.items():
        ax = grid.axes[row, column]
        layers = _heat(figure, ax)
        assert sorted(layer["name"] for layer in layers) == ["u", "v"]
        for layer, mesh in zip(layers, _meshes(ax)):
            own = frame[frame["h"] == layer["name"]]
            assert layer["data"]["points"] == _counts_of(own, mesh, x, y)


# --- nothing else registers -------------------------------------------------


@pytest.mark.parametrize(
    "draw",
    [
        lambda: sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2, cbar=True),
        lambda: sns.displot(CORNERS, x="x", y="y", hue="h", bins=2, cbar=True),
    ],
    ids=["histplot", "displot"],
)
def test_a_colorbar_per_level_adds_no_layer(draw):
    """``cbar=True`` draws one colorbar per level, each a mesh on its own axes."""
    figure = draw().figure
    bars = [ax for ax in figure.axes if ax.get_label() == "<colorbar>"]
    assert len(bars) == 2

    layers = _layers(figure)

    assert [layer["type"] for layer in layers] == ["heat", "heat"]
    assert [layer["name"] for layer in layers] == ["u", "v"]
    assert [layer["data"]["points"] for layer in layers] == [U_COUNTS, V_COUNTS]


def test_a_mesh_already_on_the_axes_is_neither_claimed_nor_read():
    """
    ``histplot`` over an ``ax.pcolormesh`` read that mesh's values, because
    the layer searched the axes for its artist. It reads its own.
    """
    figure, ax = plt.subplots()
    ax.pcolormesh(np.array([[7.0, 8.0], [9.0, 10.0]]))
    sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2, ax=ax)

    layers = _layers(figure)

    assert [layer["data"]["points"] for layer in layers] == [
        # Its rows top first as drawn, the row at y = 1 first (#985).
        [[9.0, 10.0], [7.0, 8.0]],
        U_COUNTS,
        V_COUNTS,
    ]
    assert [layer.get("name") for layer in layers] == [None, "u", "v"]


def test_the_axes_payload_is_canonical():
    ax = sns.histplot(CORNERS, x="x", y="y", hue="h", bins=2)

    for layer in _layers(ax.figure):
        assert set(layer["axes"]) == {"x", "y", "z"}
        for config in layer["axes"].values():
            assert set(config) == {"label"}
