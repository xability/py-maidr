"""Plotly timelines: bars that run from a start for a length of time.

``px.timeline`` draws a schedule as horizontal ``go.Bar`` traces on a date
axis. Each bar starts at its ``base``, a date, and its ``x`` is how long it
lasts, in milliseconds. Read as a bar chart, a task from nine to three was
announced as a bar of 21,600,000 with no start and no end, which says
nothing a reader can place.

It is read here as a ``gantt`` layer instead: one lane per category of the
``y`` axis, holding the intervals drawn on it, each with the instant it
starts and the instant it ends.
"""

from __future__ import annotations

import math
import re
import warnings
from datetime import datetime
from typing import Any

import numpy as np

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType
from maidr.plotly.plotly_plot import PlotlyPlot, as_list, axis_title, paired_axes
from maidr.util.schedule_axis import schedule_format, schedule_unit


#: A date string whose time is followed by a zone: ``Z``, ``+02``, ``+02:00``
#: or ``-0530``. Plotly.js takes a zone only after the minutes, and so does
#: this, which also keeps the ``-15`` of ``2024-01-15`` from reading as one.
_NAMES_A_ZONE = re.compile(
    r"^(?P<wall>.*[ Tt]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)"
    r"(?:[zZ]|[+-]\d{2}(?::?\d{2})?)\s*$",
    re.DOTALL,
)


def _wall_clock(value: Any) -> Any:
    """
    A date as plotly.js places it: the time written in it, without its zone.

    Plotly.js has no time zones. A date string that names one -- ``...Z``,
    ``...+02:00`` -- is drawn at the wall-clock time written before the zone,
    and the zone is dropped: ``2024-01-02T09:00:00+02:00`` sits at nine on
    the axis, in every reader's zone. A ``datetime`` or ``pandas.Timestamp``
    that carries a zone is serialized as such a string, so it is drawn at its
    own wall-clock time too. Converting either to UTC, as numpy does, would
    announce seven for a bar drawn at nine.

    Parameters
    ----------
    value : Any
        One entry of a trace's ``base``.

    Returns
    -------
    Any
        The entry without its zone; anything that names none is returned as
        it is.
    """
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.replace(tzinfo=None)
    if isinstance(value, str):
        zoned = _NAMES_A_ZONE.match(value)
        if zoned:
            return zoned.group("wall")
    return value


def _instants(dates: list) -> list[float] | None:
    """
    The epoch milliseconds of each date, read as plotly reads one.

    Plotly places a date at the wall-clock time written in it, whatever zone
    the reader is in and whatever zone the date names (see
    :func:`_wall_clock`). Read as UTC here and written back in UTC by the
    axis's format, the wall clock comes back as it was given.

    Parameters
    ----------
    dates : list
        The dates, as :func:`~maidr.plotly.plotly_plot.as_list` spells them.

    Returns
    -------
    list[float] | None
        One instant per date, or ``None`` when any entry is not a date.
    """
    if not dates:
        return None
    walls = [_wall_clock(value) for value in dates]
    try:
        # What still names a zone here is spelled as plotly.js reads no date
        # (``2024-01-15T09Z``). Numpy would convert it to UTC with a warning,
        # so the warning is an error and the trace stays a bar chart.
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            parsed = np.array(walls, dtype="datetime64[ms]")
    except (TypeError, ValueError, Warning):
        return None
    if np.isnat(parsed).any():
        return None
    return [float(instant) for instant in parsed.astype("int64")]


def _a_length(value: Any) -> float | None:
    """A bar's length in milliseconds, or ``None`` when it is not a number."""
    try:
        length = float(value)
    except (TypeError, ValueError):
        return None
    return length if math.isfinite(length) else None


def _tidy(value: float) -> float | int:
    """A count of days or hours, as an ``int`` when it is a whole number."""
    rounded = round(value, 9)
    return int(rounded) if rounded == int(rounded) else rounded


def is_timeline_trace(trace: dict, layout: dict, xaxis_name: str = "xaxis") -> bool:
    """
    Whether plotly draws *trace* as intervals of time.

    That is a horizontal bar trace on an axis the layout declares a date
    axis, every bar of which has a date to start from. ``px.timeline`` writes
    exactly this. A bar trace with a single ``base`` for all of its bars, or
    one on an axis plotly is left to detect, stays a bar chart.

    Parameters
    ----------
    trace : dict
        The trace.
    layout : dict
        The figure's layout.
    xaxis_name : str
        The layout key of the trace's x axis.

    Returns
    -------
    bool
        True when the trace is read as a timeline.
    """
    if trace.get("type") != "bar" or trace.get("orientation") != "h":
        return False
    axis = layout.get(xaxis_name)
    if not isinstance(axis, dict) or axis.get("type") != "date":
        return False
    base = trace.get("base")
    if base is None or isinstance(base, (str, int, float)):
        return False
    return _instants(as_list(base)) is not None


class PlotlyTimelinePlot(PlotlyPlot):
    """
    Read the timeline traces of one subplot as a single ``gantt`` layer.

    Parameters
    ----------
    traces : list[dict]
        The subplot's timeline traces, in the figure's order.
    layout : dict
        The figure's layout.
    positions : list[int]
        Where each trace sits among the subplot's bar traces, which is the
        order plotly writes their groups in.
    """

    def __init__(
        self,
        traces: list[dict],
        layout: dict,
        positions: list[int],
        **kwargs: str,
    ) -> None:
        super().__init__(traces[0], layout, PlotType.GANTT, **kwargs)
        self._traces = traces
        self._positions = positions
        # One selector per interval, in the order the data lists them, and
        # the unit the intervals are counted in. Filled by
        # `_extract_plot_data`, which `render()` runs before `_get_selector`,
        # so the three cannot disagree.
        self._selectors: list[str] = []
        self._unit = "days"

    def _get_selector(self) -> list[str]:
        return self._selectors

    def _extract_plot_data(self) -> dict:
        """
        The lanes and their intervals, in the order plotly lays them out.

        A lane is a category of the ``y`` axis, in the axis's own order from
        its origin. Its intervals are in the order they start. With more than
        one trace (``px.timeline(color=...)``) each interval is named by its
        trace, since the lane no longer names it alone.

        The ends are counted in days when every one is a whole day and in
        hours otherwise, which is the unit the length is announced in.
        """
        prefix = f"{self._subplot_css_prefix()}.barlayer .trace.bars"
        named = len(self._traces) > 1
        spans: dict[Any, list[tuple[float, float, dict, str]]] = {}
        for trace, position in zip(self._traces, self._positions):
            lengths, lanes = paired_axes(trace)
            starts = _instants(as_list(trace.get("base"))) or []
            name = trace.get("name")
            for index, (length, lane, start) in enumerate(zip(lengths, lanes, starts)):
                lane = self._to_native(lane)
                span = _a_length(length)
                if span is None:
                    continue
                # A bar drawn backwards still covers the same stretch of time.
                first, last = sorted((start, start + span))
                point: dict[Any, Any] = {MaidrKey.X: lane}
                if named and name:
                    point[MaidrKey.LABEL] = str(name)
                selector = (
                    f"{prefix}:nth-of-type({position + 1}) "
                    f".point:nth-of-type({index + 1}) > path"
                )
                spans.setdefault(lane, []).append((first, last, point, selector))

        lanes = list(spans)
        drawn = self._drawn_category_order(self._yaxis_name, lanes)
        if drawn is not None:
            lanes = [lanes[index] for index in drawn]

        if not spans:
            return {}
        self._unit, scale = schedule_unit(
            end
            for row in spans.values()
            for first, last, _, _ in row
            for end in (first, last)
        )

        points: list[list[dict]] = []
        self._selectors = []
        for lane in lanes:
            row = sorted(spans[lane], key=lambda span: span[:2])
            for first, last, point, selector in row:
                point[MaidrKey.START] = _tidy(first / scale)
                point[MaidrKey.END] = _tidy(last / scale)
                self._selectors.append(selector)
            points.append([point for _, _, point, _ in row])

        return {
            MaidrKey.POINTS: points,
            MaidrKey.LANES: lanes,
            # The GanttData field; ``MaidrKey`` has no member for it.
            "unit": self._unit,
        }

    def render(self) -> dict:
        schema = super().render()
        schema[MaidrKey.ORIENTATION] = "horz"
        axis = schema[MaidrKey.AXES][MaidrKey.X]
        axis[MaidrKey.FORMAT] = schedule_format(self._unit)
        if not axis_title(self._layout, self._xaxis_name):
            # `px.timeline` leaves the date axis untitled.
            axis[MaidrKey.LABEL] = "Time"
        return schema
