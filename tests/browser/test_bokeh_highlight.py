"""A Bokeh chart is read from the keyboard, and highlights what it reads.

Bokeh draws to a ``<canvas>``, so MAIDR's CSS-selector highlight cannot
reach it. The page answers MAIDR's ``onNavigate`` instead, by selecting the
announced row of the renderer's data source, or by moving a cursor glyph
onto a line. These drive the shipped bundle over saved pages and read both
halves back: what MAIDR announces, and what the Bokeh document now shows.

Pages are saved with ``use_cdn=False``, which inlines BokehJS from the
installed package. A page that links ``cdn.bokeh.org`` instead is handed the
copy the installed ``bokeh`` package ships -- the same build, since the page
links the installed version -- so nothing here needs a network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

bokeh = pytest.importorskip("bokeh")

#: The BokehJS bundles the installed package ships, by name.
_BOKEH_JS = Path(bokeh.__file__).parent / "server" / "static" / "js"
_BOKEH_CDN = re.compile(
    r"^https://cdn\.bokeh\.org/bokeh/release/(bokeh[a-z-]*)-[^/]+\.min\.js$"
)

_BUNDLE_READY = "() => window.maidrLive !== undefined"
_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: How many MAIDR instances the page mounted.
_INSTANCES = """() => document
  .querySelectorAll('article[id^="maidr-article"]').length"""

#: A renderer's selected source rows, by model id.
_SELECTED = """(id) => {
  for (const doc of Bokeh.documents) {
    const model = doc.get_model_by_id(id);
    if (model) return [...model.data_source.selected.indices];
  }
  return null;
}"""

#: Whether a renderer is muted, by model id.
_MUTED = """(id) => {
  for (const doc of Bokeh.documents) {
    const model = doc.get_model_by_id(id);
    if (model) return model.muted;
  }
  return null;
}"""

#: Where the highlight cursor sits, or null when it is not drawn.
_CURSOR = """() => {
  for (const doc of Bokeh.documents) {
    for (const model of doc.all_models) {
      if (model.name === 'maidr-highlight-cursor') {
        const data = model.data_source.data;
        return data.x.length ? [data.x[0], data.y[0]] : null;
      }
    }
  }
  return undefined;
}"""


def _save(model, path: Path) -> Path:
    import maidr

    # Bundled rather than CDN: the shipped bundle is the thing under test.
    maidr.save_html(model, str(path), use_cdn=False)
    return path


def _local_bokeh(route) -> None:
    """Serve a BokehJS bundle from the installed package."""
    name = _BOKEH_CDN.match(route.request.url).group(1)
    route.fulfill(
        path=str(_BOKEH_JS / f"{name}.min.js"),
        content_type="application/javascript",
    )


def _open(browser, page_path: Path):
    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))

    page.route(_BOKEH_CDN, _local_bokeh)
    page.goto(page_path.as_uri(), wait_until="load")
    page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
    page.wait_for_selector('article[id^="maidr-article"]', timeout=_PARSE_TIMEOUT_MS)
    # The callback is handed over a couple of frames after the chart mounts.
    page.wait_for_timeout(500)
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    return page, errors


def _step(page, key: str) -> str:
    page.keyboard.press(key)
    page.wait_for_timeout(300)
    return page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""


def test_a_bar_selects_the_bar_it_announces(browser, tmp_path):
    from bokeh.plotting import figure

    p = figure(x_range=["a", "b", "c"], x_axis_label="Store", y_axis_label="Units")
    # Source rows out of the drawn order, so a highlight keyed on the wrong
    # one would land on a neighbour.
    renderer = p.vbar(x=["c", "a", "b"], top=[3, 1, 2], width=0.9)
    page, errors = _open(browser, _save(p, tmp_path / "bar.html"))
    try:
        assert page.evaluate(_INSTANCES) == 1

        assert _step(page, "ArrowRight") == "Store is a, Units is 1"
        assert page.evaluate(_SELECTED, renderer.id) == [1]

        assert _step(page, "ArrowRight") == "Store is b, Units is 2"
        assert page.evaluate(_SELECTED, renderer.id) == [2]

        assert _step(page, "ArrowRight") == "Store is c, Units is 3"
        assert page.evaluate(_SELECTED, renderer.id) == [0]
        assert not errors, errors
    finally:
        page.close()


def test_a_line_cursor_follows_the_series_being_read(browser, tmp_path):
    from bokeh.plotting import figure

    p = figure()
    p.line([1, 2, 3], [1, 2, 3], legend_label="up")
    p.line([1, 2, 3], [8, 7, 6], legend_label="down")
    renderers_before = list(p.renderers)
    page, errors = _open(browser, _save(p, tmp_path / "line.html"))
    try:
        # The cursor was only lent to the document for serializing.
        assert list(p.renderers) == renderers_before

        assert _step(page, "ArrowRight") == "X is 1, Y is 1, Group is up"
        assert page.evaluate(_CURSOR) == [1, 1]

        assert _step(page, "ArrowRight") == "X is 2, Y is 2, Group is up"
        assert page.evaluate(_CURSOR) == [2, 2]

        assert _step(page, "ArrowUp") == "X is 2, Y is 7, Group is down"
        assert page.evaluate(_CURSOR) == [2, 7]
        assert not errors, errors
    finally:
        page.close()


def test_a_scatter_selects_the_points_it_announces(browser, tmp_path):
    from bokeh.plotting import figure

    p = figure()
    renderer = p.scatter([3, 1, 2], [6, 4, 5])
    page, errors = _open(browser, _save(p, tmp_path / "scatter.html"))
    try:
        assert _step(page, "ArrowRight") == "X is 1, Y is 4"
        assert page.evaluate(_SELECTED, renderer.id) == [1]

        assert _step(page, "ArrowRight") == "X is 2, Y is 5"
        assert page.evaluate(_SELECTED, renderer.id) == [2]
        assert not errors, errors
    finally:
        page.close()


def test_a_group_s_view_selects_the_point_it_announces(browser, tmp_path):
    """maidr.js 5.2 makes a view per legend group out of the one layer and
    names a point there by its index into the whole layer's data, so the
    row selected is the announced point's own, not the nth of the source."""
    from bokeh.models import ColumnDataSource
    from bokeh.plotting import figure

    source = ColumnDataSource(
        {
            "x": [1, 2, 3, 4, 5, 6, 7],
            # The fourth row is not drawn, so rows and points part there.
            "y": [2, 5, 3, float("nan"), 7, 1, 4],
            "team": ["bay", "inlet", "bay", "cape", "inlet", "cape", "cape"],
            "mass": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0],
        }
    )
    p = figure(x_axis_label="Bill", y_axis_label="Depth")
    renderer = p.scatter("x", "y", source=source, size="mass", legend_group="team")
    page, errors = _open(browser, _save(p, tmp_path / "groups.html"))
    try:
        assert _step(page, "ArrowRight") == (
            "Bill is 1, Depth is 2, mass is 10, team is bay"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [0]

        assert _step(page, "PageUp") == (
            "Layer 2 of 4: team: bay at Bill is 1, Depth is 2, mass is 10"
        )
        assert _step(page, "PageUp") == (
            "Layer 3 of 4: team: cape at Bill is 6, Depth is 1, mass is 60"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [5]

        assert _step(page, "ArrowRight") == (
            "Bill is 7, Depth is 4, mass is 70, team is cape"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [6]

        assert _step(page, "PageUp") == (
            "Layer 4 of 4: team: inlet at Bill is 5, Depth is 7, mass is 50"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [4]
        assert not errors, errors
    finally:
        page.close()


def test_scatters_named_by_one_legend_select_in_their_own_renderer(
    browser, tmp_path
):
    """One ``scatter`` call per legend label is one layer of groups; the
    point read is selected in the renderer that drew it, the rest muted."""
    from bokeh.plotting import figure

    p = figure(x_axis_label="Bill", y_axis_label="Depth")
    bay = p.scatter([1, 3], [2, 3], legend_label="bay", color="red")
    cape = p.scatter([2, 5], [5, 7], legend_label="cape", color="blue")
    p.legend.title = "Team"
    page, errors = _open(browser, _save(p, tmp_path / "series.html"))
    try:
        assert _step(page, "ArrowRight") == "Bill is 1, Depth is 2, Team is bay"
        assert page.evaluate(_SELECTED, bay.id) == [0]
        assert page.evaluate(_MUTED, cape.id) is True

        assert _step(page, "ArrowRight") == "Bill is 2, Depth is 5, Team is cape"
        assert page.evaluate(_SELECTED, bay.id) == []
        assert page.evaluate(_SELECTED, cape.id) == [0]

        assert _step(page, "PageUp") == (
            "Layer 2 of 3: Team: bay at Bill is 1, Depth is 2"
        )
        assert _step(page, "PageUp") == (
            "Layer 3 of 3: Team: cape at Bill is 2, Depth is 5"
        )
        assert _step(page, "ArrowRight") == "Bill is 5, Depth is 7, Team is cape"
        assert page.evaluate(_SELECTED, cape.id) == [1]
        assert page.evaluate(_MUTED, bay.id) is True
        assert not errors, errors
    finally:
        page.close()


def test_a_heatmap_selects_the_cell_it_announces(browser, tmp_path):
    import pandas as pd
    from bokeh.plotting import figure
    from bokeh.transform import linear_cmap

    frame = pd.DataFrame(
        {"x": ["a", "b", "a", "b"], "y": ["u", "u", "v", "v"], "rate": [1, 2, 3, 4]}
    )
    p = figure(x_range=["a", "b"], y_range=["u", "v"])
    renderer = p.rect(
        x="x", y="y", width=1, height=1, source=frame,
        fill_color=linear_cmap("rate", "Viridis256", 1, 4),
    )
    page, errors = _open(browser, _save(p, tmp_path / "heat.html"))
    try:
        assert _step(page, "ArrowRight") == "X is a, Y is u, rate is 1"
        assert page.evaluate(_SELECTED, renderer.id) == [0]

        # Up is towards ``v``, the upper factor: source row 2.
        assert _step(page, "ArrowUp") == "X is a, Y is v, rate is 3"
        assert page.evaluate(_SELECTED, renderer.id) == [2]
        assert not errors, errors
    finally:
        page.close()


def test_a_stacked_bar_selects_the_segment_it_announces(browser, tmp_path):
    from bokeh.plotting import figure

    p = figure(x_range=["Apples", "Pears"])
    low, high = p.vbar_stack(
        ["2015", "2016"], x="fruit", width=0.9,
        source={"fruit": ["Apples", "Pears"], "2015": [2, 1], "2016": [5, 3]},
        legend_label=["2015", "2016"],
    )
    page, errors = _open(browser, _save(p, tmp_path / "stacked.html"))
    try:
        # The stack's legend has no title, so its series are named "Series",
        # as maidr.js's data table heads them (xability/maidr#1563).
        assert _step(page, "ArrowRight") == "X is Apples, Y is 2, Series is 2015"
        assert page.evaluate(_SELECTED, low.id) == [0]
        assert page.evaluate(_SELECTED, high.id) == []
        # Each series has a source of its own, so the other one is muted to
        # be dimmed with the rest of this one.
        assert page.evaluate(_MUTED, high.id) is True
        assert page.evaluate(_MUTED, low.id) is False

        assert _step(page, "ArrowUp") == "X is Apples, Y is 5, Series is 2016"
        assert page.evaluate(_SELECTED, low.id) == []
        assert page.evaluate(_SELECTED, high.id) == [0]
        assert page.evaluate(_MUTED, low.id) is True
        assert page.evaluate(_MUTED, high.id) is False

        # Leaving the chart leaves both as the author drew them.
        page.evaluate("document.activeElement.blur()")
        page.wait_for_timeout(300)
        assert page.evaluate(_MUTED, low.id) is False
        assert page.evaluate(_MUTED, high.id) is False
        assert not errors, errors
    finally:
        page.close()


#: How many pure-red pixels the page's canvases hold, shadow roots included.
_RED_PIXELS = """() => {
  let count = 0;
  const walk = (root) => root.querySelectorAll('*').forEach((el) => {
    if (el.shadowRoot) walk(el.shadowRoot);
    if (el.tagName !== 'CANVAS' || !el.width || !el.height) return;
    const px = el.getContext('2d').getImageData(0, 0, el.width, el.height).data;
    for (let i = 0; i < px.length; i += 4) {
      if (px[i] > 200 && px[i + 1] < 60 && px[i + 2] < 60 && px[i + 3] > 200) count++;
    }
  });
  walk(document);
  return count;
}"""


def test_markers_on_a_line_leave_the_line_drawn(browser, tmp_path):
    # One source for both, the usual way to mark a line's points in Bokeh.
    # Selecting its row would repaint the line with its nonselection glyph
    # and erase it from the chart while the reader is on a marker.
    from bokeh.models import ColumnDataSource
    from bokeh.plotting import figure

    source = ColumnDataSource({"x": [1, 2, 3, 4], "y": [1, 3, 2, 4]})
    p = figure(width=500, height=400)
    markers = p.scatter("x", "y", source=source, size=10, color="blue")
    p.line("x", "y", source=source, line_width=4, color="red")
    page, errors = _open(browser, _save(p, tmp_path / "shared.html"))
    try:
        drawn = page.evaluate(_RED_PIXELS)
        assert drawn > 500

        # The first layer is the scatter: its markers are the first renderer.
        assert _step(page, "ArrowRight") == "X is 1, Y is 1"
        assert page.evaluate(_CURSOR) == [1, 1]
        assert page.evaluate(_SELECTED, markers.id) == []
        # The ring may cover a little of the line; the line is still there.
        assert page.evaluate(_RED_PIXELS) > 0.8 * drawn

        assert _step(page, "ArrowRight") == "X is 2, Y is 3"
        assert page.evaluate(_CURSOR) == [2, 3]
        assert not errors, errors
    finally:
        page.close()


def test_reading_one_series_of_a_stack_dims_the_other(browser, tmp_path):
    # A stack built from a dict gives each series a source of its own, and
    # selecting a segment dimmed only its own series: every segment of the
    # other series stayed as bright as the one being read.
    from bokeh.plotting import figure

    p = figure(x_range=["Apples", "Pears"], width=500, height=400)
    p.vbar_stack(
        ["2015", "2016"], x="fruit", width=0.9, color=["blue", "red"],
        source={"fruit": ["Apples", "Pears"], "2015": [2, 1], "2016": [5, 3]},
    )
    page, errors = _open(browser, _save(p, tmp_path / "dimmed.html"))
    try:
        drawn = page.evaluate(_RED_PIXELS)
        assert drawn > 500

        # On a blue segment, no red one is drawn at full strength.
        assert _step(page, "ArrowRight") == "X is Apples, Y is 2, Series is 2015"
        assert page.evaluate(_RED_PIXELS) < 0.05 * drawn

        # On the red segment over Apples, it alone is: the one over Pears,
        # three eighths of the red, is dimmed.
        assert _step(page, "ArrowUp") == "X is Apples, Y is 5, Series is 2016"
        assert 0.4 * drawn < page.evaluate(_RED_PIXELS) < 0.8 * drawn
        assert not errors, errors
    finally:
        page.close()


def test_dodged_bars_on_one_source_ring_the_bar_announced(browser, tmp_path):
    # Both groups draw a bar from each row of the one source, so selecting
    # the row lit up both bars of the category being read.
    from bokeh.models import ColumnDataSource
    from bokeh.plotting import figure
    from bokeh.transform import dodge

    source = ColumnDataSource({"c": ["A", "B"], "v": [3, 5], "w": [1, 2]})
    p = figure(x_range=["A", "B"], x_axis_label="Store", y_axis_label="Units")
    left = p.vbar(
        x=dodge("c", -0.2, range=p.x_range), top="v", width=0.3, source=source,
        legend_label="v",
    )
    p.vbar(
        x=dodge("c", 0.2, range=p.x_range), top="w", width=0.3, source=source,
        legend_label="w",
    )
    page, errors = _open(browser, _save(p, tmp_path / "dodged.html"))
    try:
        assert _step(page, "ArrowRight").startswith("Store is A, Units is 3")
        assert page.evaluate(_CURSOR) == [["A", -0.2], 3]
        assert page.evaluate(_SELECTED, left.id) == []

        assert _step(page, "ArrowUp").startswith("Store is A, Units is 1")
        assert page.evaluate(_CURSOR) == [["A", 0.2], 1]
        assert not errors, errors
    finally:
        page.close()


def test_leaving_a_subplot_clears_the_highlight(browser, tmp_path):
    from bokeh.layouts import gridplot
    from bokeh.plotting import figure

    left = figure(x_range=["a", "b"], title="left")
    bars = left.vbar(x=["a", "b"], top=[1, 2], width=0.8)
    right = figure(title="right")
    right.line([1, 2, 3], [3, 1, 2])
    grid = _save(gridplot([[left, right]]), tmp_path / "grid.html")
    page, errors = _open(browser, grid)
    try:
        assert page.evaluate(_INSTANCES) == 1
        assert _step(page, "Enter").startswith("Entered subplot 1 of 2, left")
        assert _step(page, "ArrowRight") == "X is a, Y is 1"
        assert page.evaluate(_SELECTED, bars.id) == [0]

        # Back to the figure overview: MAIDR reports ``null``, and the
        # highlight must not follow the reader to the other panel.
        assert _step(page, "Escape").startswith(
            "Returned to figure overview, subplot 1 of 2, left"
        )
        assert page.evaluate(_SELECTED, bars.id) == []

        # The overview retains the subplot we just left.
        assert _step(page, "ArrowRight").startswith("Subplot 2 of 2, right")
        assert page.evaluate(_SELECTED, bars.id) == []
        assert _step(page, "Enter").startswith("Entered subplot 2 of 2, right")
        assert _step(page, "ArrowRight") == "X is 1, Y is 3"
        assert page.evaluate(_CURSOR) == [1, 3]
        assert not errors, errors
    finally:
        page.close()


#: ``maidr.js`` as jsDelivr would serve it; the shipped bundle stands in.
_MAIDR_CDN = re.compile(r"^https://cdn\.jsdelivr\.net/npm/maidr@[^/]+/dist/maidr\.js$")
_BUNDLE = Path(__file__).parents[2] / "maidr" / "static" / "maidr.js"


@pytest.mark.parametrize("use_cdn", [True, "auto"])
def test_a_chart_beside_a_matplotlib_chart_is_bound(browser, tmp_path, use_cdn):
    # maidr.js reads ``maidr-data`` on its first scan only when the page has
    # no ``[maidr]`` chart; beside a matplotlib one it skipped the Bokeh
    # chart, which was then drawn with no keyboard access at all.
    import matplotlib.pyplot as plt
    from bokeh.plotting import figure
    from htmltools import HTMLDocument

    import maidr

    p = figure(x_range=["a", "b"], x_axis_label="Store", y_axis_label="Units")
    renderer = p.vbar(x=["a", "b"], top=[7, 3], width=0.9)
    fig, ax = plt.subplots()
    ax.bar(["x", "y"], [1, 2])
    path = tmp_path / "mixed.html"
    HTMLDocument(
        maidr.render(p, use_cdn=use_cdn), maidr.render(ax, use_cdn=use_cdn), lang="en"
    ).save_html(str(path), libdir="lib")
    plt.close(fig)

    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.route(_BOKEH_CDN, _local_bokeh)
    page.route(
        _MAIDR_CDN,
        lambda route: route.fulfill(
            path=str(_BUNDLE), content_type="application/javascript"
        ),
    )
    try:
        page.goto(path.as_uri(), wait_until="load")
        page.wait_for_function(
            f"() => ({_INSTANCES})() === 2", timeout=_PARSE_TIMEOUT_MS
        )
        page.wait_for_timeout(500)
        page.evaluate(
            """() => document.querySelector('[maidr-data]')
                .closest('article').querySelector('[tabindex="0"]').focus()"""
        )
        page.wait_for_timeout(400)

        assert _step(page, "ArrowRight") == "Store is a, Units is 7"
        assert page.evaluate(_SELECTED, renderer.id) == [0]
        assert not errors, errors
    finally:
        page.close()


def test_up_and_down_between_subplots_follow_the_page(browser, tmp_path):
    # A Bokeh plot is drawn where no selector reaches, and with nothing to
    # measure MAIDR takes row 0 for the bottom row: from the top plot,
    # ArrowDown said there was nothing below and ArrowUp went down.
    from bokeh.layouts import column, row
    from bokeh.plotting import figure

    def plot(title):
        p = figure(title=title, width=300, height=200)
        p.line([1, 2, 3], [1, 3, 2])
        return p

    layout = column(row(plot("top left"), plot("top right")), plot("bottom left"))
    page, errors = _open(browser, _save(layout, tmp_path / "column.html"))
    try:
        assert _step(page, "ArrowRight").startswith("Subplot 1 of 4, top left")
        assert _step(page, "ArrowDown").startswith("Subplot 3 of 4, bottom left")
        assert _step(page, "ArrowDown") == "No more subplots to display"
        assert _step(page, "ArrowUp").startswith("Subplot 1 of 4, top left")
        assert _step(page, "ArrowUp") == "No more subplots to display"
        assert _step(page, "ArrowRight").startswith("Subplot 2 of 4, top right")
        # The gap under ``top right`` is a subplot with nothing in it.
        assert _step(page, "ArrowDown").startswith("Subplot 4 of 4 is empty")
        assert not errors, errors
    finally:
        page.close()


def test_a_pie_selects_the_slice_it_announces_walking_clockwise(browser, tmp_path):
    # Bokeh draws the usual ``cumsum`` pie counterclockwise from 3 o'clock,
    # so Right, which walks clockwise, starts on the row drawn last.
    import math

    from bokeh.models import ColumnDataSource
    from bokeh.plotting import figure
    from bokeh.transform import cumsum

    source = ColumnDataSource(
        {
            "fruit": ["Apples", "Pears", "Plums"],
            "count": [5, 3, 2],
            "angle": [c / 10 * 2 * math.pi for c in (5, 3, 2)],
        }
    )
    p = figure()
    renderer = p.wedge(
        x=0, y=0, radius=1, source=source, legend_field="fruit",
        start_angle=cumsum("angle", include_zero=True), end_angle=cumsum("angle"),
    )
    page, errors = _open(browser, _save(p, tmp_path / "pie.html"))
    try:
        assert _step(page, "ArrowRight").startswith("fruit is Plums, count is 2")
        assert page.evaluate(_SELECTED, renderer.id) == [2]

        assert _step(page, "ArrowRight").startswith("fruit is Pears, count is 3")
        assert page.evaluate(_SELECTED, renderer.id) == [1]

        assert _step(page, "ArrowRight").startswith("fruit is Apples, count is 5")
        assert page.evaluate(_SELECTED, renderer.id) == [0]
        assert not errors, errors
    finally:
        page.close()


def test_an_harea_cursor_sits_on_the_bands_right_edge(browser, tmp_path):
    from bokeh.plotting import figure

    p = figure(x_axis_label="Depth", y_axis_label="Level")
    p.harea(y=[1, 2, 3], x1=0, x2=[2, 4, 3])
    page, errors = _open(browser, _save(p, tmp_path / "harea.html"))
    try:
        assert _step(page, "ArrowRight").startswith("Level is 1, Depth is 2")
        assert page.evaluate(_CURSOR) == [2, 1]

        # Up, to the level drawn above: the layer says it is drawn on its
        # side, and maidr.js moves along such a band with Up and Down
        # (xability/maidr#1711). Right moved along it before.
        assert _step(page, "ArrowUp").startswith("Level is 2, Depth is 4")
        assert page.evaluate(_CURSOR) == [4, 2]
        assert not errors, errors
    finally:
        page.close()


def test_a_candlestick_selects_the_wick_and_body_it_announces(browser, tmp_path):
    import pandas as pd
    from bokeh.plotting import figure

    df = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=3),
            "open": [10.0, 12.0, 11.0],
            "close": [12.0, 11.0, 13.0],
            "high": [13.0, 13.5, 14.0],
            "low": [9.0, 10.0, 10.5],
        }
    )
    inc, dec = df.close > df.open, df.open > df.close
    p = figure(x_axis_type="datetime", x_axis_label="Day", y_axis_label="Price")
    wick = p.segment(df.date, df.high, df.date, df.low, color="black")
    falling = p.vbar(df.date[dec], 43200000, df.open[dec], df.close[dec])
    rising = p.vbar(df.date[inc], 43200000, df.open[inc], df.close[inc])
    page, errors = _open(browser, _save(p, tmp_path / "candles.html"))
    try:
        assert _step(page, "ArrowRight") == (
            "Day is 2024-01-01, close Price is 12, trend is bull"
        )
        assert page.evaluate(_SELECTED, wick.id) == [0]
        assert page.evaluate(_SELECTED, rising.id) == [0]
        assert page.evaluate(_SELECTED, falling.id) == []
        # The falling bodies are drawn from a source of their own: muted,
        # they are dimmed with every other candle.
        assert page.evaluate(_MUTED, falling.id) is True
        assert page.evaluate(_MUTED, rising.id) is False
        assert page.evaluate(_MUTED, wick.id) is False

        assert _step(page, "ArrowRight").startswith(
            "Day is 2024-01-02, close Price is 11, trend is bear"
        )
        assert page.evaluate(_SELECTED, wick.id) == [1]
        assert page.evaluate(_SELECTED, falling.id) == [0]
        assert page.evaluate(_SELECTED, rising.id) == []
        assert page.evaluate(_MUTED, rising.id) is True
        assert page.evaluate(_MUTED, falling.id) is False

        # Moving between prices of one candle keeps it highlighted.
        assert _step(page, "ArrowUp").startswith("Day is 2024-01-02, open Price is 12")
        assert page.evaluate(_SELECTED, wick.id) == [1]
        assert page.evaluate(_SELECTED, falling.id) == [0]
        assert not errors, errors
    finally:
        page.close()


def test_a_gantt_selects_the_task_it_announces(browser, tmp_path):
    import pandas as pd
    from bokeh.plotting import figure

    day = pd.Timestamp
    p = figure(
        y_range=["Test", "Build", "Design"], x_axis_type="datetime",
        x_axis_label="Date", y_axis_label="Task",
    )
    # Source rows top lane first; the lanes run bottom to top on screen.
    renderer = p.hbar(
        y=["Design", "Build", "Build", "Test"],
        left=[day("2024-01-01"), day("2024-01-05"), day("2024-01-10"),
              day("2024-01-12")],
        right=[day("2024-01-05"), day("2024-01-08"), day("2024-01-12"),
               day("2024-01-15")],
        height=0.5,
    )
    page, errors = _open(browser, _save(p, tmp_path / "gantt.html"))
    try:
        # The bottom lane first, its ends spelled back as dates.
        assert _step(page, "ArrowRight") == (
            "Task is Test, Date is 2024-01-12 through 2024-01-15, Length is 3 days"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [3]

        assert _step(page, "ArrowUp") == (
            "Task is Build, Date is 2024-01-05 through 2024-01-08, Length is 3 days"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [1]

        assert _step(page, "ArrowRight") == (
            "Task is Build, Date is 2024-01-10 through 2024-01-12, Length is 2 days"
        )
        assert page.evaluate(_SELECTED, renderer.id) == [2]
        assert not errors, errors
    finally:
        page.close()


def test_a_hexbin_selects_the_tile_it_announces(browser, tmp_path):
    import numpy as np
    from bokeh.plotting import figure

    p = figure(match_aspect=True)
    renderer, _ = p.hexbin(
        np.array([0, 0.1, 1, 2, 2.1, 2.2, -1]),
        np.array([0, 0.1, 1, 0, 0.1, 0, 1]),
        size=0.5,
    )
    page, errors = _open(browser, _save(p, tmp_path / "hexbin.html"))
    try:
        assert _step(page, "ArrowRight") == "X is 0, Y is 0, count is 2"
        assert page.evaluate(_SELECTED, renderer.id) == [0]

        assert _step(page, "ArrowRight") == "X is 1.73, Y is 0, count is 2"
        assert page.evaluate(_SELECTED, renderer.id) == [1]

        # Up lands on the nearest tile of the staggered row above.
        assert _step(page, "ArrowUp") == "X is 1.3, Y is 0.75, count is 1"
        assert page.evaluate(_SELECTED, renderer.id) == [2]
        assert not errors, errors
    finally:
        page.close()


def test_an_image_cursor_rings_the_cell_it_announces(browser, tmp_path):
    import numpy as np
    from bokeh.plotting import figure

    p = figure()
    p.image(image=[np.array([[1, 2], [3, 4]])], x=0, y=0, dw=2, dh=2,
            palette="Viridis256")
    page, errors = _open(browser, _save(p, tmp_path / "image.html"))
    try:
        # Array row 0 is the bottom row, where the reader starts.
        assert _step(page, "ArrowRight") == "X is 0.5, Y is 0.5, Value is 1"
        assert page.evaluate(_CURSOR) == [0.5, 0.5]

        assert _step(page, "ArrowUp") == "X is 0.5, Y is 1.5, Value is 3"
        assert page.evaluate(_CURSOR) == [0.5, 1.5]
        assert not errors, errors
    finally:
        page.close()


def test_an_image_on_a_flipped_y_range_reads_up_the_plot(browser, tmp_path):
    # `Range1d(2, 0)` draws y = 2 at the bottom, so array row 1 is the bottom
    # row and ArrowUp goes to row 0. Before #985 the rows were emitted for an
    # upright range and ArrowUp moved down the plot.
    import numpy as np
    from bokeh.models import Range1d
    from bokeh.plotting import figure

    p = figure(y_range=Range1d(2, 0))
    p.image(
        image=[np.array([[1, 2], [3, 4]])],
        x=0,
        y=0,
        dw=2,
        dh=2,
        palette="Viridis256",
    )
    page, errors = _open(browser, _save(p, tmp_path / "image.html"))
    try:
        assert _step(page, "ArrowRight") == "X is 0.5, Y is 1.5, Value is 3"
        assert page.evaluate(_CURSOR) == [0.5, 1.5]

        assert _step(page, "ArrowUp") == "X is 0.5, Y is 0.5, Value is 1"
        assert page.evaluate(_CURSOR) == [0.5, 0.5]
        assert not errors, errors
    finally:
        page.close()


def test_an_image_on_a_flipped_x_range_reads_across_the_plot(browser, tmp_path):
    # `Range1d(2, 0)` draws x = 2 at the left, so array column 1 is the left
    # column and ArrowRight goes to column 0. Before #989 the columns were
    # emitted for an upright range and ArrowRight moved left.
    import numpy as np
    from bokeh.models import Range1d
    from bokeh.plotting import figure

    p = figure(x_range=Range1d(2, 0))
    p.image(
        image=[np.array([[1, 2], [3, 4]])],
        x=0,
        y=0,
        dw=2,
        dh=2,
        palette="Viridis256",
    )
    page, errors = _open(browser, _save(p, tmp_path / "image.html"))
    try:
        assert _step(page, "ArrowRight") == "X is 1.5, Y is 0.5, Value is 2"
        assert page.evaluate(_CURSOR) == [1.5, 0.5]

        assert _step(page, "ArrowRight") == "X is 0.5, Y is 0.5, Value is 1"
        assert page.evaluate(_CURSOR) == [0.5, 0.5]
        assert not errors, errors
    finally:
        page.close()


def test_a_page_saved_without_the_cdn_works_with_no_network(browser, tmp_path):
    # ``use_cdn=False`` is the offline page: BokehJS and maidr.js both come
    # with it, so a reader with no connection still gets the chart.
    from bokeh.plotting import figure

    p = figure(x_range=["a", "b"], x_axis_label="Store", y_axis_label="Units")
    renderer = p.vbar(x=["a", "b"], top=[7, 3], width=0.9)
    path = _save(p, tmp_path / "offline.html")

    page = browser.new_page()
    errors: list[str] = []
    fetched: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))

    def offline(route) -> None:
        fetched.append(route.request.url)
        route.abort()

    page.route(re.compile(r"^https?://"), offline)
    try:
        page.goto(path.as_uri(), wait_until="load")
        page.wait_for_function(_BUNDLE_READY, timeout=_PARSE_TIMEOUT_MS)
        page.wait_for_selector(
            'article[id^="maidr-article"]', timeout=_PARSE_TIMEOUT_MS
        )
        page.wait_for_timeout(500)
        page.keyboard.press("Tab")
        page.wait_for_timeout(400)

        assert _step(page, "ArrowRight") == "Store is a, Units is 7"
        assert page.evaluate(_SELECTED, renderer.id) == [0]
        assert not [url for url in fetched if "bokeh" in url], fetched
        assert not errors, errors
    finally:
        page.close()


#: Focuses the chart the moment maidr.js mounts it, before the page has
#: handed over its highlight callback -- a reader tabbing in at once.
_FOCUS_ON_MOUNT = """(() => {
  const grab = () => {
    const plot = document.querySelector(
      'article[id^="maidr-article"] [tabindex="0"]');
    if (!plot) return false;
    plot.focus();
    window.__maidrFocusedAt = performance.now();
    return true;
  };
  new MutationObserver((_, observer) => {
    if (grab()) observer.disconnect();
  }).observe(document, { childList: true, subtree: true });
})();"""


def test_a_reader_who_focuses_at_once_still_gets_the_highlight(browser, tmp_path):
    # The callback reaches maidr.js through ``maidrLive.setData`` a couple of
    # frames after the chart mounts, and maidr.js only builds it into the
    # controller on a focus-in. Focused before then, the reader heard the
    # chart with nothing highlighted until they left it and came back.
    from bokeh.plotting import figure

    p = figure(x_range=["a", "b"], x_axis_label="Store", y_axis_label="Units")
    renderer = p.vbar(x=["a", "b"], top=[7, 3], width=0.9)
    path = _save(p, tmp_path / "early.html")

    page = browser.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e).splitlines()[0]))
    page.add_init_script(_FOCUS_ON_MOUNT)
    try:
        page.goto(path.as_uri(), wait_until="load")
        page.wait_for_function(
            "() => window.__maidrFocusedAt !== undefined", timeout=_PARSE_TIMEOUT_MS
        )
        page.wait_for_timeout(800)

        assert _step(page, "ArrowRight") == "Store is a, Units is 7"
        assert page.evaluate(_SELECTED, renderer.id) == [0]
        assert _step(page, "ArrowRight") == "Store is b, Units is 3"
        assert page.evaluate(_SELECTED, renderer.id) == [1]
        assert not errors, errors
    finally:
        page.close()
