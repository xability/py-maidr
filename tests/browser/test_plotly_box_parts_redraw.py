"""A box's hidden parts follow plotly's box when plotly draws it again (#1038).

The page draws each statistic of a plotly box -- caps, quartile edges,
median, body -- again as a hidden element beside the box, for the box
layer's selectors to name and maidr.js to outline. They were drawn once.
When plotly drew the chart again (a responsive figure resized), the box
moved and its parts stayed where it had been, so every statistic was
outlined at the old place. They are now drawn again in place, the same
elements given the new geometry; maidr.js's outline follows a part that
moves as of xability/maidr#1871.

These narrow the page, as a reader's window might, and hold each part to
where plotly now draws its statistic.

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

#: For each statistic of the first box: where plotly now draws its value on
#: screen, along the value axis, and where the hidden part stands: its
#: centre along that axis, and whether it lies across the box's drawn
#: extent; and, under ``box``, where plotly draws the box.
_PARTS = """(letter) => {
  const svg = document.querySelector("svg[maidr]");
  const gd = svg.closest(".js-plotly-plot");
  const axis = gd._fullLayout[letter + "axis"];
  const rect = svg.getBoundingClientRect();
  const origin = (letter === "x" ? rect.x : rect.y) + axis._offset;
  const d = gd.calcdata[0][0];
  const values = {min: d.lf, q1: d.q1, q2: d.med, q3: d.q3, max: d.uf};
  const box = svg.querySelector(".boxlayer path.box").getBoundingClientRect();
  const out = {box: [box.x, box.y, box.width, box.height]};
  for (const [name, value] of Object.entries(values)) {
    const part = svg.querySelector(`[data-maidr-box-part$=" ${name}"]`);
    if (!part) { out[name] = null; continue; }
    const r = part.getBoundingClientRect();
    const centre = letter === "x" ? r.x + r.width / 2 : r.y + r.height / 2;
    const [low, high, lowBox, highBox] = letter === "x"
      ? [r.y, r.y + r.height, box.y, box.y + box.height]
      : [r.x, r.x + r.width, box.x, box.x + box.width];
    out[name] = {
      want: origin + axis.l2p(value),
      centre,
      within: low >= lowBox - 1 && high <= highBox + 1,
    };
  }
  return out;
}"""


def _open(browser, fig, tmp_path: Path):
    path = tmp_path / "chart.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    page = browser.new_page(viewport={"width": 1200, "height": 800})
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


@pytest.mark.parametrize("orientation", ["v", "h"])
def test_the_parts_sit_on_the_box_plotly_draws_after_a_resize(
    browser, tmp_path, orientation
):
    sample = np.random.default_rng(3).normal(0, 1, 40).tolist()
    fig = go.Figure(go.Box(**{"y" if orientation == "v" else "x": sample}, name="b"))
    letter = "y" if orientation == "v" else "x"
    page, errors = _open(browser, fig, tmp_path)
    try:
        before = page.evaluate(_PARTS, letter)
        page.evaluate(
            "document.querySelectorAll('[data-maidr-box-part]')"
            ".forEach(p => { p.__maidrBefore = true; })"
        )
        page.set_viewport_size({"width": 700, "height": 600})
        page.wait_for_timeout(1500)
        after = page.evaluate(_PARTS, letter)
        for parts in (before, after):
            for name, part in parts.items():
                if name == "box":
                    continue
                assert part is not None, (name, parts)
                assert part["centre"] == pytest.approx(part["want"], abs=1.5), (
                    name,
                    parts,
                )
                assert part["within"], (name, parts)
        # The resize moved the box: the parts had somewhere to go.
        moved = [abs(a - b) for a, b in zip(after["box"], before["box"])]
        assert max(moved) > 10, moved
        # One set of parts, the same elements given the new geometry: an
        # outline maidr.js drew of one follows it only so.
        kept = page.evaluate(
            "[...document.querySelectorAll('[data-maidr-box-part]')]"
            ".map(p => p.__maidrBefore === true)"
        )
        assert kept == [True] * 6, kept
        assert not errors, errors
    finally:
        page.close()


#: Each trace's boxes, in the order drawn, each with the parts that follow it
#: up to the next box: their names, tags, ``d`` and whether each lies within
#: the box plotly drew.
_FOLLOWERS = """() => {
  const svg = document.querySelector("svg[maidr]");
  const within = (r, b) => r.x >= b.x - 1 && r.y >= b.y - 1
    && r.x + r.width <= b.x + b.width + 1
    && r.y + r.height <= b.y + b.height + 1;
  return [...svg.querySelectorAll(".subplot .boxlayer > g")].map(g => {
    const boxes = [];
    for (const child of g.children) {
      if (child.matches("path.box")) {
        boxes.push({
          d: child.getAttribute("d"),
          rect: child.getBoundingClientRect(),
          parts: [],
        });
      } else if (boxes.length && child.hasAttribute("data-maidr-box-part")) {
        const box = boxes[boxes.length - 1];
        box.parts.push({
          name: child.getAttribute("data-maidr-box-part"),
          tag: child.tagName.toLowerCase(),
          d: child.getAttribute("d"),
          within: within(child.getBoundingClientRect(), box.rect),
        });
      }
    }
    return boxes.map(b => ({
      x: b.rect.x, y: b.rect.y, d: b.d, parts: b.parts,
    }));
  });
}"""

_ALL = ["iq", "min", "q1", "q2", "q3", "max"]


def _keys(box: dict, names: list[str]) -> str:
    """The one key a box's parts carry, checking they are ``names`` in order."""
    keys = {part["name"].rsplit(" ", 1)[0] for part in box["parts"]}
    assert len(keys) == 1, box["parts"]
    (key,) = keys
    assert [part["name"] for part in box["parts"]] == [
        f"{key} {name}" for name in names
    ], box["parts"]
    return key


def test_two_boxes_of_a_trace_keep_parts_of_their_own_after_a_resize(browser, tmp_path):
    # One trace drawn from samples, keyed `s<i>`, and one precomputed,
    # keyed by place: a part is found again only among its trace's boxes,
    # so two boxes of a trace sharing a key would share parts.
    sample = np.random.default_rng(5).normal(0, 1, 40).tolist()
    fig = go.Figure(
        [
            go.Box(x=["a"] * 20 + ["b"] * 20, y=sample, name="samples"),
            go.Box(
                x=["a", "b"],
                q1=[-1, 0],
                median=[0, 1],
                q3=[1, 2],
                lowerfence=[-2, -1],
                upperfence=[2, 3],
                name="precomputed",
            ),
        ],
        layout={"boxmode": "group"},
    )
    page, errors = _open(browser, fig, tmp_path)
    try:
        before = page.evaluate(_FOLLOWERS)
        page.set_viewport_size({"width": 700, "height": 600})
        page.wait_for_timeout(1500)
        after = page.evaluate(_FOLLOWERS)
        for traces in (before, after):
            assert [len(boxes) for boxes in traces] == [2, 2], traces
            for boxes in traces:
                keys = [_keys(box, _ALL) for box in boxes]
                assert len(set(keys)) == 2, keys
                for box in boxes:
                    assert all(part["within"] for part in box["parts"]), box
        moved = [
            abs(a["x"] - b["x"])
            for ta, tb in zip(after, before)
            for a, b in zip(ta, tb)
        ]
        assert min(moved) > 10, moved
        assert not errors, errors
    finally:
        page.close()


def test_a_part_the_box_no_longer_has_is_taken_away_and_drawn_again(browser, tmp_path):
    sample = np.random.default_rng(3).normal(0, 1, 40).tolist()
    page, errors = _open(browser, go.Figure(go.Box(y=sample, name="b")), tmp_path)
    try:
        page.evaluate(
            "document.querySelectorAll('[data-maidr-box-part]')"
            ".forEach(p => { p.__maidrBefore = true; })"
        )
        # Drawn with no whiskers, the box has no caps or whiskers to mark.
        page.evaluate(
            "Plotly.restyle(document.querySelector('.js-plotly-plot'),"
            " {showwhiskers: false})"
        )
        page.wait_for_timeout(500)
        ((box,),) = page.evaluate(_FOLLOWERS)
        _keys(box, ["iq", "q1", "q2", "q3"])
        assert all(part["within"] for part in box["parts"]), box
        page.evaluate(
            "Plotly.restyle(document.querySelector('.js-plotly-plot'),"
            " {showwhiskers: true})"
        )
        page.wait_for_timeout(500)
        ((box,),) = page.evaluate(_FOLLOWERS)
        _keys(box, _ALL)
        assert all(part["within"] for part in box["parts"]), box
        # The body and its edges stayed the same elements throughout.
        kept = page.evaluate(
            "[...document.querySelectorAll('[data-maidr-box-part]')]"
            ".map(p => p.__maidrBefore === true)"
        )
        assert kept == [True, False, True, True, True, False], kept
        assert not errors, errors
    finally:
        page.close()


def test_a_part_whose_kind_of_shape_changed_is_drawn_anew(browser, tmp_path):
    sample = np.random.default_rng(3).normal(0, 1, 40).tolist()
    page, errors = _open(browser, go.Figure(go.Box(y=sample, name="b")), tmp_path)
    try:
        ((box,),) = page.evaluate(_FOLLOWERS)
        assert [part["tag"] for part in box["parts"]] == ["path"] + ["line"] * 5
        # A box in a shape this does not know is marked whole for every
        # statistic: each line becomes a path. plotly is not asked to draw
        # again, so the path it drew keeps the unknown shape.
        page.evaluate(
            """() => {
              const gd = document.querySelector('.js-plotly-plot');
              const box = gd.querySelector('.boxlayer path.box');
              box.setAttribute('d', box.getAttribute('d') + 'C1,1 2,2 3,3');
              gd.emit('plotly_afterplot');
            }"""
        )
        ((box,),) = page.evaluate(_FOLLOWERS)
        _keys(box, _ALL)
        assert [part["tag"] for part in box["parts"]] == ["path"] * 6, box
        assert {part["d"] for part in box["parts"]} == {box["d"]}, box
        # plotly draws the box again in its own shape: lines once more.
        page.evaluate(
            "Plotly.relayout(document.querySelector('.js-plotly-plot'),"
            " {width: 600})"
        )
        page.wait_for_timeout(500)
        ((box,),) = page.evaluate(_FOLLOWERS)
        _keys(box, _ALL)
        assert [part["tag"] for part in box["parts"]] == ["path"] + ["line"] * 5
        assert all(part["within"] for part in box["parts"]), box
        assert not errors, errors
    finally:
        page.close()
