"""A wide-form violin is announced by its column names.

``tests/core/plot/test_violin_wide_form_names.py`` pins the names in the
schema. This drives the shipped bundle to check what a reader hears: maidr.js
reads the box layer's ``z`` as the violin's label on the category axis.
Measured on ``origin/main`` (479bc69) for ``sns.violinplot(data=wide)`` with
columns ``y`` and ``z``: "X is y_y, Minimum Y is -1.27", then "X is z_z".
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
    wide = pd.DataFrame({"y": rng.normal(size=40), "z": rng.normal(size=40)})
    fig, ax = plt.subplots()
    sns.violinplot(data=wide, ax=ax)
    path = tmp_path / "violin_wide.html"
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


def test_each_violin_is_announced_by_its_column(browser, tmp_path):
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
        assert spoken.startswith("X is y,"), spoken
        spoken = _step(page, "ArrowRight")
        assert spoken.startswith("X is z,"), spoken
        assert "y_y" not in spoken and "z_z" not in spoken, spoken
        assert not errors, errors
    finally:
        page.close()
