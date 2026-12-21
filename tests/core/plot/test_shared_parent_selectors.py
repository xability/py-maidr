"""Layers that split one collection count its children among the drawn ones.

A color split makes one layer per group over a single matplotlib collection,
so every layer's elements are children of the same ``<g>``. maidr.js
outlines an element through a copy it inserts straight after it, in that
``<g>``, and it resolves the layers one after another: a later layer's
``path:nth-of-type(n)`` counted the earlier layer's copies. Measured on
``origin/main`` (479bc69) in Chromium with maidr.js 4.18.1, by comparing
each selector's first resolution in the page against its matches in the
pristine SVG:

- ``scatterplot(hue=, style=)``: 6 of the second layer's 6 points resolved
  to another element, 2 of them copies;
- ``scatterplot(hue=, size=)``: 6 of 6, 2 copies;
- ``so.Plot(color=).add(so.Dot())``: 6 of 6, 2 copies;
- ``so.Plot(color=).add(so.Dash())``: 6 of 6 ticks, 3 copies;
- ``so.Plot(color=).add(so.Bars(), so.Hist())``: 3 of 3 bins.

Walking the hue+style scatter's second layer outlined the first layer's
markers on four of its six points. These selectors now use
:func:`maidr.util.drawn_selector.nth_drawn`. The page is checked by
``tests/browser/test_shared_parent_outline.py``.

The three scatters of that list no longer split their collection at all: a
grouped scatter is one layer whose points name their groups, which maidr.js
5.2 makes its views from (xability/maidr#1938). One layer, one selector for
the whole collection, and nothing left to count past -- pinned below, with
the dash and the bars that still split.

Left as they were, with the reason pinned here: a scatter layer that reads
a part of what was drawn as ``<use>`` elements, one per point ``<g>``, names
each ``g:nth-of-type(n) > use``; a ``<use>``'s copy goes inside that point's
``<g>``, so the count of ``<g>`` children never changes.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

sns = pytest.importorskip("seaborn")
so = pytest.importorskip("seaborn.objects")
pytest.importorskip("lxml")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.util.drawn_selector import nth_drawn  # noqa: E402
from tests.core.plot.drawn_css import for_cssselect  # noqa: E402

#: The form every positional selector here must take.
DRAWN = re.compile(r":nth-child\(\d+ of path:not\(\[data-maidr-owned\]\)\)")


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "x": np.round(rng.normal(size=12), 2),
            "y": np.round(rng.normal(size=12), 2),
            "g": np.repeat(list("abc"), 4),
            "h": np.tile(["u", "v"], 6),
            "s": np.arange(12),
        }
    )


def _scatter(**kwargs):
    def draw():
        figure, ax = plt.subplots()
        sns.scatterplot(frame(), x="x", y="y", ax=ax, **kwargs)
        return figure

    return draw


def _objects(plot):
    def draw():
        figure = plt.figure()
        plot.on(figure).plot()
        return figure

    return draw


#: Grouped scatters drawn as inline ``<path>``s, which are one layer each.
WHOLE = {
    "scatterplot hue style": _scatter(hue="h", style="h"),
    "scatterplot hue size": _scatter(hue="h", size="s"),
    "so.Dot color": _objects(so.Plot(frame(), x="x", y="y", color="h").add(so.Dot())),
}

#: Charts whose layers split one collection drawn as inline ``<path>``s.
SHARED = {
    "so.Dash color": _objects(so.Plot(frame(), x="g", y="y", color="h").add(so.Dash())),
    "so.Bars color": _objects(
        so.Plot(frame(), x="x", color="h").add(so.Bars(), so.Hist())
    ),
}


def _render(draw, emitted: bool = False):
    figure = draw()
    html = maidr.render(figure)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    # The selectors as each layer built them, one per point: the payload
    # joins a scatter's into one string.
    plots = FigureManager.get_maidr(figure)._plots
    if emitted:
        # As the page carries them, where a layer's own group is named by
        # the id this render gave it.
        return [plot.schema["selectors"] for plot in plots], root
    layers = [plot._get_selector() for plot in plots]
    return layers, root


def _path(element) -> str:
    return element.getroottree().getpath(element)


@pytest.mark.parametrize("chart", list(SHARED))
def test_layers_over_one_collection_share_its_group(chart):
    # The precondition of the defect, pinned so the test below means what it
    # says: two layers whose elements are children of one `<g>`.
    layers, root = _render(SHARED[chart])
    assert len(layers) == 2

    parents = set()
    for layer in layers:
        for selector in layer:
            (found,) = CSSSelector(for_cssselect(selector))(root)
            parents.add(_path(found.getparent()))
    assert len(parents) == 1


@pytest.mark.parametrize("chart", list(SHARED))
def test_every_positional_selector_counts_only_drawn_paths(chart):
    layers, root = _render(SHARED[chart])

    matched = []
    for layer in layers:
        for selector in layer:
            assert "path:nth-of-type" not in selector
            assert DRAWN.search(selector), selector
            found = CSSSelector(for_cssselect(selector))(root)
            assert len(found) == 1 and found[0].tag == "path"
            matched.append(_path(found[0]))
    # Each element is one layer's, once.
    assert len(set(matched)) == len(matched)


@pytest.mark.parametrize("chart", list(WHOLE))
def test_a_grouped_scatter_is_one_layer_naming_every_path_once(chart):
    # No second layer, so no copies to count past: the one selector names
    # the collection's paths as they were drawn, each once and in order.
    layers, root = _render(WHOLE[chart], emitted=True)
    (selector,) = layers
    assert isinstance(selector, str)

    assert "nth-of-type" not in selector and "nth-child" not in selector
    found = CSSSelector(for_cssselect(selector))(root)
    assert len(found) == len(frame())
    assert {element.tag for element in found} == {"path"}
    assert len({_path(element) for element in found}) == len(found)
    assert len({_path(element.getparent()) for element in found}) == 1


def test_a_scatter_of_use_markers_keeps_its_point_groups():
    # A strip plot whose hue repeats its categories still reads a level a
    # layer, each a part of what was drawn, through per-point selectors.
    def draw():
        figure, ax = plt.subplots()
        sns.stripplot(frame(), x="g", y="y", hue="g", ax=ax)
        return figure

    layers, root = _render(draw)
    assert len(layers) == 3

    for layer in layers:
        assert len(layer) == 4
        for selector in layer:
            assert re.search(r"> g:nth-of-type\(\d+\) > use, ", selector)
            (found,) = CSSSelector(for_cssselect(selector))(root)
            assert found.tag == "use"


def test_nth_drawn_counts_the_drawn_children_of_a_type():
    assert nth_drawn("g[id='a']", 3) == (
        "g[id='a'] > :nth-child(3 of path:not([data-maidr-owned]))"
    )
    assert nth_drawn("g[id='a']", 1, "use") == (
        "g[id='a'] > :nth-child(1 of use:not([data-maidr-owned]))"
    )
