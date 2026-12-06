"""A plotly timeline is walked as a schedule, and each task is outlined.

``px.timeline`` used to be read as a bar chart of lengths in milliseconds.
It is read as a gantt layer: Right and Left move along a lane in the order
its tasks start, Up and Down move between lanes the way they are drawn, and
the outline is on the bar of the task being announced. This drives the
shipped bundle over a saved page.

plotly.js is linked from ``cdn.plot.ly``; the page is handed the copy the
installed ``plotly`` package ships instead, so nothing here needs a network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: The bar the visible outline is drawn on, as "trace.point" counted from
#: one, or `null` when the outline is on none of them.
_OUTLINED_BAR = """() => {
  const box = (e) => e.getBoundingClientRect();
  const outlines = [...document.querySelectorAll("svg [data-maidr-owned]")]
    .filter((e) => getComputedStyle(e).visibility !== "hidden"
      && e.getAttribute("visibility") !== "hidden");
  if (outlines.length !== 1) return `${outlines.length} outlines`;
  const at = box(outlines[0]);
  const groups = [...document.querySelectorAll(".barlayer .trace.bars")];
  for (const [t, group] of groups.entries()) {
    for (const [p, bar] of [...group.querySelectorAll(".point > path")].entries()) {
      const drawn = box(bar);
      if (Math.abs(drawn.x - at.x) <= 3 && Math.abs(drawn.y - at.y) <= 3
        && Math.abs(drawn.width - at.width) <= 6) return `${t + 1}.${p + 1}`;
    }
  }
  return null;
}"""


#: Where plotly drew each bar: the dates its x axis puts at the bar's two
#: ends, to the minute, as "start through end" in the order of the DOM.
_DRAWN_SPANS = """() => {
  const gd = document.querySelector(".js-plotly-plot");
  const axis = gd._fullLayout.xaxis;
  const origin = gd.querySelector(".nsewdrag").getBoundingClientRect().left;
  const at = (px) => new Date(Math.round(axis.p2c(px - origin) / 6e4) * 6e4)
    .toISOString().slice(0, 16).replace("T", " ");
  return [...gd.querySelectorAll(".barlayer .trace.bars .point > path")]
    .map((bar) => bar.getBoundingClientRect())
    .map((box) => `${at(box.left)} through ${at(box.right)}`);
}"""


def _zoned(tmp_path: Path) -> Path:
    """Two tasks whose starts name a zone: a string's and a datetime's."""
    from datetime import datetime, timedelta, timezone

    import plotly.graph_objects as go

    import maidr

    hour = 3_600_000
    fig = go.Figure(
        [
            go.Bar(
                x=[3 * hour],
                y=["Call"],
                base=["2024-01-02T09:00:00+02:00"],
                orientation="h",
            ),
            go.Bar(
                x=[4 * hour],
                y=["Review"],
                base=[datetime(2024, 1, 2, 14, tzinfo=timezone(timedelta(hours=-6)))],
                orientation="h",
            ),
        ]
    ).update_xaxes(type="date")
    path = tmp_path / "zoned.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    return path


def _plan(tmp_path: Path, *, reversed_axis: bool = False) -> Path:
    """Three tasks in two lanes, one trace per person."""
    import pandas as pd
    import plotly.express as px

    import maidr

    plan = pd.DataFrame(
        {
            "start": pd.to_datetime(["2024-01-01", "2024-01-05", "2024-01-03"]),
            "end": pd.to_datetime(["2024-01-04", "2024-01-09", "2024-01-06"]),
            "task": ["Design", "Build", "Design"],
            "who": ["Ann", "Bo", "Bo"],
        }
    )
    fig = px.timeline(plan, x_start="start", x_end="end", y="task", color="who")
    if reversed_axis:
        fig.update_yaxes(autorange="reversed")
    path = tmp_path / "timeline.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    return path


def _open(browser, chart: Path, zone: str | None = None):
    page = browser.new_page(timezone_id=zone) if zone else browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.route(
        re.compile(r"^https://cdn\.plot\.ly/"),
        lambda route: route.fulfill(
            path=str(_PLOTLY_JS), content_type="application/javascript"
        ),
    )
    page.goto(chart.as_uri(), wait_until="load")
    page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
    page.wait_for_selector("svg[maidr]", state="attached", timeout=_PARSE_TIMEOUT_MS)
    page.wait_for_timeout(500)
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    return page, errors


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def test_a_timeline_is_walked_task_by_task(browser, tmp_path):
    page, errors = _open(browser, _plan(tmp_path))
    try:
        spoken = _step(page, "ArrowRight")
        assert "Design, Ann" in spoken, spoken
        assert "2024-01-01 through 2024-01-04" in spoken, spoken
        assert "3 days" in spoken, spoken
        assert page.evaluate(_OUTLINED_BAR) == "1.1"

        # The next task in the lane is the next to start, from the other trace.
        spoken = _step(page, "ArrowRight")
        assert "Design, Bo" in spoken, spoken
        assert "2024-01-03 through 2024-01-06" in spoken, spoken
        assert page.evaluate(_OUTLINED_BAR) == "2.2"
        assert "No more data" in _step(page, "ArrowRight")

        # Build is drawn above Design: plotly lays a y axis out from the foot.
        spoken = _step(page, "ArrowUp")
        assert "Build, Bo" in spoken and "4 days" in spoken, spoken
        assert page.evaluate(_OUTLINED_BAR) == "2.1"
        assert "No more data" in _step(page, "ArrowUp")
        assert not errors, errors
    finally:
        page.close()


def test_a_reversed_axis_is_walked_the_way_it_is_drawn(browser, tmp_path):
    # `autorange="reversed"` is how a schedule is usually put first task at
    # the top. Design is then drawn above Build, and Down reaches Build.
    page, errors = _open(browser, _plan(tmp_path, reversed_axis=True))
    try:
        assert "Design, Ann" in _step(page, "ArrowRight")
        assert "No more data" in _step(page, "ArrowUp")
        spoken = _step(page, "ArrowDown")
        assert "Build, Bo" in spoken, spoken
        assert page.evaluate(_OUTLINED_BAR) == "2.1"
        assert not errors, errors
    finally:
        page.close()


@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Seoul"])
def test_a_start_that_names_a_zone_is_announced_where_it_is_drawn(
    browser, tmp_path, zone
):
    # Plotly.js drops a date's zone and draws the time written in it. The
    # string's task was read as a bar of 10,800,000, and the datetime's was
    # announced six hours from its bar. Both are announced with the dates
    # plotly's own axis puts at the two ends of the bar, in either zone.
    page, errors = _open(browser, _zoned(tmp_path), zone)
    try:
        call, review = page.evaluate(_DRAWN_SPANS)
        assert call == "2024-01-02 09:00 through 2024-01-02 12:00"
        assert review == "2024-01-02 14:00 through 2024-01-02 18:00"

        spoken = _step(page, "ArrowRight")
        assert "Call" in spoken and call in spoken, spoken
        assert "3 hours" in spoken, spoken
        assert page.evaluate(_OUTLINED_BAR) == "1.1"

        spoken = _step(page, "ArrowUp")
        assert "Review" in spoken and review in spoken, spoken
        assert "4 hours" in spoken, spoken
        assert page.evaluate(_OUTLINED_BAR) == "2.1"
        assert not errors, errors
    finally:
        page.close()
