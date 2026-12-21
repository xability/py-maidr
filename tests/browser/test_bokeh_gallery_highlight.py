"""The Bokeh gallery highlights the mark it announces, chart by chart.

Bokeh draws to a ``<canvas>``, so a test cannot read the highlight off an SVG
element as it can on a matplotlib page. The page answers MAIDR's
``onNavigate`` in the Bokeh document instead: it selects the announced row of
a renderer's data source, mutes the renderers of the layer it is not on, or
moves a cursor glyph onto a line, area, image cell or graph node. These run
one example of each kind of layer in ``docs/examples-bokeh.qmd`` as the page
shows it, press keys, and read back after each key both what MAIDR announces
and what the document now highlights: the data of every selected row, every
muted renderer, and where the cursor sits.

``test_bokeh_highlight.py`` holds the same behaviour on small hand-made
charts; this file holds it on the charts readers are shown.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.browser

bokeh = pytest.importorskip("bokeh")

_PAGE = Path(__file__).parents[2] / "docs" / "examples-bokeh.qmd"

#: The BokehJS bundles the installed package ships, by name.
_BOKEH_JS = Path(bokeh.__file__).parent / "server" / "static" / "js"
_BOKEH_CDN = re.compile(
    r"^https://cdn\.bokeh\.org/bokeh/release/(bokeh[a-z-]*)-[^/]+\.min\.js$"
)

_PARSE_TIMEOUT_MS = 30_000

#: Where the core writes what it announces for the current point.
_TEXT = "#maidr-text-container"

#: What the Bokeh document highlights, one line per mark: ``SEL`` and the
#: selected rows' data for a selection (the renderer named where it has a
#: name), ``muted`` for a renderer dimmed, ``CURSOR`` and where it sits.
_HIGHLIGHT = """() => {
  const fmt = (v) => {
    if (typeof v === 'number') {
      return Math.abs(v) > 1e11
        ? new Date(v).toISOString().slice(0, 10)
        : String(+v.toFixed(3));
    }
    if (Array.isArray(v)) return '[' + v.map(fmt).join(',') + ']';
    return String(v);
  };
  const out = [];
  for (const doc of Bokeh.documents) {
    for (const m of doc.all_models) {
      if (!m.data_source || !m.glyph) continue;
      const data = m.data_source.data;
      const label = m.glyph.type + (m.name ? ' ' + m.name : '');
      if (m.name === 'maidr-highlight-cursor') {
        if (data.x.length) {
          out.push('CURSOR ' + [...data.x].map(
            (x, i) => fmt(x) + ',' + fmt(data.y[i])).join(' '));
        }
        continue;
      }
      if (m.muted) out.push('muted ' + label);
      for (const i of m.data_source.selected.indices) {
        const cols = Object.keys(data)
          .filter((k) => !/^(index|level_0|color|fill_color|line_color|angle)$/.test(k))
          .sort();
        out.push('SEL ' + label + ' ' + cols.map((k) => k + '=' + fmt(data[k][i])).join(' '));
      }
    }
  }
  return out.sort();
}"""

#: Where the graph's layout puts each node, by name.
_LAYOUT = """() => {
  for (const doc of Bokeh.documents) {
    for (const m of doc.all_models) {
      if (!m.layout_provider) continue;
      const layout = m.layout_provider.graph_layout;
      const entries = layout instanceof Map ? [...layout.entries()] : Object.entries(layout);
      return Object.fromEntries(entries.map(([k, v]) => [k, [...v].map((n) => +n.toFixed(3))]));
    }
  }
  return null;
}"""


def _chunk(section: str) -> str:
    """The ``{python}`` chunk under one ``###`` heading of the gallery page."""
    text = _PAGE.read_text(encoding="utf-8")
    match = re.search(
        rf"^### {re.escape(section)}\s*\n+```\{{python\}}\n(.*?)^```",
        text,
        re.S | re.M,
    )
    assert match is not None, section
    return match.group(1)


def _save_example(section: str, path: Path) -> Path:
    """Run a gallery chunk, saving what it shows as a page with ``maidr.js``
    and BokehJS inlined: the shipped bundle is the thing under test."""
    import maidr

    shown = []
    namespace = {"__name__": "__gallery__"}
    original = maidr.show
    maidr.show = lambda plot, *args, **kwargs: shown.append(plot)
    try:
        exec(compile(_chunk(section), str(_PAGE), "exec"), namespace)
    finally:
        maidr.show = original
    assert len(shown) == 1, section
    maidr.save_html(shown[0], str(path), use_cdn=False)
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
    page.wait_for_function(
        "() => window.maidrLive !== undefined", timeout=_PARSE_TIMEOUT_MS
    )
    page.wait_for_selector('article[id^="maidr-article"]', timeout=_PARSE_TIMEOUT_MS)
    # The callback is handed over a couple of frames after the chart mounts.
    page.wait_for_timeout(500)
    page.keyboard.press("Tab")
    page.wait_for_timeout(400)
    return page, errors


def _walk(browser, tmp_path: Path, section: str, keys: list[str]):
    """Each key pressed, with what is announced and what is highlighted."""
    path = _save_example(section, tmp_path / "example.html")
    page, errors = _open(browser, path)
    try:
        steps = []
        for key in keys:
            page.keyboard.press(key)
            page.wait_for_timeout(300)
            text = page.evaluate(f"document.querySelector('{_TEXT}')?.innerText") or ""
            steps.append((key, text.strip(), page.evaluate(_HIGHLIGHT)))
        layout = page.evaluate(_LAYOUT)
        assert not errors, errors
        return steps, layout
    finally:
        page.close()


#: Per gallery section, each key, what it announces and what it highlights.
#: Page Up and Page Down find no other layer on these one-layer charts, and
#: must leave the highlight where it was.
WALKS: dict[str, list[tuple[str, str, list[str]]]] = {
    "Bar Plot": [
        (
            "ArrowRight",
            "Species is Adelie, Body Mass (g) is 3700.7",
            ["SEL VBar top=3700.7 x=Adelie"],
        ),
        (
            "ArrowRight",
            "Species is Chinstrap, Body Mass (g) is 3733.1",
            ["SEL VBar top=3733.1 x=Chinstrap"],
        ),
        ("PageDown", "No additional layer", ["SEL VBar top=3733.1 x=Chinstrap"]),
        (
            "ArrowRight",
            "Species is Gentoo, Body Mass (g) is 5076",
            ["SEL VBar top=5076 x=Gentoo"],
        ),
        (
            "ArrowLeft",
            "Species is Chinstrap, Body Mass (g) is 3733.1",
            ["SEL VBar top=3733.1 x=Chinstrap"],
        ),
    ],
    "Stacked Bar Plot": [
        (
            "ArrowRight",
            "Day is Thur, Total Bill ($) is 561.44, Sex is Male",
            ["SEL VBar Male Female=534.89 Male=561.44 day=Thur", "muted VBar Female"],
        ),
        (
            "ArrowRight",
            "Day is Fri, Total Bill ($) is 198.57, Sex is Male",
            ["SEL VBar Male Female=127.31 Male=198.57 day=Fri", "muted VBar Female"],
        ),
        (
            "ArrowUp",
            "Day is Fri, Total Bill ($) is 127.31, Sex is Female",
            ["SEL VBar Female Female=127.31 Male=198.57 day=Fri", "muted VBar Male"],
        ),
        (
            "PageUp",
            "No additional layer",
            ["SEL VBar Female Female=127.31 Male=198.57 day=Fri", "muted VBar Male"],
        ),
        (
            "ArrowDown",
            "Day is Fri, Total Bill ($) is 198.57, Sex is Male",
            ["SEL VBar Male Female=127.31 Male=198.57 day=Fri", "muted VBar Female"],
        ),
    ],
    "Dodged (Grouped) Bar Plot": [
        (
            "ArrowRight",
            "Species is Adelie, Body Mass (g) is 4043.5, Sex is Male",
            ["CURSOR [Adelie,-0.2],4043.5"],
        ),
        (
            "ArrowRight",
            "Species is Chinstrap, Body Mass (g) is 3939, Sex is Male",
            ["CURSOR [Chinstrap,-0.2],3939"],
        ),
        (
            "ArrowUp",
            "Species is Chinstrap, Body Mass (g) is 3527.2, Sex is Female",
            ["CURSOR [Chinstrap,0.2],3527.2"],
        ),
        (
            "ArrowDown",
            "Species is Chinstrap, Body Mass (g) is 3939, Sex is Male",
            ["CURSOR [Chinstrap,-0.2],3939"],
        ),
    ],
    "Histogram": [
        (
            "ArrowRight",
            "Flipper Length (mm) is 172 through 176.92, Count is 3",
            ["SEL Quad left=172 right=176.917 top=3"],
        ),
        (
            "ArrowRight",
            "Flipper Length (mm) is 176.92 through 181.83, Count is 15",
            ["SEL Quad left=176.917 right=181.833 top=15"],
        ),
        (
            "ArrowLeft",
            "Flipper Length (mm) is 172 through 176.92, Count is 3",
            ["SEL Quad left=172 right=176.917 top=3"],
        ),
    ],
    "Multi-Line Plot": [
        ("ArrowRight", "Month is 1, Passengers is 112, Year is 1949", ["CURSOR 1,112"]),
        ("ArrowRight", "Month is 2, Passengers is 118, Year is 1949", ["CURSOR 2,118"]),
        ("ArrowUp", "Month is 2, Passengers is 188, Year is 1954", ["CURSOR 2,188"]),
        ("PageDown", "No additional layer", ["CURSOR 2,188"]),
        ("ArrowDown", "Month is 2, Passengers is 118, Year is 1949", ["CURSOR 2,118"]),
    ],
    "Step Plot": [
        ("ArrowRight", "Table is 1, Total Bill ($) is 16.99", ["CURSOR 1,16.99"]),
        ("ArrowRight", "Table is 2, Total Bill ($) is 16.99", ["CURSOR 2,16.99"]),
        ("ArrowRight", "Table is 3, Total Bill ($) is 21.01", ["CURSOR 3,21.01"]),
    ],
    "Scatter Plot": [
        (
            "ArrowRight",
            "Bill Length (mm) is 32.1, Bill Depth (mm) is 15.5",
            ["SEL Scatter x=32.1 y=15.5"],
        ),
        (
            "ArrowRight",
            "Bill Length (mm) is 33.1, Bill Depth (mm) is 16.1",
            ["SEL Scatter x=33.1 y=16.1"],
        ),
        # Up reads every point at the next depth, and selects them all.
        (
            "ArrowUp",
            "Bill Depth (mm) is 16.1, 6 points, Bill Length (mm) is 33.1 through "
            "49.9. Press Enter to explore individual points.",
            [
                "SEL Scatter x=33.1 y=16.1",
                "SEL Scatter x=36.2 y=16.1",
                "SEL Scatter x=46.8 y=16.1",
                "SEL Scatter x=49 y=16.1",
                "SEL Scatter x=49.5 y=16.1",
                "SEL Scatter x=49.9 y=16.1",
            ],
        ),
    ],
    # A group's view names its points by their place in the whole layer,
    # so the row selected is the announced penguin's own.
    "Scatter Plot with Groups and a Third Variable": [
        (
            "ArrowRight",
            "Bill Length (mm) is 32.1, Bill Depth (mm) is 15.5, "
            "Body Mass (g) is 3050, Species is Adelie",
            [
                "SEL Scatter Body Mass (g)=3050 Species=Adelie bill_depth_mm=15.5 "
                "bill_length_mm=32.1 flipper_length_mm=188 island=Dream sex=Female",
            ],
        ),
        (
            "PageUp",
            "Layer 2 of 4: Species: Adelie at Bill Length (mm) is 32.1, "
            "Bill Depth (mm) is 15.5, Body Mass (g) is 3050",
            [
                "SEL Scatter Body Mass (g)=3050 Species=Adelie bill_depth_mm=15.5 "
                "bill_length_mm=32.1 flipper_length_mm=188 island=Dream sex=Female",
            ],
        ),
        (
            "PageUp",
            "Layer 3 of 4: Species: Chinstrap at Bill Length (mm) is 40.9, "
            "Bill Depth (mm) is 16.6, Body Mass (g) is 3200",
            [
                "SEL Scatter Body Mass (g)=3200 Species=Chinstrap bill_depth_mm=16.6 "
                "bill_length_mm=40.9 flipper_length_mm=187 island=Dream sex=Female",
            ],
        ),
        (
            "ArrowRight",
            "Bill Length (mm) is 42.4, Bill Depth (mm) is 17.3, "
            "Body Mass (g) is 3600, Species is Chinstrap",
            [
                "SEL Scatter Body Mass (g)=3600 Species=Chinstrap bill_depth_mm=17.3 "
                "bill_length_mm=42.4 flipper_length_mm=181 island=Dream sex=Female",
            ],
        ),
        (
            "PageUp",
            "Layer 4 of 4: Species: Gentoo at Bill Length (mm) is 42.6, "
            "Bill Depth (mm) is 13.7, Body Mass (g) is 4950",
            [
                "SEL Scatter Body Mass (g)=4950 Species=Gentoo bill_depth_mm=13.7 "
                "bill_length_mm=42.6 flipper_length_mm=213 island=Biscoe sex=Female",
            ],
        ),
    ],
    "Heatmap": [
        (
            "ArrowRight",
            "Year is 1949, Month is Dec, Passengers is 118",
            ["SEL Rect month=Dec passengers=118 year=1949"],
        ),
        (
            "ArrowRight",
            "Year is 1950, Month is Dec, Passengers is 140",
            ["SEL Rect month=Dec passengers=140 year=1950"],
        ),
        (
            "ArrowUp",
            "Year is 1950, Month is Nov, Passengers is 114",
            ["SEL Rect month=Nov passengers=114 year=1950"],
        ),
    ],
    "Image Heatmap": [
        ("ArrowRight", "x is 0.125, y is 0.125, Value is 0", ["CURSOR 0.125,0.125"]),
        ("ArrowRight", "x is 0.375, y is 0.125, Value is 0.27", ["CURSOR 0.375,0.125"]),
        ("ArrowUp", "x is 0.375, y is 0.375, Value is 0.26", ["CURSOR 0.375,0.375"]),
    ],
    "Pie Chart": [
        (
            "ArrowRight",
            "species is Gentoo, penguins is 124, Percentage is 36.0%",
            ["SEL Wedge penguins=124 species=Gentoo"],
        ),
        (
            "ArrowRight",
            "species is Chinstrap, penguins is 68, Percentage is 19.8%",
            ["SEL Wedge penguins=68 species=Chinstrap"],
        ),
        (
            "ArrowRight",
            "species is Adelie, penguins is 152, Percentage is 44.2%",
            ["SEL Wedge penguins=152 species=Adelie"],
        ),
    ],
    "Candlestick Chart": [
        (
            "ArrowRight",
            "Date is 2024-03-01, close Price ($) is 99.02, trend is bear",
            [
                "SEL Segment x0=2024-03-01 x1=2024-03-01 y0=100.68 y1=98.14",
                "SEL VBar bottom=99.02 top=100 x=2024-03-01",
                "muted VBar",
            ],
        ),
        (
            "ArrowRight",
            "Date is 2024-03-04, close Price ($) is 98.76, trend is bear",
            [
                "SEL Segment x0=2024-03-04 x1=2024-03-04 y0=100.48 y1=97.73",
                "SEL VBar bottom=98.76 top=99.02 x=2024-03-04",
                "muted VBar",
            ],
        ),
        (
            "ArrowRight",
            "Date is 2024-03-05, close Price ($) is 101.26, trend is bull, "
            "pattern is tweezer bottom",
            [
                "SEL Segment x0=2024-03-05 x1=2024-03-05 y0=102.67 y1=97.34",
                "SEL VBar bottom=101.26 top=98.76 x=2024-03-05",
                "muted VBar",
            ],
        ),
        (
            "ArrowUp",
            "Date is 2024-03-05, high Price ($) is 102.67, trend is bull, "
            "pattern is tweezer bottom",
            [
                "SEL Segment x0=2024-03-05 x1=2024-03-05 y0=102.67 y1=97.34",
                "SEL VBar bottom=101.26 top=98.76 x=2024-03-05",
                "muted VBar",
            ],
        ),
    ],
    "Stacked Area Plot [experimental]": [
        (
            "ArrowRight",
            "Month is 1, Passengers is 340, Band is 1958, Total is 1117, 30.4% of it",
            ["CURSOR 1,340"],
        ),
        (
            "ArrowRight",
            "Month is 2, Passengers is 318, Band is 1958, Total is 1051, 30.3% of it",
            ["CURSOR 2,318"],
        ),
        # The ring sits on the top edge of the band being read.
        (
            "ArrowUp",
            "Month is 2, Passengers is 342, Band is 1959, Total is 1051, 32.5% of it",
            ["CURSOR 2,660"],
        ),
    ],
    "Horizontal Area Plot [experimental]": [
        ("ArrowRight", "Month is 1, Passengers is 417", ["CURSOR 417,1"]),
        ("ArrowUp", "Month is 2, Passengers is 391", ["CURSOR 391,2"]),
        ("ArrowDown", "Month is 1, Passengers is 417", ["CURSOR 417,1"]),
    ],
    "Gantt Chart [experimental]": [
        (
            "ArrowRight",
            "Task is Launch, Date is 2024-01-30 through 2024-02-02, Length is 3 days",
            ["SEL HBar end=2024-02-02 start=2024-01-30 task=Launch"],
        ),
        (
            "ArrowUp",
            "Task is Test, Date is 2024-01-24 through 2024-01-31, Length is 7 days",
            ["SEL HBar end=2024-01-31 start=2024-01-24 task=Test"],
        ),
    ],
    "Hexbin Plot [experimental]": [
        (
            "ArrowRight",
            "Flipper Length (x10 mm from 200) is -2.08, "
            "Body Mass (x800 g from 4200) is -1.8, Penguins is 2",
            ["SEL HexTile c=2 q=-6 r=4"],
        ),
        (
            "ArrowRight",
            "Flipper Length (x10 mm from 200) is -1.56, "
            "Body Mass (x800 g from 4200) is -1.8, Penguins is 1",
            ["SEL HexTile c=1 q=-5 r=4"],
        ),
        (
            "ArrowUp",
            "Flipper Length (x10 mm from 200) is -1.82, "
            "Body Mass (x800 g from 4200) is -1.35, Penguins is 5",
            ["SEL HexTile c=5 q=-5 r=3"],
        ),
    ],
    # Escape leaves a subplot and clears its highlight. The overview keeps
    # that subplot selected, so the first arrow moves to the next one.
    "Multi-Panel Layout (gridplot)": [
        ("Enter", "Entered subplot 1 of 2, Penguins per Species, bar plot.", []),
        (
            "ArrowRight",
            "Species is Adelie, Penguins is 152",
            ["SEL VBar top=152 x=Adelie"],
        ),
        (
            "ArrowRight",
            "Species is Chinstrap, Penguins is 68",
            ["SEL VBar top=68 x=Chinstrap"],
        ),
        (
            "Escape",
            "Returned to figure overview, subplot 1 of 2, Penguins per Species.",
            [],
        ),
        (
            "ArrowRight",
            "Subplot 2 of 2, Passengers per Year: This is a line plot. "
            "Press 'ENTER' to select this subplot.",
            [],
        ),
        (
            "Enter",
            "Entered subplot 2 of 2, Passengers per Year, single line plot.",
            [],
        ),
        ("ArrowRight", "Year is 1949, Passengers is 1520", ["CURSOR 1949,1520"]),
        ("ArrowRight", "Year is 1950, Passengers is 1676", ["CURSOR 1950,1676"]),
        ("PageDown", "No additional layer", ["CURSOR 1950,1676"]),
    ],
}


@pytest.mark.parametrize("section", list(WALKS))
def test_each_key_highlights_the_mark_it_announces(browser, tmp_path, section):
    steps, _ = _walk(browser, tmp_path, section, [key for key, _, _ in WALKS[section]])

    assert steps == [(key, text, sorted(marks)) for key, text, marks in WALKS[section]]


def test_a_graph_rings_the_node_it_announces(browser, tmp_path):
    steps, layout = _walk(
        browser,
        tmp_path,
        "Directed Graph [experimental]",
        ["ArrowRight"] * 5 + ["ArrowLeft"],
    )

    walked = []
    for _, text, marks in steps:
        node = re.match(r"Node is (\w+),", text).group(1)
        x, y = layout[node]
        assert marks == [f"CURSOR {x:g},{y:g}"], (text, marks)
        walked.append(node)
    assert walked == ["load", "clean", "features", "labels", "train", "labels"]
