"""ArrowUp moves to the row drawn above, on every heat layer (#985).

maidr.js reads a ``heat`` layer's ``points`` and ``y`` top row first as the
chart is drawn, and reverses both so that its own row 0 is the bottom one.
py-maidr emitted the rows in the order the y values increase, which is top
row first only on an inverted y axis (``sns.heatmap``, ``imshow()``). On an
upright one -- ``sns.histplot(x=, y=)``, ``hist2d``, ``pcolormesh``,
``imshow(origin="lower")`` -- ArrowUp moved *down* the chart, the outline
following it.

This drives the shipped bundle on each: a reader enters the grid, steps up
twice, and each step has to land on the cell drawn directly above the one
before, with the outline on the cell whose value is announced. The two
inverted-axis charts are the controls; they read the right way up before the
fix too.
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
#: SVG's own units (points), or nothing when there is no outline.
_OUTLINE_CENTRE = """() => {
  const svg = document.querySelector('svg[maidr]');
  const marks = [...document.querySelectorAll('[id^="maidr-highlight"]')];
  if (marks.length !== 1) return marks.length;
  const r = marks[0].getBoundingClientRect();
  const p = new DOMPoint(r.x + r.width / 2, r.y + r.height / 2)
    .matrixTransform(svg.getScreenCTM().inverse());
  return [p.x, p.y];
}"""

#: A 3 x 4 grid of distinct values, row 0 first.
_ROWS, _COLUMNS = 3, 4


def _grid():
    import numpy as np

    return 100 + np.arange(_ROWS * _COLUMNS, dtype=float).reshape(_ROWS, _COLUMNS)


def _corners():
    """Observations whose 3 x 2 joint counts are 1 to 6, each count once:
    the cell in row ``r`` (from the lowest y) and column ``c`` holds
    ``1 + 2 r + c`` points, at its centre."""
    import pandas as pd

    xs, ys = [], []
    for r in range(3):
        for c in range(2):
            xs += [c + 0.5] * (1 + 2 * r + c)
            ys += [r + 0.5] * (1 + 2 * r + c)
    return pd.DataFrame({"x": xs, "y": ys})


def _counts():
    return [[1 + 2 * r + c for c in range(2)] for r in range(3)]


def _histplot(ax):
    import seaborn as sns

    sns.histplot(
        _corners(), x="x", y="y", bins=(2, 3), binrange=((0, 2), (0, 3)), ax=ax
    )
    return _counts(), 0.5


def _hist2d(ax):
    frame = _corners()
    ax.hist2d(frame["x"], frame["y"], bins=[[0, 1, 2], [0, 1, 2, 3]])
    return _counts(), 0.5


def _pcolormesh(ax):
    ax.pcolormesh(_grid())
    return _grid().tolist(), 0.5


def _imshow_lower(ax):
    ax.imshow(_grid(), origin="lower")
    return _grid().tolist(), 0.0


def _imshow(ax):
    ax.imshow(_grid())
    return _grid().tolist(), 0.0


def _heatmap(ax):
    import seaborn as sns

    sns.heatmap(_grid(), ax=ax)
    return _grid().tolist(), 0.5


#: Each chart, drawing on the axes it is given and returning its values in
#: the artist's row order (row ``r`` centred at ``y = r + offset``, column
#: ``c`` at ``x = c + offset``) and that offset.
CHARTS = {
    "sns.histplot(x=, y=)": _histplot,
    "plt.hist2d": _hist2d,
    "ax.pcolormesh": _pcolormesh,
    'ax.imshow(origin="lower")': _imshow_lower,
    # Controls: an inverted y axis, read the right way up before #985 too.
    "sns.heatmap": _heatmap,
    "ax.imshow()": _imshow,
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
        values, offset = CHARTS[request.param](ax)
        # Bundled rather than CDN: the shipped bundle is the thing under test.
        maidr.save_html(fig, file=str(path), use_cdn=False)
        centres = {}
        for r, row in enumerate(values):
            for c, value in enumerate(row):
                x, y = ax.transData.transform((c + offset, r + offset))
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


def test_arrow_up_moves_to_the_row_drawn_above(browser, chart):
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

        # Into the grid; the core starts on its bottom row.
        before = _step(page, "ArrowRight", centres)
        for _ in range(2):
            after = _step(page, "ArrowUp", centres)
            (x0, y0), (x1, y1) = centres[before], centres[after]
            # The same column, one row higher on the page (SVG y grows down).
            assert x1 == pytest.approx(x0, abs=0.5), (before, after)
            assert y1 < y0 - 1.0, (
                f"ArrowUp went from {before} at y={y0:.1f} to {after} at "
                f"y={y1:.1f}: not up the chart"
            )
            outline = page.evaluate(_OUTLINE_CENTRE)
            assert isinstance(outline, list), f"{outline} outlines for one cell"
            assert outline == pytest.approx(
                list(centres[after]), abs=3.0
            ), f"{after} is outlined at {outline}, drawn at {centres[after]}"
            before = after
        assert not errors, errors
    finally:
        page.close()
