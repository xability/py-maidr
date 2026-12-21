"""A chart an unpatched seaborn drew is refused where it is rendered.

``maidr[seaborn]`` is an extra, so an older seaborn installed for something
else stays in place, and maidr leaves it unpatched with one warning at the
import (``tests/patch/test_seaborn_version.py``).  ``import seaborn`` keeps
working, and so does a chart drawn with matplotlib alone.  A chart seaborn
drew would be read only through the matplotlib calls seaborn made, which can
miss or misread it, so rendering one raises rather than hand it to a reader.
"""

from __future__ import annotations

import os
import subprocess
import sys
import types
import warnings

import matplotlib.pyplot as plt
import pytest

import maidr
from maidr.util.seaborn_version import (
    _drawn,
    is_supported,
    note_drawn,
    unpatched_seaborn,
)


def _with_seaborn(monkeypatch, version):
    module = types.ModuleType("seaborn")
    if version is not None:
        module.__version__ = version
    monkeypatch.setitem(sys.modules, "seaborn", module)


@pytest.fixture
def figure():
    fig, ax = plt.subplots()
    ax.bar(["a", "b"], [1, 2])
    yield fig
    _drawn.discard(fig)
    plt.close(fig)


def _render_quietly(fig) -> list[warnings.WarningMessage]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        maidr.render(fig)
    return [w for w in caught if "seaborn" in str(w.message)]


@pytest.mark.parametrize(
    ("version", "supported"),
    [("0.13.2", True), ("0.14.0.dev0", True), ("0.12.2", False), ("", True)],
)
def test_which_versions_are_supported(version, supported):
    assert is_supported(version) is supported


def test_no_seaborn_loaded_renders(monkeypatch, figure):
    monkeypatch.delitem(sys.modules, "seaborn", raising=False)
    note_drawn(figure.axes[0])
    assert unpatched_seaborn() is None
    assert _render_quietly(figure) == []


def test_a_supported_seaborn_renders_what_it_drew(monkeypatch, figure):
    _with_seaborn(monkeypatch, "0.13.2")
    note_drawn(figure.axes[0])
    assert _render_quietly(figure) == []


def test_an_unreadable_version_renders(monkeypatch, figure):
    _with_seaborn(monkeypatch, None)
    note_drawn(figure.axes[0])
    assert _render_quietly(figure) == []


def test_an_old_seaborn_leaves_a_matplotlib_chart_alone(monkeypatch, figure):
    """Someone with an old seaborn for styling, drawing with matplotlib."""
    _with_seaborn(monkeypatch, "0.12.2")
    assert _render_quietly(figure) == []


def test_a_chart_an_old_seaborn_drew_is_refused(monkeypatch, figure):
    _with_seaborn(monkeypatch, "0.12.2")
    note_drawn(figure.axes[0])

    with pytest.raises(RuntimeError) as raised:
        maidr.render(figure)

    message = str(raised.value)
    assert "seaborn 0.12.2" in message
    assert "0.13" in message
    assert 'pip install -U "maidr[seaborn]"' in message


@pytest.mark.parametrize("entry", ["render", "save_html"])
def test_each_way_to_render_refuses_it(monkeypatch, figure, tmp_path, entry):
    """``show`` and the widgets render through the same ``_create_html_tag``."""
    _with_seaborn(monkeypatch, "0.12.2")
    note_drawn(figure.axes[0])
    with pytest.raises(RuntimeError, match="drawn with seaborn 0.12.2"):
        if entry == "render":
            maidr.render(figure)
        else:
            maidr.save_html(figure, str(tmp_path / "chart.html"))
    assert not (tmp_path / "chart.html").exists()


def test_every_public_plotting_call_is_wrapped():
    """The wrapped names cover every plotting call the installed seaborn lists.

    seaborn's modules list their public calls in ``__all__``; a call added
    there and missing here would draw a chart that is not refused.
    """
    import importlib

    pytest.importorskip("seaborn")
    from maidr.patch._seaborn_version import _GRIDS, _PLOTTING_CALLS

    listed: set[str] = set()
    for name in (
        "axisgrid",
        "categorical",
        "distributions",
        "matrix",
        "regression",
        "relational",
    ):
        listed |= set(importlib.import_module(f"seaborn.{name}").__all__)
    assert listed - set(_GRIDS) <= set(_PLOTTING_CALLS)
    assert set(_GRIDS) <= listed


def test_a_subfigure_marks_its_root(monkeypatch):
    _with_seaborn(monkeypatch, "0.12.2")
    fig = plt.figure()
    ax = fig.subfigures(1, 2)[0].subplots()
    ax.bar(["a"], [1])
    try:
        note_drawn(ax)
        assert fig in _drawn
    finally:
        _drawn.discard(fig)
        plt.close(fig)


def test_a_grid_is_followed_to_its_figure(figure):
    """A grid has ``.figure``, or ``.fig`` before seaborn 0.11.2."""
    note_drawn(types.SimpleNamespace(fig=figure))
    assert figure in _drawn


def test_clearing_the_figure_forgets_what_seaborn_drew(monkeypatch, figure):
    _with_seaborn(monkeypatch, "0.12.2")
    note_drawn(figure.axes[0])
    figure.clear()
    figure.subplots().bar(["a", "b"], [1, 2])
    assert _render_quietly(figure) == []


_STAND_IN = """\
__version__ = "0.12.2"

import matplotlib.pyplot as plt


def barplot(x=None, y=None, ax=None):
    ax = ax or plt.gca()
    ax.bar(x, y)
    return ax


class FacetGrid:
    def __init__(self):
        self.fig, self.axes = plt.subplots()
"""

_SCRIPT = """\
{imports}
import matplotlib.pyplot as plt

fig, ax = plt.subplots()
ax.bar(['a', 'b'], [1, 2])
maidr.render(fig)
print("matplotlib rendered")

{draw}
try:
    maidr.render(fig)
except RuntimeError as error:
    print("refused:", error)
"""


@pytest.mark.parametrize(
    "imports",
    ["import maidr\nimport seaborn", "import seaborn\nimport maidr"],
    ids=["maidr-first", "seaborn-first"],
)
@pytest.mark.parametrize(
    "draw",
    [
        "fig, ax = plt.subplots()\nseaborn.barplot(x=['a'], y=[1], ax=ax)",
        "fig = seaborn.FacetGrid().fig\nfig.axes[0].bar(['a'], [1])",
    ],
    ids=["axes-level", "grid"],
)
def test_an_old_seaborn_end_to_end(tmp_path, imports, draw):
    """In a process of its own, with a stand-in for seaborn 0.12.

    The import warns once; a matplotlib chart renders; a chart the stand-in
    drew, through an axes-level call or on a grid, is refused.
    """
    package = tmp_path / "seaborn"
    package.mkdir()
    (package / "__init__.py").write_text(_STAND_IN)
    script = tmp_path / "chart.py"
    script.write_text(_SCRIPT.format(imports=imports, draw=draw))
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), *sys.path]))
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stderr.count("has left seaborn unpatched") == 1, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0] == "matplotlib rendered", result.stdout
    assert lines[1].startswith("refused: maidr: this chart was drawn with seaborn")
