"""Every line-like layer's selector names the marks the line drew, and no template.

matplotlib writes a ``Line2D`` into a group with its gid: the stroke as a
``<path>`` child, and for a line with markers the marker shape once, as a
``<path>`` in a ``<defs>`` inside the same group, then a ``<use>`` per marker
in a ``<g>`` child. The line, step, smooth, ROC and precision-recall layers
named the line as ``g[id=...] path``, which matched the stroke and the
template both. Measured on ``origin/main`` (479bc69) in Chromium with the
bundled maidr.js 4.18.1:

- ``ax.plot([1, 2], [3, 1], marker="o")``: two matches for two points, which
  the line trace takes as the series' own marks. The first point outlined the
  whole stroke, the second the template in ``<defs>``, which draws nothing.
  Same for ``sns.lineplot(..., style=, markers=True)`` with two x values.
- ``ax.plot(x, y, "o")`` (markers, no stroke): the template was the only
  match, and the outline was placed at its vertices round the SVG origin, so
  no point's outline was visible.
- A marked line of three or more points was outlined correctly, because
  maidr.js 4.18.1 leaves elements inside ``<defs>`` out when it parses a path;
  the selector still matched two elements.

The selector now names the stroke as the group's ``<path>`` child, and a line
with markers and no stroke by its ``<use>`` markers
(:func:`maidr.util.line_selector.line_selector`). The browser side is
``tests/browser/test_marked_line_highlight.py``.
"""

from __future__ import annotations

import inspect
import json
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
from matplotlib.lines import Line2D  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.util.line_selector import line_selector  # noqa: E402

#: The layer types whose selectors name a ``Line2D``.
LINE_TYPES = {"line", "step", "smooth", "roc", "pr_curve"}


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "t": np.tile(np.arange(6), 4),
            "y": np.round(rng.normal(size=24), 2),
            "h": np.repeat(["u", "v"], 12),
            "x": rng.normal(size=24),
        }
    )


def two_points() -> pd.DataFrame:
    return pd.DataFrame({"t": [1, 2, 1, 2], "y": [3, 1, 2, 4], "h": list("aabb")})


#: Charts drawn with a stroke, with and without markers: each series' selector
#: has to match its stroke alone.
STROKED = {
    "ax.plot": lambda ax: ax.plot([1, 2, 3], [3, 1, 2]),
    "ax.plot marker": lambda ax: ax.plot([1, 2, 3], [3, 1, 2], marker="o"),
    "ax.plot marker, two points": lambda ax: ax.plot([1, 2], [3, 1], marker="o"),
    "ax.plot two marked lines": lambda ax: (
        ax.plot([1, 2, 3], [3, 1, 2], marker="o"),
        ax.plot([1, 2, 3], [1, 2, 3], marker="s"),
    ),
    "ax.plot marker, unclipped": lambda ax: ax.plot(
        [1, 2, 3], [3, 1, 2], "o-", clip_on=False
    ),
    "ax.step marker": lambda ax: ax.step([1, 2, 3], [3, 1, 2], marker="o"),
    "sns.lineplot": lambda ax: sns.lineplot(frame(), x="t", y="y", ax=ax),
    "sns.lineplot marker, band": lambda ax: sns.lineplot(
        frame(), x="t", y="y", marker="o", ax=ax
    ),
    "sns.lineplot markers, hue style, band": lambda ax: sns.lineplot(
        frame(), x="t", y="y", hue="h", style="h", markers=True, ax=ax
    ),
    "sns.lineplot markers, hue style, no band": lambda ax: sns.lineplot(
        frame(), x="t", y="y", hue="h", style="h", markers=True, errorbar=None, ax=ax
    ),
    "sns.lineplot markers, two x values": lambda ax: sns.lineplot(
        two_points(), x="t", y="y", hue="h", style="h", markers=True, ax=ax
    ),
    "sns.lineplot marker, error bars": lambda ax: sns.lineplot(
        frame(), x="t", y="y", marker="o", err_style="bars", ax=ax
    ),
    "sns.regplot": lambda ax: sns.regplot(frame(), x="x", y="y", ax=ax),
    "sns.regplot marked fit": lambda ax: sns.regplot(
        frame(), x="x", y="y", line_kws={"marker": "o"}, ax=ax
    ),
    "sns.regplot lowess": lambda ax: sns.regplot(
        frame(), x="x", y="y", lowess=True, ax=ax
    ),
    "sns.kdeplot marker": lambda ax: sns.kdeplot(frame(), x="x", marker="o", ax=ax),
    "sns.histplot kde": lambda ax: sns.histplot(frame(), x="x", kde=True, ax=ax),
    "sns.ecdfplot marker": lambda ax: sns.ecdfplot(frame(), x="x", marker="o", ax=ax),
}

#: Charts drawn with markers and no stroke: each series' selector has to match
#: one marker per point.
MARKERS_ONLY = {
    "ax.plot 'o'": lambda ax: ax.plot([1, 2, 3], [3, 1, 2], "o"),
    "ax.plot 'o', two points": lambda ax: ax.plot([1, 2], [3, 1], "o"),
    "ax.plot 'o', unclipped": lambda ax: ax.plot(
        [1, 2, 3], [3, 1, 2], "o", clip_on=False
    ),
    "ax.step 'o'": lambda ax: ax.step([1, 2, 3], [3, 1, 2], "o"),
    "sns.lineplot marker, no linestyle": lambda ax: sns.lineplot(
        x=[1, 2, 3], y=[3, 1, 2], marker="o", linestyle="", ax=ax
    ),
}


def _svg(html: str) -> etree._Element:
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _render(draw):
    """Draw a chart and return its line-like layers and its SVG."""
    figure, ax = plt.subplots()
    draw(ax)
    root = _svg(maidr.render(figure)._repr_html_())
    layers = [
        plot.schema
        for plot in FigureManager.get_maidr(figure)._plots
        if plot.schema.get("type") in LINE_TYPES and "selectors" in plot.schema
    ]
    return layers, root


def _series_selectors(layer: dict) -> list:
    selectors = layer["selectors"]
    return [selectors] if isinstance(selectors, str) else list(selectors)


def _in_defs(element) -> bool:
    return any(parent.tag == "defs" for parent in element.iterancestors())


@pytest.mark.parametrize("chart", list(STROKED))
def test_a_stroked_line_selector_matches_its_stroke_alone(chart):
    layers, root = _render(STROKED[chart])
    assert layers, "the chart emitted no line-like layer"

    matched = []
    for layer in layers:
        for selector in _series_selectors(layer):
            found = CSSSelector(selector)(root)
            assert len(found) == 1, f"{selector!r} matched {len(found)} elements"
            (stroke,) = found
            assert stroke.tag == "path"
            assert not _in_defs(stroke)
            matched.append(stroke)
    assert len({id(e) for e in matched}) == len(matched)


@pytest.mark.parametrize("chart", list(MARKERS_ONLY))
def test_a_line_of_markers_only_is_named_by_one_marker_per_point(chart):
    (layer,), root = _render(MARKERS_ONLY[chart])

    (selector,) = _series_selectors(layer)
    found = CSSSelector(selector)(root)
    assert len(found) == len(layer["data"][0])
    assert all(e.tag == "use" and not _in_defs(e) for e in found)


def test_a_marked_line_with_a_missing_value_matches_fewer_markers_than_points():
    # matplotlib skips the marker of a NaN point, so the markers cannot be
    # paired with the points by position. maidr.js outlines nothing when the
    # counts differ, which is what this leaves to it: no template is named.
    (layer,), root = _render(lambda ax: ax.plot([1, 2, 3, 4], [3, np.nan, 1, 2], "o"))

    (selector,) = _series_selectors(layer)
    found = CSSSelector(selector)(root)
    assert len(found) == 3 < len(layer["data"][0])
    assert not any(_in_defs(e) for e in found)


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, "g[id='g1'] > path"),
        ({"marker": "o"}, "g[id='g1'] > path"),
        ({"marker": "o", "linestyle": "--"}, "g[id='g1'] > path"),
        ({"marker": "o", "linestyle": "none"}, "g[id='g1'] > g > use"),
        ({"marker": "o", "linestyle": ""}, "g[id='g1'] > g > use"),
        ({"marker": "o", "linestyle": "None"}, "g[id='g1'] > g > use"),
        # No stroke and no marker draws nothing; the stroke is named, which
        # matches nothing, rather than a template.
        ({"linestyle": "none"}, "g[id='g1'] > path"),
        ({"marker": "o", "linestyle": "none", "markersize": 0}, "g[id='g1'] > path"),
    ],
)
def test_line_selector_names_the_stroke_unless_only_markers_are_drawn(kwargs, expected):
    assert line_selector("g1", Line2D([0, 1], [0, 1], **kwargs)) == expected


def test_line_selector_without_the_line_names_the_stroke():
    assert line_selector("g1") == "g[id='g1'] > path"


def test_a_roc_and_a_pr_curve_drawn_with_markers_name_their_strokes():
    metrics = pytest.importorskip("sklearn.metrics")
    y = np.array([0, 1, 0, 1, 1, 0, 1, 0])
    score = np.array([0.1, 0.8, 0.3, 0.7, 0.6, 0.4, 0.9, 0.2])
    for display in (metrics.RocCurveDisplay, metrics.PrecisionRecallDisplay):
        plt.close("all")
        # scikit-learn 1.7 takes the line's keywords as `curve_kwargs`; before
        # it, as keywords of the call.
        if "curve_kwargs" in inspect.signature(display.from_predictions).parameters:
            drawn = display.from_predictions(y, score, curve_kwargs={"marker": "o"})
        else:
            drawn = display.from_predictions(y, score, marker="o")
        root = _svg(maidr.render(drawn.figure_)._repr_html_())
        (layer,) = [
            plot.schema
            for plot in FigureManager.get_maidr(drawn.figure_)._plots
            if plot.schema.get("type") in LINE_TYPES
        ]
        for selector in _series_selectors(layer):
            (stroke,) = CSSSelector(selector)(root)
            assert stroke.tag == "path" and not _in_defs(stroke)


def test_a_plotnine_line_names_its_stroke():
    plotnine = pytest.importorskip("plotnine")
    from maidr.plotnine import PlotnineMaidr

    data = pd.DataFrame({"x": [1, 2, 3, 4], "y": [2, 4, 3, 5], "g": list("ppqq")})
    plot = plotnine.ggplot(data, plotnine.aes("x", "y", color="g"))
    root = _svg(str(PlotnineMaidr(plot + plotnine.geom_line()).render(use_cdn=False)))
    (layer,) = [
        layer
        for row in json.loads(root.get("maidr"))["subplots"]
        for cell in row
        for layer in cell["layers"]
    ]
    for selector in layer["selectors"]:
        assert selector.endswith("> path")
        assert len(CSSSelector(selector)(root)) == 1
