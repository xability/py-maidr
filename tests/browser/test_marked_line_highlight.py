"""A line drawn with markers outlines the point it announces, on the line.

matplotlib writes a marked line's marker shape into a ``<defs>`` inside the
line's own group, and the line layers named the line as ``g[id=...] path``,
which matched that template as well as the stroke. Measured on
``origin/main`` with the bundled maidr.js 4.18.1:

- a marked line of two points matched two elements for its two points, and
  the line trace took them as the points' own marks: the first point was
  outlined as a copy of the whole stroke, the second as a copy of the
  template, inside ``<defs>``, where nothing draws;
- a line of markers only matched the template alone, and every outline was
  put inside ``<defs>`` at the template's vertices.

These drive the shipped bundle and check that each outline is drawn outside
``<defs>``, at the point announced.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"

#: Each visible outline the core drew: its tag, whether it sits in a
#: ``<defs>``, and the centre of its box on the page.
_OUTLINED = """() => [...document.querySelectorAll("svg [data-maidr-owned]")]
  .filter((e) => getComputedStyle(e).visibility !== "hidden")
  .map((e) => {
    const b = e.getBoundingClientRect();
    return {tag: e.tagName, inDefs: e.closest("defs") !== null,
            x: b.x + b.width / 2, y: b.y + b.height / 2,
            w: b.width, h: b.height};
  })"""

#: Where the line's own markers are drawn on the page, in drawn order.
_MARKERS = """(gid) => [...document.querySelectorAll(`g[id='${gid}'] > g > use`)]
  .filter((e) => !e.hasAttribute("data-maidr-owned"))
  .map((e) => { const b = e.getBoundingClientRect();
                return [b.x + b.width / 2, b.y + b.height / 2]; })"""


def _save(tmp_path: Path, name: str, draw) -> tuple[Path, list[str]]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    import maidr

    fig, ax = plt.subplots()
    draw(ax)
    path = tmp_path / f"{name}.html"
    try:
        maidr.save_html(fig, file=str(path), use_cdn=False)
        # The gids are given at render, so read them after it.
        gids = [line.get_gid() for line in ax.get_lines()]
    finally:
        plt.close("all")
    return path, gids


def _walk(browser, chart: Path, steps: int):
    page = browser.new_page()
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.click("svg[maidr]", force=True)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1_500)
        seen = []
        for _ in range(steps):
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(400)
            text = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText")
            seen.append((text or "", page.evaluate(_OUTLINED)))
        return seen, page
    except Exception:
        page.close()
        raise


def _near(a, b, slack: float = 2.0) -> bool:
    return abs(a[0] - b[0]) <= slack and abs(a[1] - b[1]) <= slack


@pytest.mark.parametrize(
    "draw",
    [
        pytest.param(lambda ax: ax.plot([1, 2], [3, 1], marker="o"), id="ax.plot"),
        pytest.param(lambda ax: ax.step([1, 2], [3, 1], marker="o"), id="ax.step"),
    ],
)
def test_each_point_of_a_two_point_marked_line_is_outlined_on_its_marker(
    browser, tmp_path, draw
):
    chart, (gid,) = _save(tmp_path, "marked", draw)
    seen, page = _walk(browser, chart, 2)
    try:
        markers = page.evaluate(_MARKERS, gid)
    finally:
        page.close()

    assert [text.split(",")[0] for text, _ in seen] == ["X is 1", "X is 2"]
    assert len(markers) == 2
    for (_, outlined), marker in zip(seen, markers):
        assert len(outlined) == 1
        (outline,) = outlined
        # A point's outline, not the stroke's: small, and drawn.
        assert not outline["inDefs"]
        assert outline["w"] < 20 and outline["h"] < 20
        assert _near((outline["x"], outline["y"]), marker)


def test_a_seaborn_line_with_markers_outlines_each_point_on_its_marker(
    browser, tmp_path
):
    import pandas as pd
    import seaborn as sns

    frame = pd.DataFrame({"t": [1, 2, 1, 2], "y": [3, 1, 2, 4], "h": list("aabb")})
    chart, gids = _save(
        tmp_path,
        "lineplot",
        lambda ax: sns.lineplot(
            frame, x="t", y="y", hue="h", style="h", markers=True, ax=ax
        ),
    )
    seen, page = _walk(browser, chart, 2)
    try:
        markers = page.evaluate(_MARKERS, gids[0])
    finally:
        page.close()

    assert [text.split(",")[0] for text, _ in seen] == ["t is 1", "t is 2"]
    assert len(markers) == 2
    for (_, outlined), marker in zip(seen, markers):
        (outline,) = outlined
        assert not outline["inDefs"] and outline["w"] < 20
        assert _near((outline["x"], outline["y"]), marker)


def test_a_line_of_markers_only_outlines_each_marker(browser, tmp_path):
    chart, (gid,) = _save(
        tmp_path, "markers", lambda ax: ax.plot([1, 2, 3], [3, 1, 2], "o")
    )
    seen, page = _walk(browser, chart, 3)
    try:
        markers = page.evaluate(_MARKERS, gid)
    finally:
        page.close()

    assert len(markers) == 3
    assert [text.split(",")[0] for text, _ in seen] == ["X is 1", "X is 2", "X is 3"]
    for (_, outlined), marker in zip(seen, markers):
        (outline,) = outlined
        assert not outline["inDefs"]
        assert _near((outline["x"], outline["y"]), marker)
