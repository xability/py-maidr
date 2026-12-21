"""A date axis made ``render()`` raise, or announced epoch nanoseconds (#699).

``Figure.to_dict()`` hands a date column over as a ``datetime64`` array -- it
base64-encodes only the numeric kinds -- and a hand-written one as the
``datetime`` or ``date`` objects the author gave. Neither survived the
schema: ``as_list`` decomposed the array into ``datetime64`` scalars,
``_to_native`` unwrapped those with ``.item()``, and what came out was a
``datetime`` that ``json.dumps`` rejects at microsecond resolution or an
epoch *integer* at nanosecond. So ``px.line`` over a ``date_range`` raised,
and a ``datetime64[ns]`` array announced ``1704067200000000000`` as a day.

Plotly's own ``to_json`` spells the same values as ISO strings, and an ISO
string on an axis is an input every extractor already expects -- see
``PlotlyPlot._looks_like_date``. So that is what both now emit, with one
spelling across an array: the coarsest unit that loses nothing of any entry.
"""

from __future__ import annotations

import json
from datetime import date, datetime

import pytest

plotly = pytest.importorskip("plotly")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402
from maidr.plotly.plotly_plot import PlotlyPlot, as_list  # noqa: E402

DAYS = pd.date_range("2024-01-01", periods=6, freq="D")
SPELLED = [f"2024-01-0{day}" for day in range(1, 7)]
VALUES = [1, 3, 2, 5, 4, 6]


def frame() -> pd.DataFrame:
    return pd.DataFrame({"d": DAYS, "v": VALUES})


def serialized(fig) -> dict:
    """The schema, round-tripped through the JSON the page embeds it as."""
    return json.loads(json.dumps(PlotlyMaidr(fig)._flatten_maidr()))


def points(fig) -> list[dict]:
    """Every point of a single-subplot figure's first layer, series flattened."""
    data = serialized(fig)["subplots"][0][0]["layers"][0]["data"]
    if data and isinstance(data[0], list):
        return [point for series in data for point in series]
    return data


class TestADateAxisRenders:
    @pytest.mark.parametrize("plot", [px.line, px.bar, px.scatter])
    def test_an_express_date_column_serializes(self, plot):
        # Raised `TypeError: Object of type datetime is not JSON serializable`
        # from inside the page template.
        figure = plot(frame(), x="d", y="v")

        assert [point["x"] for point in points(figure)] == SPELLED

    @pytest.mark.parametrize(
        "spelling",
        [
            list(DAYS.to_pydatetime()),
            [day.date() for day in DAYS],
            list(DAYS),
            DAYS.to_numpy().astype("datetime64[D]"),
            DAYS.to_numpy(),
        ],
        ids=["datetime", "date", "Timestamp", "datetime64[D]", "datetime64[ns]"],
    )
    def test_every_spelling_of_a_date_is_a_string_plotly_reads_as_one(self, spelling):
        figure = go.Figure(go.Scatter(x=spelling, y=VALUES))

        emitted = [point["x"] for point in points(figure)]

        assert len(emitted) == len(VALUES)
        assert all(isinstance(x, str) for x in emitted)
        assert all(PlotlyPlot._looks_like_date(x) for x in emitted)

    def test_a_date_on_y_is_spelled_the_same_way(self):
        figure = go.Figure(go.Scatter(x=VALUES, y=DAYS.to_numpy()))

        assert [point["y"] for point in points(figure)] == SPELLED

    def test_the_page_renders(self):
        # `render` is where the schema meets `json.dumps`, so it is the call
        # that raised.
        assert PlotlyMaidr(px.line(frame(), x="d", y="v")).render() is not None


class TestTheSpelling:
    def test_an_array_of_midnights_reads_as_dates(self):
        # Plotly's verbatim rule writes `2024-01-01T00:00:00.000000` for a
        # `datetime64[us]`; nothing of that is a date to a listener.
        assert as_list(DAYS.to_numpy()) == SPELLED

    def test_an_array_with_a_time_carries_it_throughout(self):
        # One unit for the array: `unit="auto"` picks per entry and would
        # spell the midnight and the noon of the same series differently.
        half_days = pd.date_range("2024-01-01", periods=3, freq="12h")

        assert as_list(half_days.to_numpy()) == [
            "2024-01-01T00:00",
            "2024-01-01T12:00",
            "2024-01-02T00:00",
        ]

    def test_a_list_of_datetime64_scalars_is_spelled_as_one_series(self):
        # Entry by entry through `_to_native` the midnight would read
        # `2024-01-01` and the noon `2024-01-01T12:00`; as one series they
        # share the finer unit.
        by_hand = [
            np.datetime64("2024-01-01T00:00"),
            np.datetime64("2024-01-01T12:00"),
            np.datetime64("2024-01-02"),
        ]

        assert as_list(by_hand) == [
            "2024-01-01T00:00",
            "2024-01-01T12:00",
            "2024-01-02T00:00",
        ]
        assert as_list(tuple(by_hand)) == as_list(by_hand)

    def test_a_missing_date_stays_missing(self):
        with_a_gap = np.array(
            ["2024-01-01", "NaT", "2024-01-03"], dtype="datetime64[ns]"
        )

        assert as_list(with_a_gap) == ["2024-01-01", "NaT", "2024-01-03"]

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (np.datetime64("2024-01-01T00:00:00.000000000"), "2024-01-01"),
            (np.datetime64("2024-01-01T12:30"), "2024-01-01T12:30"),
            (datetime(2024, 1, 1, 12, 30), "2024-01-01T12:30:00"),
            (date(2024, 1, 1), "2024-01-01"),
            (pd.Timestamp("2024-01-01"), "2024-01-01T00:00:00"),
        ],
        ids=["datetime64[ns]", "datetime64[m]", "datetime", "date", "Timestamp"],
    )
    def test_a_scalar_is_spelled_as_plotly_would(self, value, expected):
        assert PlotlyPlot._to_native(value) == expected

    def test_a_number_is_still_unwrapped(self):
        unwrapped = PlotlyPlot._to_native(np.float64(1.5))

        assert unwrapped == 1.5
        assert isinstance(unwrapped, float)
        assert PlotlyPlot._to_native(np.int64(3)) == 3


def x_format(fig) -> dict | None:
    """The format of a single-subplot figure's first layer's x axis."""
    axes = serialized(fig)["subplots"][0][0]["layers"][0]["axes"]
    return axes["x"].get("format")


HOURS = pd.date_range("2024-01-01 09:00", periods=6, freq="h")
CLOCK = {
    "year": "numeric",
    "month": "numeric",
    "day": "numeric",
    "hour": "numeric",
    "minute": "2-digit",
}


class TestADateAxisIsFormattedAsOne:
    """A date axis's ``tickformat`` is a d3 *time* format.

    Every directive of one starts with ``%``, so read as a number format
    ``%b %d`` made the axis a percentage, and a line over hourly readings on
    a date axis announced every point of a day with the same date.
    """

    @pytest.mark.parametrize(
        "tickformat",
        ["%b %d", "%Y-%m-%d", "%b %e", "%-I:%M %p", "%d %B (%a)<br>%Y", "%2f"],
    )
    def test_a_time_tickformat_is_not_a_number_format(self, tickformat):
        # `%b %d` was a percentage; `%b %e` matched scientific notation too.
        fig = px.line(frame(), x="d", y="v")
        fig.update_xaxes(tickformat=tickformat)

        assert x_format(fig) == {"type": "date"}

    def test_a_declared_date_axis_is_a_date_whatever_its_ticks_say(self):
        fig = px.line(frame(), x="d", y="v")
        fig.update_xaxes(type="date", tickformat="%b %d", tickprefix="$")

        assert x_format(fig) == {"type": "date"}

    @pytest.mark.parametrize(
        ("tickformat", "expected"),
        [
            (".0%", "percent"),
            (",.1%", "percent"),
            ("$,.2f", "currency"),
            (".2e", "scientific"),
            (",", "number"),
            (".2f", "fixed"),
        ],
    )
    def test_a_number_tickformat_is_still_read_as_one(self, tickformat, expected):
        fig = go.Figure(go.Scatter(x=[1, 2, 3], y=[1, 3, 2], mode="lines"))
        fig.update_xaxes(tickformat=tickformat)

        assert x_format(fig)["type"] == expected

    def test_an_axis_plotly_is_left_to_detect_carries_no_format(self):
        # Unchanged: the dates are announced as they are spelled.
        assert x_format(px.line(frame(), x="d", y="v")) is None

    def test_hourly_readings_name_the_time_of_day(self):
        fig = px.line(pd.DataFrame({"d": HOURS, "v": VALUES}), x="d", y="v")
        fig.update_xaxes(type="date")

        assert x_format(fig) == {"type": "date", "dateOptions": CLOCK}

    def test_readings_with_seconds_name_them(self):
        seconds = pd.date_range("2024-01-01 09:00:00", periods=6, freq="30s")
        fig = px.line(pd.DataFrame({"d": seconds, "v": VALUES}), x="d", y="v")
        fig.update_xaxes(tickformat="%H:%M:%S")

        assert x_format(fig) == {
            "type": "date",
            "dateOptions": {**CLOCK, "second": "2-digit"},
        }

    def test_daily_readings_stay_dates(self):
        # Midnights, however they are spelled, are days.
        fig = go.Figure(
            go.Scatter(
                x=["2024-01-01 00:00:00", "2024-01-02T00:00", "2024-01-03"],
                y=[1, 3, 2],
                mode="lines",
            )
        )
        fig.update_xaxes(type="date")

        assert x_format(fig) == {"type": "date"}

    def test_a_date_on_y_is_read_from_its_own_values(self):
        fig = go.Figure(
            go.Scatter(x=[1, 2, 3], y=list(HOURS[:3]), mode="lines"),
        )
        fig.update_yaxes(type="date")
        axes = serialized(fig)["subplots"][0][0]["layers"][0]["axes"]

        assert axes["y"]["format"] == {"type": "date", "dateOptions": CLOCK}
        assert "format" not in axes["x"]

    def test_readings_within_a_second_name_the_millisecond(self):
        # Three readings in one second were announced as the same day.
        fig = go.Figure(
            go.Scatter(
                x=[f"2024-01-01T00:00:00.{part}" for part in ("100", "500", "900")],
                y=[1, 3, 2],
                mode="lines",
            )
        )
        fig.update_xaxes(type="date")

        assert x_format(fig) == {
            "type": "date",
            "dateOptions": {**CLOCK, "second": "2-digit", "fractionalSecondDigits": 3},
        }

    def test_one_reading_off_midnight_names_the_time_for_the_axis(self):
        # One format reads every point of an axis, so it has to tell the
        # reading at half past nine from the midnight before it.
        fig = go.Figure(
            go.Scatter(
                x=["2024-01-01", "2024-01-01 09:30", "2024-01-02"],
                y=[1, 3, 2],
                mode="lines",
            )
        )
        fig.update_xaxes(type="date")

        assert x_format(fig) == {"type": "date", "dateOptions": CLOCK}

    @pytest.mark.parametrize("trace", [go.Candlestick, go.Ohlc])
    def test_hourly_candles_name_the_time_of_day(self, trace):
        # A candle is named by its `value`, not by an `x`.
        fig = go.Figure(
            trace(
                x=HOURS[:3],
                open=[1, 2, 3],
                high=[4, 5, 6],
                low=[0.5, 1, 2],
                close=[2, 3, 2.5],
            )
        )
        fig.update_xaxes(type="date")
        layer = serialized(fig)["subplots"][0][0]["layers"][0]

        assert [candle["value"] for candle in layer["data"]] == [
            "2024-01-01T09:00",
            "2024-01-01T10:00",
            "2024-01-01T11:00",
        ]
        assert layer["axes"]["x"]["format"] == {"type": "date", "dateOptions": CLOCK}

    def test_daily_candles_stay_dates(self):
        fig = go.Figure(
            go.Candlestick(
                x=DAYS[:3],
                open=[1, 2, 3],
                high=[4, 5, 6],
                low=[0.5, 1, 2],
                close=[2, 3, 2.5],
            )
        )
        fig.update_xaxes(type="date")

        assert x_format(fig) == {"type": "date"}

    def test_a_bar_from_a_date_is_a_length_of_time_not_a_date(self):
        # A bar with a `base` on a date axis runs from the base for its
        # length in milliseconds. With a start for each bar that is a
        # timeline, read as a gantt layer; with one start for all of them it
        # stays a bar chart, and its lengths are not dates.
        fig = go.Figure(
            go.Bar(
                x=[7_200_000, 3_600_000],
                y=["a", "b"],
                base="2024-01-01 09:00",
                orientation="h",
            )
        )
        fig.update_xaxes(type="date")
        layer = serialized(fig)["subplots"][0][0]["layers"][0]

        assert layer["type"] == "bar"
        assert [bar["x"] for bar in layer["data"]] == [7_200_000, 3_600_000]
        assert "format" not in layer["axes"]["x"]
