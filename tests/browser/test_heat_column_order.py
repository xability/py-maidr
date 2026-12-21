"""ArrowRight moves to the column drawn to the right, on every heat layer (#989).

maidr.js reads a ``heat`` layer's columns and ``data.x`` left to right as
drawn. py-maidr emitted them in the order the x values increase, which puts
the first column on the right of an inverted x axis (``imshow``,
``pcolormesh``, ``sns.heatmap`` with ``invert_xaxis()``) or of a mesh drawn
from decreasing x edges, and ArrowRight moved left.

This drives the shipped bundle on each: a reader enters the grid, steps right
twice and then up once, and each step has to land on the cell drawn next to
the one before in that direction, with the outline on the cell whose value is
announced. The step up checks that the row order of #985 and the column order
compose on a grid turned over both ways. Charts drawn left to right are the
controls; they read the right way round before the fix too.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

#: Installed on `window` by the bundle once the inlined JavaScript has parsed.
_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: The centre of the outline the core draws for the current cell, in the
#: SVG's own units (points), or how many outlines there are when not one.
_OUTLINE_CENTRE = """() => {
  const svg = document.querySelector('svg[maidr]');
  const marks = [...document.querySelectorAll('[id^="maidr-highlight"]')];
  if (marks.length !== 1) return marks.length;
  const r = marks[0].getBoundingClientRect();
  const p = new DOMPoint(r.x + r.width / 2, r.y + r.height / 2)
    .matrixTransform(svg.getScreenCTM().inverse());
  return [p.x, p.y];
}"""


def _grid():
    import numpy as np

    return 100 + np.arange(12, dtype=float).reshape(3, 4)


def _at(offset: float):
    """Cell ``(r, c)`` centred at ``(c + offset, r + offset)``."""
    return lambda r, c: (c + offset, r + offset)


def _imshow_x(ax):
    ax.imshow(_grid())
    ax.invert_xaxis()
    return _at(0.0)


def _imshow_both(ax):
    ax.imshow(_grid())
    ax.invert_xaxis()
    ax.invert_yaxis()
    return _at(0.0)


def _pcolormesh_x(ax):
    ax.pcolormesh(_grid())
    ax.invert_xaxis()
    return _at(0.5)


def _pcolormesh_both(ax):
    ax.pcolormesh(_grid())
    ax.invert_xaxis()
    ax.invert_yaxis()
    return _at(0.5)


def _pcolormesh_down(ax):
    import numpy as np

    ax.pcolormesh(np.array([4.0, 3.0, 2.0, 1.0, 0.0]), np.arange(4.0), _grid())
    return lambda r, c: (3.5 - c, r + 0.5)


def _heatmap_x(ax):
    import seaborn as sns

    sns.heatmap(_grid(), ax=ax)
    ax.invert_xaxis()
    return _at(0.5)


def _imshow(ax):
    ax.imshow(_grid())
    return _at(0.0)


def _pcolormesh(ax):
    ax.pcolormesh(_grid())
    return _at(0.5)


def _heatmap(ax):
    import seaborn as sns

    sns.heatmap(_grid(), ax=ax)
    return _at(0.5)


#: Each chart draws ``_grid()`` on the axes it is given and returns where, in
#: data coordinates, the cell in the grid's row ``r`` and column ``c`` is.
CHARTS = {
    "imshow+invert_xaxis": _imshow_x,
    "imshow both inverted": _imshow_both,
    "pcolormesh+invert_xaxis": _pcolormesh_x,
    "pcolormesh both inverted": _pcolormesh_both,
    "pcolormesh decreasing x edges": _pcolormesh_down,
    "sns.heatmap+invert_xaxis": _heatmap_x,
    # Controls: drawn left to right, read the right way round before #989.
    "imshow": _imshow,
    "pcolormesh": _pcolormesh,
    "sns.heatmap": _heatmap,
}


@pytest.fixture(params=list(CHARTS))
def chart(request, tmp_path) -> tuple[Path, dict]:
    """The page, and the centre of each value's cell in the SVG's points."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import maidr

    fig, ax = plt.subplots()
    path = tmp_path / "heat.html"
    try:
        where = CHARTS[request.param](ax)
        # Bundled rather than CDN: the shipped bundle is the thing under test.
        maidr.save_html(fig, file=str(path), use_cdn=False)
        centres = {}
        for r, row in enumerate(_grid().tolist()):
            for c, value in enumerate(row):
                x, y = ax.transData.transform(where(r, c))
                centres[value] = (
                    x * 72 / fig.dpi,
                    fig.get_figheight() * 72 - y * 72 / fig.dpi,
                )
    finally:
        plt.close("all")
    return path, centres


def _step(page, key: str, centres: dict) -> float:
    """Press a key; return the value announced, which must be one cell's."""
    page.keyboard.press(key)
    page.wait_for_timeout(500)
    spoken = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""
    # The value is announced last: "X is 0.5, Y is 1.5, Z is 104".
    numbers = re.findall(r"-?\d+(?:\.\d+)?", spoken)
    assert numbers, spoken
    value = float(numbers[-1])
    assert value in centres, spoken
    return value


def _assert_outlined(page, value: float, centres: dict) -> None:
    outline = page.evaluate(_OUTLINE_CENTRE)
    assert isinstance(outline, list), f"{outline} outlines for one cell"
    assert outline == pytest.approx(
        list(centres[value]), abs=3.0
    ), f"{value} is outlined at {outline}, drawn at {centres[value]}"


def test_arrow_right_moves_to_the_column_drawn_to_the_right(browser, chart):
    page_file, centres = chart
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    try:
        page.goto(page_file.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.click("svg[maidr]", force=True)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1_500)

        # Into the grid; the core starts on its first column.
        before = _step(page, "ArrowRight", centres)
        for _ in range(2):
            after = _step(page, "ArrowRight", centres)
            (x0, y0), (x1, y1) = centres[before], centres[after]
            # The same row, one column further right on the page.
            assert y1 == pytest.approx(y0, abs=0.5), (before, after)
            assert x1 > x0 + 1.0, (
                f"ArrowRight went from {before} at x={x0:.1f} to {after} at "
                f"x={x1:.1f}: not right across the chart"
            )
            _assert_outlined(page, after, centres)
            before = after

        after = _step(page, "ArrowUp", centres)
        (x0, y0), (x1, y1) = centres[before], centres[after]
        assert x1 == pytest.approx(x0, abs=0.5), (before, after)
        assert y1 < y0 - 1.0, (
            f"ArrowUp went from {before} at y={y0:.1f} to {after} at "
            f"y={y1:.1f}: not up the chart"
        )
        _assert_outlined(page, after, centres)
        assert not errors, errors
    finally:
        page.close()
