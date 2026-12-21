"""A seaborn violin of wide-form data names each violin by its column.

``sns.violinplot(data=df_wide)`` puts each column on the category axis and,
as seaborn's own default for wide-form data, colors the violins by the same
column names: ``plot_data`` holds them in both the category column and the
hue column, while ``plotter.variables`` names neither. The box layer joins a
category and a hue as ``f"{category}_{hue}"`` unless the hue is the category,
and decided that by the variables' names, which are both ``None`` here.
Measured on ``origin/main`` (479bc69), columns ``y`` and ``z``::

    sns.violinplot(data=wide)                  violin_box y_y, z_z  violin_kde y, z
    sns.violinplot(data=wide, orient="h")      violin_box y_y, z_z  violin_kde y, z
    sns.catplot(data=wide, kind="violin")      violin_box y_y, z_z  violin_kde y, z
    sns.violinplot(data=wide, inner="quart")   violin_box y_y, z_z  violin_kde y, z
    sns.violinplot(data=np_array)              violin_box 0_0, 1_1, 2_2
    sns.violinplot(df, x="g", y="y", hue="g2") violin_box a_a, ...  (g2 a copy of g)

The box layer now asks whether the hue column restates the category row by
row, as the ``inner="point"``/``"stick"`` layers already do, so it names the
violins ``y`` and ``z``: what the density layer, ``boxplot``, ``stripplot``
and the axis say. A hue that differs from the category keeps the joined name
(``a_u``).
"""

from __future__ import annotations

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import maidr  # noqa: E402,F401
from maidr.core.figure_manager import FigureManager  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def wide() -> pd.DataFrame:
    """Two columns of forty values, the shape the defect was reported on."""
    rng = np.random.default_rng(0)
    return pd.DataFrame({"y": rng.normal(size=40), "z": rng.normal(size=40)})


def long() -> pd.DataFrame:
    """Three categories over two hue levels, every combination populated."""
    rng = np.random.default_rng(3)
    return pd.DataFrame(
        {
            "g": np.repeat(["a", "b", "c"], 20),
            "h": np.tile(["u", "v"], 30),
            "y": rng.normal(size=60),
        }
    )


def _value(item):
    return getattr(item, "value", item)


def layers(fig) -> list[dict]:
    """Every layer of every panel of ``fig``, in registration order."""
    schema = FigureManager.get_maidr(fig)._flatten_maidr()
    return [
        layer
        for row in schema["subplots"]
        for cell in row
        for layer in cell.get("layers", [])
    ]


def types(fig) -> list[str]:
    return [_value(layer["type"]) for layer in layers(fig)]


def box_names(fig) -> list[str]:
    """What each ``violin_box`` layer calls its violins, panel by panel."""
    return [
        point["z"]
        for layer in layers(fig)
        if _value(layer["type"]) == "violin_box"
        for point in layer["data"]
    ]


def _kde(fig) -> list[str]:
    """What each ``violin_kde`` layer calls its violins, panel by panel."""
    names = []
    for layer in layers(fig):
        if _value(layer["type"]) != "violin_kde":
            continue
        for violin in layer["data"]:
            first = {str(_value(k)): v for k, v in violin[0].items()}
            names.append(first["x"])
    return names


def _figure(result):
    return result.figure if hasattr(result, "figure") else result.get_figure()


WIDE_SPELLINGS = {
    "vertical": lambda: sns.violinplot(data=wide()),
    "horizontal": lambda: sns.violinplot(data=wide(), orient="h"),
    "catplot": lambda: sns.catplot(data=wide(), kind="violin"),
    "catplot-horizontal": lambda: sns.catplot(data=wide(), kind="violin", orient="h"),
    # `color=` makes seaborn drop the hue variable, but not the column.
    "color": lambda: sns.violinplot(data=wide(), color="C0"),
}


class TestWideFormIsNamedByColumn:
    @pytest.mark.parametrize("draw", WIDE_SPELLINGS.values(), ids=WIDE_SPELLINGS)
    def test_the_box_layer_names_each_column_once(self, draw) -> None:
        fig = _figure(draw())

        assert box_names(fig) == ["y", "z"]

    @pytest.mark.parametrize("draw", WIDE_SPELLINGS.values(), ids=WIDE_SPELLINGS)
    def test_the_two_layers_agree(self, draw) -> None:
        fig = _figure(draw())

        assert box_names(fig) == _kde(fig) == ["y", "z"]

    @pytest.mark.parametrize("draw", WIDE_SPELLINGS.values(), ids=WIDE_SPELLINGS)
    def test_each_violin_registers_once(self, draw) -> None:
        fig = _figure(draw())

        assert types(fig) == ["violin_box", "violin_kde"]

    def test_the_quartile_layer_names_each_column_once(self) -> None:
        fig = _figure(sns.violinplot(data=wide(), inner="quart"))

        assert types(fig) == ["violin_box", "violin_kde"]
        assert box_names(fig) == ["y", "z"]

    def test_a_dict_of_columns(self) -> None:
        rng = np.random.default_rng(1)
        data = {"p": rng.normal(size=10), "q": rng.normal(size=12)}
        fig = _figure(sns.violinplot(data=data))

        assert box_names(fig) == ["p", "q"]

    def test_an_array_whose_columns_are_numbered(self) -> None:
        # seaborn turns the category column into strings and leaves the hue
        # column as integers, so the comparison is made as strings.
        rng = np.random.default_rng(2)
        fig = _figure(sns.violinplot(data=rng.normal(size=(30, 3))))

        assert box_names(fig) == ["0", "1", "2"]


class TestAHueThatRestatesTheCategory:
    def test_a_copy_of_the_category_under_another_name(self) -> None:
        frame = long().assign(g2=lambda f: f["g"])
        fig = _figure(sns.violinplot(frame, x="g", y="y", hue="g2"))

        assert box_names(fig) == ["a", "b", "c"]

    def test_the_same_list_passed_twice(self) -> None:
        frame = long()
        fig = _figure(
            sns.violinplot(x=list(frame["g"]), y=list(frame["y"]), hue=list(frame["g"]))
        )

        assert box_names(fig) == ["a", "b", "c"]


JOINED = ["a_u", "a_v", "b_u", "b_v", "c_u", "c_v"]

HUE_SPELLINGS = {
    "vertical": lambda: sns.violinplot(long(), x="g", y="y", hue="h"),
    "horizontal": lambda: sns.violinplot(long(), y="g", x="y", hue="h"),
    "split": lambda: sns.violinplot(long(), x="g", y="y", hue="h", split=True),
    "catplot": lambda: sns.catplot(long(), x="g", y="y", hue="h", kind="violin"),
}


class TestWhatMustNotChange:
    @pytest.mark.parametrize("draw", HUE_SPELLINGS.values(), ids=HUE_SPELLINGS)
    def test_a_hue_that_differs_keeps_the_joined_name(self, draw) -> None:
        fig = _figure(draw())

        assert sorted(box_names(fig)) == JOINED

    def test_the_hue_named_as_the_category(self) -> None:
        fig = _figure(sns.violinplot(long(), x="g", y="y", hue="g"))

        assert box_names(fig) == ["a", "b", "c"]

    def test_two_unnamed_variables_with_different_values(self) -> None:
        frame = long()
        fig = _figure(
            sns.violinplot(x=list(frame["g"]), y=list(frame["y"]), hue=list(frame["h"]))
        )

        assert sorted(box_names(fig)) == JOINED

    def test_a_facet_grid_keeps_each_panel_s_names(self) -> None:
        frame = long()
        grid = sns.catplot(frame, x="g", y="y", col="h", kind="violin")

        assert box_names(grid.figure) == ["a", "b", "c", "a", "b", "c"]

    @pytest.mark.parametrize(
        "draw, kind",
        [
            (lambda: sns.boxplot(data=wide()), "box"),
            (lambda: sns.boxenplot(data=wide()), "boxen"),
        ],
        ids=["boxplot", "boxenplot"],
    )
    def test_the_other_wide_form_boxes_already_named_the_columns(
        self, draw, kind
    ) -> None:
        fig = _figure(draw())

        assert types(fig) == [kind]
        assert [point["z"] for point in layers(fig)[0]["data"]] == ["y", "z"]

    @pytest.mark.parametrize("draw", [sns.stripplot, sns.swarmplot])
    def test_the_wide_form_points_already_named_the_columns(self, draw) -> None:
        fig = _figure(draw(data=wide()))

        assert types(fig) == ["point", "point"]
        assert [layer["data"][0]["xLabel"] for layer in layers(fig)] == ["y", "z"]
