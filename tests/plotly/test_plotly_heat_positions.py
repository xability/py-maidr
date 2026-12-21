"""A plotly heatmap that names no cells is named where plotly places them.

maidr.js cannot open a ``heat`` layer without both ``x`` and ``y``: with
the bundled 4.18.1, the page of ``go.Heatmap(z=...)`` or
``px.imshow(array)`` stopped with "t.x is not iterable" and no key reached
the chart. The reader left both out when the trace gave none. Plotly
places such a trace's cells at ``x0 + i * dx`` and ``y0 + j * dy``
(``0, 1, 2, ...`` by default) and ticks the axes with those values, so
those are emitted, in the drawn order of the cells they name.
"""

from __future__ import annotations

import warnings

import pytest

pytest.importorskip("plotly")
import numpy as np  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

warnings.filterwarnings("ignore")

Z = [[1, 2], [3, 4], [5, 6]]


def _data(fig) -> dict:
    (layer,) = PlotlyMaidr(fig)._flatten_maidr()["subplots"][0][0]["layers"]
    return {str(getattr(k, "value", k)): v for k, v in layer["data"].items()}


def test_an_unlabelled_heatmap_is_named_by_index() -> None:
    # Before: neither key was emitted.
    data = _data(go.Figure(go.Heatmap(z=Z)))
    assert data["x"] == [0, 1]
    # Rows top first, as the points are.
    assert data["y"] == [2, 1, 0]
    assert data["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]


def test_px_imshow_of_an_array() -> None:
    # imshow reverses y, so row 0 is drawn on top.
    data = _data(px.imshow(np.array(Z)))
    assert data["x"] == [0, 1]
    assert data["y"] == [0, 1, 2]
    assert data["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]


def test_x0_and_dx_place_the_cells() -> None:
    data = _data(go.Figure(go.Heatmap(z=Z, x0=10, dx=5, y0=-1, dy=0.5)))
    assert data["x"] == [10, 15]
    assert data["y"] == [0, -0.5, -1]


def test_a_reversed_x_axis_names_the_columns_right_to_left() -> None:
    fig = go.Figure(go.Heatmap(z=Z), layout={"xaxis": {"autorange": "reversed"}})
    data = _data(fig)
    assert data["x"] == [1, 0]
    assert data["points"][0] == [6.0, 5.0]


def test_one_named_axis_keeps_its_names() -> None:
    data = _data(go.Figure(go.Heatmap(z=Z, x=["a", "b"])))
    assert data["x"] == ["a", "b"]
    assert data["y"] == [2, 1, 0]


def test_a_date_x0_is_named_by_index() -> None:
    # Not placed here: a date x0 with a step in milliseconds.
    data = _data(go.Figure(go.Heatmap(z=Z, x0="2020-01-01", dx=86_400_000)))
    assert data["x"] == [0, 1]
