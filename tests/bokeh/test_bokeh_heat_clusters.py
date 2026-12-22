"""The outer level of nested factors is the cluster of a ``rect`` heatmap's cells."""

from __future__ import annotations

import pytest

pytest.importorskip("bokeh")
from bokeh.models import ColumnDataSource, FactorRange  # noqa: E402
from bokeh.plotting import figure  # noqa: E402
from bokeh.transform import linear_cmap  # noqa: E402

from maidr.bokeh.bokeh_maidr import BokehMaidr  # noqa: E402


def _layer(columns: list, rows: list, x_range=None):
    """A heatmap valued ``10 * row + column`` over the given factors."""
    cells = [(c, r) for r in rows for c in columns]
    source = ColumnDataSource(
        {
            "x": [c for c, _ in cells],
            "y": [r for _, r in cells],
            "v": [10 * rows.index(r) + columns.index(c) for c, r in cells],
        }
    )
    p = figure(x_range=FactorRange(*(x_range or columns)), y_range=FactorRange(*rows))
    p.rect(
        "x", "y", 1, 1, source=source, fill_color=linear_cmap("v", "Viridis256", 0, 20)
    )
    (layer,) = BokehMaidr(p).layers
    data = {str(getattr(k, "value", k)): v for k, v in layer.schema["data"].items()}
    return data, layer.highlight["grid"]


COLUMNS = [("Fruit", "Apple"), ("Fruit", "Pear"), ("Root", "Beet")]


def test_the_outer_level_is_the_cluster():
    data, _ = _layer(COLUMNS, [("Q1", "Jan"), ("Q2", "Apr")])

    assert data == {
        "x": ["Apple", "Pear", "Beet"],
        # The first factor is drawn at the bottom, and rows go top first.
        "y": ["Apr", "Jan"],
        "points": [[10, 11, 12], [0, 1, 2]],
        "xClusters": ["Fruit", "Fruit", "Root"],
        "yClusters": ["Q2", "Q1"],
    }


def test_a_group_listed_in_pieces_is_drawn_together():
    # BokehJS gathers it: `map_two_levels` keys the outer level in a Map.
    data, grid = _layer(COLUMNS, ["u"], [COLUMNS[0], COLUMNS[2], COLUMNS[1]])

    assert data["x"] == ["Apple", "Pear", "Beet"]
    assert data["points"] == [[0, 1, 2]]
    assert [cell[1] for cell in grid[0]] == [0, 1, 2]


def test_three_levels_keep_the_inner_two_as_the_name():
    data, _ = _layer(
        [("A", "x", "1"), ("B", "x", "1"), ("A", "y", "1"), ("A", "x", "2")], ["u"]
    )

    assert data["x"] == ["x, 1", "x, 2", "y, 1", "x, 1"]
    assert data["xClusters"] == ["A", "A", "A", "B"]
    assert data["points"] == [[0, 3, 2, 1]]


def test_flat_factors_have_no_clusters():
    data, _ = _layer(["a", "b"], ["u", "v"])

    assert set(data) == {"x", "y", "points"}
