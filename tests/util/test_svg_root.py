"""A chart's SVG written as text is the SVG lxml wrote, byte for byte (#834).

``Maidr._get_svg`` used to parse every chart's SVG with lxml, set the root's
``id`` and ``maidr`` attributes and write it out again. A chart nothing else
changes is now written by :func:`maidr.util.svg_root.with_root_attributes`,
which edits the text. These tests hold it to what lxml writes for the same
document: on a corpus of charts, as the render hands them over, and on each
construct whose round trip lxml changes, which has to be left to lxml.
"""

from __future__ import annotations

import io
from typing import Any, Callable

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from lxml import etree
from matplotlib.artist import Artist

import maidr
import maidr.core.maidr as maidr_module
from maidr.util.svg_root import is_plain_svg, with_root_attributes

# The fonts have no glyph for a control character, which the labels hold.
pytestmark = pytest.mark.filterwarnings("ignore:Glyph .* missing from font")

#: A label with all that XML escapes or quotes, and characters past ASCII.
AWKWARD = 'it\'s "quoted" & <tagged> -- caf\u00e9 \u2603 \U0001f600 \x7f \u2028'


def lxml_writes(svg: str, attributes: dict[str, str]) -> str:
    """What ``Maidr._get_svg`` wrote through lxml for a chart left as drawn."""
    tree = etree.fromstring(svg.encode(), parser=None)
    root = None
    for element in tree.iter(tag="{http://www.w3.org/2000/svg}svg"):
        for name, value in attributes.items():
            element.attrib[name] = value
        root = element
        break
    return etree.tostring(root, pretty_print=True, encoding="unicode")


def saved(fig: Any) -> str:
    """The SVG matplotlib writes for ``fig``."""
    buffer = io.StringIO()
    fig.savefig(buffer, format="svg")
    plt.close(fig)
    return buffer.getvalue()


# --- The corpus ------------------------------------------------------------


def _rng() -> np.random.Generator:
    return np.random.default_rng(834)


def bar() -> Any:
    _, ax = plt.subplots()
    ax.bar(["a", "b", "c"], [3, 1, 2])
    ax.set_title("Bar")
    return ax


def barh() -> Any:
    _, ax = plt.subplots()
    ax.barh(["a", "b", "c"], [3, 1, 2])
    return ax


def scatter() -> Any:
    _, ax = plt.subplots()
    ax.scatter(_rng().random(300), _rng().random(300))
    return ax


def lines() -> Any:
    _, ax = plt.subplots()
    ax.plot(_rng().random(200), label="one")
    ax.plot(_rng().random(200) + 1, label="two")
    ax.legend()
    return ax


def step() -> Any:
    _, ax = plt.subplots()
    ax.step([1, 2, 3, 4], [1, 3, 2, 4])
    return ax


def imshow() -> Any:
    _, ax = plt.subplots()
    ax.imshow(_rng().random((8, 8)))
    return ax


def pcolormesh() -> Any:
    _, ax = plt.subplots()
    ax.pcolormesh(_rng().random((8, 8)))
    return ax


def box() -> Any:
    _, ax = plt.subplots()
    ax.boxplot([_rng().normal(size=50) + i for i in range(3)])
    return ax


def violin() -> Any:
    _, ax = plt.subplots()
    ax.violinplot([_rng().normal(size=50) + i for i in range(3)])
    return ax


def hist() -> Any:
    _, ax = plt.subplots()
    ax.hist(_rng().normal(size=400), bins=20)
    return ax


def subplots() -> Any:
    fig, axs = plt.subplots(2, 2)
    axs[0, 0].bar(["a", "b"], [1, 2])
    axs[0, 1].plot([1, 3, 2])
    axs[1, 0].scatter([1, 2, 3], [3, 1, 2])
    axs[1, 1].hist(_rng().normal(size=100))
    return fig


def awkward_text() -> Any:
    _, ax = plt.subplots()
    ax.bar(["it's", 'say "hi"', "a & b", "<x>"], [1, 2, 3, 4])
    ax.set_title(AWKWARD + "\nsecond line")
    ax.set_xlabel("x 'y' \"z\"")
    return ax


def mathtext() -> Any:
    _, ax = plt.subplots()
    ax.plot([1, 2, 3])
    ax.set_title(r"$\alpha^2 + \sqrt{x}$")
    return ax


def linked() -> Any:
    _, ax = plt.subplots()
    (line,) = ax.plot([1, 2, 3])
    line.set_url("https://example.com/?a=1&b=<2>")
    return ax


def colorbar() -> Any:
    fig, ax = plt.subplots()
    points = ax.scatter([1, 2, 3], [3, 1, 2], c=[1, 2, 3])
    fig.colorbar(points)
    return ax


def seaborn_bar() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.barplot(x=["a", "b", "c"], y=[3, 1, 2])


def seaborn_box() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.boxplot(data=[_rng().normal(size=40), _rng().normal(size=40) + 1])


def seaborn_violin() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.violinplot(data=[_rng().normal(size=40), _rng().normal(size=40) + 1])


def seaborn_heat() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.heatmap(_rng().random((5, 5)), annot=True)


def seaborn_scatter() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.scatterplot(x=_rng().random(50), y=_rng().random(50))


def seaborn_line() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.lineplot(x=np.arange(50), y=_rng().random(50))


def seaborn_hist() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.histplot(_rng().normal(size=200))


def seaborn_count() -> Any:
    sns = pytest.importorskip("seaborn")
    return sns.countplot(x=["a", "b", "b", "c", "c", "c"])


def candlestick() -> Any:
    mpf = pytest.importorskip("mplfinance")
    prices = 100 + _rng().normal(size=20).cumsum()
    frame = pd.DataFrame(
        {
            "Open": prices,
            "High": prices + 1,
            "Low": prices - 1,
            "Close": prices + _rng().normal(size=20) * 0.5,
            "Volume": _rng().integers(100, 1000, size=20),
        },
        index=pd.date_range("2024-01-01", periods=20, freq="D"),
    )
    _, axes = mpf.plot(frame, type="candle", returnfig=True)
    return axes[0]


def plotnine_point() -> Any:
    p9 = pytest.importorskip("plotnine")
    frame = pd.DataFrame({"x": [1, 2, 3, 4], "y": [3, 1, 4, 2]})
    return p9.ggplot(frame, p9.aes("x", "y")) + p9.geom_point()


def plotnine_col() -> Any:
    p9 = pytest.importorskip("plotnine")
    frame = pd.DataFrame({"x": ["a", "b", "c"], "y": [3, 1, 2]})
    return p9.ggplot(frame, p9.aes("x", "y")) + p9.geom_col()


#: The charts, and whether maidr leaves each SVG as drawn but for its root.
#: One it changes, such as a heatmap's image, goes through lxml as before,
#: and is here to show that the render still takes it there.
CHARTS: dict[str, tuple[Callable[[], Any], bool]] = {
    "bar": (bar, True),
    "barh": (barh, True),
    "scatter": (scatter, True),
    "lines": (lines, True),
    "step": (step, True),
    "imshow": (imshow, False),
    "pcolormesh": (pcolormesh, False),
    "box": (box, True),
    "violin": (violin, True),
    "hist": (hist, True),
    "subplots": (subplots, True),
    "awkward_text": (awkward_text, True),
    "awkward_text_as_text": (awkward_text, True),
    "mathtext": (mathtext, True),
    "mathtext_as_text": (mathtext, True),
    "linked": (linked, True),
    "colorbar": (colorbar, True),
    "seaborn_bar": (seaborn_bar, True),
    "seaborn_box": (seaborn_box, True),
    "seaborn_violin": (seaborn_violin, True),
    "seaborn_heat": (seaborn_heat, False),
    "seaborn_scatter": (seaborn_scatter, True),
    "seaborn_line": (seaborn_line, True),
    "seaborn_hist": (seaborn_hist, True),
    "seaborn_count": (seaborn_count, True),
    "candlestick": (candlestick, True),
    "plotnine_point": (plotnine_point, True),
    "plotnine_col": (plotnine_col, True),
}


#: Settings a chart is drawn and saved with: text as ``<text>``, not paths.
AS_TEXT = {"svg.fonttype": "none"}
RC = {"awkward_text_as_text": AS_TEXT, "mathtext_as_text": AS_TEXT}


@pytest.fixture
def written(monkeypatch) -> list[tuple[str | None, str]]:
    """Each document a render writes as text, beside what lxml writes for it."""
    pairs: list[tuple[str | None, str]] = []

    def checked(svg: str, attributes: dict[str, str]) -> str | None:
        text = with_root_attributes(svg, attributes)
        pairs.append((text, lxml_writes(svg, attributes)))
        return text

    monkeypatch.setattr(maidr_module, "with_root_attributes", checked)
    return pairs


@pytest.mark.parametrize("data_in_svg", [True, False], ids=["in_svg", "in_script"])
@pytest.mark.parametrize("name", list(CHARTS))
def test_a_chart_is_written_as_lxml_wrote_it(written, tmp_path, name, data_in_svg):
    build, as_text = CHARTS[name]
    with plt.rc_context(RC.get(name, {})):
        plot = build()
        if data_in_svg:
            str(maidr.render(plot))
        else:
            maidr.save_html(plot, file=str(tmp_path / "chart.html"), data_in_svg=False)
    plt.close("all")

    assert all(text == expected for text, expected in written if text is not None)
    assert any(text is not None for text, _ in written) == as_text


# --- What lxml changes, left to it -----------------------------------------


def _bar_svg(**rc: Any) -> str:
    with plt.rc_context(rc):
        fig, ax = plt.subplots()
        ax.bar(["a", "b"], [1, 2])
        ax.set_title("Title")
        return saved(fig)


def test_the_plain_corpus_document_is_plain():
    svg = _bar_svg()
    attributes = {"id": "chart", "maidr": '{"id": "chart", "a": "<&>\'\\""}'}

    assert is_plain_svg(svg)
    assert with_root_attributes(svg, attributes) == lxml_writes(svg, attributes)


@pytest.mark.skipif(
    "svg.id" not in plt.rcParams, reason="matplotlib before 3.10 has no svg.id"
)
def test_an_id_the_root_has_keeps_its_place():
    svg = _bar_svg(**{"svg.id": "drawn"})
    attributes = {"id": "chart", "maidr": "{}"}

    assert ' id="drawn"' in svg
    assert is_plain_svg(svg)
    assert with_root_attributes(svg, attributes) == lxml_writes(svg, attributes)


def _drawn(**text: Any) -> str:
    """A chart's SVG with a title, a label or a gid matplotlib writes as given."""
    with plt.rc_context({"svg.fonttype": text.pop("fonttype", "path")}):
        fig, ax = plt.subplots()
        (line,) = ax.plot([1, 2, 3])
        if "gid" in text:
            line.set_gid(text["gid"])
        if "title" in text:
            ax.set_title(text["title"])
        return saved(fig)


@pytest.mark.parametrize(
    "svg",
    [
        # matplotlib single-quotes a value with a " in it; lxml double-quotes.
        pytest.param(lambda: _drawn(gid='a"b'), id="single-quoted"),
        # ... and writes &apos; in one with both; lxml writes '.
        pytest.param(lambda: _drawn(gid="a\"b'c"), id="apos"),
        # lxml writes a carriage return as a newline.
        pytest.param(lambda: _drawn(title="a\rb", fonttype="none"), id="cr"),
        # lxml writes a tab in a value as a space.
        pytest.param(lambda: _drawn(gid="a\tb"), id="tab-in-value"),
        pytest.param(lambda: _drawn(title="a\tb", fonttype="none"), id="tab"),
    ],
)
def test_what_matplotlib_writes_and_lxml_changes_is_left_to_lxml(svg):
    document = svg()

    assert not is_plain_svg(document)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("<dc:format>", "<dc:format><![CDATA[x]]>"),
        ("<dc:format>", "<dc:format>&#10;"),
        ("<dc:format>", "<dc:format>&#x41;"),
        ("<dc:format>", "<dc:format>&quot;"),
        ("</metadata>", '<a id="x"></a>\n</metadata>'),
        ("</metadata>", "<g><path/></g>\n</metadata>"),
        ("</metadata>", "<g><!-- x -->\n</g>\n</metadata>"),
        ("</metadata>", "<?pi x?>\n</metadata>"),
        ("</metadata>", "<!-- a\nb -->\n</metadata>"),
        ("</metadata>", "<!-- a > b -->\n</metadata>"),
        ("</metadata>", "<text>a\nb</text>\n</metadata>"),
        ("</metadata>", "<text>a\n</text>\n</metadata>"),
        ("</metadata>", "<text>a > b</text>\n</metadata>"),
        ("</metadata>", "<text>a\r\nb</text>\n</metadata>"),
        ("</metadata>", "<text>a\x0bb</text>\n</metadata>"),
        ("</metadata>", "<text>a\ufffeb</text>\n</metadata>"),
        ("</metadata>", "<text>a\ud800b</text>\n</metadata>"),
        ('version="1.1"', 'version="1.1" lang="en&amp;fr"'),
        ('version="1.1"', "version='1.1'"),
    ],
    ids=lambda value: repr(value)[:40],
)
def test_a_construct_lxml_changes_is_left_to_lxml(old, new):
    svg = _bar_svg()
    assert old in svg
    changed = svg.replace(old, new, 1)

    assert not is_plain_svg(changed)


def test_text_after_a_newline_first_in_it_is_plain():
    # lxml keeps a text's leading newline; so does the edit.
    svg = _bar_svg().replace("</metadata>", "<text>\nab</text>\n</metadata>", 1)
    attributes = {"id": "chart"}

    assert is_plain_svg(svg)
    assert with_root_attributes(svg, attributes) == lxml_writes(svg, attributes)


def test_a_value_lxml_escapes_is_left_to_lxml():
    svg = _bar_svg()

    assert is_plain_svg(svg)
    assert with_root_attributes(svg, {"maidr": "a\nb"}) is None
    assert with_root_attributes(svg, {"maidr": "a\tb"}) is None


def test_a_control_character_in_a_label_still_raises():
    _, ax = plt.subplots()
    ax.bar(["a", "b"], [1, 2])
    ax.set_title("bell\x07")

    with pytest.raises(etree.XMLSyntaxError):
        str(maidr.render(ax))
    plt.close("all")


class _Nested(Artist):
    """Draws nothing, in groups nested ``depth`` deep."""

    def __init__(self, depth: int) -> None:
        super().__init__()
        self._depth = depth

    def draw(self, renderer: Any) -> None:
        for level in range(self._depth):
            renderer.open_group(f"nest{level}")
        for level in reversed(range(self._depth)):
            renderer.close_group(f"nest{level}")


def test_a_document_nested_deeper_than_lxml_reads_is_left_to_it():
    fig, ax = plt.subplots()
    ax.add_artist(_Nested(300))
    svg = saved(fig)

    assert not is_plain_svg(svg)
    with pytest.raises(etree.XMLSyntaxError):
        etree.fromstring(svg.encode())


def test_a_value_longer_than_lxml_reads_is_left_to_it():
    svg = _bar_svg()
    long_path = '<path d="' + "L 1 2 " * 1_700_000 + '"/>\n</metadata>'
    changed = svg.replace("</metadata>", long_path, 1)

    assert not is_plain_svg(changed)
    with pytest.raises(etree.XMLSyntaxError):
        etree.fromstring(changed.encode())
