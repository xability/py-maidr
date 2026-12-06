"""A bar or histogram beside another bar trace is outlined on its own bars.

Plotly draws every bar and histogram trace of a subplot into one
``g.barlayer``. A layer read from one trace named every trace's bars there:
beside another such trace, maidr.js found more bars than points, outlined
none, and warned that the selectors resolved to nothing (#1033, #1027); a
stack of bars after a histogram had its first series outlined on the
histogram's bars. Each such layer now names its own trace's group.

Each layer is walked from its first point to its last, and at every step
the outline must be the bar plotly drew for that layer's trace at that
place: the drawn bars of the trace, read from plotly's own ``__data__`` and
ordered across the axis, are what the walk is held to.

plotly.js is linked from ``cdn.plot.ly``; the page is handed the copy the
installed ``plotly`` package ships instead, so nothing here needs a network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

import plotly.graph_objects as go  # noqa: E402

import maidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: The bars plotly drew for the trace named, as (trace, position), in the
#: order they stand across the axis.
_DRAWN = """(name) => [...document.querySelectorAll(".barlayer .trace.bars")]
  .filter((group) => group.__data__[0].trace.name === name)
  .flatMap((group) => [...group.querySelectorAll(".point")]
    .filter((point) => point.querySelector("path"))
    .map((point) => [name, point.__data__.p]))
  .sort((a, b) => a[1] - b[1])"""

#: The bar plotly drew under each visible outline, as (trace, position),
#: found by the screen box it shares with the outline; null for an outline
#: on no bar.
_OUTLINED = """() => {
  const outlines = [...document.querySelectorAll("svg [data-maidr-owned]")]
    .filter((e) => getComputedStyle(e).visibility !== "hidden"
      && e.getAttribute("visibility") !== "hidden");
  const bars = [...document.querySelectorAll(".barlayer .trace.bars .point > path")]
    .filter((e) => !e.hasAttribute("data-maidr-owned"));
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; };
  const same = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 0.5);
  return outlines.map((outline) => {
    const bar = bars.find((candidate) => same(box(candidate), box(outline)));
    if (!bar) return null;
    return [bar.closest(".trace").__data__[0].trace.name, bar.parentNode.__data__.p];
  });
}"""

#: Selectors that resolved to nothing, as maidr.js warns of them.
_UNRESOLVED = "resolved to no element this layer can highlight"

A = [1.1, 1.2, 2.5, 6.5]
B = [2.2, 3.3, 3.4, 4.1]
BAR = {"x": [1, 3], "y": [1, 2], "name": "bar"}
#: The same bins for both overlaid histograms, so each trace is binned as
#: plotly bins it whatever plotly makes of a bin group.
BINS = {"start": 0, "end": 8, "size": 2}

#: Each figure, and the trace whose bars each layer, in the order the
#: layers are read, is walked along (a stack is walked along its first).
FIGURES = {
    "a bar before a stack of histograms": (
        lambda: go.Figure(
            [go.Bar(**BAR), go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b")]
        ).update_layout(barmode="stack"),
        ["a", "bar"],
    ),
    "a bar before a histogram": (
        lambda: go.Figure([go.Bar(**BAR), go.Histogram(x=A, name="a")]),
        ["bar", "a"],
    ),
    "a histogram before a bar": (
        lambda: go.Figure([go.Histogram(x=A, name="a"), go.Bar(**BAR)]),
        ["a", "bar"],
    ),
    "two bars overlaid": (
        lambda: go.Figure(
            [
                go.Bar(x=[1, 3], y=[1, 2], name="p"),
                go.Bar(x=[1, 3], y=[2, 1], name="q"),
            ]
        ).update_layout(barmode="overlay"),
        ["p", "q"],
    ),
    # #1027: one histogram layer per trace, overlaid.
    "two histograms overlaid": (
        lambda: go.Figure(
            [
                go.Histogram(x=A, name="a", xbins=BINS),
                go.Histogram(x=B, name="b", xbins=BINS),
            ]
        ).update_layout(barmode="overlay"),
        ["a", "b"],
    ),
    # A stack of bars after a histogram: its first series was outlined on
    # the histogram's bars.
    "a histogram before a stack of bars": (
        lambda: go.Figure(
            [
                go.Histogram(x=[1.1, 2.5], name="h"),
                go.Bar(x=[1, 2], y=[1, 2], name="p"),
                go.Bar(x=[1, 2], y=[2, 1], name="q"),
            ]
        ).update_layout(barmode="stack"),
        ["p", "h"],
    ),
}


def _open(browser, fig, tmp_path: Path):
    path = tmp_path / "chart.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    page = browser.new_page()
    errors: list[str] = []
    warnings: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.on(
        "console",
        lambda m: warnings.append(m.text) if m.type == "warning" else None,
    )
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
    return page, errors, warnings


def _press(page, key: str, times: int = 1) -> None:
    for _ in range(times):
        page.keyboard.press(key)
        page.wait_for_timeout(250)


def _walk(page, count: int) -> list:
    """The outlines from the layer's first point to its last."""
    _press(page, "ArrowLeft", count + 1)
    # Left from the first point says there is no more; Right then Left puts
    # the walk on the first point, outlined.
    _press(page, "ArrowRight")
    _press(page, "ArrowLeft")
    seen = [page.evaluate(_OUTLINED)]
    for _ in range(count - 1):
        _press(page, "ArrowRight")
        seen.append(page.evaluate(_OUTLINED))
    return seen


@pytest.mark.parametrize("name", sorted(FIGURES))
def test_each_layer_is_outlined_on_its_own_bars(browser, tmp_path, name):
    build, traces = FIGURES[name]
    page, errors, warnings = _open(browser, build(), tmp_path)
    try:
        for layer, trace in enumerate(traces):
            if layer:
                _press(page, "PageUp")
            drawn = [list(bar) for bar in page.evaluate(_DRAWN, trace)]
            assert drawn, (name, trace)
            seen = _walk(page, len(drawn))
            assert seen == [[bar] for bar in drawn], (name, trace, seen, drawn)
        assert not [w for w in warnings if _UNRESOLVED in w], warnings
        assert not errors, errors
    finally:
        page.close()
