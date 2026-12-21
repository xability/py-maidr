"""A ``displot(rug=True)`` is walked histogram first, then rug, tick by tick.

``sns.displot(..., rug=True)`` registers the rug after the histogram
(``tests/core/plot/test_displot_rug.py``). This drives the shipped bundle over
that chart: the histogram is the first layer, the rug the second, and each
observation the rug announces is outlined on the tick drawn at that value.

The hue-split charts are here for the second group. maidr.js outlines a tick
with a copy of its ``<path>`` placed beside it, and makes the copies layer by
layer, so a later group's selectors are resolved in a ``<g>`` that already
holds the earlier group's copies. Measured before the selector counted only
the drawn paths, on these six values: the second group announced 1.2, 8.1 and
9 and outlined the ticks at 2.2, 9 and 3, for ``rugplot(hue=)`` and
``displot(hue=, rug=True)`` alike. ``tests/browser/test_rug_highlight.py``
walks the first group only, where nothing has been copied yet.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"

#: The outline the core draws for the current mark: a visible copy of its
#: ``<path>``, placed beside it. The first point says which mark it copies
#: and the parent's id which artist that mark belongs to -- a histogram bar
#: starts on the baseline at its bin's edge, where a tick can start too.
_HIGHLIGHTED = """() => [...document.querySelectorAll("svg [data-maidr-owned]")]
  .filter((e) => getComputedStyle(e).visibility !== "hidden")
  .map((e) => [
    ...e.getAttribute("d").trim().split(/\\s+/).slice(1, 3).map(Number),
    e.parentElement.id,
  ])"""

#: The first point of every tick matplotlib drew in a rug's ``<g>``, in draw
#: order, leaving out the copies the core adds.
_DRAWN_TICKS = """(gid) => [...document.querySelectorAll(`g[id='${gid}'] > path`)]
  .filter((e) => !e.hasAttribute("data-maidr-owned"))
  .map((e) => e.getAttribute("d").trim().split(/\\s+/).slice(1, 3).map(Number))"""

#: Drawn out of order on purpose, so the walk and the draw order differ.
_VALUES = [2.2, 1.2, 3.0, 9.0, 2.6, 8.1]
_GROUPS = ["a", "b", "a", "b", "a", "b"]

#: An observation's announcement: ``v is 8.1, Observation is 5 of 6`` on a
#: step, ``Layer 2 of 2: v at v is 2.6`` on arriving. A histogram bin reads
#: ``v is 1.2 through 3.8, Count is 4`` and does not match.
_OBSERVATION = re.compile(r"v is (-?\d+(?:\.\d+)?)(?:,|$)")


def _save(tmp_path: Path, name: str, draw) -> tuple[Path, str]:
    """Draw a chart, save it, and return the page and the rug's gid."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd

    import maidr
    from maidr.core.figure_manager import FigureManager

    frame = pd.DataFrame({"v": _VALUES, "g": _GROUPS})
    fig = draw(frame)
    path = tmp_path / f"{name}.html"
    try:
        maidr.save_html(fig, file=str(path), use_cdn=False)
        gids = {
            plot._collection.get_gid()
            for plot in FigureManager.get_maidr(fig).plots
            if plot.type.value == "rug"
        }
    finally:
        plt.close("all")
    # One collection, however many groups it was split into.
    (gid,) = gids
    return path, gid


def _open(browser, chart: Path):
    page = browser.new_page()
    page.goto(chart.as_uri(), wait_until="load")
    page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
    page.click("svg[maidr]", force=True)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1_500)
    return page


def _press(page, key: str) -> tuple[str, list]:
    page.keyboard.press(key)
    page.wait_for_timeout(400)
    text = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText")
    return text or "", page.evaluate(_HIGHLIGHTED)


def _walk_rug(page, arrived: tuple[str, list], ticks: int) -> list[tuple[float, list]]:
    """
    Walk the rug layer the page is on, end to end, from wherever it arrived.

    Left to the first tick, then right to the last. Returns each observation
    announced on the way right, with what was outlined as it was announced,
    starting from the first tick.
    """
    seen = [arrived]
    for _ in range(ticks):
        seen.append(_press(page, "ArrowLeft"))
    # The last announcement on the way left is the first tick's, or the
    # arrival's own if the layer was entered there.
    first = [step for step in seen if _OBSERVATION.search(step[0])][-1]
    rising = [first]
    for _ in range(ticks):
        rising.append(_press(page, "ArrowRight"))
    return [
        (float(_OBSERVATION.search(text).group(1)), outlined)
        for text, outlined in rising
        if _OBSERVATION.search(text)
    ]


def _assert_each_outlines_its_own_tick(page, gid: str, walked: list, values: list):
    drawn = dict(zip(_VALUES, page.evaluate(_DRAWN_TICKS, gid)))
    assert len(drawn) == len(_VALUES)

    # Every observation of the layer, lowest first, and no other.
    assert [value for value, _ in walked] == sorted(values)
    for value, outlined in walked:
        assert outlined == [[*drawn[value], gid]], (
            f"{value} was announced and {outlined} outlined; "
            f"its tick is at {drawn[value]} in {gid}"
        )


def test_the_histogram_is_read_first_and_the_rug_second(browser, tmp_path):
    import seaborn as sns

    chart, gid = _save(
        tmp_path,
        "displot_rug",
        lambda f: sns.displot(f, x="v", rug=True, bins=3).figure,
    )
    page = _open(browser, chart)
    try:
        text, outlined = _press(page, "ArrowRight")
        assert text == "v is 1.2 through 3.8, Count is 4"
        # A bar is outlined, not a tick.
        assert len(outlined) == 1
        assert outlined[0][2] != gid

        arrived = _press(page, "PageUp")
        assert arrived[0].startswith("Layer 2 of 2: v at v is ")

        walked = _walk_rug(page, arrived, len(_VALUES))
        _assert_each_outlines_its_own_tick(page, gid, walked, _VALUES)

        # And back down to the histogram.
        text, _ = _press(page, "PageDown")
        assert text.startswith("Layer 1 of 2: ") and "Count is" in text
    finally:
        page.close()


def test_each_hue_group_of_a_displot_rug_outlines_its_own_ticks(browser, tmp_path):
    import seaborn as sns

    chart, gid = _save(
        tmp_path,
        "displot_rug_hue",
        lambda f: sns.displot(f, x="v", hue="g", rug=True, bins=3).figure,
    )
    page = _open(browser, chart)
    try:
        # Two histograms, then one rug per level in legend order.
        assert "Count is" in _press(page, "ArrowRight")[0]
        assert _press(page, "PageUp")[0].startswith("Layer 2 of 4: ")

        for layer, level in ((3, "a"), (4, "b")):
            arrived = _press(page, "PageUp")
            assert arrived[0].startswith(f"Layer {layer} of 4: {level} at v is ")
            own = [v for v, g in zip(_VALUES, _GROUPS) if g == level]
            walked = _walk_rug(page, arrived, len(own))
            _assert_each_outlines_its_own_tick(page, gid, walked, own)
    finally:
        page.close()


def test_the_second_hue_group_of_a_rugplot_outlines_its_own_ticks(browser, tmp_path):
    import matplotlib.pyplot as plt
    import seaborn as sns

    def draw(frame):
        fig, ax = plt.subplots()
        sns.rugplot(frame, x="v", hue="g", ax=ax)
        return fig

    chart, gid = _save(tmp_path, "rugplot_hue", draw)
    page = _open(browser, chart)
    try:
        arrived = _press(page, "ArrowRight")
        for layer, level in ((1, "a"), (2, "b")):
            if layer == 2:
                arrived = _press(page, "PageUp")
                assert arrived[0].startswith("Layer 2 of 2: b at v is ")
            own = [v for v, g in zip(_VALUES, _GROUPS) if g == level]
            walked = _walk_rug(page, arrived, len(own))
            _assert_each_outlines_its_own_tick(page, gid, walked, own)
    finally:
        page.close()
