"""A layer sharing its parent with another outlines its own marks.

A color split makes one layer per group over one matplotlib collection, so
the layers' marks are children of one ``<g>``. maidr.js resolves the layers
one after another and puts a hidden copy of each mark it finds straight
after it. On ``origin/main`` (479bc69), with the bundled maidr.js 4.18.1, the
second layer's ``path:nth-of-type(n)`` counted the first layer's copies:
walking the second layer of ``scatterplot(hue=, style=)`` outlined first-layer
markers on four of its six points.

Two checks, both made against the marks each selector names in the page
before maidr.js has copied anything:

- every selector's first resolution in the page matches what it matched
  before (a hook on ``querySelector``/``querySelectorAll``);
- walking a layer, each outline copies a mark that layer's own selectors
  named, and for a scatter the very mark of the point announced.

A grouped scatter no longer splits its collection: it is one layer whose
points name their groups, and maidr.js 5.2 makes a view of each group from
it, borrowing the marks the one selector matched (xability/maidr#1938). The
same two checks are made of such a view, since a view that paired its points
with the marks afresh would be the same defect from the other side.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"

#: Records, before focus, what every layer selector matches, then hooks the
#: query methods so each later lookup of one of those selectors is compared
#: with it. Only a selector's first lookup is kept: the panel outline looks
#: the first layer's selector up again once the copies are in, to find the
#: panel the marks are drawn in, and reads nothing else from it.
_ARM = r"""() => {
  const svg = document.querySelector('svg[maidr]');
  const schema = JSON.parse(svg.getAttribute('maidr'));
  const flat = (v, out) => {
    if (typeof v === 'string') out.push(v);
    else if (Array.isArray(v)) v.forEach(x => flat(x, out));
    else if (v && typeof v === 'object') Object.values(v).forEach(x => flat(x, out));
    return out;
  };
  const key = (e) => ['d', 'x', 'y', 'transform', 'href', 'xlink:href']
    .map(a => e.getAttribute(a)).join('|');
  const layers = [];
  const pristine = new Map();
  for (const row of schema.subplots) for (const cell of row) for (const l of cell.layers) {
    const selectors = flat(l.selectors, []);
    const marks = selectors.map(s => Array.from(document.querySelectorAll(s)));
    selectors.forEach((s, i) => pristine.set(s, marks[i]));
    layers.push({data: l.data, marks: marks.flat().map(key)});
  }
  window.__layers = layers;
  window.__key = key;
  window.__drift = [];
  const seen = new Set();
  const check = (q, got) => {
    const want = pristine.get(q);
    if (!want || seen.has(q)) return;
    seen.add(q);
    if (got.length !== want.length || got.some((e, i) => e !== want[i])) {
      window.__drift.push(q);
    }
  };
  for (const proto of [Element.prototype, Document.prototype]) {
    const qsa = proto.querySelectorAll, qs = proto.querySelector;
    proto.querySelectorAll = function (q) {
      const found = qsa.call(this, q); check(q, Array.from(found)); return found;
    };
    proto.querySelector = function (q) {
      const found = qs.call(this, q); check(q, found ? [found] : []); return found;
    };
  }
}"""

#: Which layers' pristine marks each visible outline copies.
_OUTLINED = r"""() => [...document.querySelectorAll('svg [data-maidr-owned]')]
  .filter(e => getComputedStyle(e).visibility !== 'hidden'
    && e.getAttribute('visibility') !== 'hidden')
  .filter(e => ['path', 'use'].includes(e.tagName))
  .map(e => window.__key(e))"""


def _frame():
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "x": np.round(rng.normal(size=12), 2),
            "y": np.round(rng.normal(size=12), 2),
            "g": np.repeat(list("abc"), 4),
            "h": np.tile(["u", "v"], 6),
            "s": np.arange(12),
        }
    )


def _save(tmp_path: Path, name: str, draw) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import maidr

    figure = draw()
    path = tmp_path / f"{name}.html"
    try:
        maidr.save_html(figure, file=str(path), use_cdn=False)
    finally:
        plt.close("all")
    return path


def _walk(browser, chart: Path, keys: list[str]):
    page = browser.new_page()
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.evaluate(_ARM)
        # The click alone puts the reader in the chart. An Enter after it
        # was once a harmless second way in; since maidr.js 5.2 it opens the
        # points of the column the reader is on, one at a time, and Page Up
        # there no longer changes layer (xability/maidr#1937).
        page.click("svg[maidr]", force=True)
        page.wait_for_timeout(1_500)
        seen = []
        for key in keys:
            page.keyboard.press(key)
            page.wait_for_timeout(300)
            text = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText")
            seen.append((text or "", page.evaluate(_OUTLINED)))
        return seen, page.evaluate("window.__layers"), page.evaluate("window.__drift")
    finally:
        page.close()


def _scatter(**kwargs):
    def draw():
        import matplotlib.pyplot as plt
        import seaborn as sns

        figure, ax = plt.subplots()
        sns.scatterplot(_frame(), x="x", y="y", ax=ax, **kwargs)
        return figure

    return draw


def _objects(build):
    def draw():
        import matplotlib.pyplot as plt

        figure = plt.figure()
        build().on(figure).plot()
        return figure

    return draw


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"hue": "h", "style": "h"}, id="hue style"),
        pytest.param({"hue": "h", "size": "s"}, id="hue size"),
    ],
)
def test_a_group_s_view_outlines_the_point_it_announces(browser, tmp_path, kwargs):
    chart = _save(tmp_path, "scatter", _scatter(**kwargs))
    # Onto the first group's view, then along all six of its points.
    seen, layers, drift = _walk(
        browser, chart, ["ArrowRight", "PageUp"] + ["ArrowRight"] * 5
    )

    assert drift == []
    # The whole chart, then a view of `u` and one of `v`.
    assert seen[1][0].startswith("Layer 2 of 3: h: u"), seen[1][0]
    (whole,) = layers
    walked = set()
    for text, outlined in seen[1:]:
        x, y = (float(v) for v in re.findall(r"is (-?[\d.]+)", text)[:2])
        index = next(
            i for i, p in enumerate(whole["data"]) if p["x"] == x and p["y"] == y
        )
        assert whole["data"][index]["zGroup"] == "u", text
        # The view's n-th point is the layer's own mark for that point.
        assert outlined == [whole["marks"][index]], text
        walked.add(index)
    assert len(walked) == 6


def _dash():
    import seaborn.objects as so

    return so.Plot(_frame(), x="g", y="y", color="h").add(so.Dash())


def _bars():
    import seaborn.objects as so

    return so.Plot(_frame(), x="x", color="h").add(so.Bars(), so.Hist())


@pytest.mark.parametrize(
    "build",
    [pytest.param(_dash, id="so.Dash"), pytest.param(_bars, id="so.Bars")],
)
def test_a_color_split_layer_outlines_only_its_own_marks(browser, tmp_path, build):
    chart = _save(tmp_path, "objects", _objects(build))
    seen, layers, drift = _walk(
        browser, chart, ["ArrowRight", "PageUp"] + ["ArrowRight"] * 2
    )

    assert drift == []
    assert seen[1][0].startswith("Layer 2 of 2")
    for text, outlined in seen[1:]:
        assert outlined, text
        assert all(mark in layers[1]["marks"] for mark in outlined), text
