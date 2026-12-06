"""
A bivariate ``kdeplot(hue=...)`` names each contour layer with its hue level.

seaborn draws a bivariate density as one contour set per hue level, and each
set is read as one ``contour`` layer. Measured on seaborn 0.13.2 before this,
with ``fill=True`` and without, through ``kdeplot`` and every figure-level
spelling::

    sns.kdeplot(df, x="x", y="y", hue="h")   -> contour, contour   neither named

Two layers over one pair of axes that are announced alike. The univariate
curves of the same call were named, and so were the meshes of a bivariate
``histplot(hue=...)``.

Each set is now named from the legend swatch drawn in its color. What color
a set carries depends on ``fill``, measured:

- unfilled, every level's curve is drawn in the level's one color, which is
  the swatch's color, so the set is matched as a KDE curve is;
- filled, the bands are drawn in a 256-color ramp seaborn builds from the
  level's color, so the set is matched as a bivariate histogram's mesh is,
  by rebuilding the ramp each swatch gives.

Not by position. Measured, the legend of a bivariate density lists the levels
in the order their sets are drawn, ``hue_order=`` reversed or not -- unlike
the univariate curves, whose legend runs the other way. Pairing them off
would still be wrong: seaborn skips a level whose density it cannot estimate
and lists it all the same, so the sets and the swatches are then different
lists.

The frame below moves the ``v`` group three units along ``x``, so which group
a layer's curves belong to is read off the curves themselves and held against
the name.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd
import pytest

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
from matplotlib.contour import ContourSet  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

import maidr  # noqa: F401,E402  # activates patches
from maidr.core.enum import MaidrKey, PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.util.legend_names import legend_of  # noqa: E402
from maidr.util.mesh_names import contour_set_names  # noqa: E402

#: How far the ``v`` group is moved along ``x``.
SHIFT = 3.0


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    """Ninety points in two hue levels, ``v`` moved ``SHIFT`` along ``x``."""
    rng = np.random.default_rng(0)
    n = 90
    frame = pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "y": rng.normal(size=n),
            "g": rng.choice(list("abc"), n),
            "h": rng.choice(["u", "v"], n),
        }
    )
    frame["x"] += (frame["h"] == "v") * SHIFT
    return frame


def _contours(fig) -> list:
    return [
        plot
        for plot in FigureManager.get_maidr(fig).plots
        if plot.type == PlotType.CONTOUR
    ]


def _names(fig) -> list:
    return [plot.schema.get("name") for plot in _contours(fig)]


def _group_drawn(plot) -> str:
    """The group a layer's curves belong to, read off where they lie.

    The shifted variable is ``x``, which a pairplot's upper panel puts on the
    y axis: whichever axis is labeled ``x`` is the one asked.
    """
    schema = plot.schema
    along = "x" if schema[MaidrKey.AXES][MaidrKey.X][MaidrKey.LABEL] == "x" else "y"
    middle = np.mean(
        [point[along] for curve in schema[MaidrKey.DATA] for point in curve]
    )
    return "v" if middle > SHIFT / 2 else "u"


#: Every spelling of the chart with ``hue=``, each taking ``fill``, with the
#: number of ``contour`` layers it gives: one per set drawn.
SPELLINGS = {
    "kdeplot": (lambda df, fill: sns.kdeplot(df, x="x", y="y", hue="h", fill=fill), 2),
    "kdeplot hue_order reversed": (
        lambda df, fill: sns.kdeplot(
            df, x="x", y="y", hue="h", hue_order=["v", "u"], fill=fill
        ),
        2,
    ),
    "kdeplot common_norm=False": (
        lambda df, fill: sns.kdeplot(
            df, x="x", y="y", hue="h", common_norm=False, fill=fill
        ),
        2,
    ),
    "kdeplot alpha": (
        lambda df, fill: sns.kdeplot(df, x="x", y="y", hue="h", alpha=0.5, fill=fill),
        2,
    ),
    "kdeplot palette": (
        lambda df, fill: sns.kdeplot(
            df, x="x", y="y", hue="h", palette="Set2", fill=fill
        ),
        2,
    ),
    "kdeplot cbar": (
        lambda df, fill: sns.kdeplot(df, x="x", y="y", hue="h", cbar=True, fill=fill),
        2,
    ),
    "displot": (
        lambda df, fill: sns.displot(df, x="x", y="y", hue="h", kind="kde", fill=fill),
        2,
    ),
    "displot hue_order reversed": (
        lambda df, fill: sns.displot(
            df, x="x", y="y", hue="h", hue_order=["v", "u"], kind="kde", fill=fill
        ),
        2,
    ),
    "displot col": (
        lambda df, fill: sns.displot(
            df, x="x", y="y", hue="h", col="g", kind="kde", fill=fill
        ),
        6,
    ),
    "displot cbar": (
        lambda df, fill: sns.displot(
            df, x="x", y="y", hue="h", kind="kde", cbar=True, fill=fill
        ),
        2,
    ),
    "jointplot": (
        lambda df, fill: sns.jointplot(
            df, x="x", y="y", hue="h", kind="kde", fill=fill
        ),
        2,
    ),
    "jointplot hue_order reversed": (
        lambda df, fill: sns.jointplot(
            df, x="x", y="y", hue="h", hue_order=["v", "u"], kind="kde", fill=fill
        ),
        2,
    ),
    "pairplot": (
        lambda df, fill: sns.pairplot(
            df[["x", "y", "h"]], hue="h", kind="kde", plot_kws=dict(fill=fill)
        ),
        4,
    ),
    "JointGrid.plot_joint": (
        lambda df, fill: sns.JointGrid(df, x="x", y="y", hue="h").plot_joint(
            sns.kdeplot, fill=fill
        ),
        2,
    ),
}


def _draw(name: str, fill: bool):
    plt.close("all")
    SPELLINGS[name][0](_frame(), fill)
    return plt.gcf()


FILLS = pytest.mark.parametrize("fill", [False, True], ids=["lines", "bands"])


class TestEachLayerCarriesItsLevel:
    @FILLS
    @pytest.mark.parametrize("name", list(SPELLINGS))
    def test_every_layer_is_named_for_the_group_it_draws(self, name, fill):
        # Fails on origin/main for every spelling: no contour layer carried a
        # name. The name is held against the curves, not against an order.
        layers = _contours(_draw(name, fill))

        # One layer per set, so nothing registered twice -- `kdeplot` and the
        # plotter beneath it are both patched.
        assert len(layers) == SPELLINGS[name][1]
        for layer in layers:
            assert layer.schema.get("name") == _group_drawn(layer)

    @pytest.mark.parametrize("name", list(SPELLINGS))
    def test_bands_and_lines_of_the_same_data_are_named_alike(self, name):
        filled = _names(_draw(name, fill=True))
        unfilled = _names(_draw(name, fill=False))

        assert filled == unfilled
        assert set(filled) == {"u", "v"}

    @FILLS
    def test_the_axes_still_hold_only_x_and_y(self, fill):
        # The name is the layer's label. It is not a third axis.
        for layer in _contours(_draw("kdeplot", fill)):
            axes = layer.schema[MaidrKey.AXES]
            assert {str(getattr(key, "value", key)) for key in axes} == {"x", "y"}
            assert axes[MaidrKey.X] == {MaidrKey.LABEL: "x"}
            assert axes[MaidrKey.Y] == {MaidrKey.LABEL: "y"}

    @FILLS
    def test_a_colorbar_per_level_is_not_a_layer(self, fill):
        # With `cbar=True` and `hue=` seaborn draws a colorbar for each
        # level's set: measured, three axes on the figure.
        fig = _draw("kdeplot cbar", fill)

        assert len(fig.axes) == 3
        assert [plot.type for plot in FigureManager.get_maidr(fig).plots] == [
            PlotType.CONTOUR
        ] * 2

    @FILLS
    def test_a_grid_s_univariate_layers_keep_their_names(self, fill):
        # A jointplot's marginal curves were named before and still are.
        plots = FigureManager.get_maidr(_draw("jointplot", fill)).plots

        assert [plot.type for plot in plots].count(PlotType.SMOOTH) == 4
        assert sorted(
            plot.schema.get("name") for plot in plots if plot.type == PlotType.SMOOTH
        ) == ["u", "u", "v", "v"]


class TestNamesComeFromTheLegendNotFromPosition:
    @FILLS
    @pytest.mark.parametrize("order", [["u", "v"], ["v", "u"]])
    def test_the_legend_lists_the_levels_in_the_order_they_are_drawn(self, fill, order):
        # The measurement, pinned: here the two orders agree, which is not so
        # for the univariate curves. Position would name these right. The
        # next test is the chart where it does not.
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", hue="h", hue_order=order, fill=fill, ax=ax)

        listed = [text.get_text() for text in legend_of(ax).get_texts()]
        layers = _contours(fig)
        assert listed == order
        assert [_group_drawn(layer) for layer in layers] == order
        assert [layer.schema.get("name") for layer in layers] == order

    @FILLS
    def test_a_level_seaborn_skips_does_not_shift_the_names(self, fill):
        # One observation is no density: seaborn draws nothing for the level
        # and lists it in the legend all the same. Three swatches and two
        # sets, and pairing them off calls the `u` set `solo` and the `v` set
        # `u`.
        lone = pd.DataFrame({"x": [9.0], "y": [9.0], "h": ["solo"]})
        frame = pd.concat([lone, _frame()[["x", "y", "h"]]], ignore_index=True)

        fig, ax = plt.subplots()
        sns.kdeplot(frame, x="x", y="y", hue="h", fill=fill, ax=ax)

        listed = [text.get_text() for text in legend_of(ax).get_texts()]
        layers = _contours(fig)
        assert listed == ["solo", "u", "v"]
        assert len([c for c in ax.collections if isinstance(c, ContourSet)]) == 2
        assert [layer.schema.get("name") for layer in layers] == ["u", "v"]
        assert [_group_drawn(layer) for layer in layers] == ["u", "v"]

    @FILLS
    def test_a_pairplot_s_legend_is_read_when_the_chart_is_rendered(self, fill):
        # `pairplot` builds its legend after every panel is drawn, so there
        # is none to read when the layers register.
        grid = sns.pairplot(
            _frame()[["x", "y", "h"]], hue="h", kind="kde", plot_kws=dict(fill=fill)
        )
        layers = _contours(grid.figure)

        assert [layer.schema.get("name") for layer in layers] == [
            _group_drawn(layer) for layer in layers
        ]


class TestWhatIsLeftUnnamed:
    @FILLS
    def test_no_legend_no_names(self, fill):
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", hue="h", legend=False, fill=fill, ax=ax)

        assert _names(fig) == [None, None]
        # Left out of the layer, not written as an empty one.
        assert all("name" not in layer.schema for layer in _contours(fig))

    @FILLS
    def test_two_levels_in_one_color_are_not_told_apart(self, fill):
        # Two swatches claim each set: one color unfilled, one ramp filled.
        # The drawing does not tell them apart either.
        fig, ax = plt.subplots()
        sns.kdeplot(
            _frame(),
            x="x",
            y="y",
            hue="h",
            palette={"u": "C0", "v": "C0"},
            fill=fill,
            ax=ax,
        )

        assert _names(fig) == [None, None]

    @FILLS
    def test_a_set_no_swatch_claims_is_unnamed_and_the_other_is_not(self, fill):
        # Recolored after the call: curves in a color the legend does not
        # hold, bands in a colormap no swatch's ramp is.
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", hue="h", fill=fill, ax=ax)
        first = next(c for c in ax.collections if isinstance(c, ContourSet))
        if fill:
            first.set_cmap("viridis")
        else:
            first.set_edgecolor("black")

        assert _names(fig) == [None, "v"]

    @FILLS
    def test_the_only_set_of_a_one_panel_chart_is_unnamed(self, fill):
        # The floor every hue-split reader keeps: a name on the only layer
        # reads as though there were another to tell it from.
        frame = _frame()
        fig, ax = plt.subplots()
        sns.kdeplot(frame[frame.h == "u"], x="x", y="y", hue="h", fill=fill, ax=ax)

        assert legend_of(ax) is not None
        assert _names(fig) == [None]

    @FILLS
    def test_the_only_set_of_a_panel_of_a_grid_is_named(self, fill):
        # One hue level per panel when `col` is the hue variable: the other
        # level is drawn next door, and the legend names both (#608).
        grid = sns.displot(
            _frame(), x="x", y="y", hue="h", col="h", kind="kde", fill=fill
        )
        layers = _contours(grid.figure)

        assert [layer.schema.get("name") for layer in layers] == ["u", "v"]
        assert [_group_drawn(layer) for layer in layers] == ["u", "v"]

    @FILLS
    @pytest.mark.parametrize(
        "draw",
        [
            lambda df, fill: sns.kdeplot(df, x="x", y="y", fill=fill),
            lambda df, fill: sns.displot(df, x="x", y="y", kind="kde", fill=fill),
            lambda df, fill: sns.displot(
                df, x="x", y="y", col="h", kind="kde", fill=fill
            ),
            lambda df, fill: sns.jointplot(df, x="x", y="y", kind="kde", fill=fill),
        ],
        ids=["kdeplot", "displot", "displot col", "jointplot"],
    )
    def test_a_density_without_hue_is_unnamed(self, draw, fill):
        draw(_frame(), fill)

        layers = _contours(plt.gcf())
        assert layers
        assert all("name" not in layer.schema for layer in layers)

    def test_no_axes_no_names(self):
        assert contour_set_names(None, [object(), object()]) == [None, None]


class TestWhatIsNotTouched:
    def test_a_plain_contour_is_unnamed_whatever_the_legend_says(self):
        # Two `ax.contour` calls, each in one color, and a legend naming
        # those colors: exactly what a hue-split density looks like. The
        # `Axes.contour` patch asks for no name, so none is given.
        axis = np.linspace(-3, 3, 40)
        x, y = np.meshgrid(axis, axis)

        fig, ax = plt.subplots()
        ax.contour(x, y, np.exp(-((x - 1) ** 2 + y**2)), colors="C0")
        ax.contour(x, y, np.exp(-((x + 1) ** 2 + y**2)), colors="C1")
        ax.legend(
            handles=[Line2D([], [], color="C0"), Line2D([], [], color="C1")],
            labels=["right", "left"],
        )

        layers = _contours(fig)
        assert len(layers) == 2
        assert all("name" not in layer.schema for layer in layers)

    @pytest.mark.parametrize("fill", [False, True])
    def test_univariate_curves_are_named_as_before(self, fill):
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", hue="h", fill=fill, ax=ax)

        plots = FigureManager.get_maidr(fig).plots
        assert [plot.type for plot in plots] == [PlotType.SMOOTH] * 2
        assert sorted(plot.schema.get("name") for plot in plots) == ["u", "v"]

    def test_a_bivariate_histogram_s_meshes_are_named_as_before(self):
        fig, ax = plt.subplots()
        sns.histplot(_frame(), x="x", y="y", hue="h", ax=ax)

        plots = FigureManager.get_maidr(fig).plots
        assert [plot.type for plot in plots] == [PlotType.HEAT] * 2
        assert [plot.schema.get("name") for plot in plots] == ["u", "v"]

    def test_an_unfilled_displot_reads_the_curves_kdeplot_reads(self):
        # `displot`'s unfilled sets were registered by the `Axes.contour`
        # patch and are registered by the plotter's patch now, to be named.
        # What they read is the same.
        frame = _frame()
        grid = sns.displot(frame, x="x", y="y", hue="h", kind="kde")
        (panel,) = grid.axes.flat
        fig, ax = plt.subplots()
        sns.kdeplot(frame, x="x", y="y", hue="h", ax=ax)

        from_displot, from_kdeplot = _contours(grid.figure), _contours(fig)
        assert len(from_displot) == 2
        assert [layer.schema[MaidrKey.DATA] for layer in from_displot] == [
            layer.schema[MaidrKey.DATA] for layer in from_kdeplot
        ]
        assert [layer._contour_set for layer in from_displot] == [
            c for c in panel.collections if isinstance(c, ContourSet)
        ]

    def test_a_contour_drawn_on_a_displot_panel_afterwards_still_registers(self):
        # The plotter's patch draws inside the internal context. Left set, a
        # later `ax.contour` would register nothing.
        grid = sns.displot(_frame(), x="x", y="y", hue="h", kind="kde")
        (panel,) = grid.axes.flat
        axis = np.linspace(-3, 3, 40)
        x, y = np.meshgrid(axis, axis)
        panel.contour(x, y, np.exp(-(x**2 + y**2)), levels=[0.5])

        assert _names(grid.figure) == ["u", "v", None]
