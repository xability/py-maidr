"""A box and a violin over dates are announced as plotly draws them.

Plotly computes a box's quartiles and fences, and a violin's density, in
the browser, on the instants it places the dates at. Each case here is
drawn by the plotly.js the installed ``plotly`` package ships, and what
the reader emits is held to plotly's own ``gd.calcdata``; the box is then
walked with the keyboard and each statistic must be announced as the date
plotly computed, in two zones on either side of Greenwich.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

import maidr  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: Seven readings, the last of them an outlier.
_WHEN = pd.to_datetime(
    [
        "2024-01-01 09:00",
        "2024-01-01 12:00",
        "2024-01-01 15:00",
        "2024-01-02 09:00",
        "2024-01-03 10:00",
        "2024-01-05 00:00",
        "2024-01-12 00:00",
    ]
)

#: Plotly's statistics of the first trace, as epoch milliseconds.
_CALCDATA = """() => {
  const d = document.querySelector(".js-plotly-plot").calcdata[0][0];
  return {
    min: d.lf, q1: d.q1, q2: d.med, q3: d.q3, max: d.uf,
    density: (d.density || []).map((p) => [p.t, p.v]),
  };
}"""


def _open(browser, fig, tmp_path: Path, zone: str):
    path = tmp_path / "chart.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    page = browser.new_page(timezone_id=zone)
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
    return page, errors


#: True once the core announces a point other than *before*.
_NEW_TEXT = """([selector, before]) => {
  const text = document.querySelector(selector)?.innerText || "";
  return text !== "" && text !== before && !text.startsWith("This is a maidr");
}"""


def _announced(page, key: str, before: list[str]) -> str:
    """Press *key* and return the next point announced after *before*.

    The core writes the intro on focus and each reading a moment after the
    key, so the text is waited for rather than read after a fixed pause.
    """
    page.keyboard.press(key)
    page.wait_for_function(
        _NEW_TEXT, arg=[_TEXT, before[0] if before else ""], timeout=5_000
    )
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText")


def _layers(fig) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Seoul"])
def test_a_box_over_dates_is_announced_as_plotly_draws_it(browser, tmp_path, zone):
    # The box used to be dropped with a warning, and nothing was announced.
    fig = go.Figure(go.Box(y=_WHEN, name="when"))
    (layer,) = _layers(fig)
    (box,) = layer["data"]

    page, errors = _open(browser, fig, tmp_path, zone)
    try:
        drawn = page.evaluate(_CALCDATA)
        for key in ("min", "q1", "q2", "q3", "max"):
            assert box[key] == pytest.approx(drawn[key], abs=1), key
        assert box["upperOutliers"] == [1705017600000.0]

        page.keyboard.press("Tab")
        # The intro, written on focus, before any key is pressed.
        page.wait_for_function(
            f"(document.querySelector('{_TEXT}')?.innerText || '').length > 0",
            timeout=5_000,
        )
        # Up the box from its foot, to its last statistic.
        spoken: list[str] = []
        for _ in range(6):
            spoken.append(_announced(page, "ArrowUp", spoken[-1:]))
        assert spoken == [
            "X is when, no Lower outlier(s) for Y",
            "X is when, Minimum Y is 1/1/2024, 9:00 AM",
            "X is when, 25% Y is 1/1/2024, 12:45 PM",
            "X is when, 50% Y is 1/2/2024, 9:00 AM",
            "X is when, 75% Y is 1/4/2024, 2:30 PM",
            "X is when, Maximum Y is 1/5/2024, 12:00 AM",
        ], spoken
        assert not errors, errors
    finally:
        page.close()


def test_a_violin_over_dates_has_plotly_s_curve(browser, tmp_path):
    # A violin over dates raised `ValueError` out of `save_html`.
    fig = go.Figure(go.Violin(y=_WHEN, name="when", box_visible=True))
    box, kde = _layers(fig)
    (summary,) = box["data"]
    (curve,) = kde["data"]

    page, errors = _open(browser, fig, tmp_path, "America/Chicago")
    try:
        drawn = page.evaluate(_CALCDATA)
        assert summary["q1"] == pytest.approx(drawn["q1"], abs=1)
        assert summary["q3"] == pytest.approx(drawn["q3"], abs=1)
        # Each position once per edge plotly draws: both, here.
        assert curve[0::2] == curve[1::2]
        assert len(curve[0::2]) == len(drawn["density"])
        for point, (position, density) in zip(curve[0::2], drawn["density"]):
            assert point["y"] == pytest.approx(position, abs=1)
            assert point["density"] == pytest.approx(density, rel=1e-9)
        assert not errors, errors
    finally:
        page.close()
