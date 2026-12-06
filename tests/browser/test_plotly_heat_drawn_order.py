"""ArrowUp and ArrowRight on a plotly heatmap move to the cell drawn there.

maidr.js reads a ``heat`` layer's rows top row first and its columns left
to right, as the chart is drawn. The plotly heatmap reader turned the rows
over by trace index alone, which is the drawn order only when the trace's
coordinates rise. A ``transpose=True`` trace, coordinates that fall
(``y=[30, 20, 10]``, ``x=[2, 1]``) and a ``px.imshow`` facet whose y axis is
reversed through ``matches`` each walked the wrong way: ArrowUp announced
the cell drawn below, or ArrowRight the one drawn to the left.

This drives the shipped bundle on each. Where a value is drawn is read from
plotly.js itself on the page (``calcdata`` and the axes' ``c2p``), so the
test does not assume plotly's placement rules.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

#: The plotly.js the installed package ships, served in place of the CDN.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: Each value of the first heatmap trace and the screen centre plotly drew
#: its cell at, as ``[value, x, y]``.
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

#: A 3 x 2 grid of distinct values.
_Z = [[101, 102], [103, 104], [105, 106]]


def _charts():
    import numpy as np
    import plotly.express as px
    import plotly.graph_objects as go

    # Every chart names its rows and columns: maidr.js cannot open a heat
    # layer that has no ``x`` or ``y``.
    columns, rows = ["a", "b"], ["p", "q", "r"]
    return {
        "transpose=True": go.Figure(
            go.Heatmap(z=_Z, transpose=True, x=rows, y=columns)
        ),
        "y falling": go.Figure(go.Heatmap(z=_Z, x=columns, y=[30, 20, 10])),
        "x falling": go.Figure(go.Heatmap(z=_Z, x=[2, 1], y=rows)),
        "px.imshow(y falling)": px.imshow(np.array(_Z), x=columns, y=[30, 20, 10]),
        # The control: read the right way before the fix too.
        "go.Heatmap": go.Figure(go.Heatmap(z=_Z, x=columns, y=rows)),
    }


@pytest.fixture(
    params=[
        "transpose=True",
        "y falling",
        "x falling",
        "px.imshow(y falling)",
        "go.Heatmap",
    ]
)
def chart(request, tmp_path) -> Path:
    import maidr

    path = tmp_path / "heat.html"
    maidr.save_html(_charts()[request.param], file=str(path), use_cdn=False)
    return path


def _announced(page) -> float:
    spoken = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""
    numbers = re.findall(r"-?\d+(?:\.\d+)?", spoken)
    assert numbers, spoken
    return float(numbers[-1])


def _press(page, key: str) -> float:
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    return _announced(page)


def test_arrows_move_to_the_cell_drawn_that_way(browser, chart):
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

        # The core enters on the bottom row, at its left end.
        start = _press(page, "ArrowRight")
        bottom = max(y for _, y in centres.values())
        left = min(x for x, _ in centres.values())
        assert centres[start] == pytest.approx((left, bottom)), (start, centres)

        before = start
        rows = len({round(y, 3) for _, y in centres.values()})
        for _ in range(rows - 1):
            after = _press(page, "ArrowUp")
            (x0, y0), (x1, y1) = centres[before], centres[after]
            assert x1 == pytest.approx(x0), (before, after)
            assert y1 < y0, f"ArrowUp went from {before} to {after}, not up"
            before = after

        after = _press(page, "ArrowRight")
        (x0, y0), (x1, y1) = centres[before], centres[after]
        assert y1 == pytest.approx(y0), (before, after)
        assert x1 > x0, f"ArrowRight went from {before} to {after}, not right"
        assert not errors, errors
    finally:
        page.close()
