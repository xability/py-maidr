"""maidr.js words the bins of a stacked histogram and a histogram2d (#1040).

py-maidr named such a bin in text, ``2024-01-01 08:00 through 2024-01-01
09:00``: English words and ISO dates, whatever the reader reads in. It now
also hands maidr.js the bin's edges, which the bundled maidr.js (5.0.0) words
itself, in the reader's language and each edge in the axis's format. These
read the saved page in Chromium and hold the announcement to maidr.js's
wording of a date, in the axis's date format, which the text cannot produce.

The words are maidr.js's too: ``0 bis 2`` with its German pack,
``locale-de.js``, loaded. py-maidr does not ship the pack, and maidr.js
stays in English without it, so the language itself is not read here.

plotly.js is linked from ``cdn.plot.ly``; the page is handed the copy the
installed ``plotly`` package ships instead, so nothing here needs a network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

import maidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: Whether the announcement is something other than ``prev``, and not empty.
_ANNOUNCED = f"""(prev) => {{
  const text = document.querySelector("{_TEXT}")?.innerText || "";
  return text !== "" && text !== prev;
}}"""

WHEN = pd.date_range("2024-01-01 08:10", periods=12, freq="25min")


def _read(browser, fig, tmp_path: Path, keys: list[str]) -> list[str]:
    """What the chart announces on each of ``keys``."""
    path = tmp_path / "chart.html"
    maidr.save_html(fig, file=str(path), use_cdn=False)
    context = browser.new_context(locale="en-US")
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.route(
        re.compile(r"^https://cdn\.plot\.ly/"),
        lambda route: route.fulfill(
            path=str(_PLOTLY_JS), content_type="application/javascript"
        ),
    )
    try:
        page.goto(path.as_uri(), wait_until="load", timeout=60_000)
        page.wait_for_selector("[tabindex='0']", state="attached", timeout=30_000)
        page.focus("[tabindex='0']")
        page.wait_for_function(_ANNOUNCED, arg="", timeout=10_000)
        spoken = []
        for key in keys:
            before = page.evaluate(f"document.querySelector('{_TEXT}').innerText")
            page.keyboard.press(key)
            page.wait_for_function(_ANNOUNCED, arg=before, timeout=10_000)
            spoken.append(page.evaluate(f"document.querySelector('{_TEXT}').innerText"))
        assert not errors, errors
        return spoken
    finally:
        context.close()


@pytest.mark.parametrize(
    ("binned", "first"),
    [
        ("x", "X is 1/1/2024, 8:00 AM through 1/1/2024, 9:00 AM, Y is 2"),
        ("y", "Y is 1/1/2024, 8:00 AM through 1/1/2024, 9:00 AM, X is 2"),
    ],
    ids=["upright", "sideways"],
)
def test_a_stacks_bin_of_dates_is_read_in_the_axis_date_format(
    browser, tmp_path, binned, first
):
    fig = go.Figure(
        [
            go.Histogram(**{binned: WHEN[:6]}, name="a"),
            go.Histogram(**{binned: WHEN[4:]}, name="b"),
        ],
        layout={"barmode": "stack"},
    )
    (spoken,) = _read(browser, fig, tmp_path, ["ArrowRight"])

    # The text py-maidr writes says 2024-01-01 08:00 through 2024-01-01 09:00.
    assert spoken.startswith(first), spoken


def test_a_histogram2ds_columns_and_rows_are_read_from_their_edges(browser, tmp_path):
    fig = go.Figure(
        go.Histogram2d(x=WHEN, y=WHEN + pd.Timedelta(days=1), ybins={"size": 7.2e6})
    )
    spoken = _read(browser, fig, tmp_path, ["ArrowRight", "ArrowUp"])

    assert spoken[0].startswith(
        "X is 1/1/2024, 8:00 AM through 1/1/2024, 10:00 AM, "
        "Y is 1/2/2024, 8:00 AM through 1/2/2024, 10:00 AM"
    ), spoken
    assert spoken[1].startswith(
        "X is 1/1/2024, 8:00 AM through 1/1/2024, 10:00 AM, "
        "Y is 1/2/2024, 10:00 AM through 1/2/2024, 12:00 PM"
    ), spoken
