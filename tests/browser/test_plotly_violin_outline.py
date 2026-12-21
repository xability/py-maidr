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
  if (!shown.length) return {shown: 0};
  const centres = shown.map((e) => {
    const box = e.getBoundingClientRect();
    return [box.x + box.width / 2, box.y + box.height / 2];
  });
  const layer = JSON.parse(svg.getAttribute("maidr")).subplots[0][0].layers
    .find((one) => one.type === "violin_kde");
  const outline = [];
  layer.selectors.forEach((selector, i) => {
    if (layer.data[i][0].x !== label) return;
    const path = svg.querySelector(selector);
    const ctm = path.getScreenCTM();
    const length = path.getTotalLength();
    for (let s = 0; s <= length; s += 0.25) {
      outline.push(path.getPointAtLength(s).matrixTransform(ctm));
    }
  });
  const off = ([x, y]) => Math.min(...outline.map((p) => Math.hypot(p.x - x, p.y - y)));
  const trace = gd._fullData[0];
  const flat = trace.orientation === "h";
  const axis = gd._fullLayout[flat ? "xaxis" : "yaxis"];
  const rect = svg.getBoundingClientRect();
  const [x, y] = centres[0];
  const pixel = (flat ? x - rect.x : y - rect.y) - axis._offset;
  // Two markers stand for one value on both edges: level with each other
  // across the value axis, apart along the other.
  const level = centres.every(([cx, cy]) => Math.abs((flat ? cx : cy) - (flat ? x : y)) < 0.5);
  const apart = new Set(centres.map(([cx, cy]) => Math.round(flat ? cy : cx))).size;
  return {
    shown: shown.length, x, y, level, apart,
    distance: Math.max(...centres.map(off)),
    value: axis.p2c(pixel),
  };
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
    # A trace's own bandwidth and span (#1035): read as plotly reads them,
    # the curve is the one plotly drew, and is marked.
    if kind == "own bandwidth":
        return go.Figure(go.Violin(y=frame.value, name="bw", bandwidth=0.2))
    if kind == "hard span":
        return go.Figure(go.Violin(y=frame.value, name="bw", spanmode="hard"))
    if kind == "manual span":
        return go.Figure(go.Violin(y=frame.value, name="bw", span=[-1, 3.5]))
    if kind == "dates with a bandwidth":
        when = pd.Timestamp("2024-01-01") + pd.to_timedelta(
            rng.uniform(0, 72, 40), unit="h"
        )
        return go.Figure(
            go.Violin(
                y=when,
                name="bw",
                bandwidth=6 * 3_600_000,
                span=["2024-01-01", "2024-01-04 12:00"],
            )
        )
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
        spread = set()
        for key in [None] + [along] * 4 + [across] + [along] * 3 + [across]:
            if key is not None:
                spoken = _step(page, key)
            marker = page.evaluate(_MARKER, _label(spoken))
            # Both edges of a two-sided violin, the one edge of a half.
            edges = 1 if kind == "halves" else 2
            assert marker["shown"] == edges, (spoken, marker)
            assert marker["level"], (spoken, marker)
            # Apart, where the violin has width there to be apart by.
            spread.add(marker["apart"])
            assert marker["distance"] <= 1, (spoken, marker)
            # The announcement rounds to three significant figures.
            assert marker["value"] == pytest.approx(_value(spoken), abs=0.006), (
                spoken,
                marker,
            )
            labels.add(_label(spoken))
        assert len(labels) == 3, labels
        assert max(spread) == (1 if kind == "halves" else 2), spread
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
            assert marker["shown"] == 2, (spoken, marker)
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


@pytest.mark.parametrize("kind", ["upright", "on its side", "halves"])
def test_the_marks_follow_the_outline_when_plotly_draws_again(browser, tmp_path, kind):
    """A resize redraws a responsive figure; the marks move with it.

    Measured before this was handled: after the page narrowed from 1200 to
    700 pixels, the mark stood 170 pixels off the outline. The marks of the
    point being read move when plotly draws again, and every later step is
    marked on the new outline.
    """
    context, page, errors, warnings = _open(browser, tmp_path, kind)
    along = "ArrowRight" if kind == "on its side" else "ArrowUp"
    edges = 1 if kind == "halves" else 2
    try:
        spoken = _onto_the_curve(page)
        page.set_viewport_size({"width": 700, "height": 600})
        page.wait_for_timeout(1500)
        for key in [None, along, along]:
            if key is not None:
                spoken = _step(page, key)
            marker = page.evaluate(_MARKER, _label(spoken))
            assert marker["shown"] == edges, (spoken, marker)
            assert marker["distance"] <= 1, (spoken, marker)
        assert not [w for w in warnings if "maidr:" in w], warnings
        assert not errors, errors
    finally:
        context.close()


@pytest.mark.parametrize(
    "kind", ["own bandwidth", "hard span", "manual span", "dates with a bandwidth"]
)
def test_a_violin_s_own_bandwidth_and_span_are_marked(browser, tmp_path, kind):
    """The curve plotly draws for a trace's own bandwidth and span (#1035).

    The reader computed the density by plotly's default rules whatever the
    trace said, so the curve it read had other points at other values than
    the one drawn, and the page left it unmarked. Each step along it must be
    marked on the drawn outline, with no warning.
    """
    context, page, errors, warnings = _open(browser, tmp_path, kind)
    try:
        spoken = _onto_the_curve(page)
        for _ in range(6):
            marker = page.evaluate(_MARKER, "bw")
            # Both edges of a two-sided violin.
            assert marker["shown"] == 2, (spoken, marker)
            assert marker["distance"] <= 1, (spoken, marker)
            spoken = _step(page, "ArrowUp")
        assert not [w for w in warnings if "does not match" in w], warnings
        assert not [w for w in warnings if _SELECTOR_WARNING in w], warnings
        assert not errors, errors
    finally:
        context.close()


#: The placing step run on a stand-in for a drawn violin: one path with the
#: density plotly binds to it, in a group bound to its trace, and axes whose
#: value axis places the value given at no finite pixel. Answers what each
#: point was given and what the page warned.
_PLACE_ON_STAND_IN = """([script, unplaced, shift]) => {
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
    trace: {xaxis: "x", yaxis: "y", side: "positive"},
    t: {posLetter: "x", valLetter: "y", bPos: 0, bdPos: 1},
  }];
  const linear = {c2l: (v) => v, l2p: (v) => 100 * v};
  const value = {
    c2l: (v) => v,
    l2p: (v) => (v === unplaced ? NaN : 100 * v),
  };
  const gd = {_fullLayout: {_plots: {xy: {xaxis: linear, yaxis: value}}}};
  const curve = values.map((y) => ({x: "a", y: y + shift, density: 0.1}));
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


@pytest.mark.parametrize(
    ("unplaced", "shift"),
    [(None, 0), (3, 0), (None, 0.25)],
    ids=["all placed", "one unplaced", "another curve"],
)
def test_a_curve_that_cannot_be_placed_whole_is_not_marked(browser, unplaced, shift):
    """A wrong mark is worse than none.

    The points of one curve are placed together or not at all. Where an
    axis gives one of them no finite pixel, or where the curve is not the
    one plotly bound to the path -- its values are other than the drawn
    density's -- none of it is placed, and the page warns once.
    """
    from maidr.plotly.violin import PLACE_VIOLINS_JS

    page = browser.new_page()
    try:
        result = page.evaluate(_PLACE_ON_STAND_IN, [PLACE_VIOLINS_JS, unplaced, shift])
    finally:
        page.close()

    if unplaced is None and not shift:
        assert result == {"placed": [True] * 4, "warned": []}
    else:
        assert result["placed"] == [False] * 4
        assert len(result["warned"]) == 1
        assert "does not match the one plotly drew" in result["warned"][0]


#: A stand-in violin placed, given maidr.js-style markers at its places, and
#: drawn again: with its axes doubled (``moved``), or with a density that is
#: no longer the curve's (``changed``). Answers where the markers are after
#: the redraw and what the page warned.
_REDRAW_STAND_IN = """([script, redraw]) => {
  eval(script + "; window.maidrPlaceViolins = maidrPlaceViolins;");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const group = document.createElementNS(ns, "g");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("class", "violin");
  group.appendChild(path);
  svg.appendChild(group);
  document.body.appendChild(svg);
  const values = [1, 2, 3];
  path.__data__ = {pos: 0, posDensityScale: 2,
    density: values.map((t) => ({t, v: 0.1}))};
  group.__data__ = [{trace: {xaxis: "x", yaxis: "y", side: "positive"},
    t: {posLetter: "x", valLetter: "y", bPos: 0, bdPos: 1}}];
  let factor = 100;
  const axis = {c2l: (v) => v, l2p: (v) => factor * v};
  const handlers = [];
  const gd = {_fullLayout: {_plots: {xy: {xaxis: axis, yaxis: axis}}}, on: (name, f) => handlers.push([name, f])};
  const curve = values.map((y) => ({x: "a", y, density: 0.1}));
  const schema = {subplots: [[{layers: [{type: "violin_kde",
    selectors: ["g > path.violin"], data: [curve]}]}]]};
  window.maidrPlaceViolins(svg, schema, gd);
  for (const point of curve) {
    const marker = document.createElementNS(ns, "circle");
    marker.setAttribute("cx", String(point.svg_x));
    marker.setAttribute("cy", String(point.svg_y));
    marker.setAttribute("data-maidr-owned", "");
    group.appendChild(marker);
  }
  if (redraw === "moved") factor = 200;
  else path.__data__ = {...path.__data__, density: [4, 5, 6].map((t) => ({t, v: 0.1}))};
  const warned = [];
  const warn = console.warn;
  console.warn = (text) => warned.push(text);
  try {
    handlers.filter(([name]) => name === "plotly_afterplot").forEach(([, f]) => f());
  } finally {
    console.warn = warn;
  }
  return {
    markers: [...svg.querySelectorAll("circle")].map((c) => [Number(c.getAttribute("cx")), Number(c.getAttribute("cy"))]),
    warned,
  };
}"""


@pytest.mark.parametrize("redraw", ["moved", "changed"])
def test_a_redraw_moves_the_marks_or_takes_them_away(browser, redraw):
    """Marks move to the new places, or, where a curve cannot be placed
    again, are taken away with one warning: a wrong mark is worse than none.
    """
    from maidr.plotly.violin import PLACE_VIOLINS_JS

    page = browser.new_page()
    try:
        result = page.evaluate(_REDRAW_STAND_IN, [PLACE_VIOLINS_JS, redraw])
    finally:
        page.close()

    if redraw == "moved":
        # Centre 0 moved by a density of 0.1 over a scale of 2, at values
        # 1, 2 and 3, on axes now twice as wide.
        assert result == {
            "markers": [[10.0, 200.0], [10.0, 400.0], [10.0, 600.0]],
            "warned": [],
        }
    else:
        assert result["markers"] == []
        assert len(result["warned"]) == 1
        assert "drawn again" in result["warned"][0]


#: A two-sided stand-in violin whose last position (the fifth, point 4 of
#: its values) has no width: both its edges stand at the centre. It is
#: placed, given one maidr.js-style marker per point, and drawn again with
#: its value axis twice as tall, so each point's new place is the old place
#: of the point above it. Answers every marker's place after the redraw,
#: and every point's place drawn afresh, each sorted.
_TIPPED_REDRAW = """([script]) => {
  eval(script + "; window.maidrPlaceViolins = maidrPlaceViolins;");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const group = document.createElementNS(ns, "g");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("class", "violin");
  group.appendChild(path);
  svg.appendChild(group);
  document.body.appendChild(svg);
  const values = [1, 2, 3, 4, 5];
  const widths = [0.1, 0.1, 0.1, 0.1, 0];
  path.__data__ = {pos: 0, posDensityScale: 2,
    density: values.map((t, i) => ({t, v: widths[i]}))};
  group.__data__ = [{trace: {xaxis: "x", yaxis: "y", side: "both"},
    t: {posLetter: "x", valLetter: "y", bPos: 0, bdPos: 1}}];
  let tall = 100;
  const across = {c2l: (v) => v, l2p: (v) => 100 * v};
  const along = {c2l: (v) => v, l2p: (v) => tall * v};
  const handlers = [];
  const gd = {_fullLayout: {_plots: {xy: {xaxis: across, yaxis: along}}},
    on: (name, f) => handlers.push([name, f])};
  const curve = values.flatMap((y, i) => [0, 1].map(() => ({x: "a", y, density: widths[i]})));
  const schema = {subplots: [[{layers: [{type: "violin_kde",
    selectors: ["g > path.violin"], data: [curve]}]}]]};
  window.maidrPlaceViolins(svg, schema, gd);
  for (const point of curve) {
    const marker = document.createElementNS(ns, "circle");
    marker.setAttribute("cx", String(point.svg_x));
    marker.setAttribute("cy", String(point.svg_y));
    marker.setAttribute("data-maidr-owned", "");
    group.appendChild(marker);
  }
  tall = 200;
  handlers.filter(([name]) => name === "plotly_afterplot").forEach(([, f]) => f());
  const sort = (list) => list.map((p) => p.join(",")).sort();
  const fresh = values.flatMap((t, i) => [1, -1].map((s) => [100 * s * widths[i] / 2, 200 * t]));
  return {
    markers: sort([...svg.querySelectorAll("circle")].map((c) => [Number(c.getAttribute("cx")), Number(c.getAttribute("cy"))])),
    fresh: sort(fresh),
    listeners: handlers.length,
  };
}"""


def test_a_redraw_moves_each_mark_once_to_its_own_place(browser):
    """No mark is moved twice, nor onto another point's edge.

    Each point's new place here is the old place of the point above it, and
    the tip's two edges share one place. Moved point by point, a mark moved
    to a place another point still had to be found at was found there again
    and moved on.
    """
    from maidr.plotly.violin import PLACE_VIOLINS_JS

    page = browser.new_page()
    try:
        result = page.evaluate(_TIPPED_REDRAW, [PLACE_VIOLINS_JS])
    finally:
        page.close()

    assert result["markers"] == result["fresh"]
    assert result["listeners"] == 1
