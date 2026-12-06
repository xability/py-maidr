"""A ``rect`` heatmap on a flipped Bokeh range is walked the way it is drawn.

#985 and #989 turned an ``image`` over on a flipped range; the ``rect``
heatmap reader sorted a numeric axis's cells by ascending coordinate
whatever the range, so under ``figure(y_range=Range1d(35, 5))`` ArrowUp
moved down the plot and under ``x_range=Range1d(3, 0)`` ArrowRight moved
left. This drives the bundle and reads where BokehJS drew each selected
cell (its glyph view's ``sx``/``sy``), so the test does not assume Bokeh's
placement rules.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

bokeh = pytest.importorskip("bokeh")

_BOKEH_JS = Path(bokeh.__file__).parent / "server" / "static" / "js"
_BOKEH_CDN = re.compile(
    r"^https://cdn\.bokeh\.org/bokeh/release/(bokeh[a-z-]*)-[^/]+\.min\.js$"
)
_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: The selected source rows of a renderer, and where BokehJS drew every
#: row of it on the canvas, as ``[selected, sx, sy]``.
_DRAWN = """(id) => {
  for (const doc of Bokeh.documents) {
    const model = doc.get_model_by_id(id);
    if (!model) continue;
    const view = Bokeh.index.find_one(model);
    return [
      [...model.data_source.selected.indices],
      Array.from(view.glyph.sx),
      Array.from(view.glyph.sy),
    ];
  }
  return null;
}"""


def _chart(x_range, y_range):
    import pandas as pd
    from bokeh.plotting import figure
    from bokeh.transform import linear_cmap

    frame = pd.DataFrame(
        {"x": [1, 2, 1, 2, 1, 2], "y": [10, 10, 20, 20, 30, 30], "v": range(1, 7)}
    )
    kwargs = {}
    if x_range is not None:
        kwargs["x_range"] = x_range
    if y_range is not None:
        kwargs["y_range"] = y_range
    p = figure(**kwargs)
    renderer = p.rect(
        x="x",
        y="y",
        width=1,
        height=10,
        source=frame,
        fill_color=linear_cmap("v", "Viridis256", 1, 6),
    )
    return p, renderer


def _ranges():
    from bokeh.models import DataRange1d, Range1d

    return {
        "y Range1d(35, 5)": (None, Range1d(35, 5)),
        "y DataRange1d(flipped=True)": (None, DataRange1d(flipped=True)),
        "x Range1d(3, 0)": (Range1d(3, 0), None),
        # The control: read the right way before the fix too.
        "upright": (None, None),
    }


@pytest.fixture(
    params=[
        "y Range1d(35, 5)",
        "y DataRange1d(flipped=True)",
        "x Range1d(3, 0)",
        "upright",
    ]
)
def chart(request, tmp_path):
    import maidr

    p, renderer = _chart(*_ranges()[request.param])
    path = tmp_path / "rect_heat.html"
    maidr.save_html(p, str(path), use_cdn=False)
    return path, renderer.id


def _local_bokeh(route) -> None:
    name = _BOKEH_CDN.match(route.request.url).group(1)
    route.fulfill(
        path=str(_BOKEH_JS / f"{name}.min.js"),
        content_type="application/javascript",
    )


def _press(page, key: str, renderer_id: str) -> tuple[float, float]:
    """Press a key; return the canvas centre of the one cell it selected."""
    page.keyboard.press(key)
    page.wait_for_timeout(300)
    selected, sx, sy = page.evaluate(_DRAWN, renderer_id)
    assert len(selected) == 1, selected
    return sx[selected[0]], sy[selected[0]]


def test_arrows_move_to_the_cell_drawn_that_way(browser, chart):
    path, renderer_id = chart
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.route(_BOKEH_CDN, _local_bokeh)
    try:
        page.goto(path.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.wait_for_selector(
            'article[id^="maidr-article"]', timeout=_PARSE_TIMEOUT_MS
        )
        page.wait_for_timeout(500)
        page.keyboard.press("Tab")
        page.wait_for_timeout(400)

        _, sx, sy = page.evaluate(_DRAWN, renderer_id)
        x0, y0 = _press(page, "ArrowRight", renderer_id)
        # The core enters on the bottom row, at its left end (canvas y grows
        # down).
        assert (x0, y0) == (min(sx), max(sy))
        for _ in range(2):
            x1, y1 = _press(page, "ArrowUp", renderer_id)
            assert x1 == pytest.approx(x0)
            assert y1 < y0, "ArrowUp did not move up the plot"
            x0, y0 = x1, y1
        x1, y1 = _press(page, "ArrowRight", renderer_id)
        assert y1 == pytest.approx(y0)
        assert x1 > x0, "ArrowRight did not move right across the plot"
        assert not errors, errors
    finally:
        page.close()
