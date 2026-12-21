"""The inner box of a seaborn violin on a log axis is read as it is drawn (#1051).

Seaborn computes the inner box on the scaled axis: ``comp_data`` passes the
observations through the axis' transform (the logarithm, on a log axis),
``matplotlib.cbook.boxplot_stats`` takes the quartiles and the 1.5 IQR
whisker ends there, and the lines are drawn at their inverse. That holds for
``log_scale=`` and for axes that were already log-scaled when the violin was
drawn. A scale set *after* the call changes the axis, not what was computed.

Measured on seaborn 0.13.2, matplotlib 3.11.2, before this was read
(``sns.violinplot(df, x="g", y="y", log_scale=True)``, 90 lognormal
observations): the ``violin_box`` layer took the statistics of the values,
so against the drawn lines ``q1`` was off by up to 0.01%, ``q2`` by 0.1%,
``q3`` by 0.4% and the upper whisker end by 31% (4.75 read, 7.08 drawn).
With ``hue=`` the lower whisker end was off by 50%. The median of an
even-sized group is the geometric mean of the middle two on a log axis, not
their average: 2.4495 is drawn for ``[1, 2, 3, 10]``, 2.5 was read.

Now the statistics are taken through the transform the axis had when seaborn
drew, and every one of the five equals the drawn line's value exactly.

What is read is what is drawn, not the data's own median. That is the
choice ``inner="quart"`` already made (``test_violin_inner_quart.py``), and
the reader hears the value the outlined line sits at. On a linear axis
nothing changes.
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
from matplotlib.cbook import boxplot_stats  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.violinplot import ViolinBoxStatsCalculator  # noqa: E402

KEYS = ("min", "q1", "q2", "q3", "max")

#: Two four-value groups whose box differs on a log axis in every statistic
#: but the minimum. Every value is inside the log-space fences, so the
#: whisker runs from the smallest to the largest.
SMALL = pd.DataFrame({"g": ["b"] * 4 + ["c"] * 4, "y": [1, 2, 3, 10, 5, 6, 8, 20.0]})


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def lognormal() -> pd.DataFrame:
    """The frame the issue was measured on."""
    rng = np.random.default_rng(0)
    n = 90
    return pd.DataFrame(
        {
            "g": rng.choice(list("abc"), n),
            "h": rng.choice(["u", "v"], n),
            "y": rng.lognormal(0.5, 0.8, n),
        }
    )


def _schema(figure) -> dict:
    return FigureManager.get_maidr(figure)._flatten_maidr()


def _box_layers(figure) -> list[dict]:
    return [
        layer
        for row in _schema(figure)["subplots"]
        for cell in row
        for layer in cell.get("layers", [])
        if layer["type"] == "violin_box"
    ]


def _drawn(figure, layer: dict) -> list[dict]:
    """
    The five values of the lines each violin's selectors name.

    ``min``/``max`` are the whisker's two ends, ``q1``/``q3`` the box line's
    and ``q2`` the median marker's one point.
    """
    by_gid = {
        line.get_gid(): line
        for ax in figure.axes
        for line in ax.lines
        if line.get_gid()
    }
    column = 1 if layer.get("orientation", "vert") == "vert" else 0

    def values(selector: str) -> np.ndarray:
        gid = re.search(r"id='([^']+)'", selector).group(1)
        return np.asarray(by_gid[gid].get_xydata(), dtype=float)[:, column]

    drawn = []
    for selector in layer["selectors"]:
        whisker, box, median = (values(selector[key]) for key in ("min", "iq", "q2"))
        drawn.append(
            {
                "min": whisker[0],
                "q1": box[0],
                "q2": median[0],
                "q3": box[1],
                "max": whisker[1],
            }
        )
    return drawn


def _log_box(values) -> dict:
    """Seaborn's own inner box on a base-10 log axis, in data units."""
    stats = boxplot_stats(np.log10(np.asarray(values, dtype=float)))[0]
    names = {"min": "whislo", "q1": "q1", "q2": "med", "q3": "q3", "max": "whishi"}
    return {key: 10 ** stats[name] for key, name in names.items()}


def _svg(figure):
    html = maidr.render(figure)._repr_html_()
    found = re.search(r"<svg.*?</svg>", html, re.S)
    assert found is not None
    root = etree.fromstring(found.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _set_log_first(data, **kwargs):
    figure, ax = plt.subplots()
    ax.set_yscale("log")
    sns.violinplot(data, x="g", y="y", ax=ax, **kwargs)
    return figure


def _log_scale(data, **kwargs):
    figure, ax = plt.subplots()
    sns.violinplot(data, x="g", y="y", log_scale=True, ax=ax, **kwargs)
    return figure


#: Every spelling that has seaborn compute the box on a log axis.
LOG_SPELLINGS = {
    "log_scale": lambda data: _log_scale(data),
    "log_scale_base_2": lambda data: _log_scale_base(data, 2),
    "set_yscale_before": lambda data: _set_log_first(data),
    "horizontal": lambda data: _horizontal(data),
    "hue": lambda data: _log_scale(data, hue="h"),
    "split": lambda data: _log_scale(data, hue="h", split=True),
    "catplot": lambda data: sns.catplot(
        data, x="g", y="y", kind="violin", log_scale=True
    ).figure,
}


def _log_scale_base(data, base):
    figure, ax = plt.subplots()
    sns.violinplot(data, x="g", y="y", log_scale=base, ax=ax)
    return figure


def _horizontal(data):
    figure, ax = plt.subplots()
    sns.violinplot(data, y="g", x="y", log_scale=True, ax=ax)
    return figure


class TestTheDrawnBoxIsRead:
    @pytest.mark.parametrize("spelling", list(LOG_SPELLINGS))
    def test_every_statistic_is_the_drawn_lines(self, spelling):
        # Before: up to 31% off on the upper whisker end, 50% on the lower
        # one with hue, and 0.01% to 0.5% on the quartiles.
        figure = LOG_SPELLINGS[spelling](lognormal())
        layers = _box_layers(figure)
        assert len(layers) == 1
        layer = layers[0]
        assert len(layer["data"]) == len(layer["selectors"]) > 0
        for row, drawn in zip(layer["data"], _drawn(figure, layer)):
            assert [row[key] for key in KEYS] == [drawn[key] for key in KEYS]

    def test_the_issue_values(self):
        figure = _log_scale(SMALL)
        rows = _box_layers(figure)[0]["data"]
        assert [row["z"] for row in rows] == ["b", "c"]
        for row in rows:
            values = SMALL.loc[SMALL["g"] == row["z"], "y"]
            expected = _log_box(values)
            assert [row[key] for key in KEYS] == pytest.approx(
                [expected[key] for key in KEYS], rel=1e-12
            )
        # The geometric mean of the middle two, not their average.
        assert rows[0]["q2"] == pytest.approx(np.sqrt(6))
        assert rows[0]["q2"] != pytest.approx(2.5)
        # 10 and 20 are outside the linear fences and inside the log-space
        # ones, and the whiskers are drawn to them.
        assert [row["max"] for row in rows] == pytest.approx([10.0, 20.0])

    def test_the_box_and_the_quartile_lines_agree(self):
        # `inner="quart"` reads its three drawn lines; the box now reads the
        # same quartiles from the same chart.
        data = lognormal()
        box = _box_layers(_log_scale(data))[0]["data"]
        quart = _box_layers(_log_scale(data, inner="quart"))[0]["data"]
        assert [row["z"] for row in box] == [row["z"] for row in quart]
        for b, q in zip(box, quart):
            assert [b["q1"], b["q2"], b["q3"]] == pytest.approx(
                [q["q1"], q["q2"], q["q3"]], rel=1e-12
            )

    def test_the_selectors_resolve(self):
        figure = _log_scale(lognormal())
        layer = _box_layers(figure)[0]
        root = _svg(figure)
        for selector in layer["selectors"]:
            for key in ("min", "iq", "q2", "max"):
                assert len(CSSSelector(selector[key])(root)) == 1


class TestWhatStaysLinear:
    def test_a_scale_set_after_the_call_reads_the_linear_box(self):
        # Seaborn computed on the linear axis; the drawn box is the linear
        # one, and setting the scale later moves no line.
        data = lognormal()
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", ax=ax)
        ax.set_yscale("log")
        layer = _box_layers(figure)[0]
        for row, drawn in zip(layer["data"], _drawn(figure, layer)):
            values = data.loc[data["g"] == row["z"], "y"].to_numpy()
            linear = ViolinBoxStatsCalculator.compute(values)
            assert [row[key] for key in KEYS] == [drawn[key] for key in KEYS]
            assert [row[key] for key in KEYS] == [linear[key] for key in KEYS]

    def test_a_linear_axis_reads_as_before(self):
        data = lognormal()
        figure, ax = plt.subplots()
        sns.violinplot(data, x="g", y="y", ax=ax)
        for row in _box_layers(figure)[0]["data"]:
            values = data.loc[data["g"] == row["z"], "y"].to_numpy()
            linear = ViolinBoxStatsCalculator.compute(values)
            assert [row[key] for key in KEYS] == [linear[key] for key in KEYS]

    def test_matplotlib_violins_on_a_log_axis_stay_linear(self):
        # `Axes.violinplot` computes on the values whatever the axis' scale,
        # and draws its median there.
        data = lognormal()
        groups = [data.loc[data["g"] == g, "y"].to_numpy() for g in "abc"]
        figure, ax = plt.subplots()
        ax.set_yscale("log")
        parts = ax.violinplot(groups, showmedians=True)
        rows = _box_layers(figure)[0]["data"]
        medians = [
            float(np.asarray(segment)[0, 1])
            for segment in parts["cmedians"].get_segments()
        ]
        assert [row["q2"] for row in rows] == pytest.approx(medians)
        assert [row["q2"] for row in rows] == pytest.approx(
            [np.median(group) for group in groups]
        )


class TestComputeOnScale:
    def test_a_flat_group_reads_its_value(self):
        stats = ViolinBoxStatsCalculator.compute_on_scale(
            np.array([3.0, 3.0, 3.0]), plt.subplots()[1].yaxis.get_transform()
        )
        assert [stats[key] for key in KEYS] == [3.0] * 5

    def test_the_mean_stays_arithmetic(self):
        _, ax = plt.subplots()
        ax.set_yscale("log")
        stats = ViolinBoxStatsCalculator.compute_on_scale(
            np.array([1.0, 2.0, 3.0, 10.0]), ax.yaxis.get_transform()
        )
        assert stats["mean"] == pytest.approx(4.0)
