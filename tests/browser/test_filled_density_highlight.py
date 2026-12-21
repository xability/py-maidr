"""A filled density's highlight sits on the point being announced.

A filled bivariate ``sns.kdeplot`` is read as the level curves of its density
and highlighted on its drawn bands: a curve names the region of the band that
starts at its level, whose outer edge it is
(``maidr/core/plot/filled_density.py``). maidr.js is not told where a point of
the curve is. It stands a marker for each along the element the series names,
by fitting the extent of the series' points to the extent of the element and
moving each point to the nearest edge.

That is right only when the element spans what the curve spans, which a band
written as one ``<path>`` does not once a level is crossed twice -- so a band
of several regions is written as one ``<path>`` per region. It is right for a
top level with no band above it only because maidr.js gives each of the
series naming one element the subpath that is its own.

Neither can be seen from the page's markup. This drives the shipped bundle
and holds every marker it stood to the place its point is drawn.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

#: Installed on `window` by the bundle once the inlined JavaScript has parsed.
_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Every marker the core stood along the layers' elements, hidden or shown,
#: in the order it made them: series by series, point by point.
_MARKERS = """() => [...document.querySelectorAll("svg circle[data-maidr-owned]")]
  .map((e) => [Number(e.getAttribute("cx")), Number(e.getAttribute("cy"))])"""


def _save(tmp_path, draw) -> tuple[Path, list]:
    """Draw a filled density and save it.

    Returns the page and, for each highlighted series of each layer in turn,
    where its points are drawn: in the SVG's points, y running down from the
    top, which is where the core places a marker.
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    import maidr
    from maidr.core.figure_manager import FigureManager

    plt.close("all")
    draw()
    fig = plt.gcf()
    path = tmp_path / "density.html"
    try:
        # Bundled rather than CDN: the shipped bundle is the thing under test.
        maidr.save_html(fig, file=str(path), use_cdn=False)
        drawn = []
        for plot in FigureManager.get_maidr(fig).plots:
            schema = plot.schema
            for selector, curve in zip(schema["selectors"], schema["data"]):
                if not selector:
                    continue
                points = np.array([[p["x"], p["y"]] for p in curve])
                at = plot.ax.transData.transform(points) * 72 / fig.dpi
                at[:, 1] = fig.get_figheight() * 72 - at[:, 1]
                drawn.append(at)
    finally:
        plt.close("all")
    return path, drawn


def _markers(browser, chart: Path):
    """Open a chart, enter it, and return every marker and the page's errors."""
    import numpy as np

    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    try:
        page.goto(chart.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.click("svg[maidr]", force=True)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1_500)
        return np.array(page.evaluate(_MARKERS)).reshape(-1, 2), errors
    finally:
        page.close()


def _frame():
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(0)
    n = 90
    return pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "y": rng.normal(size=n),
            "g": rng.choice(list("abc"), n),
            "h": rng.choice(["u", "v"], n),
        }
    )


def _two_peaks():
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "x": np.r_[rng.normal(-3, 1, 60), rng.normal(3, 1, 60)],
            "y": rng.normal(size=120),
        }
    )


def _kdeplot(frame, **kwargs):
    import seaborn as sns

    return lambda: sns.kdeplot(frame, x="x", y="y", fill=True, **kwargs)


@pytest.mark.parametrize(
    ("name", "draw", "series"),
    [
        # Ten curves; the lowest level is crossed twice, so its band is two
        # regions and each island has a path of its own.
        ("an island", lambda: _kdeplot(_frame())(), 10),
        # Two sets, a layer each.
        ("hue", lambda: _kdeplot(_frame(), hue="h")(), 17),
        # Most levels crossed twice.
        ("two peaks", lambda: _kdeplot(_two_peaks())(), None),
        # Three curves and two bands: the top curve shares the last band's
        # path with the curve below it.
        ("no band above", lambda: _kdeplot(_frame(), levels=[0.2, 0.5, 0.8])(), 3),
        # Several top curves, each a hole of a region of the last band.
        (
            "no band above, two peaks",
            lambda: _kdeplot(_two_peaks(), levels=[0.3, 0.6, 0.9])(),
            None,
        ),
        # The lowest level leaves the grid: two of its curves have no
        # selector, and the rest are placed as ever.
        ("cut by the border", lambda: _kdeplot(_frame(), cut=0)(), 9),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_every_marker_is_where_its_point_is_drawn(
    browser, tmp_path, name, draw, series
):
    import numpy as np

    chart, drawn = _save(tmp_path, draw)
    if series is not None:
        assert len(drawn) == series
    assert drawn, "no series was given a selector"

    markers, errors = _markers(browser, chart)

    expected = np.concatenate(drawn)
    assert len(markers) == len(
        expected
    ), f"{len(markers)} markers stood for {len(expected)} points"
    # Measured: under a millionth of a point. Half a point is the tolerance
    # the other highlight tests hold a marker to.
    assert float(np.abs(markers - expected).max()) < 0.5
    assert not errors, errors
