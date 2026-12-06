"""A histogram over dates is binned as plotly bins it (#699, #969).

``px.histogram`` over a ``date_range`` reached the numeric binning as a
``datetime64`` array, and six days came out as bin bounds around
``1.704e15`` on a grid of ``1e11`` microseconds (#699). A temporal sample
then formed no layer until plotly's date rules were ported.

They are now, in ``maidr/plotly/date_bins.py``: a single histogram over
dates is binned on the instants plotly places its dates at -- the
wall-clock time written in each, read as UTC -- and its binned axis carries
a date format that reads them back in UTC. ``tests/browser/
test_plotly_date_bins.py`` holds the bins to plotly.js's own. A grouped
histogram over dates is binned on one grid for every trace (#1000; see
``test_plotly_grouped_histogram_dates.py``).
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

plotly = pytest.importorskip("plotly")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.histogram import is_temporal_sample  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

DAYS = pd.date_range("2024-01-01", periods=6, freq="D")


def frame() -> pd.DataFrame:
    return pd.DataFrame({"d": DAYS, "v": [1, 3, 2, 5, 4, 6], "g": list("aabbab")})


def layers(fig) -> list[dict]:
    return PlotlyMaidr(fig)._flatten_maidr()["subplots"][0][0]["layers"]


def hours(ms: float) -> str:
    """An instant as an ISO date to the minute."""
    return str(np.datetime64(int(ms), "ms").astype("datetime64[m]"))


def bins(layer: dict) -> list[tuple[str, str, int]]:
    """A date histogram layer's bins, as (start, end, count)."""
    low, high, count = (
        ("yMin", "yMax", "x")
        if layer.get("orientation") == "horz"
        else ("xMin", "xMax", "y")
    )
    return [(hours(p[low]), hours(p[high]), p[count]) for p in layer["data"]]


#: Six days binned two days at a time, as plotly.js draws them.
SIX_DAYS = [
    ("2023-12-31T00:00", "2024-01-02T00:00", 1),
    ("2024-01-02T00:00", "2024-01-04T00:00", 2),
    ("2024-01-04T00:00", "2024-01-06T00:00", 2),
    ("2024-01-06T00:00", "2024-01-08T00:00", 1),
]

DAY_FORMAT = {
    "type": "date",
    "dateOptions": {
        "year": "numeric",
        "month": "numeric",
        "day": "numeric",
        "timeZone": "UTC",
    },
}


class TestASampleOfDatesIsBinned:
    def test_an_express_date_column(self):
        (layer,) = layers(px.histogram(frame(), x="d"))

        assert layer["type"] == PlotType.HIST.value
        assert bins(layer) == SIX_DAYS
        assert layer["axes"]["x"]["format"] == DAY_FORMAT
        assert "format" not in layer["axes"]["y"]

    def test_on_a_horizontal_trace(self):
        (layer,) = layers(px.histogram(frame(), y="d"))

        assert layer["orientation"] == "horz"
        assert bins(layer) == SIX_DAYS
        assert layer["axes"]["y"]["format"] == DAY_FORMAT
        assert "format" not in layer["axes"]["x"]

    @pytest.mark.parametrize(
        "sample",
        [
            list(DAYS),
            [str(day.date()) for day in DAYS],
            [day.to_pydatetime() for day in DAYS],
            [day.date() for day in DAYS],
        ],
        ids=["Timestamps", "date strings", "datetimes", "dates"],
    )
    def test_however_the_dates_are_spelled(self, sample):
        # A list of Timestamps used to be counted as categories, one bar per
        # instant, and date strings still were.
        (layer,) = layers(go.Figure(go.Histogram(x=sample)))

        assert layer["type"] == PlotType.HIST.value
        assert bins(layer) == SIX_DAYS

    def test_an_aggregate_over_the_bins(self):
        (layer,) = layers(px.histogram(frame(), x="d", y="v", histfunc="sum"))

        assert [point["y"] for point in layer["data"]] == [1, 5, 9, 6]

    def test_times_of_day_are_named(self):
        # A zone is dropped, as plotly.js drops it: each reading is drawn at
        # the time written in it.
        sample = [
            "2024-01-01T09:00:00Z",
            "2024-01-01T09:20:00+05:00",
            "2024-01-01 10:10",
            "2024-01-01 11:59",
        ]
        (layer,) = layers(go.Figure(go.Histogram(x=sample)))

        assert bins(layer) == [
            ("2024-01-01T08:00", "2024-01-01T10:00", 2),
            ("2024-01-01T10:00", "2024-01-01T12:00", 2),
        ]
        assert layer["axes"]["x"]["format"]["dateOptions"] == {
            **DAY_FORMAT["dateOptions"],
            "hour": "numeric",
            "minute": "2-digit",
        }

    def test_a_word_among_the_dates_is_left_out(self):
        # plotly.js reads "n/a" as no date and draws the rest.
        sample = [str(day.date()) for day in DAYS] + ["n/a", None]
        (layer,) = layers(go.Figure(go.Histogram(x=sample)))

        assert bins(layer) == SIX_DAYS

    @pytest.mark.parametrize(
        "odd",
        ["24-01-03", 1704067200000],
        ids=["a two-digit year", "a number"],
    )
    def test_a_date_this_does_not_read_declines_the_layer(self, odd):
        # plotly.js places both; counting without them would misreport.
        sample = [str(day.date()) for day in DAYS] * 3 + [odd]
        assert layers(go.Figure(go.Histogram(x=sample))) == []

    def test_another_calendar_declines_the_layer(self):
        fig = go.Figure(go.Histogram(x=list(DAYS), xcalendar="ethiopian"))
        assert layers(fig) == []

    def test_on_an_axis_declared_categorical_they_are_counted_as_names(self):
        fig = go.Figure(go.Histogram(x=[str(day.date()) for day in DAYS]))
        fig.update_xaxes(type="category")
        (layer,) = layers(fig)

        assert layer["type"] == PlotType.BAR.value


class TestAGroupOverDates:
    def test_a_grouped_one_is_one_layer_over_dates(self):
        (layer,) = layers(px.histogram(frame(), x="d", color="g"))

        assert layer["type"] == PlotType.STACKED.value
        # Each bar names its bin by its two dates (#1007).
        low, high = layer["data"][0][0]["x"].split(" through ")
        assert np.datetime64(low) < np.datetime64(high)

    def test_a_numeric_sample_is_unaffected(self):
        emitted = layers(px.histogram(frame(), x="v"))

        assert [layer["type"] for layer in emitted] == [PlotType.HIST.value]

    def test_a_numeric_group_is_unaffected(self):
        emitted = layers(px.histogram(frame(), x="v", color="g"))

        assert [layer["type"] for layer in emitted] == [PlotType.STACKED.value]


class TestIsTemporalSample:
    @pytest.mark.parametrize(
        ("values", "expected"),
        [
            (DAYS.to_numpy(), True),
            (DAYS.to_numpy().astype("datetime64[D]"), True),
            (list(DAYS), True),
            ([datetime(2024, 1, 1), datetime(2024, 1, 2)], True),
            ([date(2024, 1, 1), date(2024, 1, 2)], True),
            ([np.datetime64("2024-01-01"), np.datetime64("2024-01-02")], True),
            (np.array([pd.Timestamp("2024-01-01"), None], dtype=object), True),
            ([1.0, 2.0, 3.0], False),
            (np.array([1.0, 2.0, 3.0]), False),
            # Date strings are dates to plotly when it picks the axis type.
            (["2024-01-01", "2024-01-02"], True),
            # Twice as many dates as numbers, counting a year as both.
            (["2024", "2025", "2024-03-01"], False),
            (["2024", "2024-02-01", "2024-03-01", "2024-04-01"], True),
            (["a", "b"], False),
            (np.array(["a", None], dtype=object), False),
            ({"dtype": "f8", "bdata": "AAAAAAAA8D8="}, False),
            (None, False),
            ([], False),
        ],
        ids=[
            "datetime64[ns]",
            "datetime64[D]",
            "Timestamps",
            "datetimes",
            "dates",
            "datetime64 scalars",
            "object array",
            "floats",
            "float array",
            "date strings",
            "years and a date",
            "a year and dates",
            "strings",
            "object strings",
            "typed-array spec",
            "None",
            "empty",
        ],
    )
    def test_it_reads_what_plotly_would_put_on_a_date_axis(self, values, expected):
        assert is_temporal_sample(values) is expected

    @pytest.mark.parametrize(
        ("axis_type", "expected"),
        [(None, True), ("-", True), ("date", True), ("category", False)],
    )
    def test_a_declared_axis_type_decides(self, axis_type, expected):
        assert is_temporal_sample(list(DAYS), axis_type) is expected

    def test_a_declared_date_axis_takes_strings_plotly_would_call_years(self):
        assert is_temporal_sample(["2024", "2025"], "date") is True
        assert is_temporal_sample(["2024", "2025"]) is False
