"""The observations inside a violin are announced and outlined.

``sns.violinplot(inner="point")`` and ``inner="stick"`` are read as one
``point`` layer per violin, after the density layer. The payload tests in
``tests/core/plot/test_violin_inner_observations.py`` resolve each layer's
selector against the exported SVG; this drives the shipped bundle to check
what a reader gets: the layer is reached with Page Up, a step announces an
observation, and the outline the core draws is a copy of that observation's
own dot or stick. Two observations of one value are announced together and
both of their marks are outlined.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

#: Installed on `window` by the bundle once the inlined JavaScript has parsed.
_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: The SVG y of each mark the core outlines for the current point: the `y`
#: of a dot's `<use>`, or the y a stick's `<path>` starts at.
_HIGHLIGHTED_Y = """() => [...document.querySelectorAll("svg [data-maidr-owned]")]
  .filter((e) => getComputedStyle(e).visibility !== "hidden")
  .map((e) => e.tagName === "use"
    ? Number(e.getAttribute("y"))
    : Number(e.getAttribute("d").trim().split(/\\s+/)[2]))"""

#: Vertical violins "a" and "b"; "a" holds the value 2 twice.
_VALUES = {"a": [1.0, 2.0, 2.0, 3.5], "b": [4.0, 5.0, 6.5, 7.0]}


def _violin(tmp_path, inner: str):
    """Save a two-violin chart; return its page and a value-to-SVG-y map."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    import seaborn as sns

    import maidr

    frame = pd.DataFrame(
        {
            "g": [name for name, values in _VALUES.items() for _ in values],
            "y": [value for values in _VALUES.values() for value in values],
        }
    )
    fig, ax = plt.subplots()
    sns.violinplot(frame, x="g", y="y", inner=inner, ax=ax)
    path = tmp_path / f"violin_{inner}.html"
    try:
        # Bundled rather than CDN: the shipped bundle is the thing under test.
        maidr.save_html(fig, file=str(path), use_cdn=False)
        scale = 72 / fig.dpi
        height = fig.get_figheight() * 72

        def at(value: float) -> float:
            return float(height - ax.transData.transform((0, value))[1] * scale)

    finally:
        plt.close("all")
    return path, at


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(500)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def _enter(page, chart: Path) -> None:
    page.goto(chart.as_uri(), wait_until="load")
    page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
    page.click("svg[maidr]", force=True)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1_500)


@pytest.mark.parametrize("inner", ["point", "stick"])
def test_a_violins_observations_are_announced_and_outlined(browser, tmp_path, inner):
    chart, at = _violin(tmp_path, inner)
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    try:
        _enter(page, chart)

        # The density layer comes first; Page Up reaches violin "a".
        spoken = _step(page, "PageUp")
        assert "Layer 2 of 3" in spoken and "a" in spoken, spoken
        outlined = sorted(page.evaluate(_HIGHLIGHTED_Y))
        want = sorted(at(value) for value in _VALUES["a"])
        assert outlined == pytest.approx(want, abs=0.01), (
            "the violin's observations are announced but its marks are not "
            "the ones outlined"
        )

        # Up the column: the value held twice, then the largest.
        spoken = _step(page, "ArrowUp")
        assert "2" in spoken, spoken
        assert page.evaluate(_HIGHLIGHTED_Y) == pytest.approx([at(2.0)] * 2, abs=0.01)
        spoken = _step(page, "ArrowUp")
        assert "3.5" in spoken, spoken
        assert page.evaluate(_HIGHLIGHTED_Y) == pytest.approx([at(3.5)], abs=0.01)

        # And violin "b" is its own layer, with its own marks.
        spoken = _step(page, "PageUp")
        assert "Layer 3 of 3" in spoken and "b" in spoken, spoken
        outlined = sorted(page.evaluate(_HIGHLIGHTED_Y))
        want = sorted(at(value) for value in _VALUES["b"])
        assert outlined == pytest.approx(want, abs=0.01)
        assert not errors, errors
    finally:
        page.close()
