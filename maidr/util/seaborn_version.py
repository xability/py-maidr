"""Which seaborn maidr's seaborn support can read, and the figures it drew.

seaborn is the ``maidr[seaborn]`` extra, so pip enforces its floor only for
someone who asked for that extra, and an older seaborn installed for
something else is left in place.  maidr then leaves it unpatched
(``maidr/patch/_seaborn_version.py``) and warns once, at the import, so that
``import seaborn`` keeps working for someone who never draws a seaborn chart
with maidr.

Drawing one is another matter.  A seaborn chart maidr left unpatched is read
only through the matplotlib calls seaborn made, which can miss or misread
it, and nothing in the chart shows that.  So the figures that seaborn's
plotting calls drew are noted (:func:`note_drawn`), and rendering one of them
raises (:func:`raise_if_drawn_with_unpatched_seaborn`) rather than hand a
reader a chart that reads wrong.  A chart drawn with matplotlib alone renders
as before, whatever seaborn is loaded.

A leaf module: it imports nothing from maidr's model or patches, so both the
patches and ``maidr.core.maidr`` can import it.
"""

from __future__ import annotations

import sys
import weakref
from typing import Any

#: The release that introduced the seaborn internals the patches wrap.
MIN_SEABORN = (0, 13)


def parse(version: str) -> tuple[int, ...]:
    """Return the major and minor numbers of a version string.

    Deliberately tolerant: a version this cannot read is let through rather
    than guessed at, so it never costs a working install its patches.  Only
    the first two components are read, so a pre-release of a supported
    version (``0.13.0.dev0``) is supported.

    Parameters
    ----------
    version : str
        A version string, such as ``seaborn.__version__``.

    Returns
    -------
    tuple of int
        Up to two leading numbers; empty when none can be read.
    """
    parts: list[int] = []
    for chunk in version.split(".")[:2]:
        digits = ""
        for char in chunk:
            if not char.isdigit():
                break
            digits += char
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def is_supported(version: str) -> bool:
    """Whether the patches can wrap a seaborn of this version.

    Parameters
    ----------
    version : str
        The seaborn version.

    Returns
    -------
    bool
        True when it is at least :data:`MIN_SEABORN` or cannot be read.
    """
    parsed = parse(version)
    return not parsed or parsed >= MIN_SEABORN


def min_seaborn_version() -> str:
    """Return :data:`MIN_SEABORN` as a version string, such as ``"0.13"``."""
    return ".".join(str(part) for part in MIN_SEABORN)


def unpatched_seaborn() -> str | None:
    """Return the version of a loaded seaborn maidr left unpatched, if any.

    Returns
    -------
    str or None
        The version, when seaborn is imported in this process and older than
        :data:`MIN_SEABORN`; otherwise None.  A process that never imported
        seaborn drew no seaborn chart, so it is None there too.
    """
    module = sys.modules.get("seaborn")
    if module is None:
        return None
    version = getattr(module, "__version__", "")
    return None if is_supported(version) else version


#: Root figures a seaborn left unpatched drew into.  Weak, so a figure that
#: is closed and collected leaves it.
_drawn: weakref.WeakSet[Any] = weakref.WeakSet()


def _root_figure(obj: Any) -> Any:
    """Return the root figure behind what a seaborn plotting call returned.

    An axes-level call returns its ``Axes``, a figure-level one its grid
    (``.figure``, or ``.fig`` before seaborn 0.11.2).  Anything else names no
    figure, and none is guessed at.  A subfigure's ``figure`` is its parent,
    and a root figure's ``figure`` is itself.
    """
    figure = getattr(obj, "figure", None)
    if figure is None:
        figure = getattr(obj, "fig", None)
    if figure is None:
        return None
    while getattr(figure, "figure", figure) is not figure:
        figure = figure.figure
    return figure


def note_drawn(obj: Any) -> None:
    """Note that an unpatched seaborn drew the figure behind ``obj``.

    Parameters
    ----------
    obj : Any
        What a seaborn plotting call returned, or the grid it built.
    """
    figure = _root_figure(obj)
    if figure is not None:
        _drawn.add(figure)


def forget_drawn(figure: Any) -> None:
    """Forget a figure that was cleared, so what is drawn next is read anew.

    Only a whole figure's clear forgets it.  Clearing one axes (``cla``)
    does not: the rest of the figure may still be seaborn's, so it is still
    refused rather than read partly.

    Parameters
    ----------
    figure : matplotlib.figure.Figure
        The figure.
    """
    _drawn.discard(figure)


def raise_if_drawn_with_unpatched_seaborn(figure: Any) -> None:
    """Refuse to render a chart an unpatched seaborn drew.

    Parameters
    ----------
    figure : matplotlib.figure.Figure
        The figure about to be rendered.

    Raises
    ------
    RuntimeError
        When seaborn is older than :data:`MIN_SEABORN` and drew into
        ``figure``.  A chart drawn with matplotlib alone is let through.
    """
    version = unpatched_seaborn()
    if version is None or figure not in _drawn:
        return
    raise RuntimeError(
        f"maidr: this chart was drawn with seaborn {version}, which is older "
        f"than the {min_seaborn_version()} maidr's seaborn support needs, so "
        f"maidr left seaborn unpatched and would read this chart only through "
        f"the matplotlib calls seaborn made, which can miss or misread it. "
        f"maidr will not render it. Upgrade seaborn with: "
        f'pip install -U "maidr[seaborn]".'
    )


__all__ = [
    "MIN_SEABORN",
    "forget_drawn",
    "is_supported",
    "min_seaborn_version",
    "note_drawn",
    "parse",
    "raise_if_drawn_with_unpatched_seaborn",
    "unpatched_seaborn",
]
