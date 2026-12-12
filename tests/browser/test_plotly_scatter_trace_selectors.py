"""Each plotly scatter layer highlights its own trace's markers.

``px.scatter(frame, x, y, color=...)`` draws one scatter trace per colour,
and py-maidr reads one layer per trace. Every layer used to name
``.subplot.xy .trace.scatter .point``, which matches every marker on the
subplot: three colours of 2, 3 and 2 markers each resolved to all 7, so the
core paired a layer's point *i* with the *i*-th marker of the subplot and
outlined a marker of another colour. Each layer now names its own trace's
group in the subplot's ``scatterlayer``.

These drive the shipped bundle over a saved page, as
``test_plotly_line_highlight.py`` does, and hold each layer's selector to the
markers of its own trace and the outline to the screen position plotly maps
the announced point to. plotly.js is linked from ``cdn.plot.ly``; the page is
handed the copy the installed ``plotly`` package ships instead.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")
pd = pytest.importorskip("pandas")

import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"

#: How many elements a selector resolves to, and the data plotly bound to
#: each: the trace's index and the point's.
_RESOLVED = """(query) => [...document.querySelectorAll(query)].map((el) => {
  const d = el.__data__ || {};
  const trace = el.closest(".trace");
  return [trace && trace.__data__ ? trace.__data__[0].trace.index : null, d.i];
})"""

#: The visible outlines the core draws, as screen centres.
_OUTLINED = """() => [...document.querySelectorAll("svg [data-maidr-owned]")]
  .filter((e) => getComputedStyle(e).visibility !== "hidden"
    && e.getAttribute("visibility") !== "hidden")
  .map((e) => {
    const r = e.getBoundingClientRect();
    return [r.x + r.width / 2, r.y + r.height / 2];
  })"""

#: Where plotly draws a data point on screen.
_SCREEN_POINT = """([x, y]) => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot") || document.querySelector(".js-plotly-plot");
  const { xaxis, yaxis } = gd._fullLayout;
  const box = svg.getBoundingClientRect();
  return [box.x + xaxis._offset + xaxis.l2p(x), box.y + yaxis._offset + yaxis.l2p(y)];
}"""

_TOLERANCE_PX = 1.5

FRAME = pd.DataFrame(
    {
        "x": [1, 2, 3, 4, 5, 6, 7],
        "y": [3, 1, 4, 1, 5, 9, 2],
        "c": list("aabbbcc"),
    }
)


def _figures() -> dict[str, go.Figure]:
    return {
        "px.scatter colours": px.scatter(FRAME, x="x", y="y", color="c"),
        "px.line colours": px.line(FRAME, x="x", y="y", color="c"),
        "px.line colours with markers": px.line(
            FRAME, x="x", y="y", color="c", markers=True
        ),
        "lines and markers mixed": go.Figure(
            [
                go.Scatter(x=[1, 2, 3], y=[1, 2, 3], mode="lines"),
                go.Scatter(x=[1, 2], y=[3, 1], mode="markers"),
                go.Scatter(x=[1, 2, 3, 4], y=[2, 2, 2, 2], mode="markers"),
                go.Scatter(x=[1, 2], y=[5, 5], mode="lines+markers"),
                go.Scatter(x=[3, 4], y=[4, 6], mode="markers"),
            ]
        ),
        "a facet of markers": px.scatter(FRAME, x="x", y="y", color="c", facet_col="c"),
    }


def _open(browser, fig: go.Figure, path: Path):
    import maidr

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
    page.goto(path.as_uri(), wait_until="load")
    page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
    page.wait_for_selector("svg[maidr]", state="attached", timeout=_PARSE_TIMEOUT_MS)
    page.wait_for_timeout(500)
    return page, errors


def _layers(fig: go.Figure) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


@pytest.mark.parametrize("name", list(_figures()))
def test_each_layer_names_the_markers_of_its_own_trace(browser, tmp_path, name):
    fig = _figures()[name]
    page, errors = _open(browser, fig, tmp_path / "chart.html")
    try:
        # Once the core has drawn its outlines, so its copies are in the page.
        page.keyboard.press("Tab")
        page.wait_for_timeout(300)
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(300)
        for layer in _layers(fig):
            if layer["type"] != PlotType.SCATTER:
                # A line names one path per series.
                selectors = layer["selectors"]
                if isinstance(selectors, str):
                    selectors = [selectors]
                for selector in selectors:
                    assert len(page.evaluate(_RESOLVED, selector)) == 1, selector
                continue
            resolved = page.evaluate(_RESOLVED, layer["selectors"])
            assert len(resolved) == len(layer["data"]), (layer["selectors"], resolved)
            # Every element is a marker of one trace, one per point.
            assert len({trace for trace, _ in resolved}) == 1, resolved
            assert sorted(point for _, point in resolved) == list(
                range(len(layer["data"]))
            )
        assert not errors, errors
    finally:
        page.close()


def _announced(page, key: str) -> tuple[float, float]:
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    spoken = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""
    x = re.search(r"X is (-?[\d.]+)", spoken, re.IGNORECASE)
    y = re.search(r"Y is (-?[\d.]+)", spoken, re.IGNORECASE)
    assert x and y, spoken
    return float(x.group(1)), float(y.group(1))


def _assert_outlined_at(page, point: tuple[float, float]) -> None:
    outlined = page.evaluate(_OUTLINED)
    want = page.evaluate(_SCREEN_POINT, list(point))
    near = [
        centre
        for centre in outlined
        if abs(centre[0] - want[0]) <= _TOLERANCE_PX
        and abs(centre[1] - want[1]) <= _TOLERANCE_PX
    ]
    assert len(outlined) == 1 and near, (point, outlined, want)


def test_each_colour_outlines_the_marker_it_announces(browser, tmp_path):
    fig = px.scatter(FRAME, x="x", y="y", color="c")
    page, errors = _open(browser, fig, tmp_path / "chart.html")
    try:
        page.keyboard.press("Tab")
        page.wait_for_timeout(400)
        point = _announced(page, "ArrowRight")
        _assert_outlined_at(page, point)
        seen = [point]
        # PageUp moves to the next layer, at its point nearest the current one.
        for _ in range(2):
            point = _announced(page, "PageUp")
            _assert_outlined_at(page, point)
            seen.append(point)
            _assert_outlined_at(page, _announced(page, "ArrowRight"))
        # Three layers were read, each on its own markers.
        assert len(set(seen)) == 3, seen
        assert not errors, errors
    finally:
        page.close()
