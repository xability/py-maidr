"""A plotly heatmap is emitted in the order plotly.js draws its cells.

maidr.js reads a ``heat`` layer's rows top row first and its columns left
to right. The reader turned the rows over by trace index and reversed an
axis only when the layout declared it reversed, which is the drawn order
only when the trace's coordinates rise and the reversal is declared on the
axis itself. Measured in Chromium on plotly.js (``calcdata`` cell centres
through each axis's ``c2p``), these were walked the wrong way on
``origin/main``:

- ``transpose=True``: plotly draws ``z[i][j]`` in column ``i``, row ``j``;
  the grid was emitted untransposed, under column labels it does not have.
- coordinates that fall -- ``y=[30, 20, 10]``, ``x=[2, 1]``, falling dates,
  falling edges, ``dy`` or ``dx`` below zero -- put the first row at the top
  or the first column at the right.
- a ``px.imshow(..., facet_col=...)`` facet: its y axis is reversed through
  ``matches="y"``, and only ``yaxis`` declares ``autorange="reversed"``.

Each expected grid below is the one plotly.js drew, top row first.
"""

from __future__ import annotations

import warnings

import pytest

pytest.importorskip("plotly")
import numpy as np  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from plotly.subplots import make_subplots  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

warnings.filterwarnings("ignore")

#: Three rows of two; ``z[0]`` is the row at the first ``y``.
Z = [[1, 2], [3, 4], [5, 6]]


def _heat_layers(fig) -> list[dict]:
    """Every heat layer's data, keyed by raw strings, in subplot order."""
    out = []
    for row in PlotlyMaidr(fig)._flatten_maidr()["subplots"]:
        for cell in row:
            for layer in cell.get("layers", []):
                if str(getattr(layer["type"], "value", layer["type"])) == "heat":
                    data = layer["data"]
                    out.append(
                        {str(getattr(k, "value", k)): v for k, v in data.items()}
                    )
    return out


def _one(fig) -> dict:
    (layer,) = _heat_layers(fig)
    return layer


class TestTranspose:
    def test_emits_the_grid_plotly_draws(self) -> None:
        # Before: [[5, 6], [3, 4], [1, 2]] -- three rows under three columns.
        layer = _one(
            go.Figure(go.Heatmap(z=Z, transpose=True, x=["a", "b", "c"], y=["p", "q"]))
        )
        assert layer["points"] == [[2.0, 4.0, 6.0], [1.0, 3.0, 5.0]]
        assert layer["x"] == ["a", "b", "c"]
        assert layer["y"] == ["q", "p"]

    def test_composes_with_two_reversed_axes(self) -> None:
        fig = go.Figure(
            go.Heatmap(z=Z, transpose=True),
            layout={
                "xaxis": {"autorange": "reversed"},
                "yaxis": {"autorange": "reversed"},
            },
        )
        assert _one(fig)["points"] == [[5.0, 3.0, 1.0], [6.0, 4.0, 2.0]]

    def test_leaves_the_cells_a_short_row_lacks_blank(self) -> None:
        fig = go.Figure(go.Heatmap(z=[[1, 2], [3], [5, 6]], transpose=True))
        assert _one(fig)["points"] == [[2.0, None, 6.0], [1.0, 3.0, 5.0]]


class TestFallingCoordinates:
    def test_falling_y_puts_the_first_row_on_top(self) -> None:
        # Before: [[5, 6], [3, 4], [1, 2]] under y [10, 20, 30].
        layer = _one(go.Figure(go.Heatmap(z=Z, y=[30, 20, 10])))
        assert layer["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
        assert layer["y"] == [30.0, 20.0, 10.0]

    def test_falling_x_runs_each_row_right_to_left(self) -> None:
        layer = _one(go.Figure(go.Heatmap(z=Z, x=[2, 1])))
        assert layer["points"] == [[6.0, 5.0], [4.0, 3.0], [2.0, 1.0]]
        assert layer["x"] == [1.0, 2.0]

    def test_falling_x_on_a_reversed_axis_is_left_alone(self) -> None:
        fig = go.Figure(
            go.Heatmap(z=Z, x=[5, 1]), layout={"xaxis": {"autorange": "reversed"}}
        )
        assert _one(fig)["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]

    def test_falling_dates(self) -> None:
        dates = np.array(["2022-01-01", "2021-01-01", "2020-01-01"], "datetime64[ns]")
        layer = _one(go.Figure(go.Heatmap(z=Z, y=dates)))
        assert layer["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]

    def test_falling_edges(self) -> None:
        layer = _one(go.Figure(go.Heatmap(z=Z, y=[3, 2, 1, 0])))
        assert layer["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
        assert layer["y"] == [3.0, 2.0, 1.0, 0.0]

    def test_a_negative_dy(self) -> None:
        layer = _one(go.Figure(go.Heatmap(z=Z, y0=10, dy=-1)))
        assert layer["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]

    def test_a_negative_dx(self) -> None:
        layer = _one(go.Figure(go.Heatmap(z=Z, dx=-1)))
        assert layer["points"] == [[6.0, 5.0], [4.0, 3.0], [2.0, 1.0]]

    def test_px_imshow_with_falling_labels(self) -> None:
        # imshow reverses y, so the smallest label is drawn on top.
        layer = _one(px.imshow(np.array(Z), y=[30, 20, 10]))
        assert layer["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]
        assert layer["y"] == [10.0, 20.0, 30.0]

    def test_px_imshow_lower_with_falling_labels(self) -> None:
        layer = _one(px.imshow(np.array(Z), x=[9, 1], origin="lower"))
        assert layer["points"] == [[6.0, 5.0], [4.0, 3.0], [2.0, 1.0]]


class TestLeftAsTheTraceGivesIt:
    def test_a_category_axis_places_by_order_not_value(self) -> None:
        fig = go.Figure(
            go.Heatmap(z=Z, y=[10, 5, 0]), layout={"yaxis": {"type": "category"}}
        )
        assert _one(fig)["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]

    def test_rising_coordinates_read_as_before(self) -> None:
        layer = _one(go.Figure(go.Heatmap(z=Z, x=["a", "b"], y=[0, 1, 2])))
        assert layer["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]
        assert layer["y"] == [2.0, 1.0, 0.0]

    def test_coordinates_that_double_back_are_not_reordered(self) -> None:
        # Plotly draws such cells overlapping one another: no single order.
        layer = _one(go.Figure(go.Heatmap(z=Z, y=[0, 10, 5])))
        assert layer["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]


class TestMatchedAxes:
    def test_every_px_imshow_facet_reads_top_row_first(self) -> None:
        # Before: the second facet came out [[50, 60], [30, 40], [10, 20]].
        fig = px.imshow(np.stack([np.array(Z), np.array(Z) * 10]), facet_col=0)
        first, second = _heat_layers(fig)
        assert first["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
        assert second["points"] == [[10.0, 20.0], [30.0, 40.0], [50.0, 60.0]]

    @pytest.mark.parametrize("declared_on", ["yaxis", "yaxis2"])
    def test_a_reversal_on_either_side_of_matches(self, declared_on: str) -> None:
        fig = make_subplots(rows=1, cols=2)
        fig.add_trace(go.Heatmap(z=Z), 1, 1)
        fig.add_trace(go.Heatmap(z=Z), 1, 2)
        fig.update_layout(yaxis2={"matches": "y"})
        fig.layout[declared_on].autorange = "reversed"
        for layer in _heat_layers(fig):
            assert layer["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]

    def test_an_unmatched_axis_is_not_reversed_by_its_neighbour(self) -> None:
        fig = make_subplots(rows=1, cols=2)
        fig.add_trace(go.Heatmap(z=Z), 1, 1)
        fig.add_trace(go.Heatmap(z=Z), 1, 2)
        fig.update_yaxes(autorange="reversed", row=1, col=1)
        first, second = _heat_layers(fig)
        assert first["points"] == [[1.0, 2.0], [3.0, 4.0], [5.0, 6.0]]
        assert second["points"] == [[5.0, 6.0], [3.0, 4.0], [1.0, 2.0]]

    def test_a_matched_histogram2d_facet_reads_top_row_first(self) -> None:
        fig = make_subplots(rows=1, cols=2)
        for col in (1, 2):
            fig.add_trace(
                go.Histogram2d(x=[0, 0, 1, 2, 2, 2], y=[0, 1, 1, 0, 1, 1]), 1, col
            )
        fig.update_layout(yaxis={"autorange": "reversed"}, yaxis2={"matches": "y"})
        first, second = _heat_layers(fig)
        assert second["points"] == first["points"]
        assert first["points"] == [[1.0, 1.0], [2.0, 2.0]]

    def test_a_cycle_of_matches_ends(self) -> None:
        # Not a figure plotly lays out as matched; this only pins that
        # following ``matches`` stops.
        fig = make_subplots(rows=1, cols=2)
        fig.add_trace(go.Heatmap(z=Z), 1, 1)
        fig.add_trace(go.Heatmap(z=Z), 1, 2)
        fig.update_layout(
            yaxis={"matches": "y2"}, yaxis2={"matches": "y", "autorange": "reversed"}
        )
        assert len(_heat_layers(fig)) == 2
