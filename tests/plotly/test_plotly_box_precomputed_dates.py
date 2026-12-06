"""A plotly box whose statistics are given as dates is read as plotly draws it.

A box with ``q1``, ``median`` and ``q3`` given directly is drawn by plotly
from those values. Given as dates, on a date axis, plotly places each at the
wall-clock time written in it, as it places a sample. The reader took only
finite numbers there, so such a box was dropped with ``has no complete
quartiles`` and the figure had no layer (#998).

What plotly draws was measured in Chromium with the plotly.js the installed
package ships (``gd.calcdata``), and the values below are those:

* on an axis declared ``type="date"``, the box is drawn from the dates, its
  fences where given and its quartiles where not;
* on an axis whose type is left to plotly, with no trace holding values on
  it, plotly makes it a linear axis and draws a flat line at 0: there is
  nothing to read, and the box stays dropped;
* an axis typed a date axis by a trace of samples drawn first counts as
  declared.

``tests/browser/test_plotly_box_precomputed_dates.py`` holds the reading to
plotly's ``calcdata`` in the browser.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: The issue's box.
GIVEN = {
    "q1": ["2024-01-02"],
    "median": ["2024-01-04"],
    "q3": ["2024-01-08"],
    "lowerfence": ["2024-01-01"],
    "upperfence": ["2024-01-12"],
}

#: What plotly draws for it, to the minute.
DRAWN = {
    "min": "2024-01-01T00:00",
    "q1": "2024-01-02T00:00",
    "q2": "2024-01-04T00:00",
    "q3": "2024-01-08T00:00",
    "max": "2024-01-12T00:00",
}

#: A date format read in UTC.
DAYS = {
    "type": "date",
    "dateOptions": {
        "year": "numeric",
        "month": "numeric",
        "day": "numeric",
        "timeZone": "UTC",
    },
}
TIMED = {
    "type": "date",
    "dateOptions": {**DAYS["dateOptions"], "hour": "numeric", "minute": "2-digit"},
}


def _layers(fig) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _minutes(box: dict) -> dict:
    """A box's five statistics as ISO instants to the minute."""
    return {
        key: str(np.datetime64(round(box[key]), "ms").astype("datetime64[m]"))
        for key in DRAWN
    }


@pytest.mark.parametrize(
    ("fig", "value_axis"),
    [
        (go.Figure(go.Box(x=["a"], **GIVEN)).update_yaxes(type="date"), "y"),
        (go.Figure(go.Box(y=["a"], **GIVEN)).update_xaxes(type="date"), "x"),
    ],
    ids=["upright", "on its side"],
)
def test_a_box_given_as_dates_is_read(fig, value_axis):
    (layer,) = _layers(fig)

    assert layer["type"] is PlotType.BOX
    (box,) = layer["data"]
    assert _minutes(box) == DRAWN
    assert box[MaidrKey.Z.value] == "a"
    assert layer["axes"][value_axis]["format"] == DAYS


def test_a_time_of_day_is_read_and_named():
    fig = go.Figure(
        go.Box(
            x=["a", "b"],
            q1=["2024-01-02 06:00", "2024-02-01"],
            median=["2024-01-04 12:30", "2024-02-03"],
            q3=["2024-01-08", "2024-02-09"],
            lowerfence=["2024-01-01", "2024-01-20"],
            upperfence=["2024-01-12 18:00", "2024-02-20"],
        )
    ).update_yaxes(type="date")
    (layer,) = _layers(fig)

    assert [_minutes(box) for box in layer["data"]] == [
        {
            "min": "2024-01-01T00:00",
            "q1": "2024-01-02T06:00",
            "q2": "2024-01-04T12:30",
            "q3": "2024-01-08T00:00",
            "max": "2024-01-12T18:00",
        },
        {
            "min": "2024-01-20T00:00",
            "q1": "2024-02-01T00:00",
            "q2": "2024-02-03T00:00",
            "q3": "2024-02-09T00:00",
            "max": "2024-02-20T00:00",
        },
    ]
    assert layer["axes"]["y"]["format"] == TIMED


def test_dates_of_every_kind_are_placed_as_plotly_places_them():
    # A zone is dropped: plotly draws the wall-clock time written.
    fig = go.Figure(
        go.Box(
            x=["a"],
            q1=[pd.Timestamp("2024-01-02")],
            median=[dt.datetime(2024, 1, 4, 9)],
            q3=[pd.Timestamp("2024-01-08", tz="Asia/Seoul")],
            lowerfence=[dt.date(2024, 1, 1)],
            upperfence=["2024-01-12"],
        )
    ).update_yaxes(type="date")
    (layer,) = _layers(fig)

    assert _minutes(layer["data"][0]) == {**DRAWN, "q2": "2024-01-04T09:00"}


def test_without_fences_the_whiskers_end_at_the_quartiles():
    fig = go.Figure(
        go.Box(x=["a"], q1=["2024-01-02"], median=["2024-01-04"], q3=["2024-01-08"])
    ).update_yaxes(type="date")
    (layer,) = _layers(fig)

    assert _minutes(layer["data"][0]) == {
        **DRAWN,
        "min": "2024-01-02T00:00",
        "max": "2024-01-08T00:00",
    }


def test_a_fence_that_is_no_date_gives_way_to_its_quartile():
    fig = go.Figure(go.Box(x=["a"], **{**GIVEN, "upperfence": ["soon"]})).update_yaxes(
        type="date"
    )
    (layer,) = _layers(fig)

    assert _minutes(layer["data"][0]) == {**DRAWN, "max": "2024-01-08T00:00"}


def test_an_axis_left_to_plotly_draws_no_box(caplog):
    # No trace holds values on the y axis, so plotly makes it linear and
    # draws a flat line at 0.
    assert _layers(go.Figure(go.Box(x=["a"], **GIVEN))) == []
    assert "no complete quartiles" in caplog.text


def test_samples_drawn_first_make_the_axis_a_date_axis():
    fig = go.Figure(
        [
            go.Box(
                y=pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-09"]), name="s"
            ),
            go.Box(x=["a"], **GIVEN),
        ]
    )
    (layer,) = _layers(fig)

    assert [box[MaidrKey.Z.value] for box in layer["data"]] == ["s", "a"]
    assert _minutes(layer["data"][1]) == DRAWN
    assert layer["axes"]["y"]["format"]["type"] == "date"


def test_two_traces_given_as_dates():
    fig = go.Figure(
        [go.Box(x=["a"], **GIVEN, name="one"), go.Box(x=["b"], **GIVEN, name="two")]
    ).update_yaxes(type="date")
    (layer,) = _layers(fig)

    assert [_minutes(box) for box in layer["data"]] == [DRAWN, DRAWN]
    assert layer["axes"]["y"]["format"] == DAYS


def test_a_date_maidr_cannot_place_drops_the_box(caplog):
    # A number is a date to plotly on a date axis, and where it draws it
    # depends on the reader's zone: measured, 1704153600000 is drawn at
    # 18:00 the day before in America/Chicago and at 09:00 in Asia/Seoul.
    fig = go.Figure(
        go.Box(x=["a", "b"], **{k: v * 2 for k, v in GIVEN.items()})
    ).update_yaxes(type="date")
    fig.data[0].q1 = ["2024-01-02", 1704153600000]
    (layer,) = _layers(fig)

    assert [box[MaidrKey.Z.value] for box in layer["data"]] == ["a"]
    assert "cannot place" in caplog.text


def test_numbers_on_a_numeric_axis_are_read_as_before():
    fig = go.Figure(
        go.Box(x=["a"], q1=[2], median=[4], q3=[8], lowerfence=[1], upperfence=[12])
    )
    (layer,) = _layers(fig)

    assert {key: layer["data"][0][key] for key in DRAWN} == {
        "min": 1,
        "q1": 2,
        "q2": 4,
        "q3": 8,
        "max": 12,
    }
    assert "format" not in layer["axes"]["y"]
