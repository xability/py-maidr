"""A plotly heatmap that names no cells can be opened and walked.

With no ``x`` or ``y`` in its heat layer, the bundled maidr.js stopped
with "t.x is not iterable" on ``go.Heatmap(z=...)`` and
``px.imshow(array)``: no key reached the chart. This drives the bundle on
both: ArrowRight announces a cell, and ArrowUp the one plotly.js drew
directly above it (read from ``calcdata`` and the axes' ``c2p`` on the
page).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"

#: Each value of the first trace and the screen centre of its cell.
_CELL_CENTRES = """() => {
  const gd = document.querySelector('.js-plotly-plot');
  const cd = gd.calcdata[0][0];
  const xa = gd._fullLayout.xaxis, ya = gd._fullLayout.yaxis;
  const out = [];
  cd.z.forEach((row, r) => row.forEach((v, c) => out.push([
    v,
    (xa.c2p(cd.x[c]) + xa.c2p(cd.x[c + 1])) / 2,
    (ya.c2p(cd.y[r]) + ya.c2p(cd.y[r + 1])) / 2,
  ])));
  return out;
}"""

_Z = [[101, 102], [103, 104], [105, 106]]


@pytest.fixture(params=["go.Heatmap(z=...)", "px.imshow(array)"])
def chart(request, tmp_path) -> Path:
    import numpy as np
    import plotly.express as px
    import plotly.graph_objects as go

    import maidr

    fig = (
        go.Figure(go.Heatmap(z=_Z))
        if request.param.startswith("go.")
        else px.imshow(np.array(_Z))
    )
    path = tmp_path / "heat.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    return path


def _press(page, key: str) -> float:
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    spoken = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""
    numbers = re.findall(r"-?\d+(?:\.\d+)?", spoken)
    assert numbers, f"nothing announced after {key}"
    return float(numbers[-1])


def test_the_chart_opens_and_arrow_up_moves_up(browser, chart):
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.route(
        re.compile(r"^https://cdn\.plot\.ly/"),
        lambda route: route.fulfill(
            path=str(_PLOTLY_JS), content_type="application/javascript"
        ),
    )
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.wait_for_selector("svg[maidr]", state="attached")
        page.wait_for_timeout(500)
        centres = {v: (x, y) for v, x, y in page.evaluate(_CELL_CENTRES)}
        page.keyboard.press("Tab")
        page.wait_for_timeout(400)

        before = _press(page, "ArrowRight")
        for _ in range(2):
            after = _press(page, "ArrowUp")
            (x0, y0), (x1, y1) = centres[before], centres[after]
            assert x1 == pytest.approx(x0), (before, after)
            assert y1 < y0, f"ArrowUp went from {before} to {after}, not up"
            before = after
        assert not errors, errors
    finally:
        page.close()
