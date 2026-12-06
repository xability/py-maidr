"""A plotly violin's density curve is marked on the outline plotly drew.

maidr.js marks the point being read on a ``violin_kde`` layer with a circle
at the point's ``svg_x``/``svg_y``. py-maidr wrote neither, since plotly lays
the chart out in the browser, so every point of the curve was read and none
was marked, and maidr.js warned on every plotly violin page that the layer's
selectors resolved to no element it could highlight (#999). The init script
now writes them from the drawn chart before attaching the payload.

These drive the shipped bundle over a saved page, step along the curve and
across the violins, and hold each marker to the outline plotly drew for the
violin announced, at the value announced.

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

#: The one visible marker's centre on screen, the screen distance from it to
#: the nearest of the outlines plotly drew for the violins named *label*
#: (each sampled every quarter pixel along its length), and the value the
#: value axis holds at the marker.
_MARKER = """(label) => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const shown = [...svg.querySelectorAll("[data-maidr-owned]")].filter(
    (e) => e.getAttribute("visibility") !== "hidden"
      && getComputedStyle(e).visibility !== "hidden");
  if (shown.length !== 1) return {shown: shown.length};
  const box = shown[0].getBoundingClientRect();
  const x = box.x + box.width / 2, y = box.y + box.height / 2;
  const layer = JSON.parse(svg.getAttribute("maidr")).subplots[0][0].layers
    .find((one) => one.type === "violin_kde");
  let distance = Infinity;
  layer.selectors.forEach((selector, i) => {
    if (layer.data[i][0].x !== label) return;
    const path = svg.querySelector(selector);
    const ctm = path.getScreenCTM();
    const length = path.getTotalLength();
    for (let s = 0; s <= length; s += 0.25) {
      const p = path.getPointAtLength(s).matrixTransform(ctm);
      distance = Math.min(distance, Math.hypot(p.x - x, p.y - y));
    }
  });
  const trace = gd._fullData[0];
  const flat = trace.orientation === "h";
  const axis = gd._fullLayout[flat ? "xaxis" : "yaxis"];
  const rect = svg.getBoundingClientRect();
  const pixel = (flat ? x - rect.x : y - rect.y) - axis._offset;
  return {shown: 1, x, y, distance, value: axis.p2c(pixel)};
}"""

#: What a page warned on the console about a layer's selectors.
_SELECTOR_WARNING = "resolved to no element this layer can highlight"


def _violins(kind: str):
    import numpy as np
    import pandas as pd
    import plotly.express as px
    import plotly.graph_objects as go

    rng = np.random.default_rng(3)
    frame = pd.DataFrame(
        {
            "group": np.repeat(["a", "b", "c"], 30),
            "value": rng.normal(0, 1, 90) + np.repeat([0, 2, 4], 30),
        }
    )
    if kind == "upright":
        return px.violin(frame, x="group", y="value")
    if kind == "on its side":
        return go.Figure(
            [
                go.Violin(x=rng.normal(i, 1, 30), name=f"t{i}", orientation="h")
                for i in range(3)
            ]
        )
    if kind == "halves":
        return go.Figure(
            [
                go.Violin(x=frame.group, y=frame.value, side="negative", name="l"),
                go.Violin(x=frame.group, y=frame.value + 1, side="positive", name="r"),
            ]
        ).update_layout(violinmode="overlay")
    if kind == "dates":
        when = pd.to_datetime(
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
        return go.Figure(go.Violin(y=when, name="when"))
    if kind == "own bandwidth":
        return go.Figure(go.Violin(y=frame.value, name="bw", bandwidth=0.2))
    raise AssertionError(kind)


def _open(browser, tmp_path: Path, kind: str, timezone: str = "America/Chicago"):
    import maidr

    chart = tmp_path / "violin.html"
    maidr.save_html(_violins(kind), file=str(chart), use_cdn=False)
    context = browser.new_context(timezone_id=timezone)
    page = context.new_page()
    errors: list[str] = []
    warnings: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.on(
        "console",
        lambda m: warnings.append(m.text) if m.type == "warning" else None,
    )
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
    return context, page, errors, warnings


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(300)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def _onto_the_curve(page) -> str:
    _step(page, "ArrowRight")
    spoken = _step(page, "PageUp")
    assert "density is" in spoken, spoken
    return spoken


def _label(spoken: str) -> str:
    found = re.search(r"(?:group|X|Y) is (\w+),", spoken)
    assert found, spoken
    return found.group(1)


def _value(spoken: str) -> float:
    found = re.search(r"(?:value|X|Y) is (-?[\d.]+), density", spoken)
    assert found, spoken
    return float(found.group(1))


@pytest.mark.parametrize("kind", ["upright", "on its side", "halves"])
def test_each_point_is_marked_on_its_own_violin(browser, tmp_path, kind):
    context, page, errors, warnings = _open(browser, tmp_path, kind)
    # Along the curve is Up for an upright violin and Right for one on its
    # side; across the violins the other.
    along, across = (
        ("ArrowRight", "ArrowUp")
        if kind == "on its side"
        else ("ArrowUp", "ArrowRight")
    )
    try:
        spoken = _onto_the_curve(page)
        labels = set()
        for key in [None] + [along] * 4 + [across] + [along] * 3 + [across]:
            if key is not None:
                spoken = _step(page, key)
            marker = page.evaluate(_MARKER, _label(spoken))
            assert marker["shown"] == 1, (spoken, marker)
            assert marker["distance"] <= 1, (spoken, marker)
            # The announcement rounds to three significant figures.
            assert marker["value"] == pytest.approx(_value(spoken), abs=0.006), (
                spoken,
                marker,
            )
            labels.add(_label(spoken))
        assert len(labels) == 3, labels
        assert not [w for w in warnings if _SELECTOR_WARNING in w], warnings
        assert not errors, errors
    finally:
        context.close()


@pytest.mark.parametrize("timezone", ["America/Chicago", "Asia/Seoul"])
def test_a_violin_over_dates_is_marked_where_it_is_drawn(browser, tmp_path, timezone):
    context, page, errors, warnings = _open(browser, tmp_path, "dates", timezone)
    try:
        spoken = _onto_the_curve(page)
        heights = []
        for _ in range(5):
            marker = page.evaluate(_MARKER, "when")
            assert marker["shown"] == 1, (spoken, marker)
            assert marker["distance"] <= 1, (spoken, marker)
            heights.append(marker["y"])
            spoken = _step(page, "ArrowUp")
        # Up the curve is up the page, a step at a time.
        assert heights == sorted(heights, reverse=True), heights
        assert len(set(heights)) == len(heights), heights
        assert not [w for w in warnings if _SELECTOR_WARNING in w], warnings
        assert not errors, errors
    finally:
        context.close()


def test_a_curve_plotly_did_not_draw_is_not_marked(browser, tmp_path):
    """A wrong mark is worse than none.

    The reader does not follow a trace's own ``bandwidth``, so the curve it
    reads is not the one plotly drew: it has other points at other values.
    Marked anyway, a point would sit where some other value is drawn. So the
    page marks none of it, and says so once.
    """
    context, page, errors, warnings = _open(browser, tmp_path, "own bandwidth")
    try:
        spoken = _onto_the_curve(page)
        assert page.evaluate(_MARKER, "bw")["shown"] == 0, spoken
        assert [w for w in warnings if "does not match the one plotly drew" in w]
        assert not errors, errors
    finally:
        context.close()


#: The placing step run on a stand-in for a drawn violin: one path with the
#: density plotly binds to it, in a group bound to its trace, and axes whose
#: value axis places the value given at no finite pixel. Answers what each
#: point was given and what the page warned.
_PLACE_ON_STAND_IN = """([script, unplaced]) => {
  eval(script + "; window.maidrPlaceViolins = maidrPlaceViolins;");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const group = document.createElementNS(ns, "g");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("class", "violin");
  group.appendChild(path);
  svg.appendChild(group);
  document.body.appendChild(svg);
  const values = [1, 2, 3, 4];
  path.__data__ = {
    pos: 0, posDensityScale: 2,
    density: values.map((t) => ({t, v: 0.1})),
  };
  group.__data__ = [{
    trace: {xaxis: "x", yaxis: "y", side: "both"},
    t: {posLetter: "x", valLetter: "y", bPos: 0, bdPos: 1},
  }];
  const linear = {c2l: (v) => v, l2p: (v) => 100 * v};
  const value = {
    c2l: (v) => v,
    l2p: (v) => (v === unplaced ? NaN : 100 * v),
  };
  const gd = {_fullLayout: {_plots: {xy: {xaxis: linear, yaxis: value}}}};
  const curve = values.map((y) => ({x: "a", y, density: 0.1}));
  const schema = {subplots: [[{layers: [{
    type: "violin_kde", selectors: ["g > path.violin"], data: [curve],
  }]}]]};
  const warned = [];
  const warn = console.warn;
  console.warn = (text) => warned.push(text);
  try {
    window.maidrPlaceViolins(svg, schema, gd);
  } finally {
    console.warn = warn;
  }
  return {placed: curve.map((point) => "svg_x" in point), warned};
}"""


@pytest.mark.parametrize("unplaced", [None, 3], ids=["all placed", "one unplaced"])
def test_a_curve_with_a_point_the_axes_cannot_place_is_not_marked(browser, unplaced):
    """A curve marked at some of its points and not at others is not marked.

    The points of one curve are placed together or not at all: where an axis
    gives one of them no finite pixel, none of the curve is placed, and the
    page warns once, as for a curve plotly did not draw.
    """
    from maidr.plotly.violin import PLACE_VIOLINS_JS

    page = browser.new_page()
    try:
        result = page.evaluate(_PLACE_ON_STAND_IN, [PLACE_VIOLINS_JS, unplaced])
    finally:
        page.close()

    if unplaced is None:
        assert result == {"placed": [True] * 4, "warned": []}
    else:
        assert result["placed"] == [False] * 4
        assert len(result["warned"]) == 1
        assert "does not match the one plotly drew" in result["warned"][0]
