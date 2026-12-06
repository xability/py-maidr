"""
Read a filled bivariate density -- ``seaborn.kdeplot(x=, y=, fill=True)``.

Measured on seaborn 0.13.2, the unfilled density read as a ``contour`` layer
and the filled one as nothing::

    sns.kdeplot(df, x="x", y="y")              -> contour
    sns.kdeplot(df, x="x", y="y", fill=True)   -> nothing; the figure is a picture

The decline was right about the drawn artist: ``Axes.contourf`` draws the
bands between levels, and a band's outline runs along two level curves. It
was not the only thing to read. seaborn computes the density on a grid and
hands ``(x, y, density, levels=...)`` to ``contourf``; the level curves of
that grid are what the unfilled spelling draws, and
:func:`maidr.core.plot.filled_density.read_field` cuts them from it.

So ``contourf`` is wrapped here to *record* what it was given, and only while
a seaborn density is being drawn. Outside that the wrapper is the original
call: ``ax.contourf`` called by anyone else registers nothing, as before, and
so do ``ax.tricontourf`` and ``ax.tripcolor``, which are not wrapped. A
caller who asks matplotlib for bands has asked for a different chart than
one who asks seaborn for a density, and reading that chart is not decided
here.

The layers carry no group name under ``hue``, because the unfilled layers
carry none: measured, ``kdeplot(x=, y=, hue=)`` emits two ``contour`` layers
with no ``name``.
"""

from __future__ import annotations

import contextlib
import contextvars
from typing import Any, Iterator

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.contour import ContourSet

from maidr.core.context_manager import ContextManager
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.contour import tag
from maidr.core.plot.filled_density import FilledDensityPlot, read_field

#: The ``contourf`` calls of the seaborn density being drawn, or ``None``
#: when none is. A context variable for the reason
#: :class:`~maidr.core.context_manager.ContextManager` is one: two threads
#: drawing at once must not record into each other's list.
_RECORDED: contextvars.ContextVar = contextvars.ContextVar(
    "maidr_filled_density_calls", default=None
)


@contextlib.contextmanager
def recording() -> Iterator[list]:
    """
    Record the ``Axes.contourf`` calls made inside the block.

    Yields
    ------
    list
        One ``(contour_set, args, kwargs)`` per call, in call order: the set
        the call returned and what it was given.
    """
    calls: list = []
    token = _RECORDED.set(calls)
    try:
        yield calls
    finally:
        _RECORDED.reset(token)


def _record_contourf(wrapped, instance, args, kwargs) -> Any:
    """
    Call ``Axes.contourf``, noting its arguments while a density is drawn.

    Registers nothing. With no :func:`recording` block open -- every
    ``contourf`` call that is not seaborn drawing a density -- this is the
    original call and nothing else.

    Parameters
    ----------
    wrapped : Callable
        ``Axes.contourf``.
    instance : Any
        The axes it was called on.
    args, kwargs : Any
        As passed by the caller.

    Returns
    -------
    Any
        Whatever ``contourf`` returned, unchanged.
    """
    calls = _RECORDED.get()
    drawn = wrapped(*args, **kwargs)
    if calls is not None and isinstance(drawn, ContourSet):
        # Copies, taken as the call returns. The curves are cut once the
        # seaborn call is over, and an array changed in between would not be
        # the grid that was drawn. It would not be read wrongly either way --
        # the bands cut from it would not be the drawn ones, and the set
        # would be declined -- but a copy keeps the reading.
        noted = dict(kwargs)
        if "levels" in noted:
            noted["levels"] = _snapshot(noted["levels"])
        calls.append((drawn, tuple(_snapshot(arg) for arg in args), noted))
    return drawn


def _snapshot(value: Any) -> Any:
    """
    A copy of an array-like argument, as it is when the call returns.

    Parameters
    ----------
    value : Any
        A positional argument of ``contourf``, or its ``levels``.

    Returns
    -------
    Any
        An array holding a copy of the values, masked if ``value`` was; or
        ``value`` itself when it cannot be made into an array, which
        :func:`~maidr.core.plot.filled_density.read_field` then declines.
    """
    try:
        if isinstance(value, np.ma.MaskedArray):
            return np.ma.array(value, copy=True)
        return np.array(value)
    except Exception:
        return value


def register_filled(calls: list) -> None:
    """
    Register each filled density a call drew as a CONTOUR layer.

    One layer per set, as the unfilled spelling registers one per set:
    ``hue`` draws a set per group. A set whose curves cannot be recovered
    from what was recorded (:func:`~maidr.core.plot.filled_density.read_field`)
    is left unread, as is one that crosses none of its levels.

    Parameters
    ----------
    calls : list
        What :func:`recording` collected.
    """
    for drawn, args, kwargs in calls:
        ax = getattr(drawn, "axes", None)
        if ax is None or ax.get_figure() is None or not drawn.filled:
            continue
        field = read_field(drawn, args, kwargs)
        if field is None:
            continue
        # A set that reaches none of its levels draws no curve; a layer for
        # it would be a row a reader can land on and be told nothing about.
        if not any(len(path.vertices) for path in field.curves):
            continue
        tag(drawn)
        FigureManager.add_plot(FilledDensityPlot(ax, drawn, field))


def sns_bivariate_density(wrapped, instance, args, kwargs) -> Any:
    """
    Register the filled panels ``seaborn.displot(kind="kde")`` draws.

    ``displot`` does not call ``kdeplot``; it drives
    ``_DistributionPlotter.plot_bivariate_density`` itself. Measured, its
    unfilled panels already read, because nothing sets the internal context
    on that path and the ``Axes.contour`` patch registers each set. That is
    left exactly as it is: this draws without setting the context, and adds
    only the filled sets, which ``Axes.contour`` never sees::

        sns.displot(df, x="x", y="y", kind="kde")             -> contour
        sns.displot(df, x="x", y="y", kind="kde", fill=True)  -> nothing

    ``kdeplot`` sets the internal context around its own call and registers
    what it recorded itself, so this declines when it is the one driving and
    no set registers twice.
    """
    if ContextManager.is_internal_context():
        return wrapped(*args, **kwargs)

    with recording() as calls:
        drawn = wrapped(*args, **kwargs)
    register_filled(calls)
    return drawn


# Recorded, not read: see the module docstring. `tricontourf` and `tripcolor`
# are not touched at all.
wrapt.wrap_function_wrapper(Axes, "contourf", _record_contourf)


@wrapt.when_imported("seaborn")
def _patch_seaborn(_seaborn: Any) -> None:
    """Patch seaborn once it is imported; see ``maidr/patch/__init__.py``."""
    wrapt.wrap_function_wrapper(
        "seaborn.distributions",
        "_DistributionPlotter.plot_bivariate_density",
        sns_bivariate_density,
    )
