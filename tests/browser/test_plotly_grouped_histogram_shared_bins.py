"""Moving between the traces of a stacked histogram stays at one bin (#1006).

maidr.js moves between the series of a stack by place in each series. The
reader cut each trace's series to the bins that trace draws, so where two
traces' bars stood at different bins, Up and Down read another bin: from
``X is 5, Y is 1, Series is b``, Down read ``X is 3, Y is 1, Series is a``.

These drive the shipped bundle over a saved page, step across bins and
between traces, and hold each announcement to one bin, and each outline to
the bar plotly drew for the trace and the bin announced, or to none where
the trace draws no bar there.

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
#: bin's centre, found by the screen box it shares with the outline.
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
    const point = bar.parentNode.__data__;
    const trace = bar.closest(".trace").__data__[0].trace;
    return {name: trace.name, bin: point.p};
  });
}"""

A = [1.1, 1.2, 2.5, 6.5]
B = [2.2, 3.3, 3.4, 4.1]


def _figure(kind: str) -> go.Figure:
    if kind == "avg":
        traces = [
            go.Histogram(x=A, y=[1, 2, 3, 4], histfunc="avg", name="a"),
            go.Histogram(x=B, y=[1, 2, 3, 4], histfunc="avg", name="b"),
        ]
    else:
        traces = [go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b")]
    if kind == "beside a bar":
        traces.insert(0, go.Bar(x=[1, 3], y=[1, 2], name="bar"))
    barmode = "group" if kind == "group" else "stack"
    return go.Figure(traces).update_layout(barmode=barmode)


def _open(browser, fig, tmp_path: Path):
    path = tmp_path / "chart.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    page = browser.new_page()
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
    page.wait_for_timeout(300)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def _read(spoken: str) -> tuple[float, str, str]:
    """The bin's centre, the value and the series, from one announcement.

    A bar names its bin as ``low through high`` (#1007).
    """
    found = re.fullmatch(
        r"X is ([\d.]+) through ([\d.]+), Y is ([^,]+), Series is (\w+)", spoken
    )
    assert found, spoken
    low, high = float(found.group(1)), float(found.group(2))
    return (low + high) / 2, found.group(3), found.group(4)


@pytest.mark.parametrize("kind", ["stack", "group", "avg", "beside a bar"])
def test_up_and_down_stay_at_one_bin(browser, tmp_path, kind):
    page, errors = _open(browser, _figure(kind), tmp_path)
    keys = ["ArrowRight"] * 3 + ["ArrowUp", "ArrowDown", "ArrowRight", "ArrowUp"]
    try:
        bins = []
        for key in keys:
            spoken = _step(page, key)
            if "Subplot" in spoken:
                pytest.fail(spoken)
            at, value, name = _read(spoken)
            bins.append(at)
            outlined = page.evaluate(_OUTLINED)
            if value in ("0", "missing") and outlined == []:
                continue  # a cell where the trace draws no bar
            assert outlined == [{"name": name, "bin": at}], (spoken, outlined)
        # Right, Right, Right: 1, 3, 5; Up and Down stay at 5; Right: 7; Up
        # stays at 7.
        assert bins == [1, 3, 5, 5, 5, 7, 7], bins
        assert not errors, errors
    finally:
        page.close()
