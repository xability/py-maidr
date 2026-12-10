"""A seaborn violin's density layer names each violin by its group.

The ``violin_kde`` layer named its violins from the category axis: one tick
label per body when the counts agreed, ``Group 1``, ``Group 2``, ... when they
did not. They disagree whenever seaborn draws a group without a body (a group
with no variance is drawn as a flat line) or draws several bodies at one tick
(a hue). Measured on ``origin/main`` (479bc69), categories ``a``, ``c``, ``b``
in draw order, ``b`` constant::

    sns.violinplot(flat, x="g", y="y")            violin_box a, c, b
                                                  violin_kde Group 1, Group 2
    sns.violinplot(df, x="g", y="y", hue="h")     violin_box a_u, a_v, ... b_v
                                                  violin_kde Group 1 ... Group 6

and the same for horizontal, split, ``catplot`` (each facet), ``inner="quart"``,
``"point"`` and ``"stick"``. maidr.js reads the name as the violin's label, so
moving from the box layer to the density layer of violin ``a`` announced
``Group 1``.

Now each body is named after the group seaborn drew it for, as the box layer
names its box; the flat group stays out of the density layer, which still
holds only the bodies drawn. The pairing is declined, and the axis names the
violins as before, when the groups do not account for the bodies one for one
or a body sits at another category's tick.
"""

from __future__ import annotations

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402

import maidr  # noqa: E402,F401
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.patch.violin_body_names import body_names  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    """Three categories over two hue levels, drawn in the order a, c, b."""
    rng = np.random.default_rng(3)
    return pd.DataFrame(
        {
            "g": np.repeat(["a", "c", "b"], 20),
            "h": np.tile(["u", "v"], 30),
            "y": rng.normal(size=60),
        }
    )


def flat() -> pd.DataFrame:
    """``frame()`` with every value of category ``b`` the same."""
    data = frame()
    data.loc[data["g"] == "b", "y"] = 1.0
    return data


def flat_one() -> pd.DataFrame:
    """``frame()`` with only ``b`` at hue ``u`` constant."""
    data = frame()
    data.loc[(data["g"] == "b") & (data["h"] == "u"), "y"] = 1.0
    return data


def _value(item):
    return getattr(item, "value", item)


def layers(fig) -> list[dict]:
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
    return [
        point["z"]
        for layer in layers(fig)
        if _value(layer["type"]) == "violin_box"
        for point in layer["data"]
    ]


def kde_names(fig) -> list:
    """The name the density layer gives each violin, panel by panel."""
    names = []
    for layer in layers(fig):
        if _value(layer["type"]) != "violin_kde":
            continue
        assert len(layer["selectors"]) == len(layer["data"])
        for violin in layer["data"]:
            first = {str(_value(k)): v for k, v in violin[0].items()}
            names.append(first["x"])
    return names


def _figure(result):
    return result.figure if hasattr(result, "figure") else result.get_figure()


FLAT = {
    "vertical": lambda: sns.violinplot(flat(), x="g", y="y"),
    "horizontal": lambda: sns.violinplot(flat(), y="g", x="y"),
    "catplot": lambda: sns.catplot(flat(), x="g", y="y", kind="violin"),
    "quart": lambda: sns.violinplot(flat(), x="g", y="y", inner="quart"),
    "point": lambda: sns.violinplot(flat(), x="g", y="y", inner="point"),
    "stick": lambda: sns.violinplot(flat(), x="g", y="y", inner="stick"),
    "no-inner": lambda: sns.violinplot(flat(), x="g", y="y", inner=None),
}


class TestAGroupWithoutVariance:
    @pytest.mark.parametrize("draw", FLAT.values(), ids=FLAT)
    def test_the_bodies_are_named_by_category(self, draw) -> None:
        fig = _figure(draw())

        assert kde_names(fig) == ["a", "c"]

    @pytest.mark.parametrize("draw", FLAT.values(), ids=FLAT)
    def test_each_layer_registers_once(self, draw) -> None:
        fig = _figure(draw())

        assert types(fig).count("violin_kde") == 1
        assert types(fig).count("violin_box") <= 1

    def test_the_box_layer_still_holds_the_flat_group(self) -> None:
        fig = _figure(sns.violinplot(flat(), x="g", y="y"))

        assert box_names(fig) == ["a", "c", "b"]
        assert types(fig) == ["violin_box", "violin_kde"]

    def test_the_inner_points_agree(self) -> None:
        fig = _figure(sns.violinplot(flat(), x="g", y="y", inner="point"))

        assert types(fig) == ["violin_kde", "point", "point"]
        points = [layer["data"][0]["xLabel"] for layer in layers(fig)[1:]]
        assert kde_names(fig) == points == ["a", "c"]

    def test_each_facet_names_its_own_bodies(self) -> None:
        grid = sns.catplot(flat(), x="g", y="y", col="h", kind="violin")

        assert kde_names(grid.figure) == ["a", "c", "a", "c"]

    def test_a_flat_hue_level_within_a_category(self) -> None:
        fig = _figure(sns.violinplot(flat_one(), x="g", y="y", hue="h"))

        assert kde_names(fig) == ["a_u", "a_v", "c_u", "c_v", "b_v"]

    def test_a_flat_hue_level_of_a_split_violin(self) -> None:
        fig = _figure(sns.violinplot(flat_one(), x="g", y="y", hue="h", split=True))

        assert kde_names(fig) == ["a_u", "a_v", "c_u", "c_v", "b_v"]

    def test_a_flat_hue_level_of_a_horizontal_violin(self) -> None:
        data = frame()
        data.loc[(data["g"] == "b") & (data["h"] == "v"), "y"] = 1.0
        fig = _figure(sns.violinplot(data, y="g", x="y", hue="h"))

        assert kde_names(fig) == ["a_u", "a_v", "c_u", "c_v", "b_u"]

    def test_a_whole_flat_category_under_a_hue(self) -> None:
        fig = _figure(sns.violinplot(flat(), x="g", y="y", hue="h"))

        assert kde_names(fig) == ["a_u", "a_v", "c_u", "c_v"]

    def test_a_numeric_category_axis(self) -> None:
        # `native_scale=True` leaves the axis numeric, so no tick is checked
        # and the groups' own values name the bodies.
        rng = np.random.default_rng(4)
        where = np.repeat([1, 2, 5], 30)
        values = np.where(where == 2, 1.0, rng.normal(size=90))
        fig = _figure(sns.violinplot(x=where, y=values, native_scale=True))

        assert kde_names(fig) == ["1", "5"]

    def test_a_flat_wide_form_column(self) -> None:
        rng = np.random.default_rng(5)
        wide = pd.DataFrame({"y": np.ones(40), "z": rng.normal(size=40)})
        fig = _figure(sns.violinplot(data=wide))

        assert kde_names(fig) == ["z"]


HUE = {
    "vertical": lambda: sns.violinplot(frame(), x="g", y="y", hue="h"),
    "horizontal": lambda: sns.violinplot(frame(), y="g", x="y", hue="h"),
    "split": lambda: sns.violinplot(frame(), x="g", y="y", hue="h", split=True),
    "catplot": lambda: sns.catplot(frame(), x="g", y="y", hue="h", kind="violin"),
}


class TestAHue:
    @pytest.mark.parametrize("draw", HUE.values(), ids=HUE)
    def test_the_two_layers_agree(self, draw) -> None:
        # Six bodies at three ticks: the axis could not name them, and they
        # were Group 1 to Group 6.
        fig = _figure(draw())

        assert kde_names(fig) == box_names(fig)
        assert sorted(kde_names(fig)) == [
            "a_u",
            "a_v",
            "b_u",
            "b_v",
            "c_u",
            "c_v",
        ]


class TestWhatMustNotChange:
    def test_a_plain_violin(self) -> None:
        fig = _figure(sns.violinplot(frame(), x="g", y="y"))

        assert kde_names(fig) == box_names(fig) == ["a", "c", "b"]

    def test_a_horizontal_violin_keeps_the_box_layer_s_order(self) -> None:
        fig = _figure(sns.violinplot(frame(), y="g", x="y"))

        assert kde_names(fig) == box_names(fig)

    def test_a_violin_relabeled_after_the_call(self) -> None:
        # The density layer now names a seaborn violin as the box layer
        # does, from seaborn's data. Before, it took the relabeled ticks,
        # and the two layers of the chart disagreed.
        fig = _figure(sns.violinplot(frame(), x="g", y="y"))
        fig.axes[0].set_xticks([0, 1, 2], ["A", "C", "B"])

        assert kde_names(fig) == box_names(fig) == ["a", "c", "b"]

    def test_a_single_distribution(self) -> None:
        # No category to pair by; named by the axis as before.
        fig = _figure(sns.violinplot(y=frame()["y"]))

        assert types(fig) == ["violin_box", "violin_kde"]
        assert len(kde_names(fig)) == 1

    def test_a_hue_without_a_category_is_paired_by_level(self) -> None:
        # This was left unpaired while the box layer read the chart as one
        # pooled "Violin" and the density layer said "Group 1", "Group 2".
        # Both layers now read one violin per hue level, named by the level
        # (#1029); `tests/core/plot/test_violin_hue_no_category.py` pins it.
        fig = _figure(sns.violinplot(frame(), y="y", hue="h"))

        assert box_names(fig) == kde_names(fig) == ["u", "v"]

    def test_the_matplotlib_violin(self) -> None:
        fig, ax = plt.subplots()
        ax.violinplot([[1, 2, 3, 4], [2, 3, 4, 6], [5, 5, 6, 7]])

        assert kde_names(fig) == ["Group 1", "Group 2", "Group 3"]


class TestThePairingDeclines:
    def _plotter_and_bodies(self, data):
        """Draw ``data`` and capture seaborn's plotter and the bodies."""
        import seaborn.categorical as categorical

        captured = {}
        original = categorical._CategoricalPlotter.plot_violins

        def spy(self, *args, **kwargs):
            captured["plotter"] = self
            return original(self, *args, **kwargs)

        categorical._CategoricalPlotter.plot_violins = spy
        try:
            ax = sns.violinplot(data, x="g", y="y")
        finally:
            categorical._CategoricalPlotter.plot_violins = original
        bodies = [c for c in ax.collections if isinstance(c, PolyCollection)]
        plotter = captured["plotter"]
        return ax, plotter.plot_data, plotter, bodies

    def test_when_the_paired_names_are_read(self) -> None:
        ax, panel, plotter, bodies = self._plotter_and_bodies(flat())

        assert body_names(ax, panel, plotter, bodies) == ["a", "c"]

    def test_when_a_body_is_unaccounted_for(self) -> None:
        ax, panel, plotter, bodies = self._plotter_and_bodies(flat())

        assert body_names(ax, panel, plotter, bodies[:1]) is None

    def test_when_a_body_sits_at_another_category(self) -> None:
        ax, panel, plotter, bodies = self._plotter_and_bodies(flat())

        assert body_names(ax, panel, plotter, bodies[::-1]) is None
