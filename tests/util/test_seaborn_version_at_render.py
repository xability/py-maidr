"""An unpatched seaborn is said again where a chart is rendered.

``maidr[seaborn]`` is an extra, so an older seaborn installed for something
else stays in place, and maidr leaves it unpatched with one warning at the
import (``tests/patch/test_seaborn_version.py``).  That warning is easily
scrolled past -- a notebook's first cell -- and what it warns about is not
visible in the chart: a seaborn chart is still drawn, but read only through
the matplotlib calls seaborn made.  So every render says it again, at the
line that rendered.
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
from maidr.util.seaborn_version import is_supported, unpatched_seaborn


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
    plt.close(fig)


def _render_warnings(fig) -> list[warnings.WarningMessage]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        maidr.render(fig)
    return [w for w in caught if "unpatched" in str(w.message)]


@pytest.mark.parametrize(
    ("version", "supported"),
    [("0.13.2", True), ("0.14.0.dev0", True), ("0.12.2", False), ("", True)],
)
def test_which_versions_are_supported(version, supported):
    assert is_supported(version) is supported


def test_no_seaborn_loaded_says_nothing(monkeypatch, figure):
    monkeypatch.delitem(sys.modules, "seaborn", raising=False)
    assert unpatched_seaborn() is None
    assert _render_warnings(figure) == []


def test_a_supported_seaborn_says_nothing(monkeypatch, figure):
    _with_seaborn(monkeypatch, "0.13.2")
    assert _render_warnings(figure) == []


def test_an_unreadable_version_says_nothing(monkeypatch, figure):
    _with_seaborn(monkeypatch, None)
    assert _render_warnings(figure) == []


def test_an_old_seaborn_is_named_at_the_rendering_line(monkeypatch, figure):
    _with_seaborn(monkeypatch, "0.12.2")
    caught = _render_warnings(figure)

    assert len(caught) == 1
    warning = caught[0]
    assert issubclass(warning.category, UserWarning)
    message = str(warning.message)
    assert "seaborn 0.12.2" in message
    assert "0.13" in message
    assert 'pip install -U "maidr[seaborn]"' in message
    # The line that called maidr.render, not a line inside maidr.
    assert os.path.abspath(warning.filename) == os.path.abspath(__file__)


def test_each_rendering_line_is_told(monkeypatch, figure):
    """Shown once per line under Python's default filter, not once per process.

    The default action keys a warning by its message and location, so a
    warning located inside maidr would be shown for the first chart only.
    Located at the caller's line, each cell or call site that renders shows it.
    """
    _with_seaborn(monkeypatch, "0.12.2")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("default")
        # A fresh registry for this module, as a new process would have.
        monkeypatch.setitem(globals(), "__warningregistry__", {})
        maidr.render(figure)
        maidr.render(figure)
    lines = {w.lineno for w in caught if "unpatched" in str(w.message)}
    assert len(lines) == 2


def test_an_old_seaborn_warns_at_import_and_at_render(tmp_path):
    """End to end, in a process of its own, with a stand-in for seaborn 0.12.

    The import warns once, as before; the render warns again, naming the
    script's own line.
    """
    package = tmp_path / "seaborn"
    package.mkdir()
    (package / "__init__.py").write_text('__version__ = "0.12.2"\n')
    script = tmp_path / "chart.py"
    script.write_text(
        "import maidr\n"
        "import seaborn\n"
        "import matplotlib.pyplot as plt\n"
        "fig, ax = plt.subplots()\n"
        "ax.bar(['a', 'b'], [1, 2])\n"
        "maidr.render(fig)\n"
    )
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), *sys.path]))
    result = subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stderr.count("left seaborn unpatched") == 2, result.stderr
    assert f"{script}:6: UserWarning" in result.stderr, result.stderr
