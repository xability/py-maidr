"""A histogram over dates is binned where plotly.js bins it.

``maidr/plotly/date_bins.py`` ports plotly.js's date binning. Each case here
is drawn by the plotly.js the installed ``plotly`` package ships, and its
bins -- ``gd.calcdata``, the centre and count of every bar with a count --
are held to the layer the reader emits for the same figure: the same bars,
at the same instants, with the same counts. Plotly.js places a date at its
wall-clock time whatever zone the page is read in, so the cases run in two
zones on either side of Greenwich.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

import plotly.graph_objects as go  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

_EPOCH = np.datetime64("1970-01-01T00:00:00.000")
_START = np.datetime64("2024-01-01T00:00:00.000")
_SEC, _MIN, _HOUR, _DAY = 1e3, 6e4, 3.6e6, 8.64e7

#: Each figure's bars as plotly.js computed them: "centre=count" per bar,
#: the centre as an ISO instant to the millisecond.
_DRAWN = """async (traces) => {
  const gd = document.getElementById("g");
  const iso = (ms) => new Date(ms).toISOString().slice(0, 23);
  const out = [];
  for (const trace of traces) {
    await Plotly.newPlot(gd, [trace], {});
    out.push(gd.calcdata[0].filter((d) => d.s).map((d) => `${iso(d.p)}=${d.s}`));
  }
  return out;
}"""


def _iso(offsets_ms) -> list[str]:
    """Instants after 2024-01-01, as the ISO strings a date column becomes."""
    return [str(_START + np.timedelta64(int(round(ms)), "ms")) for ms in offsets_ms]


def _month_starts(rng, months: int, count: int) -> list[str]:
    firsts = np.datetime64("2015-01", "M") + rng.integers(0, months, size=count)
    return [f"{month}-01" for month in firsts.astype(str)]


def _cases() -> dict[str, dict]:
    """Histogram traces over spans and spacings plotly bins differently."""
    rng = np.random.default_rng(7)
    cases: dict[str, dict] = {}

    def add(name: str, x: list, **spec) -> None:
        cases[name] = {"type": "histogram", "x": x, **spec}

    add("six days", _iso(np.arange(6) * _DAY))
    add("days over a month", _iso(rng.integers(0, 30, 40) * _DAY))
    add("days over three years", _iso(rng.integers(0, 1100, 200) * _DAY))
    add("hours over two days", _iso(9 * _HOUR + rng.integers(0, 48, 60) * _HOUR))
    add("minutes over an hour", _iso(rng.integers(0, 60, 60) * _MIN))
    add("seconds over 90 s", _iso(rng.integers(0, 90, 60) * _SEC))
    add("instants over 10 s", _iso(np.floor(rng.random(50) * 10 * _SEC)))
    add("instants over 7 h", _iso(np.floor(rng.random(300) * 7 * _HOUR)))
    add("instants over 45 d", _iso(np.floor(rng.random(300) * 45 * _DAY)))
    add("instants over 30 y", _iso(np.floor(rng.random(300) * 30 * 365 * _DAY)))
    add("month starts", _month_starts(rng, 30, 80))
    add("year starts", [f"{2000 + year}-01-01" for year in rng.integers(0, 20, 40)])
    add("end of day stamps", _iso(rng.integers(1, 200, 120) * _DAY - 1))
    add("noon readings", _iso(rng.integers(0, 80, 90) * _DAY + 12 * _HOUR))
    add("one date", _iso([5 * _DAY]))
    add("one date with a hint", _iso([0, 0, 0]), nbinsx=5)
    add("blanks", _iso([0, _DAY, 4 * _DAY]) + [None, ""])
    daily = _iso(rng.integers(0, 120, 200) * _DAY)
    add("a hint of 5", daily, nbinsx=5)
    add("a hint of 50", daily, nbinsx=50)
    add("a week", daily, xbins={"size": 7 * _DAY})
    add("a month", daily, xbins={"size": "M1"})
    add("a quarter", daily, xbins={"size": "M3"})
    add("a start", daily, xbins={"start": "2023-12-25"})
    add("a start and an end", daily, xbins={"start": "2024-01-08", "end": "2024-03-01"})
    add("a start that names a zone", daily, xbins={"start": "2023-12-31T06:00+02:00"})
    add(
        "zones in the sample",
        ["2024-01-01T09:00:00Z", "2024-01-01T09:20:00+05:00", "2024-01-01 10:10"],
    )
    return cases


def _emitted(trace: dict) -> list[str]:
    """The reader's bars for *trace*, as "centre=count"."""
    grid = PlotlyMaidr(go.Figure(trace))._flatten_maidr()["subplots"]
    (layer,) = grid[0][0]["layers"]
    return [
        # `new Date` drops the fraction of a millisecond, as `floor` does.
        f"{str(_EPOCH + np.timedelta64(math.floor(point['x']), 'ms'))}={point['y']}"
        for point in layer["data"]
        if point["y"]
    ]


@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Seoul"])
def test_the_bins_are_the_ones_plotly_draws(browser, zone):
    cases = _cases()
    page = browser.new_page(timezone_id=zone)
    try:
        page.set_content('<div id="g" style="width:700px;height:400px"></div>')
        page.add_script_tag(path=str(_PLOTLY_JS))
        drawn = page.evaluate(_DRAWN, json.loads(json.dumps(list(cases.values()))))
    finally:
        page.close()

    differ = {
        name: {"plotly": theirs, "maidr": _emitted(trace)}
        for (name, trace), theirs in zip(cases.items(), drawn)
        if _emitted(trace) != theirs
    }
    assert not differ, json.dumps(differ, indent=1)


#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: The date plotly's own x axis puts at the left and right of each bar,
#: to the minute.
_DRAWN_BINS = """() => {
  const gd = document.querySelector(".js-plotly-plot");
  const axis = gd._fullLayout.xaxis;
  const origin = gd.querySelector(".nsewdrag").getBoundingClientRect().left;
  const at = (px) => new Date(Math.round(axis.p2c(px - origin) / 6e4) * 6e4)
    .toISOString().slice(0, 16).replace("T", " ");
  return [...gd.querySelectorAll(".barlayer .point > path")]
    .map((bar) => bar.getBoundingClientRect())
    .map((box) => `${at(box.left)} to ${at(box.right)}`);
}"""


#: True once the text the core announces names a bin and is not *before*.
_NEW_BIN = """([selector, before]) => {
  const text = document.querySelector(selector)?.innerText || "";
  return text.includes("count is") && text !== before;
}"""


def _announced(page, key: str, before: list[str]) -> str:
    """Press *key* and return the next bin announced after *before*.

    The core writes the intro on focus and each reading a moment after the
    key, so the text is waited for rather than read after a fixed pause.
    """
    page.keyboard.press(key)
    page.wait_for_function(
        _NEW_BIN, arg=[_TEXT, before[0] if before else ""], timeout=5_000
    )
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText")


@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Seoul"])
def test_a_bin_is_announced_from_where_it_is_drawn_to_where_it_ends(
    browser, tmp_path, zone
):
    # Readings over three hours, binned an hour at a time from half past.
    # The bins used to form no layer. Each is announced by the times its
    # bar starts and ends on plotly's axis, in either zone.
    import pandas as pd
    import plotly.express as px

    import maidr

    when = pd.to_datetime(
        ["2024-01-01 08:00", "2024-01-01 08:10", "2024-01-01 09:05"]
        + ["2024-01-01 09:20", "2024-01-01 10:00", "2024-01-01 10:15"]
    )
    path = tmp_path / "hours.html"
    fig = px.histogram(pd.DataFrame({"when": when}), x="when")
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
    try:
        page.goto(path.as_uri(), wait_until="load", timeout=60_000)
        page.wait_for_function("() => window.maidrLive !== undefined", timeout=30_000)
        page.wait_for_selector("svg[maidr]", state="attached", timeout=30_000)
        page.wait_for_timeout(500)
        assert page.evaluate(_DRAWN_BINS) == [
            "2024-01-01 07:30 to 2024-01-01 08:30",
            "2024-01-01 08:30 to 2024-01-01 09:30",
            "2024-01-01 09:30 to 2024-01-01 10:30",
        ]
        page.keyboard.press("Tab")
        # The intro, written on focus, before any key is pressed.
        page.wait_for_function(
            f"(document.querySelector('{_TEXT}')?.innerText || '').length > 0",
            timeout=5_000,
        )
        spoken = []
        for _ in range(3):
            spoken.append(_announced(page, "ArrowRight", spoken[-1:]))
        assert spoken == [
            "when is 1/1/2024, 7:30 AM through 1/1/2024, 8:30 AM, count is 2",
            "when is 1/1/2024, 8:30 AM through 1/1/2024, 9:30 AM, count is 2",
            "when is 1/1/2024, 9:30 AM through 1/1/2024, 10:30 AM, count is 2",
        ], spoken
        assert not errors, errors
    finally:
        page.close()
