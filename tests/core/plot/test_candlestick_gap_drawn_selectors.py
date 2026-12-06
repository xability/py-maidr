"""A gapped candlestick names each candle's paths among the drawn ones.

A frame with a row of NaN prices is emitted without that candle, and each
emitted candle then names its own body and wick paths by position (#749).
maidr.js resolves such a list one selector at a time and puts a hidden copy
of each element it found straight after it, marked ``data-maidr-owned``,
before resolving the next. ``:nth-child(n)`` counted those copies: measured
on ``origin/main`` (479bc69) in Chromium with maidr.js 4.18.1, on eight
candles with one gap, 18 of the 21 selectors first resolved to a copy or to
another candle's path, and every high and low after the first candle was
outlined on the wrong wick.

Each is now ``:nth-child(n of path:not([data-maidr-owned]))``
(:func:`maidr.util.drawn_selector.nth_drawn`). The page is checked by
``tests/browser/test_candlestick_gap_highlight.py``. A frame with no gap
keeps its one range selector per kind, which maidr.js resolves in one
query per kind: the high wicks' copies land after the low wicks, so the low
wicks' ``:nth-child(-n+N)`` is not shifted (measured: no selector drifts).
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

mpf = pytest.importorskip("mplfinance")
pytest.importorskip("lxml")

import matplotlib.pyplot as plt  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402
from maidr.core.enum import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from tests.core.plot.drawn_css import for_cssselect  # noqa: E402

DRAWN = re.compile(
    r"^g\[id='[^']+'\] > :nth-child\(\d+ of path:not\(\[data-maidr-owned\]\)\)$"
)


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame(gap: int | None) -> pd.DataFrame:
    opens = np.array([10, 11, 12, 11, 10, 11, 12, 13.0])
    frame = pd.DataFrame(
        {"Open": opens, "High": opens + 2, "Low": opens - 2, "Close": opens + 1},
        index=pd.date_range("2024-01-01", periods=len(opens)),
    )
    if gap is not None:
        frame.iloc[gap] = np.nan
    return frame


def _render(gap: int | None):
    figure, _ = mpf.plot(_frame(gap), type="candle", returnfig=True)
    html = maidr.render(figure)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    (plot,) = [
        p
        for p in FigureManager.get_maidr(figure)._plots
        if p.type == PlotType.CANDLESTICK
    ]
    return plot.schema, root


@pytest.mark.parametrize("gap", [0, 3, 7])
def test_each_gapped_selector_counts_only_the_drawn_paths(gap):
    schema, root = _render(gap)
    selectors = schema["selectors"]
    assert len(schema["data"]) == 7

    for key in ("body", "wickLow", "wickHigh"):
        assert len(selectors[key]) == 7
        for selector in selectors[key]:
            assert DRAWN.match(selector), selector
            (found,) = CSSSelector(for_cssselect(selector))(root)
            assert found.get("d") is not None


def test_the_drawn_count_names_the_candle_after_the_gap():
    # Source row 4 is data index 3 once row 3 is dropped: its paths are the
    # fifth body and the fifth low and high wicks.
    schema, root = _render(3)
    selectors = schema["selectors"]
    assert schema["data"][3]["open"] == 10.0

    assert selectors["body"][3].endswith(
        ":nth-child(5 of path:not([data-maidr-owned]))"
    )
    assert selectors["wickLow"][3].endswith(
        ":nth-child(5 of path:not([data-maidr-owned]))"
    )
    assert selectors["wickHigh"][3].endswith(
        ":nth-child(13 of path:not([data-maidr-owned]))"
    )


def test_a_frame_without_a_gap_keeps_its_range_selectors():
    schema, _ = _render(None)
    selectors = schema["selectors"]

    assert selectors["body"].endswith("> path")
    assert selectors["wickLow"].endswith("> path:nth-child(-n+8)")
    assert selectors["wickHigh"].endswith("> path:nth-child(n+9)")
