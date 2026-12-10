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
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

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

#: How far, in CSS pixels, plotly's mark must move for the resize to count.
_MOVED_PX = 10

#: How long, in milliseconds, a condition is waited for before it fails.
_WAIT_MS = 10_000

#: Whether the announcement is something other than ``prev``, and not empty.
_ANNOUNCED = f"""(prev) => {{
  const text = document.querySelector("{_TEXT}")?.innerText || "";
  return text !== "" && text !== prev;
}}"""

#: Whether the one outline is on bar ``i`` and, when ``oldX`` is given, the
#: bar has moved from it.
_ON_BAR = f"""([i, oldX, tol, moved]) => {{
  const outlines = ({_OUTLINED})();
  const bar = ({_DRAWN})(".barlayer .point > path")[i];
  if (outlines.length !== 1 || !bar) return false;
  if (oldX !== null && Math.abs(bar.x - oldX) <= moved) return false;
  return ["x", "y", "width", "height"]
    .every((k) => Math.abs(outlines[0][k] - bar[k]) <= tol);
}}"""

#: Whether the one outline is a line across the first box at its statistic
#: ``stat`` and, when ``oldX`` is given, the box has moved from it.
_ON_STAT = f"""([stat, oldX, tol, moved]) => {{
  const outlines = ({_OUTLINED})();
  const box = ({_DRAWN})(".boxlayer path.box")[0];
  if (outlines.length !== 1 || !box) return false;
  if (oldX !== null && Math.abs(box.x - oldX) <= moved) return false;
  const line = outlines[0];
  const want = ({_SCREEN_STAT})(stat);
  return Math.abs(line.y + line.height / 2 - want) <= tol
    && line.x >= box.x - tol
    && line.x + line.width <= box.x + box.width + tol
    && line.width > box.width / 2;
}}"""


def _until(page, condition: str, arg) -> bool:
    """Whether ``condition`` comes to hold within :data:`_WAIT_MS`."""
    try:
        page.wait_for_function(condition, arg=arg, timeout=_WAIT_MS)
    except PlaywrightTimeoutError:
        return False
    return True


def _spoken(page) -> str:
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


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
    # The chart is entered where maidr.js made it focusable; entering it
    # announces how to read it.
    page.wait_for_selector("[tabindex='0']", state="attached", timeout=30_000)
    page.focus("[tabindex='0']")
    page.wait_for_function(_ANNOUNCED, arg="", timeout=_WAIT_MS)
    return page, errors


def _step(page, key: str) -> str:
    """Press ``key`` and return what is announced once it changes."""
    before = _spoken(page)
    page.keyboard.press(key)
    _until(page, _ANNOUNCED, before)
    return _spoken(page)


def _measured(page, selector: str) -> dict:
    """What a failure reports: the outline and the marks plotly drew."""
    return {
        "spoken": _spoken(page),
        "outlines": page.evaluate(_OUTLINED),
        "drawn": page.evaluate(_DRAWN, selector),
    }


def test_a_bars_outline_follows_the_bar_plotly_draws_again(browser, tmp_path):
    page, errors = _open(browser, go.Figure(go.Bar(x=["a", "b"], y=[1, 2])), tmp_path)
    try:
        bars = ".barlayer .point > path"
        # The first Right lands on the first bar, the second moves on.
        assert "X is a" in _step(page, "ArrowRight")
        spoken = _step(page, "ArrowRight")
        assert "X is b" in spoken, spoken
        assert _until(page, _ON_BAR, [1, None, _TOLERANCE_PX, _MOVED_PX]), _measured(
            page, bars
        )

        old = page.evaluate(_DRAWN, bars)[1]["x"]
        page.set_viewport_size({"width": 700, "height": 600})
        assert _until(page, _ON_BAR, [1, old, _TOLERANCE_PX, _MOVED_PX]), (
            old,
            _measured(page, bars),
        )

        # And the next bar the reader moves to is outlined where it is now.
        assert "X is a" in _step(page, "ArrowLeft")
        assert _until(page, _ON_BAR, [0, None, _TOLERANCE_PX, _MOVED_PX]), _measured(
            page, bars
        )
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
        spoken = ""
        for _ in range(6):
            spoken = _step(page, "ArrowUp")
            if f"{section} Y is" in spoken:
                break
        else:
            pytest.fail(f"never reached {section}; last announced: {spoken!r}")
        boxes = ".boxlayer path.box"
        # A line across the box, at the statistic plotly draws.
        assert _until(page, _ON_STAT, [stat, None, _TOLERANCE_PX, _MOVED_PX]), (
            "before",
            _measured(page, boxes),
        )

        old = page.evaluate(_DRAWN, boxes)[0]["x"]
        page.set_viewport_size({"width": 700, "height": 600})
        assert _until(page, _ON_STAT, [stat, old, _TOLERANCE_PX, _MOVED_PX]), (
            "after",
            old,
            _measured(page, boxes),
        )
        assert not errors, errors
    finally:
        page.close()
