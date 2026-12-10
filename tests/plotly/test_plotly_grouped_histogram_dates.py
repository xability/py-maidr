"""Stacked and grouped histograms over dates, and histogram2d over dates (#1000).

Since #990 a single plotly histogram over dates is binned where plotly bins
it. A stack or group of them (``barmode='stack'``/``'group'``) still formed
no layer, and a ``histogram2d`` with a date axis read its dates as numbers,
found none, and formed no layer either.

The group is now binned on one grid of dates from every trace's dates
together, as plotly bins it, and the ``histogram2d`` bins each date axis the
same way. The values pinned here were read off plotly's own ``gd.calcdata``
in Chromium, with the plotly.js the installed package ships, in
America/Chicago and Asia/Seoul; ``tests/browser/test_plotly_grouped_histogram_dates.py``
holds more cases to it.
"""

from __future__ import annotations

import logging

import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

A = ["2024-01-01 08:10", "2024-01-01 08:40", "2024-01-01 09:20", "2024-01-01 11:05"]
B = ["2024-01-01 09:50", "2024-01-01 10:15", "2024-01-01 10:45"]

#: Plotly's hour bins for A and B together, as each bar names its bin
#: (#1007), and each trace's counts. Every trace runs over the group's
#: bins, B with nothing at the two it draws no bar at (#1006).
BINS_A = [
    "08:00 through 09:00",
    "09:00 through 10:00",
    "10:00 through 11:00",
    "11:00 through 12:00",
]
COUNTS_A = [2, 1, 0, 1]
BINS_B = BINS_A
COUNTS_B = [0, 1, 2, 0]


def _layers(fig) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _span(label: str) -> str:
    """A bin of 2024-01-01, named as the bar names it, as its two clock times."""
    low, high = label.split(" through ")
    assert low.startswith("2024-01-01 ") and high.startswith("2024-01-01 "), label
    return f"{low[-5:]} through {high[-5:]}"


def _read(series: list[dict], at: str, count: str) -> tuple[list, list]:
    return [_span(p[at]) for p in series], [p[count] for p in series]


def _edges(series: list[dict], at: str) -> list[str]:
    """Each bar's ``xMin``/``xMax`` (``yMin``/``yMax``), named as :func:`_span`.

    The edges are epoch milliseconds of the wall-clock time plotly draws, so
    they are read back in UTC, as the axis's date format reads them.
    """

    def clock(edge: int) -> str:
        when = pd.Timestamp(edge, unit="ms")
        assert when.date() == pd.Timestamp("2024-01-01").date(), when
        return when.strftime("%H:%M")

    return [f"{clock(p[f'{at}Min'])} through {clock(p[f'{at}Max'])}" for p in series]


#: The binned axis's format, which maidr.js 5.0.0 reads the edges with
#: (#1040): the hour and minute, since the edges are not midnights, in UTC.
DATE_FORMAT = {
    "type": "date",
    "dateOptions": {
        "year": "numeric",
        "month": "numeric",
        "day": "numeric",
        "timeZone": "UTC",
        "hour": "numeric",
        "minute": "2-digit",
    },
}


@pytest.mark.parametrize(
    ("barmode", "plot_type"),
    [("stack", PlotType.STACKED), ("group", PlotType.DODGED)],
)
def test_a_group_over_dates_is_binned_on_one_grid(barmode, plot_type):
    fig = go.Figure(
        [go.Histogram(x=A, name="a"), go.Histogram(x=B, name="b")]
    ).update_layout(barmode=barmode)
    (layer,) = _layers(fig)

    assert layer["type"] is plot_type
    first, second = layer["data"]
    assert [p[MaidrKey.Z.value] for p in first + second] == ["a"] * 4 + ["b"] * 4
    assert _read(first, "x", "y") == (BINS_A, COUNTS_A)
    assert _read(second, "x", "y") == (BINS_B, COUNTS_B)
    # The same bins as numbers, for maidr.js to word in the reader's language.
    assert _edges(first, "x") == _edges(second, "x") == BINS_A
    assert layer["axes"]["x"]["format"] == DATE_FORMAT


def test_a_group_on_its_side_reads_its_dates_off_y():
    fig = go.Figure(
        [go.Histogram(y=A, name="a"), go.Histogram(y=B, name="b")]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    assert layer["orientation"] == "horz"
    first, second = layer["data"]
    assert _read(first, "y", "x") == (BINS_A, COUNTS_A)
    assert _read(second, "y", "x") == (BINS_B, COUNTS_B)
    assert _edges(first, "y") == _edges(second, "y") == BINS_A
    assert not any("xMin" in p or "xMax" in p for p in first + second)
    assert layer["axes"]["y"]["format"] == DATE_FORMAT


def test_an_express_date_column_split_by_colour():
    frame = pd.DataFrame(
        {"when": pd.to_datetime(A + B), "who": ["a"] * len(A) + ["b"] * len(B)}
    )
    (layer,) = _layers(px.histogram(frame, x="when", color="who", barmode="stack"))

    first, second = layer["data"]
    assert _read(first, "x", "y") == (BINS_A, COUNTS_A)
    assert _read(second, "x", "y") == (BINS_B, COUNTS_B)


def test_a_start_named_on_some_traces_only_is_not_read(caplog):
    # Plotly then bins the other traces from a start of its own, which
    # depends on the reader's zone: measured, the second trace's first bin
    # is drawn in America/Chicago and not in Asia/Seoul.
    fig = go.Figure(
        [
            go.Histogram(x=A, name="a", xbins={"start": "2024-01-01"}),
            go.Histogram(x=B, name="b"),
        ]
    ).update_layout(barmode="stack")

    with caplog.at_level(logging.WARNING):
        assert _layers(fig) == []
    assert caplog.text.count("bin start on some traces only") == 1


def test_the_same_bins_on_every_trace_are_read():
    bins = {"start": "2024-01-01 08:00", "end": "2024-01-01 12:00", "size": 7_200_000}
    fig = go.Figure(
        [
            go.Histogram(x=A, name="a", xbins=bins),
            go.Histogram(x=B, name="b", xbins=bins),
        ]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    first, second = layer["data"]
    assert _read(first, "x", "y") == (
        ["08:00 through 10:00", "10:00 through 12:00"],
        [3, 1],
    )
    assert _read(second, "x", "y") == (
        ["08:00 through 10:00", "10:00 through 12:00"],
        [1, 2],
    )


def test_a_number_among_the_dates_declines_the_group():
    # Plotly places a number on a date axis, and this does not read it.
    fig = go.Figure(
        [go.Histogram(x=A, name="a"), go.Histogram(x=[1704067200000], name="b")]
    ).update_layout(barmode="stack")

    assert _layers(fig) == []


def test_a_numeric_group_is_read_as_before():
    fig = go.Figure(
        [go.Histogram(x=[1, 2, 2, 3], name="a"), go.Histogram(x=[2, 3, 3], name="b")]
    ).update_layout(barmode="stack")
    (layer,) = _layers(fig)

    assert layer["type"] is PlotType.STACKED
    assert "format" not in layer["axes"]["x"]


class TestHistogram2dOverDates:
    X = [
        "2024-01-01",
        "2024-01-02",
        "2024-01-02",
        "2024-01-05",
        "2024-01-06",
        "2024-01-09",
    ]
    Y = [1, 2, 2, 3, 1, 2]

    def test_a_date_axis_is_binned_and_named_as_plotly_bins_it(self):
        # Plotly's week bins from Sunday 2023-12-31, and unit bins on y.
        (layer,) = _layers(go.Figure(go.Histogram2d(x=self.X, y=self.Y)))

        assert layer["type"] is PlotType.HEAT
        assert layer["data"][MaidrKey.X] == [
            "2023-12-31 through 2024-01-07",
            "2024-01-07 through 2024-01-14",
        ]
        assert layer["data"][MaidrKey.Y] == [
            "2.5 through 3.5",
            "1.5 through 2.5",
            "0.5 through 1.5",
        ]
        assert layer["data"][MaidrKey.POINTS] == [[1, 0], [2, 1], [2, 0]]

    def test_the_y_axis_too(self):
        (layer,) = _layers(go.Figure(go.Histogram2d(x=self.Y, y=self.X)))

        assert layer["data"][MaidrKey.X] == [
            "0.5 through 1.5",
            "1.5 through 2.5",
            "2.5 through 3.5",
        ]
        assert layer["data"][MaidrKey.Y] == [
            "2024-01-07 through 2024-01-14",
            "2023-12-31 through 2024-01-07",
        ]

    def test_a_time_of_day_is_written(self):
        when = [
            f"2024-01-01 {hour:02d}:{minute:02d}"
            for hour in range(8, 18)
            for minute in (5, 35)
        ]
        (layer,) = _layers(go.Figure(go.Histogram2d(x=when, y=[1, 2] * 10)))

        assert layer["data"][MaidrKey.X][0].startswith("2024-01-01 ")
        assert all(
            len(label) == len("2024-01-01 08:00 through 2024-01-01 10:00")
            for label in layer["data"][MaidrKey.X]
        )

    def test_a_number_among_the_dates_forms_no_layer(self):
        x = [*self.X, 1704067200000]
        fig = go.Figure(go.Histogram2d(x=x, y=[*self.Y, 1])).update_xaxes(type="date")

        assert _layers(fig) == []

    def test_a_histogram2dcontour_over_dates_still_forms_no_layer(self):
        # Its widened grid is not ported for dates.
        assert _layers(go.Figure(go.Histogram2dContour(x=self.X, y=self.Y))) == []
