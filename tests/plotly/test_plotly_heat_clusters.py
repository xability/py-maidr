"""A two-level plotly axis groups a heatmap's cells into clusters.

``x=[[outer, ...], [inner, ...]]`` puts a trace on a *multicategory* axis.
The two levels were emitted as they stood, so ``data.x`` was two lists for a
grid of four columns. Each expected order below is the one measured in
Chromium on the plotly.js that plotly ships, from the cells' text and
``_categories``.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("plotly")
import plotly.graph_objects as go  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

Z = [[1, 2, 3, 4], [5, 6, 7, 8]]
LEVELS = [["A", "A", "B", "B"], ["a", "b", "a", "b"]]


def _data(layout: dict | None = None, **trace) -> dict:
    fig = go.Figure(go.Heatmap(**{"z": Z, **trace}), layout=layout or {})
    (layer,) = PlotlyMaidr(fig)._flatten_maidr()["subplots"][0][0]["layers"]
    return {str(getattr(k, "value", k)): v for k, v in layer["data"].items()}


@pytest.mark.parametrize("spell", [list, np.array])
def test_the_outer_level_is_the_cluster_and_the_inner_the_name(spell):
    data = _data(x=spell(LEVELS), y=[["R", "S"], ["r1", "r2"]])

    assert data == {
        "points": [[5, 6, 7, 8], [1, 2, 3, 4]],
        "x": ["a", "b", "a", "b"],
        "y": ["r2", "r1"],
        "xClusters": ["A", "A", "B", "B"],
        "yClusters": ["S", "R"],
    }


def test_reversed_axes_turn_the_clusters_over():
    data = _data(
        {"xaxis": {"autorange": "reversed"}, "yaxis": {"autorange": "reversed"}},
        x=LEVELS,
        y=[["R", "S"], ["r1", "r2"]],
    )

    assert data["points"] == [[4, 3, 2, 1], [8, 7, 6, 5]]
    assert data["x"] == ["b", "a", "b", "a"]
    assert data["xClusters"] == ["B", "B", "A", "A"]
    assert data["yClusters"] == ["R", "S"]


def test_a_group_listed_in_pieces_is_drawn_together():
    data = _data(x=[["A", "B", "A", "B"], ["a", "a", "b", "b"]])

    assert data["points"][1] == [1, 3, 2, 4]
    assert data["x"] == ["a", "b", "a", "b"]
    assert data["xClusters"] == ["A", "A", "B", "B"]


def test_a_category_order_does_nothing_on_two_levels():
    data = _data(
        {"xaxis": {"categoryorder": "category ascending"}},
        x=[["B", "B", "A", "A"], ["b", "a", "b", "a"]],
    )

    assert data["points"][1] == [1, 2, 3, 4]
    assert data["xClusters"] == ["B", "B", "A", "A"]


def test_numbers_are_written_as_their_ticks_are():
    data = _data(x=[[2, 2, 1, 1], [1, 2, 1, 2]])

    assert data["x"] == ["1", "2", "1", "2"]
    assert data["xClusters"] == ["2", "2", "1", "1"]


def test_a_two_by_two_grid_is_told_from_two_labels():
    levels = _data(z=[[1, 2], [3, 4]], x=[["A", "B"], ["a", "b"]])
    labels = _data(z=[[1, 2], [3, 4]], x=["a", "b"])

    assert levels["xClusters"] == ["A", "B"]
    assert set(labels) == {"points", "x", "y"}


def test_one_level_has_no_clusters():
    assert set(_data(x=list("abcd"), y=["p", "q"])) == {"points", "x", "y"}
    assert set(_data()) == {"points", "x", "y"}
