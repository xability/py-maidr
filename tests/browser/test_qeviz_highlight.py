"""A reader walks a qeviz plot, and the mark announced is the one marked.

qe-viz is not on PyPI, so CI has no copy of it: the tests there run over the
plots recorded in ``tests/qeviz``, with a stand-in that keeps what maidr asks
qeviz to highlight. The last test draws the same plots with qeviz itself and
holds every layer to what it draws; it runs where qe-viz is installed::

    uv pip install qe-viz --extra-index-url https://qe-libs.org/py/simple/
    uv run --no-sync pytest tests/browser/test_qeviz_highlight.py --run-browser
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.browser

import maidr  # noqa: E402

from tests.qeviz.recorded import PLOTS, recorded, stand_in  # noqa: E402

_TEXT = "document.querySelector('#maidr-text-container')?.innerText || ''"
_WAIT_MS = 10_000

#: What qeviz drew: its marks, its connections with their weights' size, and
#: the states along each trajectory with a dot.
_DRAWN = """() => {
  const root = document.querySelector("qe-graph").shadowRoot;
  return {
    marks: [...root.querySelectorAll("[data-point-id]")]
      .map((e) => e.dataset.pointId),
    edges: [...root.querySelectorAll("[data-edge-source]")].map((e) => [
      e.dataset.edgeSource, e.dataset.edgeTarget, Number(e.dataset.edgeWeight)]),
    states: [...root.querySelectorAll(".qe-trajectory-points")]
      .map((g) => g.querySelectorAll("circle").length),
  };
}"""

#: How far, in CSS pixels, the ring on a trajectory is from a dot of it.
_RING_OFF = """([line, state]) => {
  const root = document.querySelector("qe-graph").shadowRoot;
  const at = (e) => {
    const r = e.getBoundingClientRect();
    return [r.x + r.width / 2, r.y + r.height / 2];
  };
  const rings = root.querySelectorAll('circle[stroke="#f5a623"]');
  if (rings.length !== 1) return null;
  const dots = root.querySelectorAll(".qe-trajectory-points")[line];
  const [a, b] = [at(rings[0]), at(dots.querySelectorAll("circle")[state])];
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}"""


def _open(browser: Any, plot: Any, tmp_path: Path) -> Any:
    """Save a plot, open it, and tab into the chart."""
    out = maidr.save_html(plot, str(tmp_path / "ena.html"), use_cdn=False)
    page = browser.new_page(viewport={"width": 900, "height": 800})
    page.goto(Path(out).as_uri())
    page.wait_for_selector("[id^=maidr-article]", state="attached")
    # The callback is handed over two frames after the chart mounts.
    page.wait_for_timeout(500)
    page.keyboard.press("Tab")
    page.wait_for_function(f"({_TEXT}).includes('maidr plot')", timeout=_WAIT_MS)
    return page


def _press(page: Any, key: str) -> str:
    """Press a key and return what is then announced."""
    before = page.evaluate(_TEXT)
    page.keyboard.press(key)
    page.wait_for_function(
        f"(before) => ({_TEXT}) !== before", arg=before, timeout=_WAIT_MS
    )
    return page.evaluate(_TEXT)


@pytest.fixture
def walk(browser: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Open a recorded plot by name."""
    stand_in(monkeypatch)
    pages = []

    def _walk(name: str) -> Any:
        pages.append(_open(browser, recorded(name), tmp_path))
        return pages[-1]

    yield _walk
    for page in pages:
        page.close()


def test_a_code_is_marked_with_its_connections(walk: Any) -> None:
    page = walk("group")
    said = _press(page, "ArrowRight")
    marks = page.evaluate("window.qevizMarks")
    (code,) = marks["nodes"]
    assert f"Code is {code}," in said
    assert marks["edges"]
    # A connection of the code with itself is on the code's own point.
    assert all(
        code in (edge["source"], edge["target"]) and edge["source"] != edge["target"]
        for edge in marks["edges"]
    )
    assert page.evaluate("window.qevizModel.nodes.data.length") == 4


def test_a_mean_is_marked_and_the_mark_goes_with_the_reader(walk: Any) -> None:
    page = walk("bare")
    assert "Name is A; confidence interval" in _press(page, "ArrowRight")
    assert page.evaluate("window.qevizMarks") == {"edges": [], "nodes": ["mean-A"]}
    page.keyboard.press("Tab")
    page.wait_for_function("window.qevizMarks === null", timeout=_WAIT_MS)


def test_an_ordered_code_is_read_with_the_weight_of_each_direction(walk: Any) -> None:
    page = walk("ordered")
    said = _press(page, "ArrowRight")
    first = PLOTS["ordered"]["model"]["nodes"]["data"][0]["code"]
    assert f"Code is {first}," in said
    assert "Self-connection weight is" in said
    assert page.evaluate("window.qevizMarks.nodes") == [first]


@pytest.mark.parametrize("name", list(PLOTS))
def test_qeviz_draws_what_is_read(browser: Any, tmp_path: Path, name: str) -> None:
    pytest.importorskip("qeviz", reason="qe-viz is not on PyPI")
    from maidr.qeviz import QevizMaidr

    made = importlib.import_module("tests.qeviz.fixtures.make_fixtures")
    plot = made.plots()[name]
    page = _open(browser, plot, tmp_path)
    drawn = page.evaluate(_DRAWN)

    layers = {layer.schema["name"]: layer for layer in QevizMaidr(plot).layers}
    for layer in layers.values():
        kind, data = layer.schema["type"], layer.schema["data"]
        if kind == "line":
            assert drawn["states"] == [len(line) for line in data]
        elif kind == "point":
            marks = [mark["nodes"][0] for mark in layer.highlight]
            assert set(marks) <= set(drawn["marks"])
        elif kind == "network":
            read = {(d["source"], d["target"]): abs(d["weight"]) for d in data}
            names = {
                row["code"]: row.get("label") or row["code"]
                for row in plot.model["nodes"]["data"]
            }
            # A connection heavier than the threshold's upper end is drawn at it.
            top = 0.2 if name == "threshold" else 1.0
            assert {(names[s], names[t]): w for s, t, w in drawn["edges"]} == (
                pytest.approx({k: min(w, top) for k, w in read.items()}, abs=1e-5)
            )
        else:
            edges = {tuple(e) for mark in layer.highlight for e in mark["edges"]}
            assert edges == {(s, t) for s, t, _ in drawn["edges"] if s != t}

    if name == "trajectories":
        _press(page, "ArrowRight")
        assert page.evaluate(_RING_OFF, [0, 0]) < 1
        _press(page, "ArrowRight")
        assert page.evaluate(_RING_OFF, [0, 1]) < 1
    page.close()
