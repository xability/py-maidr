"""A histogram2d with a blank in one array is binned as plotly bins it.

The reader worked each axis's bins out from the pairs with both coordinates.
Plotly bins an axis from all of its own values that have a partner, a blank
partner included, and counts that axis's blanks in the sample size its
automatic width divides by. With a blank in ``x``, the ``y`` bins came out
other than plotly's -- measured, plotly's from -2.5 and the reader's from -3
-- and every cell was announced under the wrong range, with the wrong count.

Each figure is drawn by the plotly.js the installed ``plotly`` package ships,
and the reader's grid is held to plotly's own ``gd.calcdata``: every cell,
and each axis's first and last edge.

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

#: Plotly's cells, bottom row first, and each axis's bins; the layer's grid
#: turned bottom row first, and its bin names.
_GRID = """() => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const layers = JSON.parse(svg.getAttribute("maidr")).subplots[0][0].layers;
  const cd = gd.calcdata[0][0];
  const bins = (letter) => {
    const axis = gd._fullLayout[letter + "axis"];
    const spec = gd._fullData[0][letter + "bins"];
    return [axis.r2c(spec.start), axis.r2c(spec.end)];
  };
  return {
    drawn: cd.z.map((row) => row.map((v) => (Number.isNaN(v) ? null : v))),
    read: layers.length ? [...layers[0].data.points].reverse() : null,
    xBins: bins("x"), yBins: bins("y"),
    xNames: layers.length ? layers[0].data.x : null,
    yNames: layers.length ? [...layers[0].data.y].reverse() : null,
  };
}"""


def _figures() -> dict[str, go.Figure]:
    rng = np.random.default_rng(11)
    figures = {}
    for case in range(12):
        count = int(rng.integers(10, 90))
        x = [float(v) for v in np.round(rng.normal(0, rng.uniform(0.5, 4), count), 3)]
        y = [float(v) for v in np.round(rng.normal(3, rng.uniform(0.5, 4), count), 3)]
        for _ in range(int(rng.integers(1, 1 + count // 4))):
            blank = int(rng.integers(0, count))
            (x if rng.random() < 0.5 else y)[blank] = None
        if case % 4 == 0:
            y = y[: count - int(rng.integers(1, 5))]
        figures[f"blanks {case}"] = go.Figure(go.Histogram2d(x=x, y=y))
        if case % 3 == 0:
            z = [float(v) for v in rng.uniform(0, 9, count // 2)]
            figures[f"avg over a short z {case}"] = go.Figure(
                go.Histogram2d(x=x, y=y, z=z, histfunc="avg")
            )
    when = [
        f"2024-01-01 {hour:02d}:{minute:02d}"
        for hour in range(8, 18)
        for minute in (5, 35)
    ]
    value = [float(v) for v in np.round(rng.normal(0, 1, len(when)), 3)]
    when[3] = None
    value[7] = None
    figures["dates with blanks"] = go.Figure(go.Histogram2d(x=when, y=value))
    # The case the issue measured: a blank and a word in x, beside y values
    # that widen nothing but are counted in y's sample size.
    figures["the issue's"] = go.Figure(
        go.Histogram2d(
            x=[*rng.uniform(0, 10, 40).round(3).tolist(), None, "n/a"],
            y=[*rng.normal(0, 1, 40).round(3).tolist(), 1, 2],
        )
    )
    return figures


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
    page.wait_for_timeout(300)
    return page, errors


def test_the_grid_is_plotly_s(browser, tmp_path):
    for name, fig in _figures().items():
        page, errors = _open(browser, fig, tmp_path)
        try:
            found = page.evaluate(_GRID)
            assert found["read"] is not None, name
            assert len(found["read"]) == len(found["drawn"]), name
            for read, drawn in zip(found["read"], found["drawn"]):
                assert read == pytest.approx(drawn, rel=1e-9), name
            assert len(found["xNames"]) == len(found["drawn"][0]), name
            assert len(found["yNames"]) == len(found["drawn"]), name
            if name != "dates with blanks":
                # The first and last edges, as the names write them.
                for names, (first, last) in (
                    (found["xNames"], found["xBins"]),
                    (found["yNames"], found["yBins"]),
                ):
                    low = float(names[0].split(" through ")[0])
                    high = float(names[-1].split(" through ")[1])
                    assert low == pytest.approx(first, abs=1e-6), (name, names[0])
                    assert high == pytest.approx(last, abs=1e-6), (name, names[-1])
            assert not errors, (name, errors)
        finally:
            page.close()
