"""A plotly box or violin over dates is summarized as plotly draws it (#969).

Both box readers cast a box's samples to numbers, and a ``datetime`` column
reaches them as ISO strings. Since #967 such a box was dropped with a
warning, and a violin over dates raised ``ValueError`` out of
``maidr.save_html``, taking every other layer of the figure with it.

On a date axis plotly places a date at the wall-clock time written in it
and computes a box's quartiles, fences and a violin's density on those
instants. The readers now do the same -- epoch milliseconds of the wall
clock, read as UTC -- and give the value axis a date format read in UTC.
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

WHEN = pd.to_datetime(
    [
        "2024-01-01 09:00",
        "2024-01-01 12:00",
        "2024-01-01 15:00",
        "2024-01-02 09:00",
        "2024-01-03 10:00",
        "2024-01-05 00:00",
    ]
)
FRAME = pd.DataFrame({"when": WHEN, "group": list("aabbab")})

#: The box plotly draws over WHEN, to the minute.
WHEN_BOX = {
    "min": "2024-01-01T09:00",
    "q1": "2024-01-01T12:00",
    "q2": "2024-01-02T00:00",
    "q3": "2024-01-03T10:00",
    "max": "2024-01-05T00:00",
}

#: A date format read in UTC, with the time of day.
TIMED = {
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


def _layers(fig) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _types(fig) -> list[PlotType]:
    return [layer["type"] for layer in _layers(fig)]


def _minutes(box: dict) -> dict:
    """A box's five statistics as ISO instants to the minute."""
    return {
        key: str(np.datetime64(round(box[key]), "ms").astype("datetime64[m]"))
        for key in WHEN_BOX
    }


@pytest.mark.parametrize(
    ("fig", "value_axis"),
    [
        (go.Figure(go.Box(x=WHEN)), "x"),
        (go.Figure(go.Box(y=WHEN)), "y"),
        (go.Figure(go.Box(y=[str(when) for when in WHEN])), "y"),
        (go.Figure(go.Box(y=list(WHEN))), "y"),
    ],
    ids=["x", "y", "date strings", "Timestamps"],
)
def test_a_box_over_dates_is_summarized_on_the_instants(fig, value_axis):
    (layer,) = _layers(fig)

    assert layer["type"] is PlotType.BOX
    (box,) = layer["data"]
    assert _minutes(box) == WHEN_BOX
    assert layer["axes"][value_axis]["format"] == TIMED


def test_a_grouped_box_over_dates():
    (layer,) = _layers(px.box(FRAME, x="group", y="when"))

    assert [_minutes(box) for box in layer["data"]] == [
        {
            "min": "2024-01-01T09:00",
            "q1": "2024-01-01T09:45",
            "q2": "2024-01-01T12:00",
            "q3": "2024-01-02T22:30",
            "max": "2024-01-03T10:00",
        },
        {
            "min": "2024-01-01T15:00",
            "q1": "2024-01-01T19:30",
            "q2": "2024-01-02T09:00",
            "q3": "2024-01-04T08:15",
            "max": "2024-01-05T00:00",
        },
    ]
    assert layer["axes"]["y"]["format"] == TIMED


def test_two_traces_over_dates():
    fig = go.Figure([go.Box(y=WHEN, name="first"), go.Box(y=WHEN[:3], name="second")])
    (layer,) = _layers(fig)

    assert [box[MaidrKey.Z.value] for box in layer["data"]] == ["first", "second"]
    assert _minutes(layer["data"][0]) == WHEN_BOX
    assert layer["axes"]["y"]["format"] == TIMED


def test_a_zone_is_dropped_as_plotly_drops_it():
    # Plotly draws each date at the time written in it.
    fig = go.Figure(go.Box(y=["2024-01-01T09:00Z", "2024-01-01T12:00+09:00"]))
    (layer,) = _layers(fig)

    assert _minutes(layer["data"][0])["min"] == "2024-01-01T09:00"
    assert _minutes(layer["data"][0])["max"] == "2024-01-01T12:00"


def test_whole_days_are_read_as_days():
    # Every statistic of these falls on a midnight.
    days = pd.to_datetime(["2024-01-01"] * 3 + ["2024-01-03"] * 3)
    (layer,) = _layers(go.Figure(go.Box(y=days)))

    assert layer["axes"]["y"]["format"] == {
        "type": "date",
        "dateOptions": {
            "year": "numeric",
            "month": "numeric",
            "day": "numeric",
            "timeZone": "UTC",
        },
    }


def test_a_date_maidr_cannot_place_drops_the_box(caplog):
    # A two-digit year is a date to plotly, which counts it in the box.
    fig = go.Figure(go.Box(y=[str(when) for when in WHEN] + ["24-01-03"]))

    assert PlotType.BOX not in _types(fig)
    assert "cannot place" in caplog.text


def test_the_layers_beside_it_are_still_read():
    # The line comes first, so plotly makes the y axis linear and draws no
    # box from the dates.
    fig = go.Figure(
        [
            go.Scatter(x=[1, 2, 3], y=[1, 3, 2], mode="lines"),
            go.Box(y=WHEN),
        ]
    )

    assert _types(fig) == [PlotType.LINE]


def test_the_numeric_box_beside_it_is_still_read():
    # The numbers come first: a linear axis, on which the dates are no
    # samples.
    fig = go.Figure(
        [go.Box(y=[1, 2, 3, 4, 5], name="counts"), go.Box(y=WHEN, name="when")]
    )
    (layer,) = _layers(fig)

    assert layer["type"] is PlotType.BOX
    assert [box[MaidrKey.Q2.value] for box in layer["data"]] == [3]
    assert "format" not in layer["axes"]["y"]


def test_a_sample_that_is_not_a_number_is_left_out_of_its_box():
    # Plotly draws this box from the four numbers.
    fig = go.Figure(go.Box(y=[1, 2, "n/a", 4, 5]))
    (layer,) = _layers(fig)

    assert layer["data"][0][MaidrKey.Q2.value] == 3
    assert layer["data"][0][MaidrKey.MIN.value] == 1
    assert layer["data"][0][MaidrKey.MAX.value] == 5


class TestAViolinOverDates:
    def test_it_no_longer_raises(self, tmp_path):
        import maidr

        fig = px.violin(FRAME, x="group", y="when")
        maidr.save_html(fig, file=str(tmp_path / "violin.html"), use_cdn=False)

    def test_its_box_and_curve_are_on_the_instants(self):
        box, kde = _layers(go.Figure(go.Violin(y=WHEN, name="when")))

        assert box["type"] is PlotType.VIOLIN_BOX
        assert kde["type"] is PlotType.VIOLIN_KDE
        (summary,) = box["data"]
        assert _minutes(summary) == WHEN_BOX
        assert box["axes"]["y"]["format"] == TIMED
        assert kde["axes"]["y"]["format"] == TIMED
        (curve,) = kde["data"]
        positions = [point["y"] for point in curve]
        # Plotly's soft span: two bandwidths past each end of the sample.
        assert positions[0] < summary["min"] < summary["max"] < positions[-1]
        assert positions == sorted(positions)

    def test_a_grouped_one(self):
        box, _ = _layers(px.violin(FRAME, x="group", y="when"))

        assert [summary[MaidrKey.Z.value] for summary in box["data"]] == ["a", "b"]

    def test_a_date_maidr_cannot_place_drops_the_violins(self, caplog):
        fig = go.Figure(go.Violin(y=[str(when) for when in WHEN] + ["24-01-03"]))

        assert _layers(fig) == []
        assert "cannot place" in caplog.text

    def test_one_trace_it_cannot_place_drops_every_violin_of_the_subplot(self, caplog):
        # Dropping only the second would move its neighbours' selectors onto
        # violins plotly draws in other places.
        fig = go.Figure(
            [
                go.Violin(y=WHEN, name="clean"),
                go.Violin(y=[str(when) for when in WHEN] + ["24-01-03"], name="mixed"),
            ]
        )

        assert _layers(fig) == []
        assert "cannot place" in caplog.text

    def test_a_word_among_the_dates_is_left_out(self):
        # plotly.js reads "n/a" as no date and draws the violin without it.
        fig = go.Figure(go.Violin(y=[str(when) for when in WHEN] + ["n/a"]))
        box, _ = _layers(fig)

        assert _minutes(box["data"][0]) == WHEN_BOX

    def test_a_numeric_violin_is_unaffected(self):
        box, _ = _layers(go.Figure(go.Violin(y=[1, 2, 3, 4, 5])))

        assert box["data"][0][MaidrKey.Q2.value] == 3
        assert "format" not in box["axes"]["y"]
