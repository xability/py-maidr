"""A smooth or violin layer with no gid named every maidr group's paths (#1030).

``SmoothPlot`` and ``ViolinKdePlot`` fell back to ``g[id^='maidr-'] path``
when they had no gid to name their element by. That selector matches every
``<path>`` under every group whose id starts with ``maidr-`` -- other layers'
lines, bars and markers included. Measured on ``origin/main`` (seaborn 0.13.2,
matplotlib 3.11.2): beside a three-point scatter and three bars, a smooth
built by hand on a line with no gid matched 13 paths; one violin built by hand
without ``poly_gids`` beside a three-point scatter matched 10.

Running the 95 test modules that draw a regression, density, violin or smooth
(3,283 tests) with the fallback instrumented reached it once, in a test that
builds a smooth by hand with ``FigureManager.create_maidr``. Every patch that
registers either layer sets the gid first; these tests pin that too.

Now a smooth gives its line a gid at extraction when it has none, as
``MultiLinePlot`` does for its series, and names that line alone. A violin
layer without gids, and a filled density without the gid of its group, emit
no selector: neither has an element that can be named.
"""

from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("lxml")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

import maidr  # noqa: E402
from maidr.core.enum import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402

#: The selector both layers fell back to.
FALLBACK = "g[id^='maidr-'] path"


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _render(fig) -> tuple[list[dict], etree._Element]:
    """Render ``fig``; return its layers as the page carries them, and its SVG."""
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    schema = FigureManager.get_maidr(fig)._flatten_maidr()
    layers = [
        layer for row in schema["subplots"] for cell in row for layer in cell["layers"]
    ]
    return layers, root


def _selectors(layer: dict) -> list[str]:
    value = layer.get("selectors")
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _hand_built_smooth(ax, line):
    FigureManager.create_maidr(ax, PlotType.SMOOTH, regression_line=line)


def test_a_hand_built_smooth_names_its_own_line_alone():
    fig, ax = plt.subplots()
    ax.scatter([0, 1, 2], [1, 2, 3])
    ax.bar([0, 1, 2], [1, 1, 1])
    (line,) = ax.plot([0, 1, 2], [0, 1, 2])
    assert line.get_gid() is None
    _hand_built_smooth(ax, line)

    layers, root = _render(fig)
    (smooth,) = [layer for layer in layers if layer["type"] == "smooth"]
    (selector,) = _selectors(smooth)
    assert selector != FALLBACK
    gid = line.get_gid()
    assert gid is not None and gid.startswith("maidr-")
    (matched,) = CSSSelector(selector)(root)
    # The line's stroke, in the group its gid names.
    assert matched.tag == "path"
    assert matched.getparent().get("id") == gid
    # Measured on main: the fallback matched 13 paths on this figure.
    assert len(CSSSelector(FALLBACK)(root)) > 1


def test_a_hand_built_smooth_keeps_a_gid_the_caller_set():
    fig, ax = plt.subplots()
    (line,) = ax.plot([0, 1, 2], [0, 1, 2], gid="mine")
    _hand_built_smooth(ax, line)
    layers, root = _render(fig)
    (smooth,) = [layer for layer in layers if layer["type"] == "smooth"]
    assert _selectors(smooth) == ["g[id='mine'] > path"]
    assert len(CSSSelector("g[id='mine'] > path")(root)) == 1


def test_a_hand_built_smooth_on_a_marker_only_line_names_its_markers():
    fig, ax = plt.subplots()
    (line,) = ax.plot([0, 1, 2], [0, 1, 2], "o")
    _hand_built_smooth(ax, line)
    layers, root = _render(fig)
    (smooth,) = [layer for layer in layers if layer["type"] == "smooth"]
    (selector,) = _selectors(smooth)
    assert selector == f"g[id='{line.get_gid()}'] > g > use"
    assert len(CSSSelector(selector)(root)) == 3


def test_a_smooth_guessing_its_line_names_the_line_it_read():
    # No line handed over: the layer reads the first labelled line, and
    # names that line, whichever layer gives it its gid.
    fig, ax = plt.subplots()
    ax.scatter([0, 1, 2], [1, 2, 3])
    (line,) = ax.plot([0, 1, 2], [0, 1, 2], label="mine")
    FigureManager.create_maidr(ax, PlotType.SMOOTH)
    layers, root = _render(fig)
    (smooth,) = [layer for layer in layers if layer["type"] == "smooth"]
    assert _selectors(smooth) == [f"g[id='{line.get_gid()}'] > path"]
    assert len(CSSSelector(_selectors(smooth)[0])(root)) == 1


def test_two_hand_built_smooths_on_one_line_read_once():
    # Each read the same line. On main neither had a gid, so the rule that
    # drops a second smooth under one gid could not see them, and the curve
    # was announced twice. Now the line has a gid and is read once, as a
    # patched line registered twice is.
    fig, ax = plt.subplots()
    (line,) = ax.plot([0, 1, 2], [0, 1, 2])
    _hand_built_smooth(ax, line)
    _hand_built_smooth(ax, line)
    layers, _ = _render(fig)
    assert [layer["type"] for layer in layers] == ["smooth"]


def test_a_hand_built_fill_without_its_group_gid_emits_no_selector():
    # The line read for a fill is its boundary, which is never drawn, so its
    # gid would name nothing; the fill itself has no gid to name.
    fig, ax = plt.subplots()
    ax.scatter([0, 1, 2], [1, 2, 3])
    fill = ax.fill_between([0, 1, 2], [0, 0, 0], [1, 2, 1])
    vertices = np.asarray(fill.get_paths()[0].vertices)
    boundary = Line2D(vertices[:, 0], vertices[:, 1])
    FigureManager.create_maidr(
        ax, PlotType.SMOOTH, regression_line=boundary, is_polycollection=True
    )
    layers, _ = _render(fig)
    (smooth,) = [layer for layer in layers if layer["type"] == "smooth"]
    assert "selectors" not in smooth
    assert smooth["data"][0]


def _hand_built_violin(ax):
    """Register a violin layer for ``ax``'s bodies, without their gids."""
    maidr_fig = FigureManager.get_maidr(ax.figure)
    maidr_fig._plots[:] = [p for p in maidr_fig._plots if p.type != PlotType.VIOLIN_KDE]
    bodies = [c for c in ax.collections if isinstance(c, PolyCollection)]
    lines = []
    for body in bodies:
        body.set_gid(None)
        vertices = np.asarray(body.get_paths()[0].vertices)
        line = Line2D(vertices[:, 0], vertices[:, 1])
        line.axes = ax
        lines.append(line)
    FigureManager.create_maidr(
        ax, PlotType.VIOLIN_KDE, poly_collections=bodies, kde_lines=lines
    )


def test_a_hand_built_violin_without_gids_emits_no_selector():
    fig, ax = plt.subplots()
    ax.scatter([0, 1, 2], [1, 2, 3])
    ax.violinplot([np.random.default_rng(0).normal(size=50)], showextrema=False)
    _hand_built_violin(ax)
    layers, root = _render(fig)
    (violin,) = [layer for layer in layers if layer["type"] == "violin_kde"]
    assert "selectors" not in violin
    assert violin["data"] and violin["data"][0]
    # Measured on main: the fallback matched 10 paths on this figure.
    assert len(CSSSelector(FALLBACK)(root)) > 1


sns = pytest.importorskip("seaborn")
FRAME = pd.DataFrame(
    {
        "x": np.random.default_rng(0).normal(size=60),
        "y": np.random.default_rng(1).normal(size=60),
        "g": np.repeat(list("abc"), 20),
    }
)

#: Every patched spelling that registers a smooth or a violin layer.
PATCHED = {
    "regplot": lambda: sns.regplot(FRAME, x="x", y="y"),
    "lmplot": lambda: sns.lmplot(FRAME, x="x", y="y", hue="g"),
    "residplot_lowess": lambda: sns.residplot(FRAME, x="x", y="y", lowess=True),
    "kdeplot": lambda: sns.kdeplot(FRAME, x="x", hue="g"),
    "kdeplot_fill": lambda: sns.kdeplot(FRAME, x="x", hue="g", fill=True),
    "histplot_kde": lambda: sns.histplot(FRAME, x="x", kde=True),
    "displot_kde": lambda: sns.displot(FRAME, x="x", kind="kde", col="g"),
    "jointplot_reg": lambda: sns.jointplot(FRAME, x="x", y="y", kind="reg"),
    "violinplot": lambda: sns.violinplot(FRAME, x="g", y="y"),
    "catplot_violin": lambda: sns.catplot(FRAME, x="g", y="y", kind="violin"),
    "ax_violinplot": lambda: plt.gca().violinplot(
        [FRAME.y[FRAME.g == g] for g in "abc"]
    ),
    "ax_plot_linear_fit": lambda: plt.gca().plot(
        [0, 1, 2], [0, 1, 2], label="linear fit"
    ),
}


@pytest.mark.parametrize("draw", list(PATCHED.values()), ids=list(PATCHED))
def test_patched_layers_name_their_own_elements(draw):
    draw()
    fig = plt.gcf()
    layers, root = _render(fig)
    read = [layer for layer in layers if layer["type"] in ("smooth", "violin_kde")]
    assert read
    for layer in read:
        selectors = _selectors(layer)
        assert selectors
        assert "^=" not in json.dumps(selectors)
        for selector in selectors:
            assert CSSSelector(selector)(root)
