"""A plotnine scatter's groups and third value are announced and outlined.

``geom_point`` with a discrete colour and a continuous size is one ``point``
layer whose points carry ``zGroup`` and a numeric ``z``; maidr.js 5.2 builds
the view of every group from it and outlines the n-th marker its selector
matches for the n-th point (xability/maidr#1938). plotnine draws one scatter
per shape, so the markers are not in the order of the data's rows. Only the
shipped bundle can say that the marker it outlines is the announced point's
own, in every group's view and not only the first.
"""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

#: Installed on `window` by the bundle once the inlined JavaScript has parsed.
_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "document.querySelector('#maidr-text-container')?.innerText"

_CENTRES = """(els) => els.map((e) => {
  const b = e.getBoundingClientRect();
  return [b.x + b.width / 2, b.y + b.height / 2];
})"""

#: The scatter layer as embedded, and where each marker its selector matches
#: sits on the page. The core stands a hidden clone beside each
#: (`data-maidr-owned`); those are not markers.
_LAYER = f"""() => {{
  const schema = JSON.parse(
    document.querySelector('svg[maidr]').getAttribute('maidr'));
  const layer = schema.subplots[0][0].layers[0];
  const marks = [...document.querySelectorAll(layer.selectors)]
    .filter((e) => !e.hasAttribute('data-maidr-owned'));
  return {{layer, marks: ({_CENTRES})(marks)}};
}}"""

#: Where the outline the core draws for the current point sits.
_HIGHLIGHTED = f"""() => ({_CENTRES})(
  [...document.querySelectorAll('svg [data-maidr-owned]')]
    .filter((e) => getComputedStyle(e).visibility !== 'hidden'))"""


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(500)
    return (page.evaluate(_TEXT) or "").strip()


@pytest.mark.parametrize("shapes", [False, True], ids=["one-shape", "two-shapes"])
def test_a_grouped_sized_scatter_outlines_the_point_it_announces(
    browser, tmp_path: Path, shapes: bool
):
    pytest.importorskip("plotnine")
    import pandas as pd
    from plotnine import aes, geom_point, ggplot, labs

    import maidr

    # No two points share an x, so an announcement names its point; the rows
    # are in no group's order, and no shape's.
    frame = pd.DataFrame(
        {
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0],
            "y": [3.0, 1.0, 4.0, 1.5, 5.0, 9.0, 2.0, 6.0, 5.5],
            "g": ["b", "a", "c", "b", "a", "c", "a", "b", "c"],
            "w": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0],
            "s": ["u", "v", "u", "v", "u", "v", "u", "v", "u"],
        }
    )
    mapping = {"color": "g", "size": "w", **({"shape": "s"} if shapes else {})}
    plot = (
        ggplot(frame, aes("x", "y", **mapping))
        + geom_point()
        + labs(color="Team", size="Weight")
    )
    chart = tmp_path / "scatter.html"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # Bundled rather than CDN: the shipped bundle is the thing under test.
        maidr.save_html(plot, str(chart), use_cdn=False)

    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        read = page.evaluate(_LAYER)
        points, marks = read["layer"]["data"], read["marks"]
        assert len(points) == len(marks) == len(frame)
        by_x = {point["x"]: (point, mark) for point, mark in zip(points, marks)}
        # Left to right on the page is the order of x: each point is paired
        # with its own marker, whichever scatter drew it.
        ordered = sorted(by_x.values(), key=lambda pair: pair[1][0])
        assert [point["x"] for point, _ in ordered] == list(frame["x"])

        page.click("svg[maidr]", force=True)
        page.wait_for_timeout(1_500)

        def outlined(spoken: str) -> dict:
            """The point an announcement names, its marker being the one lit."""
            x = float(re.search(r"x is ([\d.]+)", spoken).group(1))
            point, mark = by_x[x]
            (lit,) = page.evaluate(_HIGHLIGHTED)
            assert lit == pytest.approx(mark, abs=1.0), (
                f"{spoken!r} is announced but another marker is outlined"
            )
            return point

        # The whole cloud first: every point, with its weight and its team.
        for row in frame.head(4).itertuples():
            spoken = _step(page, "ArrowRight")
            assert spoken == (
                f"x is {row.x:g}, y is {row.y:g}, Weight is {row.w:g}, "
                f"Team is {row.g}"
            )
            assert outlined(spoken)["zGroup"] == row.g

        # Then a view per team, in the legend's order.
        for number, team in enumerate(("a", "b", "c"), start=2):
            spoken = _step(page, "PageUp")
            assert spoken.startswith(f"Layer {number} of 4: Team: {team} at "), spoken
            assert "Weight is" in spoken
            assert outlined(spoken)["zGroup"] == team
        assert _step(page, "PageUp") == "No additional layer"
        spoken = _step(page, "PageDown")
        assert spoken.startswith("Layer 3 of 4: Team: b at "), spoken
        assert outlined(spoken)["zGroup"] == "b"

        assert read["layer"]["scatterGroups"] == {
            "label": "Team",
            "levels": ["a", "b", "c"],
        }
        assert not errors, errors
    finally:
        page.close()
