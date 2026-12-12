"""How plotly.js bins a sample of dates.

Plotly.js holds a date as milliseconds since 1970, read off the wall-clock
time written in it: it has no time zones, and a zone a date names is dropped.
A histogram over dates is binned on those numbers, by the date branch of the
same tick code that bins a numeric one:

* the width is a "nice" span of time -- milliseconds on a 1-2-5 grid, then
  seconds and minutes (1, 2, 5, 10, 15, 30), hours (1, 2, 3, 6, 12), days
  (1, 2, 3, 7, 14), months (1, 2, 3, 6, 12) and years on a 1-2-5 grid;
* a width under a month starts from a multiple of itself counted from
  2000-01-01, or from Sunday 2000-01-02 for a width of days, and is moved
  half a bin when the sample sits on the edges;
* a width of months starts on the first of a month and is moved to the
  middle of one when the sample is whole days, so a month of daily readings
  is centred on its own month.

This module ports those rules (``autoBin``, ``autoTicks``, ``tickFirst``,
``tickIncrement``, ``autoShiftNumericBins`` and ``autoShiftMonthBins`` of
plotly.js 3.5.0, ``src/plots/cartesian/axes.js``). The edges it returns are
checked against ``gd._fullData[i].xbins`` and ``gd.calcdata`` in Chromium
over a few hundred samples in ``tests/browser/test_plotly_date_bins.py``.

Not ported, and declined with no edges rather than guessed: calendars other
than the Gregorian one, and a start or an end given as a number, which
plotly.js reads in the *reader's* time zone.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

ONE_SEC = 1_000.0
ONE_MIN = 60_000.0
ONE_HOUR = 3_600_000.0
ONE_DAY = 86_400_000.0
#: A twelfth of a year of 365.25 days, plotly's ``ONEAVGMONTH``.
ONE_AVG_MONTH = 2_629_800_000.0
ONE_AVG_YEAR = 31_557_600_000.0

#: 2000-01-01, the tick every date grid is counted from, and the Sunday
#: after it, which a grid of whole days is counted from instead.
_TICK0 = 946_684_800_000.0
_SUNDAY = _TICK0 + ONE_DAY

#: ``date(1970, 1, 1).toordinal()``.
_EPOCH_ORDINAL = 719_163

#: plotly's ``Lib.findBin`` leans every value this fraction of a bin towards
#: the next one, so a value a rounding error short of an edge is counted
#: above it. On a grid of months that is 2.6 milliseconds: a reading stamped
#: 23:59:59.999 on the last of January is counted in February.
_ROUNDING_ERROR = 1e-9

#: plotly.js's ``DATETIME_REGEXP``, with a four-digit year only: a two-digit
#: one is read against the year the page is opened in.
_DATE_STRING = re.compile(
    r"^\s*(\d{4})(?:-(\d?\d)(?:-(\d?\d)"
    r"(?:[ Tt]([01]?\d|2[0-3])(?::([0-5]\d)(?::([0-5]\d(?:\.\d+)?))?"
    r"(?:[Zz]|[+\-]\d\d(?::?\d\d)?)?)?)?)?)?\s*$"
)


def _log10(value: float) -> float:
    """``Math.log(value) / Math.LN10``, to the last bit.

    Not ``math.log10``: plotly.js divides two logarithms, and the quotient
    comes out a hair under a whole number for some exact powers of ten
    (``2.9999999999999996`` for 1000), which the ``floor`` taken of it then
    reads as the power below. A sample one second apart has a smallest
    difference of exactly 1000.
    """
    return math.log(value) / math.log(10)


def _round_up(value: float, steps: list[float], reverse: bool = False) -> float:
    """plotly's ``Lib.roundUp``: the first step strictly above *value*.

    Clamped to the last step; with *reverse*, the last step at or below
    *value*, clamped to the first.
    """
    low, high = 0, len(steps) - 1
    while low < high:
        middle = math.ceil((low + high) / 2) if reverse else (low + high) // 2
        if steps[middle] <= value:
            low = middle + (0 if reverse else 1)
        else:
            high = middle - (1 if reverse else 0)
    return steps[low]


def _tenth(instant: float) -> float:
    """An instant as plotly.js writes it back: to a tenth of a millisecond."""
    return math.floor(instant * 10 + 0.5) / 10


def _instant_of_string(text: str) -> float:
    """The epoch milliseconds of a date string, or ``nan`` when it is none."""
    match = _DATE_STRING.match(text)
    if match is None:
        return math.nan
    year, month, day, hour, minute, second = match.groups()
    try:
        whole = date(int(year), int(month or 1), int(day or 1))
    except ValueError:
        return math.nan
    return (
        (whole.toordinal() - _EPOCH_ORDINAL) * ONE_DAY
        + int(hour or 0) * ONE_HOUR
        + int(minute or 0) * ONE_MIN
        + float(second or 0) * ONE_SEC
    )


def _instant(value: Any) -> float:
    """The epoch milliseconds plotly.js places one date at, or ``nan``."""
    if isinstance(value, np.datetime64):
        if np.isnat(value):
            return math.nan
        return float(value.astype("datetime64[us]").astype("int64")) / 1000
    if isinstance(value, datetime):
        # `NaT` is a `datetime` that compares unequal to itself.
        if value != value:  # noqa: PLR0124
            return math.nan
        # A zone is dropped, as plotly.js drops it from the string the
        # value is serialized as: the bar sits at the wall-clock time.
        naive = value.replace(tzinfo=None)
        return (naive - datetime(1970, 1, 1)) / timedelta(milliseconds=1)
    if isinstance(value, date):
        return (value.toordinal() - _EPOCH_ORDINAL) * ONE_DAY
    if isinstance(value, str):
        return _instant_of_string(value)
    return math.nan


def instants(values: Any) -> np.ndarray:
    """
    The epoch milliseconds plotly.js places each date of a sample at.

    A date is read at the wall-clock time written in it, as UTC: plotly.js
    has no time zones, so ``2024-01-02T09:00`` is nine o'clock on its axis
    for every reader, and so is ``2024-01-02T09:00+02:00``.

    Parameters
    ----------
    values : Any
        A trace's array as ``Figure.to_dict()`` hands it over: a
        ``datetime64`` array, or a list or object array of ``datetime``,
        ``date``, ``pandas.Timestamp``, ``datetime64`` or date strings.

    Returns
    -------
    np.ndarray
        One float per entry; ``nan`` for a blank and for anything that is
        not a date.
    """
    if isinstance(values, np.ndarray) and values.dtype.kind == "M":
        micros = values.astype("datetime64[us]")
        out = micros.astype("int64").astype(float) / 1000
        out[np.isnat(micros)] = np.nan
        return out
    return np.array([_instant(value) for value in values], dtype=float)


def is_blank(value: Any) -> bool:
    """
    Whether plotly.js leaves *value* out of a sample of dates as no value.

    Parameters
    ----------
    value : Any
        One entry of a sample.

    Returns
    -------
    bool
        True for ``None``, a ``nan``, a ``NaT`` (as itself or as the string
        ``"NaT"`` numpy spells it as) and an empty string.
    """
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() in ("", "NaT")
    if isinstance(value, np.datetime64):
        return bool(np.isnat(value))
    if isinstance(value, float):
        return math.isnan(value)
    # `NaT` is a `datetime` that compares unequal to itself.
    return isinstance(value, datetime) and value != value  # noqa: PLR0124


#: plotly.js's ``DATETIME_REGEXP`` whole: a two-digit year counts as a date
#: when plotly decides an axis's type, though :func:`instants` does not read
#: one.
_ANY_DATE_STRING = re.compile(
    r"^\s*(-?\d{4}|\d{2})(?:-(\d?\d)(?:-(\d?\d)"
    r"(?:[ Tt]([01]?\d|2[0-3])(?::([0-5]\d)(?::([0-5]\d(?:\.\d+)?))?"
    r"(?:[Zz]|[+\-]\d\d(?::?\d\d)?)?)?)?)?)?\s*$",
    re.MULTILINE,
)

#: A number as ``fast-isnumeric`` reads one in a string.
_NUMERIC_STRING = re.compile(r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s*$")


def _is_plotly_date(value: Any) -> bool:
    """plotly's ``Lib.isDateTime``: whether a value reads as a date."""
    if isinstance(value, (date, np.datetime64)):
        return not is_blank(value)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return False
    match = _ANY_DATE_STRING.match(str(value))
    if match is None:
        return False
    year, month, day = match.group(1), match.group(2), match.group(3)
    if len(year) == 2 or year.startswith("-"):
        # Any month and day of these is a date somewhere in plotly's range.
        return 1 <= int(month or 1) <= 12 and 1 <= int(day or 1) <= 31
    try:
        date(max(int(year), 1), int(month or 1), int(day or 1))
    except ValueError:
        return False
    return True


def _is_plotly_number(value: Any) -> bool:
    """``fast-isnumeric``: a finite number, or a string spelling one."""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float, np.integer, np.floating)):
        return math.isfinite(float(value))
    return isinstance(value, str) and bool(_NUMERIC_STRING.match(value))


def more_dates(values: list) -> bool:
    """
    Whether plotly.js makes an axis that reads *values* a date axis.

    plotly's ``moreDates``: of the distinct values among at most a thousand
    spread evenly through the array, more than twice as many read as dates
    as read as numbers. A year such as ``2024`` is both.

    Parameters
    ----------
    values : list
        The array the axis's type is decided from.

    Returns
    -------
    bool
        True when plotly draws the axis as a date axis.
    """
    count = len(values)
    step = max(1.0, (count - 1) / 1000)
    dates = numbers = 0
    seen: set[str] = set()
    position = 0.0
    while position < count:
        # `Math.round` rounds a half up, where Python rounds it to even.
        value = values[math.floor(position + 0.5)]
        position += step
        # JavaScript's `String(value)`, closely enough to tell values apart.
        key = "null" if value is None else str(value)
        if key in seen:
            continue
        seen.add(key)
        dates += _is_plotly_date(value)
        numbers += _is_plotly_number(value)
    return dates > numbers * 2


def placed_unread(values: list, sample: np.ndarray) -> bool:
    """
    Whether plotly.js places a value that :func:`instants` did not read.

    A two-digit year, a year outside 1 to 9999 or a number is a date to
    plotly.js, which counts it where this would leave it out. Anything else
    left unread -- a blank, a word -- is no date to plotly.js either, and
    it draws the rest without it.

    Parameters
    ----------
    values : list
        The sample as the trace holds it.
    sample : np.ndarray
        The same sample, as :func:`instants` read it.

    Returns
    -------
    bool
        True when a count made from *sample* would differ from plotly's.
    """
    return any(
        math.isnan(instant) and (_is_plotly_date(value) or _is_plotly_number(value))
        for value, instant in zip(values, sample)
    )


def date_options(edges: np.ndarray) -> dict[str, Any]:
    """
    The ``Intl.DateTimeFormat`` options that read bin edges as plotly draws.

    The edges are wall-clock times held as UTC, so they are read in UTC: a
    bin plotly draws from nine o'clock is announced from nine in every
    reader's zone. The day always; the hour and minute where an edge has a
    time of day; the second, and then the millisecond, where an edge has
    one.

    Parameters
    ----------
    edges : np.ndarray
        The edges, in epoch milliseconds.

    Returns
    -------
    dict[str, Any]
        The options, for a ``date`` format's ``dateOptions``.
    """
    options: dict[str, Any] = {
        "year": "numeric",
        "month": "numeric",
        "day": "numeric",
        "timeZone": "UTC",
    }
    finite = edges[np.isfinite(edges)]
    if not finite.size or not np.any(finite % ONE_DAY):
        return options
    options.update(hour="numeric", minute="2-digit")
    if np.any(finite % ONE_MIN):
        options["second"] = "2-digit"
    if np.any(finite % ONE_SEC):
        options["fractionalSecondDigits"] = 3
    return options


def increment_month(instant: float, months: int) -> float:
    """
    plotly's ``Lib.incrementMonth``: *instant* moved by whole months.

    The time of day is set aside, the day is moved three days on, the month
    is changed and the three days are taken off again, so the last day of a
    month steps to the last day of the next. A day the new month does not
    have runs over into the month after, as a JavaScript ``Date`` does.

    Parameters
    ----------
    instant : float
        Epoch milliseconds.
    months : int
        How many months to move by; negative moves back.

    Returns
    -------
    float
        The moved instant.

    Raises
    ------
    ValueError
        When the result is outside the years 1 to 9999.
    """
    time_of_day = instant % ONE_DAY
    days = round((instant - time_of_day) / ONE_DAY)
    shifted = date.fromordinal(days + _EPOCH_ORDINAL + 3)
    year, month = divmod(shifted.year * 12 + shifted.month - 1 + months, 12)
    moved = date(year, month + 1, 1).toordinal() + shifted.day - 1 - 3
    return (moved - _EPOCH_ORDINAL) * ONE_DAY + time_of_day


def _months(size: float | str) -> int | None:
    """How many months a size counts, or ``None`` for a span of time."""
    return int(size[1:]) if isinstance(size, str) else None


def tick_increment(instant: float, size: float | str, reverse: bool = False) -> float:
    """
    plotly's ``Axes.tickIncrement`` on a date axis: one bin on from *instant*.

    Parameters
    ----------
    instant : float
        Epoch milliseconds.
    size : float | str
        A bin width in milliseconds, or ``"M<n>"`` for *n* months.
    reverse : bool
        Step back instead of on.

    Returns
    -------
    float
        The instant one bin away.
    """
    sign = -1 if reverse else 1
    months = _months(size)
    if months is not None:
        return increment_month(instant, sign * months)
    delta = sign * float(size)
    # `Lib.increment`: below one, step in whole units of the width, so ten
    # steps of 0.1 land on 1 and not a rounding error beside it.
    scale = 1 / abs(delta)
    if scale > 1:
        return (scale * instant + scale * delta) / scale
    return instant + delta


def _tick_first(lowest: float, tick0: float, size: float | str) -> float:
    """plotly's ``Axes.tickFirst``: the first grid line at or above *lowest*."""
    months = _months(size)
    if months is None:
        width = float(size)
        return math.ceil((lowest - tick0) / width) * width + tick0

    current = tick0
    for _ in range(10):
        following = tick_increment(current, size)
        if (following - lowest) * (current - lowest) <= 0:
            return max(current, following)
        steps = (lowest - (current + following) / 2) / (following - current)
        # `Math.round` rounds a half up, where Python rounds it to even.
        whole = abs(math.floor(steps + 0.5)) or 1
        current = tick_increment(current, f"M{whole * months}", reverse=steps < 0)
    return current


def auto_size(rough: float) -> tuple[float | str, float]:
    """
    The date branch of plotly's ``Axes.autoTicks``: a nice width near *rough*.

    Parameters
    ----------
    rough : float
        A rough bin width, in milliseconds.

    Returns
    -------
    tuple[float | str, float]
        The width -- milliseconds, or ``"M<n>"`` for months -- and the
        instant its grid is counted from.
    """
    doubled = 2 * rough
    if doubled > ONE_AVG_YEAR:
        years = rough / ONE_AVG_YEAR
        base = 10.0 ** math.floor(_log10(years))
        return f"M{round(12 * base * _round_up(years / base, [2, 5, 10]))}", _TICK0
    if doubled > ONE_AVG_MONTH:
        months = _round_up(rough / ONE_AVG_MONTH, [1, 2, 3, 6, 12])
        return f"M{months}", _TICK0
    if doubled > ONE_DAY:
        # Whole days are counted from a Sunday, so a week starts on one.
        return ONE_DAY * _round_up(rough / ONE_DAY, [1, 2, 3, 7, 14]), _SUNDAY
    if doubled > ONE_HOUR:
        return ONE_HOUR * _round_up(rough / ONE_HOUR, [1, 2, 3, 6, 12]), _TICK0
    if doubled > ONE_MIN:
        return ONE_MIN * _round_up(rough / ONE_MIN, [1, 2, 5, 10, 15, 30]), _TICK0
    if doubled > ONE_SEC:
        return ONE_SEC * _round_up(rough / ONE_SEC, [1, 2, 5, 10, 15, 30]), _TICK0
    base = 10.0 ** math.floor(_log10(rough))
    return base * _round_up(rough / base, [2, 5, 10]), _TICK0


def _rough_size(sample: np.ndarray, sample_size: int, is_2d: bool) -> float:
    """The width ``autoBin`` starts from when nothing was asked for.

    Twice the standard deviation over the sample size to the power 0.4 (0.25
    for a two-dimensional histogram), and no narrower than the smallest
    difference between two distinct values, rounded down a little.
    """
    ordered = np.sort(sample)
    spread = float(ordered[-1] - ordered[0])
    least = spread or 1.0
    # `Lib.distinctVals`: values closer than this are one value.
    error = least / (max(len(ordered) - 1, 1)) / 10000
    previous = float(ordered[0])
    for value in ordered[1:]:
        difference = float(value) - previous
        if difference > error:
            least = min(least, difference)
            previous = float(value)
    power = 10.0 ** math.floor(_log10(least))
    floor = power * _round_up(least / power, [0.9, 1.9, 4.9, 9.9], reverse=True)
    exponent = 0.25 if is_2d else 0.4
    rough = max(floor, 2 * float(np.std(sample)) / sample_size**exponent)
    return rough if math.isfinite(rough) else 1.0


def _shift_off_edges(
    start: float, sample: np.ndarray, width: float, lowest: float, highest: float
) -> float:
    """plotly's ``autoShiftNumericBins`` on a date axis.

    Half a bin, when under a tenth of the sample sits in the middle of a bin
    and either three tenths of it sits on an edge or its first or last value
    does. A numeric axis also centres a sample of whole numbers on them; a
    date axis does not, whole milliseconds being what every date is.
    """

    def near_edge(value: Any) -> Any:
        return (1 + (value - start) * 100 / width) % 100 < 2

    count = len(sample)
    on_edges = int(np.count_nonzero(near_edge(sample)))
    in_middles = int(np.count_nonzero(near_edge(sample + width / 2)))
    if in_middles < count * 0.1 and (
        on_edges > count * 0.3 or near_edge(lowest) or near_edge(highest)
    ):
        half = width / 2
        return start + half if start + half < lowest else start - half
    return start


def _shift_month_start(
    start: float, sample: np.ndarray, size: str, lowest: float
) -> float:
    """plotly's ``autoShiftMonthBins``: centre whole days in bins of months.

    Where over four fifths of the sample is whole days, the bins start half
    a day early. Where that much of it is the first of a month, they start
    fifteen and a half days into the month before, so a month's bin has its
    first day in the middle; where it is the first of a year and the bins
    are whole years, a day and a half into the July before.
    """
    whole_days = sample[sample % ONE_DAY == 0]
    days = len(whole_days)
    firsts = years = 0
    for instant in whole_days:
        day = date.fromordinal(round(float(instant) / ONE_DAY) + _EPOCH_ORDINAL)
        if day.day == 1:
            firsts += 1
            years += day.month == 1
    count = len(sample)
    threshold = 0.8
    if days / count <= threshold:
        return start
    if years / count > threshold and _months(size) % 12 == 0:  # type: ignore[operator]
        start = tick_increment(start, "M6", reverse=True) + ONE_DAY * 1.5
    elif firsts / count > threshold:
        start = tick_increment(start, "M1", reverse=True) + ONE_DAY * 15.5
    else:
        start -= ONE_DAY / 2
    following = tick_increment(start, size)
    return following if following <= lowest else start


def _clean_size(size: Any) -> float | str | None:
    """
    plotly's ``cleanTicks.dtick`` for a date axis: a width it can bin by.

    Parameters
    ----------
    size : Any
        ``xbins.size`` as the author wrote it.

    Returns
    -------
    float | str | None
        Milliseconds (at least 0.1), ``"M<n>"`` for whole months, a day for
        anything else plotly.js does not understand, and ``None`` where
        nothing was written.
    """
    if not size:
        return None
    if isinstance(size, str):
        try:
            size = float(size)
        except ValueError:
            numbered = re.fullmatch(r"M(\d+)", size)
            if numbered and int(numbered.group(1)) > 0:
                return f"M{int(numbered.group(1))}"
            return ONE_DAY
    try:
        width = float(size)
    except (TypeError, ValueError):
        return ONE_DAY
    if not math.isfinite(width) or width <= 0:
        return ONE_DAY
    return max(0.1, width)


def _bound(value: Any) -> float | None:
    """An explicit ``start`` or ``end``, or ``None`` where it is not a date.

    A number is declined with the rest: plotly.js reads one as milliseconds
    in the reader's own time zone, so the bins would differ by reader.
    """
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return None
    instant = _instant(value)
    return None if math.isnan(instant) else instant


def date_bin_edges(
    sample: np.ndarray,
    bins: dict | None = None,
    nbins: int | None = None,
    *,
    is_2d: bool = False,
) -> np.ndarray:
    """
    The bin edges plotly.js draws a histogram of dates on.

    Parameters
    ----------
    sample : np.ndarray
        The dates, as :func:`instants` reads them; ``nan`` for a blank.
    bins : dict, optional
        The trace's ``xbins`` or ``ybins``: ``start`` and ``end`` as dates,
        ``size`` in milliseconds or as ``"M<n>"`` months.
    nbins : int, optional
        The trace's ``nbinsx`` or ``nbinsy``, a hint plotly rounds to a nice
        width. Ignored where a ``size`` is written.
    is_2d : bool
        Bin one axis of a two-dimensional histogram.

    Returns
    -------
    np.ndarray
        The edges, in epoch milliseconds, one more than there are bins.
        Empty when plotly draws no bins or when the spec is one this does
        not read.
    """
    named = bins if isinstance(bins, dict) else {}
    nothing = np.array([])
    finite = sample[np.isfinite(sample)]
    if not finite.size:
        return nothing
    lowest, highest = float(finite.min()), float(finite.max())

    size = _clean_size(named.get("size")) if "size" in named else None
    if size is not None:
        tick0 = _TICK0
    else:
        if nbins and "size" not in named:
            rough = (highest - lowest) / nbins
        else:
            rough = _rough_size(finite, sample.size, is_2d)
        if not rough >= 0:
            return nothing
        # A hint over a sample with no spread asks for a width of nothing,
        # which `autoTicks` turns into a millisecond.
        size, tick0 = auto_size(rough) if rough > 0 else (1.0, _TICK0)

    try:
        # The range plotly ticks is the data's, written to a tenth of a
        # millisecond and widened by a ten-thousandth of itself.
        low, high = _tenth(lowest), _tenth(highest)
        start = tick_increment(
            _tick_first(low - (high - low) * 1e-4, tick0, size), size, reverse=True
        )
        if isinstance(size, str):
            start = _shift_month_start(start, finite, size, lowest)
            end = start
            while end <= highest:
                end = tick_increment(end, size)
        else:
            start = _shift_off_edges(start, finite, size, lowest, highest)
            end = start + (1 + math.floor((highest - start) / size)) * size
        start, end = _tenth(start), _tenth(end)

        for key in ("start", "end"):
            if named.get(key) is None:
                continue
            bound = _bound(named[key])
            if bound is None:
                return nothing
            start, end = (bound, end) if key == "start" else (start, bound)

        # plotly's `calc`: step from the start while a bin begins before the
        # end, the end pulled in a millionth of a bin against rounding.
        stop = end + (start - tick_increment(start, size)) / 1e6
        edges = [start]
        while edges[-1] < stop and len(edges) <= 1_000_000:
            following = tick_increment(edges[-1], size)
            if following <= edges[-1]:
                break
            edges.append(following)
    except (ValueError, OverflowError):
        # A month outside the years `datetime` holds.
        return nothing
    return np.array(edges) if len(edges) > 1 else nothing


def date_bin_assignment(sample: np.ndarray, edges: np.ndarray) -> np.ndarray:
    """
    Which bin plotly.js counts each date in, or ``-1`` for none.

    plotly's ``Lib.findBin``: half-open bins, every value leaned a
    billionth of a bin towards the next one.

    Parameters
    ----------
    sample : np.ndarray
        The dates, as :func:`instants` reads them.
    edges : np.ndarray
        The edges, from :func:`date_bin_edges`.

    Returns
    -------
    np.ndarray
        One bin index per date.
    """
    lean = (edges[-1] - edges[0]) / (len(edges) - 1) * _ROUNDING_ERROR
    with np.errstate(invalid="ignore"):
        leaned = sample + lean
        assignment = np.searchsorted(edges, leaned, side="right") - 1
        outside = ~np.isfinite(sample) | (leaned < edges[0]) | (leaned >= edges[-1])
    assignment[outside] = -1
    return assignment
