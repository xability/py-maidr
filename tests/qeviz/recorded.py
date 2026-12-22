"""qeviz plots for the tests, recorded from the real package.

qe-viz is not on PyPI, so the suite cannot install it. A plot here is a class
of the package's name and shape, holding what the real one held
(``fixtures/make_fixtures.py``), with a stand-in for its JavaScript.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

PLOTS = json.loads(
    (Path(__file__).parent / "fixtures" / "plots.json").read_text(encoding="utf-8")
)

#: The two elements qeviz defines, taking the calls maidr makes of them. The
#: script holds the markup maidr looks for, as qeviz's own does.
STAND_IN_JS = """
var usage = "<qe-graph>not this one</qe-graph>";
customElements.define("qe-visual", class extends HTMLElement {
  setModelData(model) { window.qevizModel = model; }
});
customElements.define("qe-graph", class extends HTMLElement {
  setHighlight(marks) { window.qevizMarks = marks; }
  clearHighlight() { window.qevizMarks = null; }
});
"""


class QEPlot:
    """The part of ``qeviz.QEPlot`` maidr reads."""

    def __init__(self, model: dict, graph: str) -> None:
        self.model = model
        self._graph = graph

    def _repr_html_(self) -> str:
        return (
            f"<script>{STAND_IN_JS}</script>\n"
            f'<qe-visual id="qeviz-1">\n  {self._graph}\n</qe-visual>\n'
            f"<script>/* {json.dumps(self.model)} */</script>"
        )


def recorded(name: str) -> QEPlot:
    """One recorded plot."""
    return QEPlot(json.loads(json.dumps(PLOTS[name]["model"])), PLOTS[name]["graph"])


def stand_in(monkeypatch: Any) -> None:
    """Have ``sys.modules`` hold a ``qeviz`` whose plots these are."""
    module = types.ModuleType("qeviz")
    module.QEPlot = QEPlot  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "qeviz", module)
