"""A seaborn violin with a hue and no category reads one violin per hue level.

``sns.violinplot(df, y="y", hue="h")`` draws one body per hue level (#1029).
Measured on ``origin/main`` (e2c68eb), seaborn 0.13.2, hue levels ``u`` and
``v``::

    violin_box   one row, "Violin", the statistics of both levels pooled,
                 and two selectors (one per drawn box) for that one row
    violin_kde   two bodies, named "Group 1" and "Group 2"

The same for horizontal, ``split=True``, ``dodge=False`` (one selector),
``catplot(kind="violin")`` and each of its facets. With ``inner="quart"`` no
box layer was emitted. Now both layers read one violin per hue level, named
by the level, with each level's own statistics, in seaborn's draw order.

Two things came with it:

* the inner-box lines were paired with violins by their position on the
  category axis. A split violin and ``dodge=False`` put two violins at one
  position, so their six lines were read as one violin. That also hit a
  chart with a category: ``sns.violinplot(df, x="g", y="y", hue="h",
  split=True)`` emitted four rows and two selectors, the first naming a
  median line that was not its own. The lines are now read in draw order,
  each violin's median line checked against its group's median;
* a constant group whose variance comes out a few units in the last place
  above zero gets a body from seaborn: a polygon about 4e-15 tall, drawn as
  a flat line. It was read as a violin whose every point had one value, and
  named ``Group 2``. It is now left out of the density layer, as the flat
  line seaborn draws for an exactly constant group is; its box row stays.
"""

from __future__ import annotations

import re

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")
pytest.importorskip("lxml")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.patch.violin_box_lines import box_lines_in_draw_order  # noqa: E402
from tests.core.plot.drawn_css import for_cssselect  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    """Two hue levels, ``v`` first, and two categories, ``b`` first."""
    rng = np.random.default_rng(0)
    n = 90
    return pd.DataFrame(
        {
            "y": rng.normal(size=n),
            "h": rng.choice(["u", "v"], n),
            "g": rng.choice(["a", "b"], n),
            "k": rng.choice(["p", "q", "r"], n),
        }
    )


def constant(value: float) -> pd.DataFrame:
    """Level ``u`` spread out, level ``v`` every observation ``value``."""
    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "g": ["a"] * 60,
            "h": ["u"] * 30 + ["v"] * 30,
            "y": np.r_[rng.lognormal(size=30) + 1, [value] * 30],
        }
    )


def _schema(plot) -> dict:
    return {(k.value if hasattr(k, "value") else k): v for k, v in plot.schema.items()}


def layers(fig) -> list[dict]:
    return [_schema(plot) for plot in FigureManager.get_maidr(fig)._plots]


def of_type(fig, kind: str) -> list[dict]:
    return [layer for layer in layers(fig) if layer["type"] == kind]


def box_names(layer: dict) -> list[str]:
    return [row["z"] for row in layer["data"]]


def kde_names(layer: dict) -> list[str]:
    # Named under "x" in either orientation.
    assert len(layer["selectors"]) == len(layer["data"])
    return [violin[0]["x"] for violin in layer["data"]]


def _gid(selector: str) -> str:
    return selector.split("id='", 1)[1].split("'", 1)[0]


def _drawn_value(fig, selector: str, horizontal: bool) -> float:
    """The value at which the line a selector names is drawn."""
    gid = _gid(selector)
    for ax in fig.axes:
        for line in ax.lines:
            if line.get_gid() == gid:
                return float((line.get_xdata() if horizontal else line.get_ydata())[0])
    raise AssertionError(f"no line carries gid {gid!r}")


def _levels(data: pd.DataFrame) -> list[str]:
    return list(pd.unique(data["h"]))


def _median(data: pd.DataFrame, level: str) -> float:
    return float(np.median(data.loc[data["h"] == level, "y"]))


VERTICAL = {"y": "y", "hue": "h"}
HORIZONTAL = {"x": "y", "hue": "h"}

SPELLINGS = {
    "vertical": VERTICAL,
    "horizontal": HORIZONTAL,
    "split": {**VERTICAL, "split": True},
    "split, horizontal": {**HORIZONTAL, "split": True},
    "dodge=False": {**VERTICAL, "dodge": False},
    "dodge=False, horizontal": {**HORIZONTAL, "dodge": False},
    "dodge=True": {**VERTICAL, "dodge": True},
}

INNER = ["box", "quart", "point", "stick", None]


class TestEachHueLevelIsAViolin:
    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_both_layers_name_the_levels_in_draw_order(self, spelling) -> None:
        data = frame()
        ax = sns.violinplot(data, **SPELLINGS[spelling])
        (box,) = of_type(ax.figure, "violin_box")
        (kde,) = of_type(ax.figure, "violin_kde")

        assert box_names(box) == kde_names(kde) == _levels(data) == ["v", "u"]

    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_each_row_holds_its_own_level_s_statistics(self, spelling) -> None:
        data = frame()
        ax = sns.violinplot(data, **SPELLINGS[spelling])
        (box,) = of_type(ax.figure, "violin_box")

        for row in box["data"]:
            level = data.loc[data["h"] == row["z"], "y"]
            assert row["q2"] == pytest.approx(float(np.median(level)))
            assert row["q1"] == pytest.approx(float(np.percentile(level, 25)))

    @pytest.mark.parametrize("inner", INNER, ids=str)
    def test_every_inner_reads_the_levels(self, inner) -> None:
        data = frame()
        ax = sns.violinplot(data, **VERTICAL, inner=inner)
        (kde,) = of_type(ax.figure, "violin_kde")

        assert kde_names(kde) == ["v", "u"]
        boxes = of_type(ax.figure, "violin_box")
        if inner in ("box", "quart"):
            # Was no box layer at all with inner="quart".
            assert [box_names(b) for b in boxes] == [["v", "u"]]
        else:
            assert boxes == []
        if inner in ("point", "stick"):
            assert [layer["name"] for layer in of_type(ax.figure, "point")] == [
                "v",
                "u",
            ]

    def test_three_levels(self) -> None:
        data = frame()
        ax = sns.violinplot(data, y="y", hue="k")
        (box,) = of_type(ax.figure, "violin_box")
        (kde,) = of_type(ax.figure, "violin_kde")

        assert box_names(box) == kde_names(kde) == list(pd.unique(data["k"]))

    def test_a_numeric_hue(self) -> None:
        data = frame().assign(n=lambda df: np.where(df["h"] == "u", 1, 2))
        ax = sns.violinplot(data, y="y", hue="n")
        (box,) = of_type(ax.figure, "violin_box")
        (kde,) = of_type(ax.figure, "violin_kde")

        assert box_names(box) == kde_names(kde) == ["1", "2"]

    def test_catplot(self) -> None:
        grid = sns.catplot(frame(), y="y", hue="h", kind="violin")
        (box,) = of_type(grid.figure, "violin_box")
        (kde,) = of_type(grid.figure, "violin_kde")

        assert box_names(box) == kde_names(kde) == ["v", "u"]

    @pytest.mark.parametrize("split", [False, True])
    def test_catplot_facets(self, split) -> None:
        data = frame()
        grid = sns.catplot(data, y="y", hue="h", col="g", kind="violin", split=split)
        boxes = of_type(grid.figure, "violin_box")
        kdes = of_type(grid.figure, "violin_kde")

        assert len(boxes) == len(kdes) == 2
        for box, kde in zip(boxes, kdes):
            assert box_names(box) == kde_names(kde) == ["v", "u"]

    def test_nothing_registers_twice(self) -> None:
        ax = sns.violinplot(frame(), **VERTICAL)

        assert [layer["type"] for layer in layers(ax.figure)] == [
            "violin_box",
            "violin_kde",
        ]


class TestEachSelectorNamesItsOwnViolin:
    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_one_selector_per_row_at_that_row_s_median(self, spelling) -> None:
        kwargs = SPELLINGS[spelling]
        ax = sns.violinplot(frame(), **kwargs)
        (box,) = of_type(ax.figure, "violin_box")
        horizontal = "x" in kwargs and kwargs["x"] == "y"

        assert len(box["selectors"]) == len(box["data"])
        for row, selector in zip(box["data"], box["selectors"]):
            drawn = _drawn_value(ax.figure, selector["q2"], horizontal)
            assert drawn == pytest.approx(row["q2"])

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"x": "g", "y": "y", "hue": "h", "split": True},
            {"x": "g", "y": "y", "hue": "h", "dodge": False},
            {"y": "g", "x": "y", "hue": "h", "split": True},
        ],
        ids=["split", "dodge=False", "split, horizontal"],
    )
    def test_with_a_category_two_violins_at_one_position(self, kwargs) -> None:
        # Four rows and two selectors on main: the lines of both levels at
        # one category were read as one violin.
        ax = sns.violinplot(frame(), **kwargs)
        (box,) = of_type(ax.figure, "violin_box")
        horizontal = kwargs["x"] == "y"

        assert box_names(box) == ["b_v", "b_u", "a_v", "a_u"]
        assert len(box["selectors"]) == 4
        for row, selector in zip(box["data"], box["selectors"]):
            drawn = _drawn_value(ax.figure, selector["q2"], horizontal)
            assert drawn == pytest.approx(row["q2"])

    @pytest.mark.parametrize("spelling", ["vertical", "split", "dodge=False"])
    def test_the_selectors_resolve_in_the_svg(self, spelling) -> None:
        fig, ax = plt.subplots()
        sns.violinplot(frame(), ax=ax, **SPELLINGS[spelling])
        html = maidr.render(fig)._repr_html_()
        svg = re.search(r"<svg.*?</svg>", html, re.S)
        assert svg is not None
        root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
        for element in root.iter():
            if isinstance(element.tag, str) and "}" in element.tag:
                element.tag = element.tag.split("}", 1)[1]

        (box,) = of_type(fig, "violin_box")
        (kde,) = of_type(fig, "violin_kde")
        claimed = []
        for selector in box["selectors"]:
            for key in ("min", "iq", "q2"):
                found = CSSSelector(for_cssselect(selector[key]))(root)
                assert len(found) == 1, (key, selector[key])
                if key != "min":
                    claimed.extend(found)
        for selector in kde["selectors"]:
            assert len(CSSSelector(for_cssselect(selector))(root)) >= 1
        # No two violins name the same box or median.
        assert len({id(element) for element in claimed}) == len(claimed)


class TestAConstantLevel:
    @pytest.mark.parametrize(
        ("value", "log_scale"),
        [(5.0, False), (3.0, True), (7.0, True)],
        ids=["5.0", "3.0 log", "7.0 log"],
    )
    @pytest.mark.parametrize("category", [False, True], ids=["hue", "category"])
    def test_a_body_drawn_flat_is_left_out(self, value, log_scale, category) -> None:
        data = constant(value)
        kwargs = {"x": "g", "y": "y", "hue": "h"} if category else VERTICAL
        ax = sns.violinplot(data, log_scale=log_scale, **kwargs)
        # seaborn drew a body for the constant level, flat along the values.
        bodies = [c.get_paths()[0].vertices for c in ax.collections]
        assert len(bodies) == 2
        assert np.ptp(bodies[1][:, 1]) < 1e-13

        (box,) = of_type(ax.figure, "violin_box")
        (kde,) = of_type(ax.figure, "violin_kde")
        named = ["a_u", "a_v"] if category else ["u", "v"]
        assert box_names(box) == named
        # Was "Group 1", "Group 2", the second a violin of one value.
        assert kde_names(kde) == named[:1]

    @pytest.mark.parametrize("category", [False, True], ids=["hue", "category"])
    def test_reads_as_an_exactly_constant_level_does(self, category) -> None:
        # 2.0 has no variance at all: seaborn draws the flat line and no
        # body. The reading was already this one.
        kwargs = {"x": "g", "y": "y", "hue": "h"} if category else VERTICAL
        ax = sns.violinplot(constant(2.0), **kwargs)
        assert len(ax.collections) == 1

        (box,) = of_type(ax.figure, "violin_box")
        (kde,) = of_type(ax.figure, "violin_kde")
        named = ["a_u", "a_v"] if category else ["u", "v"]
        assert box_names(box) == named
        assert kde_names(kde) == named[:1]

    @pytest.mark.parametrize("value", [5.0, 2.0])
    def test_the_constant_row_names_its_own_lines(self, value) -> None:
        data = constant(value)
        ax = sns.violinplot(data, **VERTICAL)
        (box,) = of_type(ax.figure, "violin_box")

        assert len(box["selectors"]) == 2
        flat = box["selectors"][1]
        assert box["data"][1]["q2"] == value
        assert _drawn_value(ax.figure, flat["min"], False) == pytest.approx(value)


class TestWhatMustNotChange:
    def test_a_single_distribution_is_still_one_violin(self) -> None:
        ax = sns.violinplot(frame(), y="y")
        (box,) = of_type(ax.figure, "violin_box")

        assert box_names(box) == ["Violin"]
        assert len(box["selectors"]) == 1

    @pytest.mark.parametrize("horizontal", [False, True])
    def test_a_dodged_hue_with_a_category(self, horizontal) -> None:
        kwargs = {"x": "y", "y": "g"} if horizontal else {"x": "g", "y": "y"}
        ax = sns.violinplot(frame(), hue="h", **kwargs)
        (box,) = of_type(ax.figure, "violin_box")
        (kde,) = of_type(ax.figure, "violin_kde")

        assert box_names(box) == kde_names(kde) == ["b_v", "b_u", "a_v", "a_u"]
        for row, selector in zip(box["data"], box["selectors"]):
            drawn = _drawn_value(ax.figure, selector["q2"], horizontal)
            assert drawn == pytest.approx(row["q2"])

    def test_the_hue_as_the_category(self) -> None:
        ax = sns.violinplot(frame(), x="g", y="y", hue="g")
        (box,) = of_type(ax.figure, "violin_box")

        assert box_names(box) == ["b", "a"]


class TestTheDrawOrderReadingDeclines:
    def _drawn(self):
        data = frame()
        ax = sns.violinplot(data, **VERTICAL)
        values = [data.loc[data["h"] == level, "y"].to_numpy() for level in "vu"]
        return ax, list(ax.lines), values

    def test_when_every_line_fits(self) -> None:
        ax, lines, values = self._drawn()

        read = box_lines_in_draw_order(ax, lines, values, "vert")
        assert read is not None
        assert [entry["median"] for entry in read] == [lines[2], lines[5]]

    def test_when_the_groups_are_swapped(self) -> None:
        ax, lines, values = self._drawn()

        assert box_lines_in_draw_order(ax, lines, values[::-1], "vert") is None

    def test_when_a_line_is_missing_or_left_over(self) -> None:
        ax, lines, values = self._drawn()

        assert box_lines_in_draw_order(ax, lines[:-1], values, "vert") is None
        assert box_lines_in_draw_order(ax, lines, values[:1], "vert") is None

    def test_when_the_lines_are_out_of_order(self) -> None:
        ax, lines, values = self._drawn()

        assert box_lines_in_draw_order(ax, lines[::-1], values, "vert") is None
