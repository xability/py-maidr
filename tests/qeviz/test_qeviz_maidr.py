"""``maidr.render``/``save_html``/``close`` of a qeviz plot."""

from __future__ import annotations

import builtins
import json
import re
import sys
from pathlib import Path

import pytest

import maidr
from maidr.qeviz.utils import is_qeviz_plot
from maidr.widget.streamlit import maidr_html

from .recorded import PLOTS, QEPlot, recorded, stand_in


@pytest.fixture(autouse=True)
def _qeviz(monkeypatch: pytest.MonkeyPatch) -> None:
    stand_in(monkeypatch)


def _schema(html: str) -> dict | None:
    """The schema the page binds."""
    found = re.search(r"var schema = (.*);\n", html)
    assert found
    return json.loads(found.group(1))


@pytest.mark.parametrize("name", list(PLOTS))
def test_every_plot_renders_with_its_layers(name: str) -> None:
    html = str(maidr.render(recorded(name), use_cdn=False))
    schema = _schema(html)
    assert schema is not None
    ((subplot,),) = schema["subplots"]
    assert subplot["layers"]
    ids = [layer["id"] for layer in subplot["layers"]]
    assert len(set(ids)) == len(ids)


def test_the_page_holds_qevizs_script_and_element_once() -> None:
    html = str(maidr.render(recorded("group"), use_cdn=False))
    assert html.count('customElements.define("qe-graph"') == 1
    assert html.count('<qe-edges group="A">') == 1
    # qeviz numbers its element by the clock, and two plots can share one.
    assert "qeviz-1" not in html


def test_the_plots_title_is_the_charts() -> None:
    assert _schema(str(maidr.render(recorded("titled"))))["title"] == "Game one"
    assert "title" not in _schema(str(maidr.render(recorded("group"))))


def test_hover_mode_reaches_the_schema() -> None:
    html = str(maidr.render(recorded("group"), hover_mode="off"))
    assert _schema(html)["hoverMode"] == "off"


def test_a_name_that_reads_as_markup_stays_a_name() -> None:
    plot = recorded("group")
    plot.model["points"]["data"][0]["QEUNIT"] = "</script><b>__LOADER__"
    html = str(maidr.render(plot, use_cdn=False))
    assert "</script><b>" not in html
    labels = [p["label"] for p in _schema(html)["subplots"][0][0]["layers"][-1]["data"]]
    assert labels[0] == "</script><b>__LOADER__"


def test_a_plot_that_draws_nothing_is_shown_with_a_warning() -> None:
    plot = QEPlot(PLOTS["bare"]["model"], '<qe-graph width="700px"></qe-graph>')
    with pytest.warns(UserWarning, match="nothing drawn") as caught:
        html = str(maidr.render(plot))
    assert caught[0].filename == __file__
    assert _schema(html) is None


def test_a_page_maidr_cannot_read_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(QEPlot, "_repr_html_", lambda self: "<p>new</p>")
    with pytest.raises(ValueError, match="qe-viz"):
        maidr.render(recorded("group"))


def test_save_html_writes_the_page_and_the_bundle(tmp_path: Path) -> None:
    out = maidr.save_html(recorded("group"), str(tmp_path / "ena.html"), use_cdn=False)
    assert _schema(Path(out).read_text(encoding="utf-8"))
    assert list(tmp_path.glob("lib/maidr-*/maidr.js"))


def test_close_and_shiny_take_the_plot(monkeypatch: pytest.MonkeyPatch) -> None:
    maidr.close(recorded("group"))
    pytest.importorskip("shiny")
    from maidr.widget.shiny import _check_supported

    monkeypatch.setattr(QEPlot, "__module__", "qeviz")
    _check_supported(recorded("group"), "plot")


def test_streamlit_is_handed_an_unchanged_chart_unchanged() -> None:
    first = maidr_html(recorded("group"), use_cdn=False)
    assert maidr_html(recorded("group"), use_cdn=False) == first
    assert maidr_html(recorded("minus"), use_cdn=False) != first


def test_the_probe_does_not_import_qeviz(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(sys.modules, "qeviz")
    real = builtins.__import__

    def importing(name, *args, **kwargs):
        assert name.split(".")[0] != "qeviz", "the probe imported qeviz"
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", importing)
    assert not is_qeviz_plot(object())
    monkeypatch.setitem(sys.modules, "qeviz", None)
    assert not is_qeviz_plot(object())


def test_the_plots_element_is_as_tall_as_the_plot() -> None:
    """Without a height of its own a Shiny frame measured it at none, and cut
    maidr's text off below the chart."""
    html = str(maidr.render(recorded("group"), use_cdn=False))
    assert re.search(r'<qe-visual id="[^"]+" style="height: 500px;">', html)
