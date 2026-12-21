"""How a histogram's bin edges are written when a bin is named by its range.

Shared by the readers that name a bin by the range it covers rather than by
its centre: a ``histogram2d``'s rows and columns
(:mod:`maidr.plotly.histogram2d`) and a stacked or grouped histogram's bars
(:mod:`maidr.plotly.grouped_histogram`).

Each bin is handed to maidr.js twice: as text, ``0 through 2``, which every
release reads, and as its two edges in numbers (:func:`edge_value`), which
maidr.js 5.0.0 and later word itself, in the reader's language and each edge
in the axis's format: ``0 bis 2`` in German. A release before 5.0.0 does not
know the numbers and reads the text (#1040).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from maidr.plotly.date_bins import ONE_DAY, ONE_MIN

#: What a bin is named with between its two edges: the word maidr.js reads a
#: single histogram's bin with, ``0 through 2``. Not a dash: at a screen
#: reader's default punctuation level ``0 – 2`` is often spoken ``0 2``, and
#: ``-3 – -2`` as "minus 3 minus 2".
RANGE_WORD = " through "

#: How many significant figures a bin edge is named to. Plotly's automatic
#: widths are 1/2/5x10ⁿ, so an edge is usually short already; this only keeps
#: an explicit ``size`` of 0.1 from reaching the reader as
#: ``0.30000000000000004``.
EDGE_FIGURES = 6


def edge_name(value: Any) -> str:
    """
    Write one numeric edge without the floating-point tail a width leaves.

    Parameters
    ----------
    value : Any
        The edge.

    Returns
    -------
    str
        The edge to :data:`EDGE_FIGURES` significant figures, a whole
        number without its ``.0``.
    """
    number = float(value)
    if not math.isfinite(number):
        return str(value)
    rounded = float(f"{number:.{EDGE_FIGURES}g}")
    return str(int(rounded)) if rounded == int(rounded) else str(rounded)


def edge_value(value: Any, dates: bool) -> float | int:
    """
    One edge as the number maidr.js words a bin with.

    Parameters
    ----------
    value : Any
        The edge.
    dates : bool
        Whether the edge is a date, in epoch milliseconds of the wall-clock
        time (see :func:`~maidr.plotly.date_bins.instants`), which the axis's
        date format reads in UTC. A date is kept exact; a number is rounded
        as :func:`edge_name` writes it, so the two never disagree.

    Returns
    -------
    float or int
        The edge, a whole number as an ``int``.
    """
    number = float(value)
    if not dates and math.isfinite(number):
        number = float(f"{number:.{EDGE_FIGURES}g}")
    return int(number) if math.isfinite(number) and number == int(number) else number


def date_edge_names(edges: np.ndarray) -> list[str]:
    """
    Write bin edges of dates as the wall-clock times plotly draws them at.

    ISO dates, ``2024-01-02``, where every edge is a midnight; with the
    hour and minute, ``2024-01-02 06:00``, where one is not; and with the
    seconds, or the milliseconds, where an edge needs them. Every edge of an
    axis is written to the same precision, so a range reads evenly.

    Parameters
    ----------
    edges : numpy.ndarray
        The edges, in epoch milliseconds of the wall-clock time (see
        :func:`~maidr.plotly.date_bins.instants`).

    Returns
    -------
    list of str
        One name per edge.
    """
    if all(float(edge) % ONE_DAY == 0 for edge in edges):
        unit = "D"
    elif all(float(edge) % ONE_MIN == 0 for edge in edges):
        unit = "m"
    elif all(float(edge) % 1000 == 0 for edge in edges):
        unit = "s"
    else:
        unit = "ms"
    return [
        str(
            np.datetime_as_string(
                np.datetime64(round(float(edge) * 1000), "us"), unit=unit
            )
        ).replace("T", " ")
        for edge in edges
    ]


def range_name(low: str, high: str) -> str:
    """
    Name a bin by its two edges, as written.

    Parameters
    ----------
    low, high : str
        The bin's edges, from :func:`edge_name` or :func:`date_edge_names`.

    Returns
    -------
    str
        ``low through high``.
    """
    return f"{low}{RANGE_WORD}{high}"
