"""A plotly timeline is read as a schedule, not as bars of milliseconds.

``px.timeline`` draws each task as a horizontal bar on a date axis: the bar
starts at the date in its ``base`` and its ``x`` is how long it lasts, in
milliseconds. Read as a bar chart, a task from the first to the fourth of
January was announced as a bar of 259,200,000 with no start and no end.

It is read as one ``gantt`` layer: a lane per category of the ``y`` axis,
each interval with its two ends, counted in days when every end is a whole
day and in hours otherwise.

Plotly.js has no time zones: a start that names one is drawn at the
wall-clock time written in it. Such a start used to be left to the bar
reader, and a ``datetime`` carrying a zone was converted to UTC, hours from
where its bar is drawn. Both are read at the time written in them.
"""

from __future__ import annotations

import json
import warnings
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

#: Days since the epoch of 1 January 2024, which the day counts start from.
JAN_1 = 19723

PLAN = pd.DataFrame(
    {
        "start": pd.to_datetime(["2024-01-01", "2024-01-05", "2024-01-03"]),
        "end": pd.to_datetime(["2024-01-04", "2024-01-09", "2024-01-06"]),
        "task": ["Design", "Build", "Design"],
        "who": ["Ann", "Bo", "Bo"],
    }
)

DAY = pd.DataFrame(
    {
        "start": pd.to_datetime(["2024-01-15 09:00", "2024-01-15 13:00"]),
        "end": pd.to_datetime(["2024-01-15 12:00", "2024-01-15 15:30"]),
        "task": ["Standup", "Review"],
    }
)


def _layers(fig) -> list[dict]:
    grid = json.loads(json.dumps(PlotlyMaidr(fig)._flatten_maidr()))["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _timeline(frame: pd.DataFrame = PLAN, **kwargs):
    return px.timeline(frame, x_start="start", x_end="end", y="task", **kwargs)


def test_a_timeline_is_one_gantt_layer():
    (layer,) = _layers(_timeline())

    assert layer["type"] == PlotType.GANTT.value
    assert layer["orientation"] == "horz"
    assert layer["data"]["lanes"] == ["Design", "Build"]
    assert layer["data"]["unit"] == "days"
    assert layer["data"]["points"] == [
        [
            {"x": "Design", "start": JAN_1, "end": JAN_1 + 3},
            {"x": "Design", "start": JAN_1 + 2, "end": JAN_1 + 5},
        ],
        [{"x": "Build", "start": JAN_1 + 4, "end": JAN_1 + 8}],
    ]


def test_each_interval_names_the_bar_plotly_draws_it_as():
    # Selectors are one per interval, lane by lane: the trace's first and
    # third bars are the Design lane's, its second is Build's.
    (layer,) = _layers(_timeline())
    bars = ".subplot.xy .barlayer .trace.bars:nth-of-type(1)"

    assert layer["selectors"] == [
        f"{bars} .point:nth-of-type(1) > path",
        f"{bars} .point:nth-of-type(3) > path",
        f"{bars} .point:nth-of-type(2) > path",
    ]


def test_the_axis_reads_a_day_count_back_as_its_date():
    (layer,) = _layers(_timeline())
    axis = layer["axes"]["x"]

    # `px.timeline` leaves the date axis untitled.
    assert axis["label"] == "Time"
    assert axis["format"]["unit"] == "day"
    assert "864e5" in axis["format"]["function"]
    assert layer["axes"]["y"]["label"] == "task"


def test_a_schedule_within_a_day_is_counted_in_hours():
    (layer,) = _layers(_timeline(DAY))
    nine = 473697  # hours since the epoch of 2024-01-15 09:00

    assert layer["data"]["unit"] == "hours"
    assert layer["axes"]["x"]["format"]["unit"] == "hour"
    assert layer["data"]["points"] == [
        [{"x": "Standup", "start": nine, "end": nine + 3}],
        [{"x": "Review", "start": nine + 4, "end": nine + 6.5}],
    ]


def test_coloured_traces_share_one_layer_and_name_their_intervals():
    (layer,) = _layers(_timeline(color="who"))
    bars = ".subplot.xy .barlayer .trace.bars"

    assert layer["data"]["points"] == [
        [
            {"x": "Design", "label": "Ann", "start": JAN_1, "end": JAN_1 + 3},
            {"x": "Design", "label": "Bo", "start": JAN_1 + 2, "end": JAN_1 + 5},
        ],
        [{"x": "Build", "label": "Bo", "start": JAN_1 + 4, "end": JAN_1 + 8}],
    ]
    assert layer["selectors"] == [
        f"{bars}:nth-of-type(1) .point:nth-of-type(1) > path",
        f"{bars}:nth-of-type(2) .point:nth-of-type(2) > path",
        f"{bars}:nth-of-type(2) .point:nth-of-type(1) > path",
    ]


def test_the_lanes_follow_a_declared_category_order():
    # Plotly express lists a y axis's categories from the top, and the axis
    # lays them out from its origin at the bottom: Design first puts Build
    # there. The lanes are in the axis's order.
    fig = _timeline(category_orders={"task": ["Design", "Build"]})
    (layer,) = _layers(fig)

    assert layer["data"]["lanes"] == ["Build", "Design"]
    assert [lane[0]["x"] for lane in layer["data"]["points"]] == ["Build", "Design"]


def test_stacked_timelines_are_still_one_schedule():
    # `barmode` lays the bars out; it does not turn intervals into amounts.
    fig = _timeline(color="who").update_layout(barmode="stack")
    (layer,) = _layers(fig)

    assert layer["type"] == PlotType.GANTT.value


@pytest.mark.parametrize(
    "fig",
    [
        # Amounts on a category axis, from a base: floating bars, not dates.
        go.Figure(go.Bar(x=[3, 4], y=["a", "b"], base=[1, 2], orientation="h")),
        # One base for every bar.
        go.Figure(
            go.Bar(x=[3, 4], y=["a", "b"], base="2024-01-01", orientation="h")
        ).update_xaxes(type="date"),
        # A zone straight after the hour, which plotly.js reads as no date.
        go.Figure(
            go.Bar(
                x=[3, 4],
                y=["a", "b"],
                base=["2024-01-01T09Z", "2024-01-02T09Z"],
                orientation="h",
            )
        ).update_xaxes(type="date"),
        # An ordinary bar chart over dates.
        px.bar(PLAN, x="start", y=[1, 2, 3]),
    ],
    ids=["numeric base", "one base", "zone after the hour", "bars over dates"],
)
def test_other_bars_stay_bars(fig):
    assert [layer["type"] for layer in _layers(fig)] == [PlotType.BAR.value]


#: Hours since the epoch of 09:00 on 1 January 2024.
NINE = JAN_1 * 24 + 9
HOUR_MS = 3_600_000
PLUS_2 = timezone(timedelta(hours=2))


def _bars_from(base: list, hours: tuple[float, float] = (3, 4)) -> go.Figure:
    """Two horizontal bars on a date axis, each from its own start."""
    return go.Figure(
        go.Bar(
            x=[hours[0] * HOUR_MS, hours[1] * HOUR_MS],
            y=["a", "b"],
            base=base,
            orientation="h",
        )
    ).update_xaxes(type="date")


@pytest.mark.parametrize(
    "base",
    [
        ["2024-01-01T09:00:00Z", "2024-01-02T09:00:00+02:00"],
        ["2024-01-01 09:00z", "2024-01-02T09:00:00.000-0530"],
        ["2024-01-01T09:00+00", "2024-01-02T09:00:00"],
        [
            datetime(2024, 1, 1, 9, tzinfo=timezone.utc),
            datetime(2024, 1, 2, 9, tzinfo=PLUS_2),
        ],
        [
            pd.Timestamp("2024-01-01 09:00", tz="UTC"),
            pd.Timestamp("2024-01-02 09:00", tz="Asia/Seoul"),
        ],
    ],
    ids=["Z and +02:00", "z and -0530", "+00 and none", "datetimes", "Timestamps"],
)
def test_a_start_that_names_a_zone_is_read_at_the_time_written_in_it(base):
    # Plotly.js drops the zone and draws both bars from nine o'clock, so
    # nine is what the schedule says, whatever the offsets are.
    with warnings.catch_warnings():
        # numpy converts a zoned date to UTC and warns that it did.
        warnings.simplefilter("error")
        (layer,) = _layers(_bars_from(base))

    assert layer["type"] == PlotType.GANTT.value
    assert layer["data"]["unit"] == "hours"
    assert layer["data"]["points"] == [
        [{"x": "a", "start": NINE, "end": NINE + 3}],
        [{"x": "b", "start": NINE + 24, "end": NINE + 28}],
    ]


def test_whole_days_in_their_own_zones_are_counted_in_days():
    # Midnight in Seoul and midnight in Chicago are both drawn at midnight.
    base = [
        pd.Timestamp("2024-01-01", tz="Asia/Seoul"),
        pd.Timestamp("2024-01-03", tz="America/Chicago"),
    ]
    (layer,) = _layers(_bars_from(base, hours=(72, 48)))

    assert layer["data"]["unit"] == "days"
    assert layer["data"]["points"] == [
        [{"x": "a", "start": JAN_1, "end": JAN_1 + 3}],
        [{"x": "b", "start": JAN_1 + 2, "end": JAN_1 + 4}],
    ]


def test_columns_in_a_zone_are_read_on_the_clock_of_that_zone():
    # A meeting from nine to twelve in Berlin is drawn from nine to twelve.
    berlin = DAY.assign(
        start=DAY["start"].dt.tz_localize("Europe/Berlin"),
        end=DAY["end"].dt.tz_localize("Europe/Berlin"),
    )
    (layer,) = _layers(_timeline(berlin))
    nine = 473697  # hours since the epoch of 2024-01-15 09:00

    assert layer["type"] == PlotType.GANTT.value
    assert layer["data"]["points"] == [
        [{"x": "Standup", "start": nine, "end": nine + 3}],
        [{"x": "Review", "start": nine + 4, "end": nine + 6.5}],
    ]
