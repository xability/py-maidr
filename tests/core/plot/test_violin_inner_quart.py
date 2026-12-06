"""``sns.violinplot(inner="quart")`` reads the three quartile lines it draws.

Measured on seaborn 0.13.2 before this was read::

    sns.violinplot(df, x="g", y="y")                  violin_box, violin_kde
    sns.violinplot(df, x="g", y="y", inner="quart")   violin_kde

while seaborn had drawn, per violin, the body and three two-point lines at
the group's 25th, 50th and 75th percentile, each as wide as the body is
there. The same through ``catplot(kind="violin")``, with ``hue=``, with
``split=True`` and horizontally.

Now a ``violin_box`` layer precedes the density layer, as it does for the
default violin:

* ``q1``, ``q2`` and ``q3`` are the values of the drawn lines, and each has a
  selector naming its line;
* ``min`` and ``max`` are the group's smallest and largest observation. They
  are not drawn as marks, so their selectors are empty, as is ``iq``. They
  are emitted because the bundled maidr.js (4.18.1) enters a ``violin_box``
  layer, and every next violin, on the minimum. With ``min`` and ``max``
  removed, every arrow key raised in the browser and no point was announced;
* a trio is paired with its violin by where it sits on the body and with its
  group by the percentiles it is drawn at, not by the order of drawing.

What the reader hears and sees outlined is measured in a browser by
``tests/browser/test_violin_quartile_highlight.py``.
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
from matplotlib.collections import PolyCollection  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.violin_quartile_plot import (  # noqa: E402
    is_quartile_inner,
    read_quartile_violins,
)
from maidr.core.plot.violinplot import ViolinBoxStatsCalculator  # noqa: E402

CATEGORIES = ["a", "b", "c"]
HUES = ["u", "v"]


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    """Three categories by two hue levels, every cell with its own quartiles."""
    rng = np.random.default_rng(11)
    n = 180
    return pd.DataFrame(
        {
            "y": rng.normal(size=n) * rng.uniform(0.5, 2.0, n),
            "g": rng.choice(CATEGORIES, n),
            "h": rng.choice(HUES, n),
        }
    )


ORDER = {"order": CATEGORIES, "hue_order": HUES}

#: Every spelling the layer is read from, keyed by a readable name. Each
#: draws on the axes it is given and returns nothing.
SPELLINGS = {
    "vertical": lambda ax: sns.violinplot(
        frame(), x="g", y="y", inner="quart", order=CATEGORIES, ax=ax
    ),
    "horizontal": lambda ax: sns.violinplot(
        frame(), x="y", y="g", inner="quart", order=CATEGORIES, ax=ax
    ),
    "quartile, spelled out": lambda ax: sns.violinplot(
        frame(), x="g", y="y", inner="quartile", order=CATEGORIES, ax=ax
    ),
    "hue, dodged": lambda ax: sns.violinplot(
        frame(), x="g", y="y", hue="h", inner="quart", ax=ax, **ORDER
    ),
    "hue, dodged, horizontal": lambda ax: sns.violinplot(
        frame(), x="y", y="g", hue="h", inner="quart", ax=ax, **ORDER
    ),
    "hue, split": lambda ax: sns.violinplot(
        frame(), x="g", y="y", hue="h", split=True, inner="quart", ax=ax, **ORDER
    ),
    "hue, overlapping": lambda ax: sns.violinplot(
        frame(), x="g", y="y", hue="h", dodge=False, inner="quart", ax=ax, **ORDER
    ),
    "unfilled": lambda ax: sns.violinplot(
        frame(), x="g", y="y", inner="quart", fill=False, order=CATEGORIES, ax=ax
    ),
}

HUED = {"hue, dodged", "hue, dodged, horizontal", "hue, split", "hue, overlapping"}
HORIZONTAL = {"horizontal", "hue, dodged, horizontal"}


def _plain(schema: dict) -> dict:
    return {(k.value if hasattr(k, "value") else k): v for k, v in schema.items()}


def _layers(figure) -> list[dict]:
    return [_plain(plot.schema) for plot in FigureManager.get_maidr(figure)._plots]


def _types(figure) -> list[str]:
    return [getattr(layer["type"], "value", layer["type"]) for layer in _layers(figure)]


def _box(figure) -> dict:
    return next(
        layer
        for layer, kind in zip(_layers(figure), _types(figure))
        if kind == "violin_box"
    )


def _draw(spelling: str):
    figure, ax = plt.subplots()
    SPELLINGS[spelling](ax)
    return figure, ax


def _group_values(data: pd.DataFrame, name: str, hued: bool) -> np.ndarray:
    if hued:
        category, hue = name.split("_")
        rows = (data["g"] == category) & (data["h"] == hue)
    else:
        rows = data["g"] == name
    return data.loc[rows, "y"].to_numpy()


def _line(ax, selector: str):
    gid = selector.split("id='", 1)[1].split("'", 1)[0]
    return next(line for line in ax.lines if line.get_gid() == gid)


def _distance(point: np.ndarray, outline: np.ndarray) -> float:
    """How far a point is from a closed outline, in data units."""
    start, end = outline[:-1], outline[1:]
    along = end - start
    length = (along**2).sum(axis=1)
    share = np.where(
        length > 0,
        ((point - start) * along).sum(axis=1) / np.where(length > 0, length, 1.0),
        0.0,
    )
    nearest = start + np.clip(share, 0.0, 1.0)[:, None] * along
    return float(np.hypot(*(nearest - point).T).min())


def _svg(figure):
    html = maidr.render(figure)._repr_html_()
    found = re.search(r"<svg.*?</svg>", html, re.S)
    assert found is not None
    root = etree.fromstring(found.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


class TestTheQuartilesAreRead:
    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_a_box_layer_precedes_the_density(self, spelling):
        # Was ['violin_kde'] for every one of these.
        figure, _ = _draw(spelling)

        assert _types(figure) == ["violin_box", "violin_kde"]
        box = _box(figure)
        assert box["orientation"] == ("horz" if spelling in HORIZONTAL else "vert")
        assert "violinOptions" not in box
        assert set(box["axes"]) <= {"x", "y", "z"}

    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_each_group_is_named_once_in_drawn_order(self, spelling):
        figure, _ = _draw(spelling)
        expected = (
            [f"{c}_{h}" for c in CATEGORIES for h in HUES]
            if spelling in HUED
            else CATEGORIES
        )

        assert [row["z"] for row in _box(figure)["data"]] == expected

    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_the_quartiles_are_the_groups_percentiles(self, spelling):
        figure, _ = _draw(spelling)
        data = frame()

        for row in _box(figure)["data"]:
            values = _group_values(data, row["z"], spelling in HUED)
            assert [row["q1"], row["q2"], row["q3"]] == pytest.approx(
                np.percentile(values, [25, 50, 75]), rel=1e-12, abs=1e-12
            )

    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_the_quartiles_are_the_values_of_the_lines_named(self, spelling):
        figure, ax = _draw(spelling)
        box = _box(figure)
        value_of = (
            (lambda line: line.get_xdata())
            if spelling in HORIZONTAL
            else (lambda line: line.get_ydata())
        )

        for row, selector in zip(box["data"], box["selectors"]):
            for key in ("q1", "q2", "q3"):
                drawn = np.asarray(value_of(_line(ax, selector[key])), dtype=float)
                assert drawn.tolist() == [row[key], row[key]]

    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_the_extremes_are_the_groups_own_and_carry_no_selector(self, spelling):
        # Not drawn as marks with inner="quart", so nothing is named for
        # them; and not Tukey whisker ends, which are not drawn either.
        figure, _ = _draw(spelling)
        box = _box(figure)
        data = frame()

        for row, selector in zip(box["data"], box["selectors"]):
            values = _group_values(data, row["z"], spelling in HUED)
            assert row["min"] == values.min()
            assert row["max"] == values.max()
            assert row["lowerOutliers"] == [] and row["upperOutliers"] == []
            assert selector["min"] == "" and selector["max"] == ""
            assert selector["iq"] == ""
            assert selector["lowerOutliers"] == [] == selector["upperOutliers"]

    def test_the_minimum_is_the_data_minimum_where_a_whisker_would_stop_short(self):
        # One far observation: the default violin's `min` is the Tukey whisker
        # end seaborn draws; here no whisker is drawn, so `min` is the datum.
        values = [-50.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
        data = pd.DataFrame({"g": ["a"] * 10, "y": values})
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", inner="quart", ax=ax)

        row = _box(figure)["data"][0]
        assert ViolinBoxStatsCalculator.compute(np.array(values))["min"] == 1.0
        assert row["min"] == -50.0
        assert row["max"] == 9.0


class TestATrioIsPairedWithItsOwnViolin:
    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_the_lines_named_sit_on_the_groups_violin(self, spelling):
        # Independent of the values: where each named line is drawn on the
        # category axis must be where seaborn put that group.
        figure, ax = _draw(spelling)
        box = _box(figure)
        across = (
            (lambda line: np.asarray(line.get_ydata(), dtype=float))
            if spelling in HORIZONTAL
            else (lambda line: np.asarray(line.get_xdata(), dtype=float))
        )

        for row, selector in zip(box["data"], box["selectors"]):
            category, _, hue = row["z"].partition("_")
            tick = float(CATEGORIES.index(category))
            for key in ("q1", "q2", "q3"):
                low, high = sorted(across(_line(ax, selector[key])))
                assert tick - 0.5 < low < high < tick + 0.5
                if spelling == "hue, split":
                    # Each half ends on the category's own position.
                    assert (high if hue == "u" else low) == pytest.approx(tick)
                elif spelling in ("hue, dodged", "hue, dodged, horizontal"):
                    centre = (low + high) / 2
                    assert centre < tick if hue == "u" else centre > tick
                else:
                    assert (low + high) / 2 == pytest.approx(tick)

    def test_overlapping_violins_keep_their_own_lines(self):
        # With dodge=False both hue levels are drawn at one position, so a
        # line lies inside both bodies' extents. Its two ends are on its own
        # body's outline and not on the other's.
        figure, ax = _draw("hue, overlapping")
        box = _box(figure)
        bodies = [c for c in ax.collections if isinstance(c, PolyCollection)]
        assert len(bodies) == len(box["data"]) == 6
        outlines = [body.get_paths()[0].vertices for body in bodies]

        for index, selector in enumerate(box["selectors"]):
            other = index + 1 if index % 2 == 0 else index - 1
            for key in ("q1", "q2", "q3"):
                line = _line(ax, selector[key])
                ends = np.column_stack([line.get_xdata(), line.get_ydata()])
                own = max(_distance(end, outlines[index]) for end in ends)
                wrong = max(_distance(end, outlines[other]) for end in ends)
                assert own < 1e-9, (index, key)
                assert wrong > 1e-3, (index, key)

    def test_a_trio_is_paired_by_its_values_not_by_its_place_in_the_list(self):
        figure, ax = plt.subplots()
        with maidr.core.context_manager.ContextManager.set_internal_context():
            sns.violinplot(
                frame(), x="g", y="y", inner="quart", order=CATEGORIES, ax=ax
            )
        data = frame()
        names = list(reversed(CATEGORIES))
        values = [_group_values(data, name, False) for name in names]

        violins = read_quartile_violins(
            ax, names, values, "vert", list(ax.lines), list(ax.collections)
        )

        assert [violin["group"] for violin in violins] == names
        for violin, group in zip(violins, values):
            assert violin["quartiles"] == pytest.approx(
                np.percentile(group, [25, 50, 75])
            )

    def test_a_violin_does_not_claim_lines_already_on_the_axes(self):
        # A two-point flat line across the first violin, at its median, and a
        # stray marker: both were there before the call.
        data = frame()
        median = float(np.median(_group_values(data, "a", False)))
        figure, ax = plt.subplots()
        (stray,) = ax.plot([-0.2, 0.2], [median, median])
        (marker,) = ax.plot([0.5], [0.0], marker="o")
        ax.axhline(median)
        sns.violinplot(data, x="g", y="y", inner="quart", order=CATEGORIES)

        assert _types(figure).count("violin_box") == 1
        box = _box(figure)
        named = {
            id(_line(ax, selector[key]))
            for selector in box["selectors"]
            for key in ("q1", "q2", "q3")
        }
        assert len(named) == 9
        assert not named & {id(stray), id(marker)}
        for row in box["data"]:
            values = _group_values(data, row["z"], False)
            assert row["q2"] == pytest.approx(np.median(values))


class TestTheSelectorsResolve:
    @pytest.mark.parametrize("spelling", list(SPELLINGS))
    def test_each_quartile_selector_matches_its_one_drawn_line(self, spelling):
        figure, _ = _draw(spelling)
        root = _svg(figure)
        box = _box(figure)
        horizontal = spelling in HORIZONTAL

        matched = []
        for row, selector in zip(box["data"], box["selectors"]):
            ends = []
            for key in ("q1", "q2", "q3"):
                found = CSSSelector(selector[key])(root)
                assert len(found) == 1, (row["z"], key)
                assert found[0].tag == "path"
                matched.append(found[0])
                numbers = [float(n) for n in re.findall(r"-?[\d.]+", found[0].get("d"))]
                assert len(numbers) == 4
                (x0, y0, x1, y1) = numbers
                # Flat on the value axis, as drawn.
                assert (x0 == x1) if horizontal else (y0 == y1)
                ends.append(x0 if horizontal else y0)
            # q1, median, q3 in page order: x grows right, y grows down.
            assert ends == sorted(ends, reverse=not horizontal)

        assert len({id(element) for element in matched}) == len(matched)

    def test_a_second_render_names_the_same_number_of_lines(self):
        figure, _ = _draw("hue, split")
        plot = next(
            plot
            for plot in FigureManager.get_maidr(figure)._plots
            if plot.type.value == "violin_box"
        )

        first = _plain(plot.render())
        second = _plain(plot.render())

        assert len(first["selectors"]) == len(first["data"]) == 6
        assert len(second["selectors"]) == len(second["data"]) == 6
        assert len(plot.elements) == 18
        assert [row["z"] for row in first["data"]] == [
            row["z"] for row in second["data"]
        ]


class TestTheFigureLevelSpelling:
    def test_catplot_reads_as_the_axes_level_function_does(self):
        grid = sns.catplot(
            frame(), x="g", y="y", kind="violin", inner="quart", order=CATEGORIES
        )
        figure_level = _box(grid.figure)["data"]
        assert _types(grid.figure) == ["violin_box", "violin_kde"]

        plt.close("all")
        figure, _ = _draw("vertical")

        assert figure_level == _box(figure)["data"]

    def test_catplot_with_hue_and_split(self):
        grid = sns.catplot(
            frame(),
            x="g",
            y="y",
            hue="h",
            split=True,
            kind="violin",
            inner="quart",
            **ORDER,
        )
        figure_level = _box(grid.figure)["data"]

        plt.close("all")
        figure, _ = _draw("hue, split")

        assert figure_level == _box(figure)["data"]

    def test_each_facet_reads_its_own_rows(self):
        data = frame()
        grid = sns.catplot(
            data,
            x="g",
            y="y",
            col="h",
            kind="violin",
            inner="quart",
            order=CATEGORIES,
            col_order=HUES,
        )

        assert _types(grid.figure) == [
            "violin_box",
            "violin_kde",
            "violin_box",
            "violin_kde",
        ]
        boxes = [
            layer
            for layer, kind in zip(_layers(grid.figure), _types(grid.figure))
            if kind == "violin_box"
        ]
        root = _svg(grid.figure)
        for hue, box in zip(HUES, boxes):
            assert [row["z"] for row in box["data"]] == CATEGORIES
            for row, selector in zip(box["data"], box["selectors"]):
                values = _group_values(data, f"{row['z']}_{hue}", True)
                assert [row["q1"], row["q2"], row["q3"]] == pytest.approx(
                    np.percentile(values, [25, 50, 75])
                )
                assert row["min"] == values.min() and row["max"] == values.max()
                for key in ("q1", "q2", "q3"):
                    assert len(CSSSelector(selector[key])(root)) == 1


class TestWhatIsReadFromTheDrawing:
    def test_on_a_log_axis_the_drawn_quartile_is_read(self):
        # Seaborn takes the percentile of the logarithms and draws its
        # inverse, which is not the percentile of the values: 1.68 for 1.75.
        data = pd.DataFrame(
            {"g": ["b"] * 4 + ["c"] * 4, "y": [1, 2, 3, 10, 5, 6, 7, 100.0]}
        )
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", inner="quart", log_scale=True, ax=ax)

        rows = _box(figure)["data"]
        assert [row["z"] for row in rows] == ["b", "c"]
        for row in rows:
            values = data.loc[data["g"] == row["z"], "y"].to_numpy()
            drawn = 10 ** np.percentile(np.log10(values), [25, 50, 75])
            assert [row["q1"], row["q2"], row["q3"]] == pytest.approx(drawn)
            assert row["min"] == values.min() and row["max"] == values.max()
        assert rows[0]["q1"] == pytest.approx(1.6817928305)
        assert rows[0]["q1"] != pytest.approx(np.percentile([1, 2, 3, 10], 25))

    def test_small_magnitudes_are_paired_and_emitted_raw(self):
        rng = np.random.default_rng(0)
        data = pd.DataFrame(
            {
                "g": ["a"] * 40 + ["b"] * 40,
                "y": np.concatenate(
                    [rng.normal(2e-6, 3e-7, 40), rng.normal(2.1e-6, 3e-7, 40)]
                ),
            }
        )
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", inner="quart", ax=ax)

        rows = _box(figure)["data"]
        assert [row["z"] for row in rows] == ["a", "b"]
        for row in rows:
            values = data.loc[data["g"] == row["z"], "y"].to_numpy()
            assert [row["q1"], row["q2"], row["q3"]] == pytest.approx(
                np.percentile(values, [25, 50, 75]), rel=1e-12, abs=0
            )


class TestWhatIsDeclined:
    def test_a_group_without_variance_has_no_quartile_lines_to_read(self):
        # Seaborn draws one flat line for it: no body, no quartiles. It is
        # left out of the box layer, as it is out of the density layer.
        data = pd.DataFrame(
            {"g": list("aaaabbbbcccc"), "y": [1, 1, 1, 1, 1, 2, 3, 10, 5, 6, 7, 9.0]}
        )
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", inner="quart", ax=ax)

        assert _types(figure) == ["violin_box", "violin_kde"]
        box = _box(figure)
        assert [row["z"] for row in box["data"]] == ["b", "c"]
        assert len(_layers(figure)[1]["data"]) == 2
        for row in box["data"]:
            values = data.loc[data["g"] == row["z"], "y"].to_numpy()
            assert [row["q1"], row["q2"], row["q3"]] == pytest.approx(
                np.percentile(values, [25, 50, 75])
            )

    def test_only_groups_without_variance_leave_no_box_layer(self):
        data = pd.DataFrame({"g": list("aabb"), "y": [1.0, 1.0, 2.0, 2.0]})
        figure, ax = plt.subplots()
        ax.plot([0, 1], [1, 2])
        sns.violinplot(data, x="g", y="y", inner="quart", ax=ax)

        assert "violin_box" not in _types(figure)

    def _drawn(self):
        figure, ax = plt.subplots()
        with maidr.core.context_manager.ContextManager.set_internal_context():
            sns.violinplot(
                frame(), x="g", y="y", inner="quart", order=CATEGORIES, ax=ax
            )
        data = frame()
        values = [_group_values(data, name, False) for name in CATEGORIES]
        return ax, values

    def test_the_helper_reads_what_the_patch_reads(self):
        ax, values = self._drawn()

        violins = read_quartile_violins(
            ax, CATEGORIES, values, "vert", list(ax.lines), list(ax.collections)
        )

        assert [violin["group"] for violin in violins] == CATEGORIES

    def test_a_trio_that_matches_no_group_declines_the_layer(self):
        # Emitting the rest would pair a violin with a neighbour's values.
        ax, values = self._drawn()
        values[1] = values[1] + 1.0

        assert (
            read_quartile_violins(
                ax, CATEGORIES, values, "vert", list(ax.lines), list(ax.collections)
            )
            == []
        )

    def test_a_body_without_three_lines_declines_the_layer(self):
        ax, values = self._drawn()

        assert (
            read_quartile_violins(
                ax, CATEGORIES, values, "vert", list(ax.lines)[1:], list(ax.collections)
            )
            == []
        )

    def test_values_that_are_not_numbers_decline_the_layer(self):
        ax, _ = self._drawn()
        values = [np.array(["x", "y"], dtype=object)] * 3

        assert (
            read_quartile_violins(
                ax, CATEGORIES, values, "vert", list(ax.lines), list(ax.collections)
            )
            == []
        )

    def test_lines_that_are_not_quartile_lines_are_not_read(self):
        # The orientation says which axis the lines are flat on; read the
        # other way round, none of them qualifies.
        ax, values = self._drawn()

        assert (
            read_quartile_violins(
                ax, CATEGORIES, values, "horz", list(ax.lines), list(ax.collections)
            )
            == []
        )


class TestWhatMustNotChange:
    def test_which_inner_values_draw_quartile_lines(self):
        assert is_quartile_inner("quart")
        assert is_quartile_inner("quartile")
        assert is_quartile_inner("quartiles")
        for other in ("box", "boxplot", "stick", "point", None, "q", 3):
            assert not is_quartile_inner(other)

    def test_the_layer_registers_once(self):
        figure, _ = _draw("vertical")

        assert _types(figure) == ["violin_box", "violin_kde"]

    def test_the_default_violin_reads_its_inner_box_as_before(self):
        data = frame()
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", order=CATEGORIES, ax=ax)

        assert _types(figure) == ["violin_box", "violin_kde"]
        box = _box(figure)
        for row, selector in zip(box["data"], box["selectors"]):
            values = _group_values(data, row["z"], False)
            stats = ViolinBoxStatsCalculator.compute(values)
            assert {key: row[key] for key in ("min", "q1", "q2", "q3", "max")} == {
                key: stats[key] for key in ("min", "q1", "q2", "q3", "max")
            }
            assert set(selector) == {
                "lowerOutliers",
                "min",
                "iq",
                "q2",
                "max",
                "upperOutliers",
            }
            assert all(selector[key] for key in ("min", "iq", "q2", "max"))

    def test_the_default_and_the_quartile_violin_agree_on_the_quartiles(self):
        figure, _ = _draw("vertical")
        quart = _box(figure)["data"]

        plt.close("all")
        figure, ax = plt.subplots()
        sns.violinplot(frame(), x="g", y="y", order=CATEGORIES, ax=ax)
        default = _box(figure)["data"]

        assert [row["z"] for row in quart] == [row["z"] for row in default]
        for one, other in zip(quart, default):
            assert [one[key] for key in ("q1", "q2", "q3")] == pytest.approx(
                [other[key] for key in ("q1", "q2", "q3")], rel=1e-12, abs=1e-12
            )

    def test_no_inner_marks_still_means_no_box_layer(self):
        figure, ax = plt.subplots()
        sns.violinplot(frame(), x="g", y="y", inner=None, ax=ax)

        assert _types(figure) == ["violin_kde"]

    @pytest.mark.parametrize("inner", ["stick", "point"])
    def test_sticks_and_points_get_no_box_layer_from_this(self, inner):
        # Neither draws a quartile; what they do read is another change's.
        figure, ax = plt.subplots()
        sns.violinplot(frame(), x="g", y="y", inner=inner, ax=ax)

        types = _types(figure)
        assert "violin_box" not in types
        assert types.count("violin_kde") == 1

    def test_the_matplotlib_violin_is_unchanged(self):
        figure, ax = plt.subplots()
        ax.violinplot([[1.0, 2.0, 3.0, 4.0, 5.0], [2.0, 3.0, 4.0, 5.0, 6.0]])

        assert _types(figure) == ["violin_box", "violin_kde"]
        assert set(_box(figure)["selectors"][0]) == {
            "lowerOutliers",
            "min",
            "iq",
            "q2",
            "max",
            "upperOutliers",
        }
