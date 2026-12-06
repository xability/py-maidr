"""Histograms plotly bins on one grid are read on that grid.

Plotly.js bins the traces of a bin group -- the facets of ``px.histogram``
and ``px.density_heatmap``, the colours of ``barmode="overlay"``, every trace
naming one ``bingroup`` -- over their samples together
(``maidr/plotly/bin_groups.py``). Each figure here is drawn by the plotly.js
the installed ``plotly`` package ships, and every trace's bins as plotly
computed them (``gd.calcdata``) are held to the layer the reader emits for
it.

Before the bin groups were read, each facet was binned on its own samples:
facet "a" of a ``px.density_heatmap`` was announced as three columns 2 wide
where plotly drew two columns 5 wide.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.browser

plotly = pytest.importorskip("plotly")
pd = pytest.importorskip("pandas")

import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from plotly.subplots import make_subplots  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: The plotly.js the installed package ships.
_PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"

#: Every trace's bins as plotly.js computed them, by ``uid``: for a 1-D
#: histogram "centre=value" per bar with a value, for a 2-D one the edges
#: (centres for a contour) and the grid, bottom row first.
_DRAWN = """async (figure) => {
  const gd = document.getElementById("g");
  await Plotly.newPlot(gd, figure.data, figure.layout);
  const num = (v) => Number(Number(v).toPrecision(12));
  const out = {};
  for (const cd of gd.calcdata) {
    const trace = cd[0].trace;
    if (trace.visible !== true) continue;
    if (trace.type === "histogram") {
      out[trace.uid] = cd.filter((d) => d.s).map((d) => `${num(d.p)}=${num(d.s)}`);
    } else {
      out[trace.uid] = {
        x: cd[0].x.map(num),
        y: cd[0].y.map(num),
        z: cd[0].z.map((row) => row.map(num)),
      };
    }
  }
  return out;
}"""


def _num(value: float) -> float:
    """A number to the twelve figures `_DRAWN` keeps."""
    return float(f"{float(value):.12g}")


def _js(value: float) -> str:
    """A number as a JavaScript template string writes it."""
    value = _num(value)
    return str(int(value)) if value.is_integer() else repr(value)


def _centre(position) -> float:
    """A bar's place along the binned axis: a number, or the centre of the
    range a stacked bar's bin is named by, ``"0 through 5"``."""
    if not isinstance(position, str):
        return position
    low, high = (_edge(part) for part in position.split(" through "))
    return (low + high) / 2


def _bars(points: list[dict], binned: str, counted: str) -> list[str]:
    return [
        f"{_js(_centre(point[binned]))}={_js(point[counted])}"
        for point in points
        if point[counted]
    ]


def _edge(text: str) -> float:
    """One edge of a bin label: a number, or a date as epoch milliseconds."""
    try:
        return _num(float(text))
    except ValueError:
        instant = np.datetime64(text.replace(" ", "T"), "ms")
        return _num(instant.astype("int64"))


def _edges(labels: list[str]) -> list[float]:
    """The edges a 2-D histogram's bin labels name, ``"0 through 5"`` and on."""
    pairs = [[_edge(part) for part in label.split(" through ")] for label in labels]
    return [pairs[0][0]] + [high for _, high in pairs]


def _emitted(fig: go.Figure) -> dict:
    """What the reader emits for each trace, in the shapes of `_DRAWN`."""
    out: dict = {}
    for plot in PlotlyMaidr(fig)._plots:
        traces = getattr(plot, "_traces", None) or [plot._trace]
        kind = plot._trace.get("type")
        if kind == "histogram" and len(traces) > 1:
            schema = plot.render()
            binned, counted = ("y", "x") if plot._horizontal else ("x", "y")
            for trace, series in zip(traces, schema["data"]):
                out[trace["uid"]] = _bars(series, binned, counted)
        elif kind == "histogram":
            binned, counted = ("y", "x") if plot._horizontal else ("x", "y")
            out[plot._trace["uid"]] = _bars(plot.render()["data"], binned, counted)
        elif kind == "histogram2d":
            data = plot.render()["data"]
            out[plot._trace["uid"]] = {
                "x": _edges(data["x"]),
                "y": _edges(list(reversed(data["y"]))),
                "z": [[_num(v) for v in row] for row in reversed(data["points"])],
            }
        elif kind == "histogram2dcontour":
            cells, x_edges, y_edges = plot._binned()
            out[plot._trace["uid"]] = {
                "x": [_num(v) for v in (x_edges[:-1] + x_edges[1:]) / 2],
                "y": [_num(v) for v in (y_edges[:-1] + y_edges[1:]) / 2],
                "z": [[_num(v or 0) for v in row] for row in cells],
            }
    return out


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(3)
    n = 120
    return pd.DataFrame(
        {
            # Facet "a" narrow and facet "b" wide, so that binned alone each
            # would have a width of its own.
            "x": np.round(
                rng.normal(size=n) * np.repeat([0.5, 4], n // 2)
                + np.repeat([0, 4], n // 2),
                2,
            ),
            "y": np.round(rng.normal(size=n) * 2, 2),
            "f": np.repeat(["a", "b"], n // 2),
            "c": rng.choice(["u", "v"], n),
            # Days over three months, binned a fortnight wide in a facet and
            # a month wide over both.
            "d": pd.Timestamp("2024-01-01")
            + pd.to_timedelta(
                np.concatenate(
                    [rng.integers(0, 20, n // 2), rng.integers(10, 90, n // 2)]
                ),
                unit="D",
            ),
            # Days over six weeks: a grid of whole weeks in a facet and
            # over both, so a 2-D grid of dates has bins of one width.
            "w": pd.Timestamp("2024-01-01")
            + pd.to_timedelta(
                np.concatenate(
                    [rng.integers(0, 20, n // 2), rng.integers(10, 40, n // 2)]
                ),
                unit="D",
            ),
        }
    )


_A = [1, 1.2, 3.1, 3.3, 5]
_B = [5.1, 2, 9, 9.5, 2.2, 8]


def _overlay(**specs) -> go.Figure:
    return go.Figure(
        [
            go.Histogram(x=_A, bingroup="g", **specs.get("first", {})),
            go.Histogram(x=_B, bingroup="g", **specs.get("second", {})),
            go.Histogram(x=[0.5, 3, 6], bingroup="g", **specs.get("third", {})),
        ],
        layout={"barmode": "overlay"},
    )


def _shared_subplots() -> go.Figure:
    fig = make_subplots(rows=2, cols=2, shared_xaxes="all", shared_yaxes="all")
    fig.add_trace(go.Histogram(x=_A), 1, 1)
    fig.add_trace(go.Histogram(x=_B), 2, 2)
    return fig


def _cases() -> dict:
    frame = _frame()
    return {
        "px.histogram facets": px.histogram(frame, x="x", facet_col="f"),
        "px.histogram facets, horizontal": px.histogram(frame, y="x", facet_col="f"),
        "px.histogram facets with nbins": px.histogram(
            frame, x="x", facet_col="f", nbins=7
        ),
        "px.histogram facets, probability": px.histogram(
            frame, x="x", facet_col="f", histnorm="probability"
        ),
        "px.histogram colours overlaid": px.histogram(
            frame, x="x", color="f", barmode="overlay"
        ),
        "px.histogram colours stacked in facets": px.histogram(
            frame, x="x", color="c", facet_col="f"
        ),
        "px.histogram facets over dates": px.histogram(frame, x="d", facet_col="f"),
        "px.density_heatmap facets": px.density_heatmap(
            frame, x="x", y="y", facet_col="f"
        ),
        "px.density_heatmap facets over dates": px.density_heatmap(
            frame, x="w", y="y", facet_col="f"
        ),
        "px.density_heatmap with a marginal": px.density_heatmap(
            frame, x="x", y="y", marginal_x="histogram"
        ),
        "px.density_contour facets": px.density_contour(
            frame, x="x", y="y", facet_col="f"
        ),
        "one bingroup": _overlay(),
        "one bingroup, a start on the second": _overlay(
            second={"xbins": {"start": 3.3}}
        ),
        "one bingroup, an end on the first": _overlay(
            first={"xbins": {"end": 4, "size": 2}}
        ),
        "a stack, a start on the second": go.Figure(
            [go.Histogram(x=_A), go.Histogram(x=_B, xbins={"start": 3.3})],
            layout={"barmode": "stack"},
        ),
        "one bingroup, the second legend-only": _overlay(
            second={"visible": "legendonly"}
        ),
        "one bingroup, the second hidden": _overlay(
            second={"visible": False, "xbins": {"size": 1}}
        ),
        "no bingroup, overlaid": go.Figure(
            [go.Histogram(x=_A), go.Histogram(x=_B)], layout={"barmode": "overlay"}
        ),
        "matched axes on two subplots": _shared_subplots(),
    }


def _as_json(fig: go.Figure) -> dict:
    """The figure as plotly.js is handed it, ``uid`` kept (``to_json`` drops
    it)."""
    return json.loads(json.dumps(fig.to_dict(), cls=plotly.utils.PlotlyJSONEncoder))


@pytest.fixture(scope="module")
def drawn(browser) -> dict:
    """Each case's bins as plotly.js computed them, and its figure."""
    cases = _cases()
    for fig in cases.values():
        for index, trace in enumerate(fig.data):
            trace.uid = f"t{index}"
    page = browser.new_page()
    try:
        page.set_content('<div id="g" style="width:900px;height:500px"></div>')
        page.add_script_tag(path=str(_PLOTLY_JS))
        return {
            name: (fig, page.evaluate(_DRAWN, _as_json(fig)))
            for name, fig in cases.items()
        }
    finally:
        page.close()


@pytest.mark.parametrize("name", list(_cases()))
def test_each_trace_is_read_on_the_bins_plotly_draws(drawn, name):
    fig, theirs = drawn[name]
    ours = _emitted(fig)
    assert ours == theirs, json.dumps({"plotly": theirs, "maidr": ours}, indent=1)
