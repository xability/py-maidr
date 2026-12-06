"""A violin's density layer is announced by the violin's category.

``tests/core/plot/test_violin_kde_group_names.py`` pins the names in the
schema. This drives the shipped bundle to check what a reader hears when one
group has no variance (seaborn draws it as a flat line, with no body).
Measured on ``origin/main`` (479bc69), categories ``a``, ``b``, ``c`` with
``b`` constant: the box layer announced "g is a", and Page Up to the density
layer announced "violin plot at g is Group 1", then "g is Group 2" for ``c``.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"


def _chart(tmp_path):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd
    import seaborn as sns

    import maidr

    rng = np.random.default_rng(0)
    frame = pd.DataFrame(
        {"g": np.repeat(["a", "b", "c"], 20), "y": rng.normal(size=60)}
    )
    frame.loc[frame["g"] == "b", "y"] = 1.0
    fig, ax = plt.subplots()
    sns.violinplot(frame, x="g", y="y", ax=ax)
    path = tmp_path / "violin_flat_group.html"
    try:
        # Bundled rather than CDN: the shipped bundle is the thing under test.
        maidr.save_html(fig, file=str(path), use_cdn=False)
    finally:
        plt.close("all")
    return path


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(500)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def test_the_density_layer_names_each_violin_by_category(browser, tmp_path):
    chart = _chart(tmp_path)
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.click("svg[maidr]", force=True)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1_500)

        spoken = _step(page, "ArrowRight")
        assert spoken.startswith("g is a,"), spoken

        spoken = _step(page, "PageUp")
        assert "Layer 2 of 2" in spoken and "g is a," in spoken, spoken
        # The next body is c's: b has none.
        spoken = _step(page, "ArrowRight")
        assert spoken.startswith("g is c,"), spoken
        assert "Group" not in spoken, spoken
        assert not errors, errors
    finally:
        page.close()
