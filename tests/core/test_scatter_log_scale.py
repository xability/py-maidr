"""A scatter says which of its axes is logarithmic.

maidr.js cuts the grid a reader moves by from the range of the points when the
axes describe none, and a log axis describes none: its ticks are not evenly
apart in value. Cells even in value put most of the points of such a chart in
the first, so ``scale: "log"`` asks for cells even along the axis as drawn.
Every reader keeps the points themselves in plain values.
"""

from __future__ import annotations

import json
import warnings

import matplotlib.pyplot as plt
import pytest

import maidr  # noqa: F401
from maidr.core.figure_manager import FigureManager

X = [1.0, 10.0, 100.0, 1000.0]
Y = [3.0, 5.0, 4.0, 9.0]


def _layer(schema: dict) -> dict:
    """The only layer of a figure's schema, as the page receives it."""
    (layer,) = [
        layer
        for row in json.loads(json.dumps(schema))["subplots"]
        for cell in row
        for layer in cell["layers"]
    ]
    assert layer["type"] == "point"
    return layer


def _scales(layer: dict) -> tuple:
    assert [point["x"] for point in layer["data"]] == pytest.approx(X)
    return layer["axes"]["x"].get("scale"), layer["axes"]["y"].get("scale")


@pytest.mark.parametrize(
    ("x_scale", "y_scale", "expected"),
    [
        ("log", "linear", ("log", None)),
        ("linear", "log", (None, "log")),
        ("log", "log", ("log", "log")),
        ("linear", "linear", (None, None)),
        # Linear near zero: a power of ten is not what every cell covers.
        ("symlog", "linear", (None, None)),
    ],
)
def test_matplotlib(x_scale, y_scale, expected):
    fig, ax = plt.subplots()
    try:
        ax.scatter(X, Y)
        ax.set_xscale(x_scale)
        ax.set_yscale(y_scale)
        axes = FigureManager.get_maidr(fig)._plots[0].schema["axes"]

        assert (axes["x"].get("scale"), axes["y"].get("scale")) == expected
        # A step in value says nothing on a log axis.
        assert ("tickStep" in axes["x"]) == (x_scale == y_scale == "linear")
    finally:
        plt.close(fig)


def test_plotly():
    go = pytest.importorskip("plotly.graph_objects")
    from maidr.plotly.plotly_maidr import PlotlyMaidr

    fig = go.Figure(go.Scatter(x=X, y=Y, mode="markers"))
    assert _scales(_layer(PlotlyMaidr(fig)._flatten_maidr())) == (None, None)

    fig.update_xaxes(type="log")
    assert _scales(_layer(PlotlyMaidr(fig)._flatten_maidr())) == ("log", None)


def test_bokeh():
    pytest.importorskip("bokeh")
    from bokeh.plotting import figure

    from maidr.bokeh.bokeh_maidr import BokehMaidr

    plot = figure(y_axis_type="log")
    plot.scatter(X, Y)

    assert _scales(_layer(BokehMaidr(plot)._flatten_maidr())) == (None, "log")


@pytest.mark.parametrize(
    ("trans", "expected"),
    [("log10", "log"), ("log2", "log"), ("log", "log"), ("log1p", None), ("sqrt", None)],
)
def test_plotnine(trans, expected):
    p9 = pytest.importorskip("plotnine")
    import pandas as pd

    from maidr.plotnine import PlotnineMaidr

    plot = (
        p9.ggplot(pd.DataFrame({"x": X, "y": Y}), p9.aes("x", "y"))
        + p9.geom_point()
        + p9.scale_x_continuous(trans=trans)
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        schema = PlotnineMaidr(plot)._flatten_maidr()

    assert _scales(_layer(schema)) == (expected, None)
