"""A bar or histogram beside another bar trace is outlined on its own bars (#1033).

Plotly draws every bar and histogram trace of a subplot into one
``g.barlayer``. A layer read from one trace named every trace's bars there,
so maidr.js found more bars than points, outlined none, and warned that the
selectors resolved to nothing. Each such layer now names its own trace's
group.

These walk each layer of a few such figures and hold each outline to the
bar plotly drew for the trace and the position announced.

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

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: The bar plotly drew under each visible outline: its trace's name and its
#: position, found by the screen box it shares with the outline.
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
    return {name: bar.closest(".trace").__data__[0].trace.name, at: bar.parentNode.__data__.p};
  });
}"""

#: Selectors that resolved to nothing, as maidr.js warns of them.
_UNRESOLVED = "resolved to no element this layer can highlight"

A = [1.1, 1.2, 2.5, 6.5]
B = [2.2, 3.3, 3.4, 4.1]
BAR = {"x": [1, 3], "y": [1, 2], "name": "bar"}

#: Each figure, and what each layer is announced and outlined at as it is
#: walked with Right twice: (name, position) per step, layer by layer.
FIGURES = {
    "a bar before a stack of histograms": (
        lambda: go.Figure(
            [go.Bar(**BAR), go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b")]
        ).update_layout(barmode="stack"),
        [[("a", 1), ("a", 3)], [("bar", 1), ("bar", 3)]],
    ),
    "a bar before a histogram": (
        lambda: go.Figure([go.Bar(**BAR), go.Histogram(x=A, name="a")]),
        [[("bar", 1), ("bar", 3)], [("a", 2.5), ("a", 7.5)]],
    ),
    "a histogram before a bar": (
        lambda: go.Figure([go.Histogram(x=A, name="a"), go.Bar(**BAR)]),
        [[("a", 2.5), ("a", 7.5)], [("bar", 3), None]],
    ),
    "two bars overlaid": (
        lambda: go.Figure(
            [
                go.Bar(x=[1, 3], y=[1, 2], name="p"),
                go.Bar(x=[1, 3], y=[2, 1], name="q"),
            ]
        ).update_layout(barmode="overlay"),
        [[("p", 1), ("p", 3)], [("q", 3), None]],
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


def _step(page, key: str) -> list:
    page.keyboard.press(key)
    page.wait_for_timeout(300)
    return page.evaluate(_OUTLINED)


@pytest.mark.parametrize("name", sorted(FIGURES))
def test_each_layer_is_outlined_on_its_own_bars(browser, tmp_path, name):
    build, expected = FIGURES[name]
    page, errors, warnings = _open(browser, build(), tmp_path)
    try:
        first = [_step(page, "ArrowRight"), _step(page, "ArrowRight")]
        # The second layer starts where the first left off; one step back
        # and one on reads its bars from the same place every time.
        page.keyboard.press("PageUp")
        page.wait_for_timeout(300)
        second = [page.evaluate(_OUTLINED), _step(page, "ArrowRight")]
        seen = [
            [None if not step else (step[0]["name"], step[0]["at"]) for step in layer]
            for layer in (first, second)
        ]
        want = [[step for step in layer] for layer in expected]
        # The last step of a layer with nothing further keeps its outline.
        for layer_seen, layer_want in zip(seen, want):
            for got, wanted in zip(layer_seen, layer_want):
                if wanted is not None:
                    assert got == wanted, (seen, want)
        assert all(len(step) <= 1 for layer in (first, second) for step in layer)
        assert not [w for w in warnings if _UNRESOLVED in w], warnings
        assert not errors, errors
    finally:
        page.close()
