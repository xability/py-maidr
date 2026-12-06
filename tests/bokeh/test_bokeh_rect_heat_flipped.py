"""A ``rect`` heatmap on a flipped numeric range reads as drawn.

maidr.js reads a ``heat`` layer's rows top first and its columns left to
right. The ``rect`` reader sorted a numeric axis's cells by ascending
coordinate whatever the range, which is drawn bottom-up only on an upright
range. Measured in Chromium (the glyph view's ``sy``): under
``figure(y_range=Range1d(35, 5))`` the cells at ``y=10`` are drawn at the
top, and they were emitted as the bottom row. #985 and #989 fixed the same
for ``image``; this does it for ``rect``. A ``FactorRange``'s factor order
is already the drawn order, and stays as it was.
"""

from __future__ import annotations

import warnings

import pandas as pd
import pytest

pytest.importorskip("bokeh")
from bokeh.models import DataRange1d, Range1d  # noqa: E402
from bokeh.plotting import figure  # noqa: E402
from bokeh.transform import linear_cmap  # noqa: E402

from maidr.bokeh.bokeh_maidr import BokehMaidr  # noqa: E402

warnings.filterwarnings("ignore")

NUMERIC = pd.DataFrame(
    {"x": [1, 2, 1, 2, 1, 2], "y": [10, 10, 20, 20, 30, 30], "v": range(1, 7)}
)
FACTORS = pd.DataFrame({"x": list("ababab"), "y": list("uuvvww"), "v": range(1, 7)})


def _heat(p) -> tuple[dict, dict]:
    maidr = BokehMaidr(p)
    schema = maidr._flatten_maidr()
    (layer,) = [
        layer for row in schema["subplots"] for cell in row for layer in cell["layers"]
    ]
    data = {str(getattr(k, "value", k)): v for k, v in layer["data"].items()}
    return data, maidr


def _rect(p, frame: pd.DataFrame, **kwargs):
    return p.rect(
        x="x",
        y="y",
        width=1,
        height=10 if frame is NUMERIC else 1,
        source=frame,
        fill_color=linear_cmap("v", "Viridis256", 1, 6),
        **kwargs,
    )


@pytest.mark.parametrize(
    "y_range", [Range1d(35, 5), DataRange1d(flipped=True)], ids=["Range1d", "flipped"]
)
def test_a_flipped_y_range_puts_the_lowest_row_on_top(y_range) -> None:
    p = figure(y_range=y_range)
    _rect(p, NUMERIC)
    data, _ = _heat(p)
    # Before: y ['30', '20', '10'] and the points with them.
    assert data["y"] == ["10", "20", "30"]
    assert data["points"] == [[1, 2], [3, 4], [5, 6]]


def test_a_flipped_x_range_runs_the_columns_right_to_left() -> None:
    p = figure(x_range=Range1d(3, 0))
    _rect(p, NUMERIC)
    data, _ = _heat(p)
    assert data["x"] == ["2", "1"]
    assert data["points"] == [[6, 5], [4, 3], [2, 1]]


def test_an_extra_flipped_range_the_renderer_names() -> None:
    p = figure()
    p.extra_y_ranges = {"down": Range1d(35, 5)}
    _rect(p, NUMERIC, y_range_name="down")
    data, _ = _heat(p)
    assert data["y"] == ["10", "20", "30"]


def test_an_upright_range_reads_as_before() -> None:
    p = figure()
    _rect(p, NUMERIC)
    data, _ = _heat(p)
    assert data["y"] == ["30", "20", "10"]
    assert data["x"] == ["1", "2"]
    assert data["points"] == [[5, 6], [3, 4], [1, 2]]


@pytest.mark.parametrize(
    ("y_factors", "top"), [(["u", "v", "w"], "w"), (["w", "v", "u"], "u")]
)
def test_a_factor_range_keeps_its_own_order(y_factors, top) -> None:
    p = figure(x_range=["a", "b"], y_range=y_factors)
    _rect(p, FACTORS)
    data, _ = _heat(p)
    assert data["y"][0] == top
    assert data["y"] == list(reversed(y_factors))


def test_the_highlight_grid_follows_the_cells() -> None:
    p = figure(y_range=Range1d(35, 5))
    renderer = _rect(p, NUMERIC)
    _, maidr = _heat(p)
    (layer,) = maidr.layers
    # Keyed bottom row first: on this range that is y=30, source rows 4, 5.
    assert layer.highlight["grid"][0] == [[renderer.id, 4], [renderer.id, 5]]
    assert layer.highlight["grid"][-1] == [[renderer.id, 0], [renderer.id, 1]]
