"""What a reader hears and sees on ``sns.violinplot(inner="quart")``.

The schema tests in ``tests/core/plot/test_violin_inner_quart.py`` show that
the quartile selectors name the three drawn lines. They cannot show what
maidr.js does with them. Measured in a browser with the bundled maidr.js
(4.18.1), on two violins:

    Group is first, Minimum Value is 8        no outline
    Group is first, 25% Value is 9            no outline
    Group is first, 50% Value is 9.75         the median line
    Group is first, 75% Value is 10.41        no outline
    Group is first, Maximum Value is 12.43    no outline

* the minimum and maximum are the group's smallest and largest observation.
  Nothing is drawn for them, and nothing is outlined;
* the median is outlined on the violin's own median line;
* the 25% and 75% stops are announced with the drawn lines' values. This
  bundle's violin model takes their outline from the two ends of one ``iq``
  element, which this chart does not have, and does not read the ``q1`` and
  ``q3`` selectors its box model reads. So they have no outline here. The
  test accepts an outline only on the line the stop names, so a bundle that
  starts reading those selectors passes and one that outlines anything else
  fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"
_HIGHLIGHTS = "[id^='maidr-highlight']"

#: Screen-space box of an element.
_MEASURE = """(element) => {
  const rect = element.getBoundingClientRect();
  return {left: rect.left, top: rect.top, width: rect.width, height: rect.height};
}"""

#: Screen-space boxes of the connected highlight elements.
_OUTLINES = f"""() => [...document.querySelectorAll("svg {_HIGHLIGHTS}")]
  .filter((element) => element.isConnected)
  .map({_MEASURE})"""


def _open(browser, path: Path):
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.goto(path.as_uri(), wait_until="load")
    page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
    page.click("svg[maidr]", force=True)
    page.keyboard.press("Enter")
    page.wait_for_timeout(1_500)
    return page, errors


def _step(page, key: str) -> str:
    """Press one key and read the announcement after the runtime updates."""
    page.keyboard.press(key)
    page.wait_for_timeout(500)
    return page.locator(_TEXT).inner_text()


def _same_box(one: dict, other: dict) -> bool:
    return all(
        one[key] == pytest.approx(other[key], abs=0.5)
        for key in ("left", "top", "width", "height")
    )


def _violins(tmp_path: Path, horizontal: bool) -> tuple[Path, dict, dict]:
    """Two quartile violins; the page, each group's line gids and its stops."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    import maidr
    from maidr.core.figure_manager import FigureManager

    sns = pytest.importorskip("seaborn")
    rng = np.random.default_rng(5)
    values = np.concatenate([rng.normal(10, 1, 60), rng.normal(30, 2, 60)])
    names = np.array(["first"] * 60 + ["second"] * 60)
    fig, ax = plt.subplots(figsize=(8, 5))
    path = tmp_path / "quartile_violins.html"
    try:
        if horizontal:
            sns.violinplot(x=values, y=names, inner="quart", ax=ax)
            ax.set(xlabel="Value", ylabel="Group")
        else:
            sns.violinplot(x=names, y=values, inner="quart", ax=ax)
            ax.set(xlabel="Group", ylabel="Value")
        maidr.save_html(fig, file=str(path), use_cdn=False)
        box = next(
            plot
            for plot in FigureManager.get_maidr(fig)._plots
            if plot.type.value == "violin_box"
        )
        gids = {
            row["z"]: {
                key: selector[key].split("id='", 1)[1].split("'", 1)[0]
                for key in ("q1", "q2", "q3")
            }
            for row, selector in zip(box.schema["data"], box.schema["selectors"])
        }
    finally:
        plt.close("all")

    stops = {}
    for name in ("first", "second"):
        group = values[names == name]
        q1, q2, q3 = np.percentile(group, [25, 50, 75])
        stops[name] = [
            ("Minimum", group.min(), None),
            ("25%", q1, "q1"),
            ("50%", q2, "q2"),
            ("75%", q3, "q3"),
            ("Maximum", group.max(), None),
        ]
    return path, gids, stops


def _spoken_value(value: float) -> str:
    """A value as maidr.js announces it: two decimals, trailing zeros cut."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


@pytest.mark.parametrize("horizontal", [False, True], ids=["vertical", "horizontal"])
def test_each_stop_is_announced_and_only_its_own_line_is_outlined(
    browser, tmp_path: Path, horizontal: bool
) -> None:
    path, gids, stops = _violins(tmp_path, horizontal)
    page, errors = _open(browser, path)
    # Along a violin, then across to the next one.
    along, across = (
        ("ArrowRight", "ArrowUp") if horizontal else ("ArrowUp", "ArrowRight")
    )
    # A horizontal layer is entered on the bottom violin, seaborn's last.
    order = ["second", "first"] if horizontal else ["first", "second"]
    try:
        drawn = {
            name: {
                key: page.locator(
                    f"g[id='{gid}'] > path:not([data-maidr-owned])"
                ).evaluate(_MEASURE)
                for key, gid in lines.items()
            }
            for name, lines in gids.items()
        }

        for index, name in enumerate(order):
            for position, (label, value, key) in enumerate(stops[name]):
                if index == 0 and position == 0:
                    spoken = _step(page, "ArrowRight")
                elif position == 0:
                    spoken = _step(page, across)
                else:
                    spoken = _step(page, along)
                assert f"Group is {name}, {label} Value is" in spoken, spoken
                assert spoken.endswith(f"Value is {_spoken_value(value)}"), spoken

                outlines = page.evaluate(_OUTLINES)
                if key == "q2":
                    assert len(outlines) == 1, spoken
                if key is None:
                    assert outlines == [], spoken
                for outline in outlines:
                    assert _same_box(outline, drawn[name][key]), spoken
        assert not errors, errors
    finally:
        page.close()
