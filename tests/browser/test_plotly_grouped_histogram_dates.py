"""Stacked and grouped histograms over dates, and histogram2d over dates,
are read as plotly.js bins them (#1000).

Each figure is drawn by the plotly.js the installed ``plotly`` package ships,
in two zones on either side of Greenwich, and what the reader emits is held
to plotly's own ``gd.calcdata``: for a stack or group, each trace's bin
centres and heights; for a ``histogram2d``, every cell of its grid and the
edges each axis's bins are named by. One of each is then walked with the
keyboard. Its bins are worded by maidr.js from the edges py-maidr gives it
(#1040), each edge in the axis's date format, read in UTC: the wall-clock
time plotly draws, the day alone where every edge is a midnight.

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
import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

import maidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

ZONES = ["America/Chicago", "Asia/Seoul"]

#: Each trace's bins as plotly drew them, ``{name: [[centre, height]]}``,
#: and the layer's series in the same form.
_GROUP = """() => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const layer = JSON.parse(svg.getAttribute("maidr")).subplots[0][0].layers[0];
  const across = layer.orientation === "horz";
  const drawn = {}, read = {};
  gd._fullData.forEach((trace, i) => {
    drawn[trace.name] = gd.calcdata[i].filter((d) => d.p !== undefined && d.s > 0)
      .map((d) => [d.p, d.s]);
  });
  // A bar names its bin as `low through high`, ISO dates here (#1007); its
  // centre is the middle of the two, as plotly's `p` is.
  const instant = (text) => Date.parse(text.replace(" ", "T") + (text.length > 10 ? "Z" : ""));
  const centre = (label) => {
    const [low, high] = label.split(" through ").map(instant);
    return (low + high) / 2;
  };
  for (const series of layer.data) {
    if (!series.length) continue;
    read[series[0].z] = series.filter((p) => (across ? p.x : p.y) > 0)
      .map((p) => across ? [centre(p.y), p.x] : [centre(p.x), p.y]);
  }
  return {drawn, read};
}"""

#: A histogram2d's cells as plotly drew them, bottom row first, its bin
#: edges per axis, and the layer's grid and bin names.
_GRID = """() => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const layer = JSON.parse(svg.getAttribute("maidr")).subplots[0][0].layers[0];
  const cd = gd.calcdata[0][0];
  const edges = (letter) => {
    const axis = gd._fullLayout[letter + "axis"];
    const bins = gd._fullData[0][letter + "bins"];
    const start = axis.r2c(bins.start), end = axis.r2c(bins.end);
    const iso = (v) => axis.type === "date"
      ? new Date(v).toISOString().slice(0, 16).replace("T", " ") : v;
    const count = letter === "x" ? cd.z[0].length : cd.z.length;
    return {first: iso(start), last: iso(end), count};
  };
  return {
    drawn: cd.z.map((row) => row.map((v) => (Number.isNaN(v) ? null : v))),
    read: [...layer.data.points].reverse(),
    x: edges("x"), y: edges("y"),
    xNames: layer.data.x, yNames: [...layer.data.y].reverse(),
  };
}"""


def _when(rng, count: int, start: str, hours: float) -> pd.DatetimeIndex:
    offsets = pd.to_timedelta(rng.uniform(0, hours, count), unit="h")
    return pd.Timestamp(start) + offsets


def _groups() -> dict[str, go.Figure]:
    rng = np.random.default_rng(9)
    hourly = pd.DataFrame(
        {
            "when": _when(rng, 120, "2024-01-01 08:00", 10),
            "who": rng.choice(["a", "b"], 120),
        }
    )
    days = pd.Timestamp("2023-01-01") + pd.to_timedelta(
        rng.integers(0, 700, 200), unit="D"
    )
    same = {"start": "2024-01-01", "end": "2024-01-02 06:00", "size": 10_800_000}
    early, late = _when(rng, 40, "2024-01-01", 30), _when(rng, 40, "2024-01-01", 30)

    def two(a, b, barmode, **layout):
        return go.Figure([a, b]).update_layout(barmode=barmode, **layout)

    return {
        "stack": px.histogram(hourly, x="when", color="who", barmode="stack"),
        "group": px.histogram(hourly, x="when", color="who", barmode="group"),
        "on its side": px.histogram(hourly, y="when", color="who", barmode="stack"),
        "months": two(
            go.Histogram(x=days[:100], name="a"),
            go.Histogram(x=days[100:], name="b"),
            "stack",
        ),
        "a size of months": two(
            go.Histogram(x=days[:100], name="a", xbins={"size": "M3"}),
            go.Histogram(x=days[100:], name="b"),
            "group",
        ),
        "nbins": two(
            go.Histogram(x=early, name="a", nbinsx=6),
            go.Histogram(x=late, name="b"),
            "stack",
        ),
        "strings and blanks": two(
            go.Histogram(
                x=["2024-03-01", "2024-03-15", "2024-04-02", None, "2024-04-20"],
                name="a",
            ),
            go.Histogram(x=["2024-06-30", "2024-07-01", "n/a", "2024-05-05"], name="b"),
            "stack",
        ),
        "the same bins": two(
            go.Histogram(x=early, name="a", xbins=same),
            go.Histogram(x=late, name="b", xbins=same),
            "stack",
        ),
        "sum": two(
            go.Histogram(x=early, y=rng.uniform(0, 5, 40), histfunc="sum", name="a"),
            go.Histogram(x=late, y=rng.uniform(0, 5, 40), histfunc="sum", name="b"),
            "stack",
        ),
        "probability": two(
            go.Histogram(x=early, name="a", histnorm="probability"),
            go.Histogram(x=late, name="b", histnorm="probability"),
            "group",
        ),
    }


def _grids() -> dict[str, go.Figure]:
    rng = np.random.default_rng(5)
    when = _when(rng, 150, "2024-01-01 08:00", 10)
    days = pd.Timestamp("2024-01-01") + pd.to_timedelta(
        rng.integers(0, 60, 150), unit="D"
    )
    value = rng.normal(0, 1, 150)
    return {
        "x": go.Figure(go.Histogram2d(x=when, y=value)),
        "y": go.Figure(go.Histogram2d(x=value, y=when)),
        "both": go.Figure(go.Histogram2d(x=when, y=days)),
        "months": go.Figure(go.Histogram2d(x=days, y=value, xbins={"size": "M1"})),
        "avg": go.Figure(
            go.Histogram2d(x=when, y=value, z=rng.uniform(0, 9, 150), histfunc="avg")
        ),
        "density": go.Figure(go.Histogram2d(x=when, y=value, histnorm="density")),
    }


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


def _walk(page, keys: list[str]) -> list[str]:
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    spoken = []
    for key in keys:
        page.keyboard.press(key)
        page.wait_for_timeout(300)
        spoken.append(page.evaluate(f"document.querySelector('{_TEXT}')?.innerText"))
    return spoken


@pytest.mark.parametrize("zone", ZONES)
def test_a_group_over_dates_has_plotly_s_bins(browser, tmp_path, zone):
    for name, fig in _groups().items():
        page, errors = _open(browser, fig, tmp_path, zone)
        try:
            found = page.evaluate(_GROUP)
            assert set(found["read"]) == set(found["drawn"]), name
            for trace, drawn in found["drawn"].items():
                read = found["read"][trace]
                assert [p for p, _ in read] == pytest.approx(
                    [p for p, _ in drawn], abs=0.5
                ), (name, trace)
                assert [s for _, s in read] == pytest.approx(
                    [s for _, s in drawn], rel=1e-9
                ), (name, trace)
            assert not errors, (name, errors)
        finally:
            page.close()


@pytest.mark.parametrize("zone", ZONES)
def test_a_histogram2d_over_dates_has_plotly_s_grid(browser, tmp_path, zone):
    for name, fig in _grids().items():
        page, errors = _open(browser, fig, tmp_path, zone)
        try:
            found = page.evaluate(_GRID)
            assert len(found["read"]) == len(found["drawn"]), name
            for read, drawn in zip(found["read"], found["drawn"]):
                assert read == pytest.approx(drawn, rel=1e-9), name
            for letter, names in (("x", found["xNames"]), ("y", found["yNames"])):
                edges = found[letter]
                assert len(names) == edges["count"], (name, letter)
                if isinstance(edges["first"], str):
                    first = edges["first"].removesuffix(" 00:00")
                    last = edges["last"].removesuffix(" 00:00")
                    assert names[0].startswith(first + " through "), (name, names[0])
                    assert names[-1].endswith(" through " + last), (name, names[-1])
            assert not errors, (name, errors)
        finally:
            page.close()


@pytest.mark.parametrize("zone", ZONES)
def test_a_stack_over_dates_is_announced(browser, tmp_path, zone):
    # Both traces hold the same four bins: maidr.js moves between the series
    # of a stack by position in each, so traces with bins of their own would
    # not be read across at one date.
    a = ["2024-01-01 08:10", "2024-01-01 08:40", "2024-01-01 09:20", "2024-01-01 11:05"]
    b = [
        "2024-01-01 08:20",
        "2024-01-01 09:50",
        "2024-01-01 10:15",
        "2024-01-01 10:45",
        "2024-01-01 11:30",
    ]
    fig = go.Figure(
        [go.Histogram(x=a, name="a"), go.Histogram(x=b, name="b")]
    ).update_layout(barmode="stack")
    page, errors = _open(browser, fig, tmp_path, zone)
    try:
        assert _walk(page, ["ArrowRight", "ArrowRight", "ArrowUp"]) == [
            "X is 1/1/2024, 8:00 AM through 1/1/2024, 9:00 AM, Y is 2, Series is a",
            "X is 1/1/2024, 9:00 AM through 1/1/2024, 10:00 AM, Y is 1, Series is a",
            "X is 1/1/2024, 9:00 AM through 1/1/2024, 10:00 AM, Y is 1, Series is b",
        ]
        assert not errors, errors
    finally:
        page.close()


@pytest.mark.parametrize("zone", ZONES)
def test_a_histogram2d_over_dates_is_announced(browser, tmp_path, zone):
    x = ["2024-01-01", "2024-01-02", "2024-01-02", "2024-01-05", "2024-01-06"]
    fig = go.Figure(go.Histogram2d(x=[*x, "2024-01-09"], y=[1, 2, 2, 3, 1, 2]))
    page, errors = _open(browser, fig, tmp_path, zone)
    try:
        assert _walk(page, ["ArrowRight", "ArrowRight"]) == [
            "X is 12/31/2023 through 1/7/2024, Y is 0.5 through 1.5, Count is 2",
            "X is 1/7/2024 through 1/14/2024, Y is 0.5 through 1.5, Count is 0",
        ]
        assert not errors, errors
    finally:
        page.close()
