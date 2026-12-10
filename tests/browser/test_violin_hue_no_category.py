"""What a reader hears on ``sns.violinplot(y=values, hue=levels)``.

``tests/core/plot/test_violin_hue_no_category.py`` pins the schema. This
drives the bundled maidr.js (5.0.0) through it. Measured on ``origin/main``
(e2c68eb), two hue levels "first" (around 10) and "second" (around 30), no
category, vertical:

    box layer     Level is Violin, Minimum Value is 8
                  Level is Violin, 25% Value is 9.75
                  Level is Violin, 50% Value is 19.38     (no outline)
                  ArrowRight: No more data to display
    density layer Level is Group 1, ... / Level is Group 2, ...

one pooled violin whose median lies between the two drawn ones, and density
bodies named by number. Split, the pooled median was outlined on the first
level's median line. Now each level is a violin of its own: its quartiles are
its own, its median is outlined on its own median line, and the density layer
names the same violin.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"
_HIGHLIGHTS = "[id^='maidr-highlight']"

_MEASURE = """(element) => {
  const rect = element.getBoundingClientRect();
  return {left: rect.left, top: rect.top, width: rect.width, height: rect.height};
}"""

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


def _same_centre(one: dict, other: dict) -> bool:
    """Whether two boxes share a centre. The median is one point, drawn as a
    marker, so its path has no extent and its outline is a ring around it."""
    return all(
        one[start] + one[size] / 2
        == pytest.approx(other[start] + other[size] / 2, abs=0.5)
        for start, size in (("left", "width"), ("top", "height"))
    )


def _spoken_value(value: float) -> str:
    """A value as maidr.js announces it: two decimals, trailing zeros cut."""
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _chart(tmp_path: Path, horizontal: bool, split: bool) -> tuple[Path, dict, dict]:
    """Two hue levels and no category; the page, median gids and quartiles."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    import maidr
    from maidr.core.figure_manager import FigureManager

    sns = pytest.importorskip("seaborn")
    rng = np.random.default_rng(5)
    values = np.concatenate([rng.normal(10, 1, 60), rng.normal(30, 2, 60)])
    levels = np.array(["first"] * 60 + ["second"] * 60)
    fig, ax = plt.subplots(figsize=(8, 5))
    path = tmp_path / "violin_hue_levels.html"
    try:
        if horizontal:
            sns.violinplot(x=values, hue=levels, split=split, ax=ax)
            ax.set(xlabel="Value", ylabel="Level")
        else:
            sns.violinplot(y=values, hue=levels, split=split, ax=ax)
            ax.set(xlabel="Level", ylabel="Value")
        maidr.save_html(fig, file=str(path), use_cdn=False)
        box = next(
            plot
            for plot in FigureManager.get_maidr(fig)._plots
            if plot.type.value == "violin_box"
        )
        medians = {
            row["z"]: selector["q2"].split("id='", 1)[1].split("'", 1)[0]
            for row, selector in zip(box.schema["data"], box.schema["selectors"])
        }
    finally:
        plt.close("all")

    stops = {
        name: np.percentile(values[levels == name], [25, 50])
        for name in ("first", "second")
    }
    return path, medians, stops


@pytest.mark.parametrize(
    ("horizontal", "split"),
    [(False, False), (True, False), (False, True)],
    ids=["vertical", "horizontal", "split"],
)
def test_each_hue_level_is_read_and_outlined_as_its_own_violin(
    browser, tmp_path: Path, horizontal: bool, split: bool
) -> None:
    path, medians, stops = _chart(tmp_path, horizontal, split)
    page, errors = _open(browser, path)
    along, across, back = (
        ("ArrowRight", "ArrowUp", "ArrowDown")
        if horizontal
        else ("ArrowUp", "ArrowRight", "ArrowLeft")
    )
    # A horizontal layer is entered on the bottom violin, seaborn's last.
    order = ["second", "first"] if horizontal else ["first", "second"]
    try:
        drawn = {
            name: page.locator(
                f"g[id='{gid}'] > path:not([data-maidr-owned])"
            ).evaluate(_MEASURE)
            for name, gid in medians.items()
        }

        for index, name in enumerate(order):
            spoken = _step(page, "ArrowRight" if index == 0 else across)
            assert f"Level is {name}, Minimum Value is" in spoken, spoken

            q1, q2 = stops[name]
            spoken = _step(page, along)
            assert spoken == f"Level is {name}, 25% Value is {_spoken_value(q1)}"
            spoken = _step(page, along)
            assert spoken == f"Level is {name}, 50% Value is {_spoken_value(q2)}"

            outlines = page.evaluate(_OUTLINES)
            assert len(outlines) == 1, spoken
            assert _same_centre(outlines[0], drawn[name]), spoken

        # The density layer names the violin the box layer was on, and the
        # other one by its level as well.
        spoken = _step(page, "PageUp")
        assert f"Level is {order[-1]}," in spoken, spoken
        spoken = _step(page, back)
        assert spoken.startswith(f"Level is {order[0]},"), spoken
        assert "Group" not in spoken, spoken
        assert not errors, errors
    finally:
        page.close()
