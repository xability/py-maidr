"""A box whose statistics are given as dates is announced as plotly draws it.

Such a box was dropped with ``has no complete quartiles`` and nothing was
announced (#998). Each case here is drawn by the plotly.js the installed
``plotly`` package ships; what the reader emits is held to plotly's own
``gd.calcdata``, and the box is walked with the keyboard in two zones on
either side of Greenwich, each statistic announced as the date plotly drew
and outlined where plotly drew it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

import plotly.graph_objects as go  # noqa: E402

import maidr  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: Plotly's statistics of every box of the first trace, in epoch ms.
_CALCDATA = """() => document.querySelector(".js-plotly-plot").calcdata[0]
  .map((d) => ({min: d.lf, q1: d.q1, q2: d.med, q3: d.q3, max: d.uf}))"""

#: The visible outlines the core draws: their screen boxes.
_OUTLINED = """() => [...document.querySelectorAll("svg [data-maidr-owned]")]
  .filter((e) => getComputedStyle(e).visibility !== "hidden"
    && e.getAttribute("visibility") !== "hidden")
  .map((e) => {
    const r = e.getBoundingClientRect();
    return {x: r.x, y: r.y, width: r.width, height: r.height};
  })"""

#: Where plotly draws a value of one axis, on screen.
_SCREEN_VALUE = """([letter, value]) => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const axis = gd._fullLayout[letter + "axis"];
  const box = svg.getBoundingClientRect();
  return (letter === "x" ? box.x : box.y) + axis._offset + axis.l2p(value);
}"""

_SECTIONS = {"Minimum": "min", "25%": "q1", "50%": "q2", "75%": "q3", "Maximum": "max"}

#: Two boxes, the first with times of day, on a declared date axis.
_TIMED = {
    "q1": ["2024-01-02 06:00", "2024-02-01"],
    "median": ["2024-01-04 12:30", "2024-02-03"],
    "q3": ["2024-01-08", "2024-02-09"],
    "lowerfence": ["2024-01-01", "2024-01-20"],
    "upperfence": ["2024-01-12 18:00", "2024-02-20"],
}


def _figure(orientation: str) -> go.Figure:
    if orientation == "v":
        return go.Figure(go.Box(x=["a", "b"], **_TIMED)).update_yaxes(type="date")
    return go.Figure(go.Box(y=["a", "b"], **_TIMED)).update_xaxes(type="date")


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
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    return page, errors


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(300)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Seoul"])
@pytest.mark.parametrize("orientation", ["v", "h"])
def test_a_box_given_as_dates_is_announced_and_outlined_as_drawn(
    browser, tmp_path, zone, orientation
):
    fig = _figure(orientation)
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    (layer,) = [layer for row in grid for cell in row for layer in cell["layers"]]
    boxes = {box["z"]: box for box in layer["data"]}
    letter = "y" if orientation == "v" else "x"
    across = "height" if orientation == "v" else "width"
    along = "ArrowUp" if orientation == "v" else "ArrowRight"

    page, errors = _open(browser, fig, tmp_path, zone)
    try:
        drawn = page.evaluate(_CALCDATA)
        assert len(drawn) == 2
        for box, plotted in zip((boxes["a"], boxes["b"]), drawn):
            for key in _SECTIONS.values():
                assert box[key] == pytest.approx(plotted[key], abs=1), key

        spoken = []
        for _ in range(7):
            said = _step(page, along)
            section = next((s for s in _SECTIONS if f"{s} " in said), None)
            if section is None:
                continue
            spoken.append(said)
            (outline,) = page.evaluate(_OUTLINED)
            centre = outline[letter] + outline[across] / 2
            want = page.evaluate(
                _SCREEN_VALUE, [letter, boxes["a"][_SECTIONS[section]]]
            )
            assert centre == pytest.approx(want, abs=1.5), (said, outline)
        value = "Y" if orientation == "v" else "X"
        place = "X" if orientation == "v" else "Y"
        assert spoken == [
            f"{place} is a, Minimum {value} is 1/1/2024, 12:00 AM",
            f"{place} is a, 25% {value} is 1/2/2024, 6:00 AM",
            f"{place} is a, 50% {value} is 1/4/2024, 12:30 PM",
            f"{place} is a, 75% {value} is 1/8/2024, 12:00 AM",
            f"{place} is a, Maximum {value} is 1/12/2024, 6:00 PM",
        ], spoken
        assert not errors, errors
    finally:
        page.close()
