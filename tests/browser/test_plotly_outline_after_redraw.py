"""An outline stays on its mark when plotly draws the chart again (#1038).

maidr.js outlines a mark with a copy of it. A responsive plotly figure draws
itself again when its page is resized, and moves its marks; the copy kept the
old geometry, so while the reader stayed in the chart every outline sat where
its mark had been. Measured on a 1200 to 700 pixel resize with the 4.18.1
bundle: a bar outlined at x 139, width 410 while plotly's bar was at x 114,
width 210, and a box's 25% line at x 349, width 502 while the box was at
x 222, width 257. maidr.js 5.0.0 (xability/maidr#1871) moves an outline when
the element it copies changes, and py-maidr draws a box's parts again on
plotly's redraw (#1041).

These drive the shipped bundle over a saved page, narrow it as a reader's
window might, and hold the outline the reader is on to the mark plotly now
draws.

plotly.js is linked from ``cdn.plot.ly``; the page is handed the copy the
installed ``plotly`` package ships instead, so nothing here needs a network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

import numpy as np  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

import maidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: The visible outlines the core draws: their screen boxes.
_OUTLINED = """() => [...document.querySelectorAll("svg [data-maidr-owned]")]
  .filter((e) => getComputedStyle(e).visibility !== "hidden"
    && e.getAttribute("visibility") !== "hidden")
  .map((e) => {
    const r = e.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height};
  })"""

#: The screen boxes of the marks plotly drew, maidr.js's copies left out.
_DRAWN = """(selector) => [...document.querySelectorAll(selector)]
  .filter((e) => !e.hasAttribute("data-maidr-owned"))
  .map((e) => {
    const r = e.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height};
  })"""

#: Where plotly draws the first box's statistic along the value axis.
_SCREEN_STAT = """(stat) => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const axis = gd._fullLayout.yaxis;
  return svg.getBoundingClientRect().y + axis._offset
    + axis.l2p(gd.calcdata[0][0][stat]);
}"""

#: How far, in CSS pixels, an outline may sit from its mark.
_TOLERANCE_PX = 1.5


def _open(browser, fig, tmp_path: Path):
    path = tmp_path / "chart.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    page = browser.new_page(viewport={"width": 1200, "height": 800})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.route(
        re.compile(r"^https://cdn\.plot\.ly/"),
        lambda route: route.fulfill(
            path=str(_PLOTLY_JS), content_type="application/javascript"
        ),
    )
    page.goto(path.as_uri(), wait_until="load", timeout=60_000)
    page.wait_for_function("() => window.maidrLive !== undefined", timeout=30_000)
    page.wait_for_selector("svg[maidr]", state="attached", timeout=30_000)
    page.wait_for_timeout(500)
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    return page, errors


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def _resize(page) -> None:
    page.set_viewport_size({"width": 700, "height": 600})
    page.wait_for_timeout(1500)


def _outline(page) -> dict:
    """The one visible outline."""
    outlined = page.evaluate(_OUTLINED)
    assert len(outlined) == 1, outlined
    return outlined[0]


def _same(a: dict, b: dict) -> bool:
    return all(abs(a[k] - b[k]) <= _TOLERANCE_PX for k in a)


def test_a_bars_outline_follows_the_bar_plotly_draws_again(browser, tmp_path):
    page, errors = _open(browser, go.Figure(go.Bar(x=["a", "b"], y=[1, 2])), tmp_path)
    try:
        bars = ".barlayer .point > path"
        # The first Right lands on the first bar, the second moves on.
        assert "X is a" in _step(page, "ArrowRight")
        spoken = _step(page, "ArrowRight")
        assert "X is b" in spoken, spoken
        before = page.evaluate(_DRAWN, bars)
        on = [i for i, bar in enumerate(before) if _same(_outline(page), bar)]
        assert on == [1], (_outline(page), before)

        _resize(page)
        after = page.evaluate(_DRAWN, bars)
        assert abs(after[1]["x"] - before[1]["x"]) > 10, (before, after)
        assert _same(_outline(page), after[1]), (_outline(page), after[1])

        # And the next bar the reader moves to is outlined where it is now.
        assert "X is a" in _step(page, "ArrowLeft")
        assert _same(_outline(page), after[0]), (_outline(page), after[0])
        assert not errors, errors
    finally:
        page.close()


@pytest.mark.parametrize(("section", "stat"), [("25%", "q1"), ("50%", "med")])
def test_a_box_statistics_outline_follows_the_box_plotly_draws_again(
    browser, tmp_path, section, stat
):
    sample = np.random.default_rng(3).normal(0, 1, 40).tolist()
    page, errors = _open(browser, go.Figure(go.Box(y=sample, name="b")), tmp_path)
    try:
        for _ in range(6):
            if f"{section} Y is" in _step(page, "ArrowUp"):
                break
        else:
            pytest.fail(f"never reached {section}")
        boxes = ".boxlayer path.box"

        for moment in ("before", "after"):
            if moment == "after":
                old = page.evaluate(_DRAWN, boxes)[0]
                _resize(page)
                assert abs(page.evaluate(_DRAWN, boxes)[0]["x"] - old["x"]) > 10
            (box,) = page.evaluate(_DRAWN, boxes)
            line = _outline(page)
            # A line across the box, at the statistic plotly draws.
            want = page.evaluate(_SCREEN_STAT, stat)
            assert line["y"] + line["height"] / 2 == pytest.approx(
                want, abs=_TOLERANCE_PX
            ), (moment, line, want)
            assert line["x"] >= box["x"] - _TOLERANCE_PX, (moment, line, box)
            assert line["x"] + line["width"] <= (
                box["x"] + box["width"] + _TOLERANCE_PX
            ), (moment, line, box)
            assert line["width"] > box["width"] / 2, (moment, line, box)
        assert not errors, errors
    finally:
        page.close()
