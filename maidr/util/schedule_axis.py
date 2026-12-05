"""How a schedule's time axis is counted and read back as dates.

A gantt layer announces each interval's length with the unit its data names,
so a schedule is carried in the unit a reader counts it in -- days when every
interval starts and ends on a whole day, hours otherwise -- rather than in
the epoch milliseconds the chart libraries draw it in. The axis's format
spells a position in that unit back as the date it stands for.

Shared by the Bokeh and the Plotly readers.
"""

from __future__ import annotations

from collections.abc import Iterable

_DAY_MS = 86_400_000.0

#: What a position counts, for the format's ``unit``.
_TIME_UNITS = {"days": "day", "hours": "hour"}

#: A position -- days or hours since the epoch -- back as the date it stands
#: for. A ``format.function`` body, which the core compiles with
#: ``new Function``.
_DATE_FORMATS = {
    "days": "return new Date(value * 864e5).toISOString().slice(0, 10);",
    "hours": (
        "var t = new Date(value * 36e5).toISOString();"
        " return t.slice(0, 10) + ' ' + t.slice(11, 16);"
    ),
}


def schedule_unit(instants: Iterable[float]) -> tuple[str, float]:
    """
    The unit a schedule is counted in, and the milliseconds in one of it.

    Parameters
    ----------
    instants : Iterable[float]
        Every interval's start and end, in epoch milliseconds.

    Returns
    -------
    tuple[str, float]
        ``("days", 86_400_000.0)`` when every instant is a whole day, and
        ``("hours", 3_600_000.0)`` otherwise.
    """
    if all(instant % _DAY_MS == 0 for instant in instants):
        return "days", _DAY_MS
    return "hours", _DAY_MS / 24


def schedule_format(unit: str) -> dict[str, str]:
    """
    The axis format that reads a position in *unit* back as a date.

    Parameters
    ----------
    unit : str
        ``"days"`` or ``"hours"``, from :func:`schedule_unit`.

    Returns
    -------
    dict[str, str]
        The ``format`` of the schedule's time axis.
    """
    return {"function": _DATE_FORMATS[unit], "unit": _TIME_UNITS[unit]}
