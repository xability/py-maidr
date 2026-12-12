"""A candlestick with a gap outlines each candle's own wick.

A row of NaN prices leaves a candle out, and each candle after it names its
paths by position. maidr.js resolves those selectors one at a time and puts
a copy of each element straight after it before resolving the next. On
``origin/main`` (479bc69), with the bundled maidr.js 4.18.1, ``:nth-child(n)``
counted those copies: walking the highs of eight candles with one gap, every
candle after the first was outlined on another wick. This walks the highs
and lows and holds each outline to the wick the candle's selector named in
the page before maidr.js copied anything.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000
_TEXT = "#maidr-text-container"

#: Each emitted candle's own body and wicks, as drawn, before focus.
_ARM = r"""() => {
  const svg = document.querySelector('svg[maidr]');
  const schema = JSON.parse(svg.getAttribute('maidr'));
  const key = (e) => e.getAttribute('d');
  let layer = null;
  for (const row of schema.subplots) for (const cell of row)
    for (const l of cell.layers) if (l.type === 'candlestick') layer = l;
  const one = (s) => {
    const found = document.querySelectorAll(s);
    return found.length === 1 ? key(found[0]) : null;
  };
  const s = layer.selectors;
  window.__candles = layer.data.map((d, i) => ({
    date: String(d.value).slice(0, 10),
    high: one(s.wickHigh[i]),
    low: one(s.wickLow[i]),
  }));
  window.__key = key;
}"""

_OUTLINED = r"""() => [...document.querySelectorAll('svg [data-maidr-owned]')]
  .filter(e => getComputedStyle(e).visibility !== 'hidden'
    && e.getAttribute('visibility') !== 'hidden' && e.tagName === 'path')
  .map(e => window.__key(e))"""


def _save(tmp_path: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    import maidr

    mpf = pytest.importorskip("mplfinance")
    opens = np.array([10, 11, 12, 11, 10, 11, 12, 13.0])
    frame = pd.DataFrame(
        {"Open": opens, "High": opens + 2, "Low": opens - 2, "Close": opens + 1},
        index=pd.date_range("2024-01-01", periods=len(opens)),
    )
    frame.iloc[3] = np.nan
    figure, _ = mpf.plot(frame, type="candle", returnfig=True)
    path = tmp_path / "candles.html"
    try:
        maidr.save_html(figure, file=str(path), use_cdn=False)
    finally:
        plt.close("all")
    return path


def test_each_candle_after_a_gap_outlines_its_own_wicks(browser, tmp_path):
    chart = _save(tmp_path)
    page = browser.new_page()
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.evaluate(_ARM)
        page.click("svg[maidr]", force=True)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1_500)
        candles = page.evaluate("window.__candles")
        assert len(candles) == 7 and all(c["high"] and c["low"] for c in candles)

        # Right onto the first candle, Up to its high, along every high, then
        # down to the lows and back along them.
        keys = ["ArrowRight", "ArrowUp"] + ["ArrowRight"] * 6
        keys += ["ArrowDown"] * 3 + ["ArrowLeft"] * 6
        checked = {"high": 0, "low": 0}
        for key in keys:
            page.keyboard.press(key)
            page.wait_for_timeout(300)
            text = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""
            section = (
                "high"
                if "high Price" in text
                else "low"
                if "low Price" in text
                else None
            )
            if section is None:
                continue
            (candle,) = [c for c in candles if c["date"] in text]
            assert page.evaluate(_OUTLINED) == [candle[section]], text
            checked[section] += 1
        assert checked == {"high": 7, "low": 7}
    finally:
        page.close()
