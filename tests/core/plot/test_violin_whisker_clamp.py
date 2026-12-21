"""A seaborn violin's whisker ends are read where they are drawn (#1053).

Seaborn draws the inner box from ``matplotlib.cbook.boxplot_stats``. Its
whisker ends at the most extreme observation inside the 1.5 IQR fences, or at
the quartile itself when that observation lies inside the box.
``ViolinBoxStatsCalculator.compute`` applied the first rule and not the
second.

Measured on seaborn 0.13.2, matplotlib 3.11.2, before:

* ``[1, 2, 3, 10]``: ``max`` read 3.0, below ``q3`` (4.75). The whisker is
  drawn to 4.75 and 10 is outside the fences;
* ``[-10, 7, 8, 9]``: ``min`` read 7.0, above ``q1`` (2.75). The whisker is
  drawn from 2.75;
* ``[5, 6, 7, 100]`` with ``log_scale=True``: ``max`` read 7.0, drawn
  13.6089 (``q3``).

The five values then did not even rise from minimum to maximum. Groups large
and even enough that an observation lies between each quartile and its
fence read the same before and after.

``Axes.violinplot`` draws no box. Its extrema lines (``cmins``/``cmaxes``)
run to the smallest and largest observation, and its layer reads those. It
is not computed by this rule and is unchanged.
"""

from __future__ import annotations

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.cbook import boxplot_stats  # noqa: E402

import maidr  # noqa: E402,F401
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.violinplot import ViolinBoxStatsCalculator  # noqa: E402

KEYS = ("min", "q1", "q2", "q3", "max")
NAMES = {"min": "whislo", "q1": "q1", "q2": "med", "q3": "q3", "max": "whishi"}


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _box_rows(figure) -> list[dict]:
    schema = FigureManager.get_maidr(figure)._flatten_maidr()
    return next(
        layer
        for row in schema["subplots"]
        for cell in row
        for layer in cell.get("layers", [])
        if layer["type"] == "violin_box"
    )["data"]


def _drawn(ax, index: int) -> list[float]:
    """The whisker, box and median lines of one plain seaborn violin."""
    whisker, box, median = ax.lines[3 * index : 3 * index + 3]
    return [
        float(whisker.get_ydata()[0]),
        float(box.get_ydata()[0]),
        float(median.get_ydata()[0]),
        float(box.get_ydata()[1]),
        float(whisker.get_ydata()[1]),
    ]


def _violin(values, **kwargs):
    figure, ax = plt.subplots()
    data = pd.DataFrame({"g": ["b"] * len(values), "y": np.asarray(values, float)})
    sns.violinplot(data, x="g", y="y", ax=ax, **kwargs)
    return figure, ax


class TestTheDrawnWhiskerIsRead:
    @pytest.mark.parametrize(
        ("values", "kwargs", "expected"),
        [
            # max read 3.0 before.
            ([1, 2, 3, 10], {}, [1.0, 1.75, 2.5, 4.75, 4.75]),
            # min read 7.0 before.
            ([-10, 7, 8, 9], {}, [2.75, 2.75, 7.5, 8.25, 9.0]),
            # max read 7.0 before.
            ([5, 6, 7, 100], {"log_scale": True}, None),
        ],
        ids=["upper", "lower", "log_scale"],
    )
    def test_the_whisker_ends_at_the_quartile(self, values, kwargs, expected):
        figure, ax = _violin(values, **kwargs)
        row = _box_rows(figure)[0]
        emitted = [row[key] for key in KEYS]
        assert emitted == _drawn(ax, 0)
        if expected is not None:
            assert emitted == pytest.approx(expected)
        assert emitted == sorted(emitted)

    def test_log_scale_whisker_is_the_drawn_q3(self):
        figure, ax = _violin([5, 6, 7, 100], log_scale=True)
        row = _box_rows(figure)[0]
        assert row["max"] == row["q3"] == pytest.approx(13.6089, abs=1e-4)

    def test_small_groups_read_as_drawn(self):
        # 200 groups of 2 to 8 observations; before, 9 of them read a
        # whisker end other than the drawn one.
        rng = np.random.default_rng(3)
        for _ in range(200):
            values = rng.lognormal(0.0, 1.0, int(rng.integers(2, 9)))
            figure, ax = _violin(values)
            assert [_box_rows(figure)[0][key] for key in KEYS] == _drawn(ax, 0)
            plt.close(figure)


class TestTheRuleIsMatplotlibs:
    @pytest.mark.parametrize("seed", range(20))
    def test_compute_is_boxplot_stats(self, seed):
        rng = np.random.default_rng(seed)
        values = rng.standard_t(2, int(rng.integers(2, 30)))
        stats = ViolinBoxStatsCalculator.compute(values)
        expected = boxplot_stats(values)[0]
        assert [stats[key] for key in KEYS] == pytest.approx(
            [expected[NAMES[key]] for key in KEYS], rel=1e-12, abs=1e-15
        )

    def test_compute_on_scale_clamps_on_the_scaled_axis(self):
        _, ax = plt.subplots()
        ax.set_yscale("log")
        stats = ViolinBoxStatsCalculator.compute_on_scale(
            np.array([5.0, 6.0, 7.0, 100.0]), ax.yaxis.get_transform()
        )
        expected = boxplot_stats(np.log10([5.0, 6.0, 7.0, 100.0]))[0]
        assert [stats[key] for key in KEYS] == pytest.approx(
            [10 ** expected[NAMES[key]] for key in KEYS], rel=1e-12
        )
        assert stats["max"] == stats["q3"]


class TestWhatIsUnchanged:
    def test_matplotlib_violins_read_their_extrema(self):
        # No box is drawn; the extrema lines run to the data's ends, and the
        # layer reads those, outliers by the Tukey rule included.
        figure, ax = plt.subplots()
        parts = ax.violinplot([[1, 2, 3, 10.0], [-10, 7, 8, 9.0]], showmedians=True)
        rows = _box_rows(figure)
        lows = [float(seg[0][1]) for seg in parts["cmins"].get_segments()]
        highs = [float(seg[0][1]) for seg in parts["cmaxes"].get_segments()]
        assert [row["min"] for row in rows] == lows == [1.0, -10.0]
        assert [row["max"] for row in rows] == highs == [10.0, 9.0]

    def test_a_group_with_values_beyond_each_quartile_reads_as_before(self):
        rng = np.random.default_rng(0)
        values = rng.normal(size=60)
        figure, ax = _violin(values)
        row = _box_rows(figure)[0]
        inside = values[
            (values >= row["q1"] - 1.5 * (row["q3"] - row["q1"]))
            & (values <= row["q3"] + 1.5 * (row["q3"] - row["q1"]))
        ]
        assert row["min"] == inside.min() and row["max"] == inside.max()
        assert [row[key] for key in KEYS] == _drawn(ax, 0)
