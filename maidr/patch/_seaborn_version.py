"""Leave a seaborn older than the patches expect alone, and say so.

Nearly every module in this package wraps a seaborn internal by name, and
the ones under ``_CategoricalPlotter`` and ``_DistributionPlotter``
arrived with the categorical rewrite in seaborn **0.13**.  On an older
seaborn ``wrapt`` cannot resolve the attribute and raises::

    AttributeError: type object '_CategoricalPlotter' has no attribute 'plot_bars'

Nothing in that names seaborn, names a version, or suggests what to do
(#441).

seaborn is an extra, ``maidr[seaborn]``, rather than a requirement, so pip
enforces ``seaborn>=0.13`` only for someone who asked for that extra.  An
older seaborn installed for something else is a supported environment: the
person may never draw a seaborn chart with maidr, and ``import seaborn`` must
keep working for them.  So an unsupported seaborn is not an error at the
import.  maidr warns once, naming the version installed, the version needed
and the install that fixes it, and applies none of its seaborn patches.

A seaborn chart drawn there would be read only through the matplotlib calls
seaborn makes, which can miss or misread it.  So seaborn's public plotting
calls, and the grids its figure-level calls build, are wrapped to note the
figure they drew, and rendering that figure raises
(:mod:`maidr.util.seaborn_version`).  These wrappers read nothing of
seaborn's internals and do nothing to what it draws, so they are safe on any
seaborn.

Every seaborn patch is registered through :func:`when_seaborn_imported`
rather than ``wrapt.when_imported("seaborn")`` directly, which is what
holds them back.  The hooks run immediately at ``import maidr`` when seaborn
is already loaded and at the end of ``import seaborn`` otherwise, so the
warning comes out of whichever of the two happens second.
"""

from __future__ import annotations

import warnings
from typing import Any, Callable

import wrapt

from maidr.util.seaborn_version import (
    MIN_SEABORN,
    is_supported,
    min_seaborn_version,
    note_drawn,
)

#: seaborn's public plotting calls, every one of which returns the axes or
#: the grid it drew on.  Those an older seaborn lacks are skipped.
_PLOTTING_CALLS = (
    "barplot",
    "boxenplot",
    "boxplot",
    "catplot",
    "clustermap",
    "countplot",
    "displot",
    "distplot",
    "ecdfplot",
    "heatmap",
    "histplot",
    "jointplot",
    "kdeplot",
    "lineplot",
    "lmplot",
    "pairplot",
    "pointplot",
    "regplot",
    "relplot",
    "residplot",
    "rugplot",
    "scatterplot",
    "stripplot",
    "swarmplot",
    "violinplot",
)

#: The grids a figure-level chart is drawn on, which a person can also build
#: and draw on themselves (``FacetGrid(...).map(plt.scatter, ...)``).
_GRIDS = ("FacetGrid", "PairGrid", "JointGrid")

#: Whether the warning has been given in this process.  One warning per
#: process, not one per patch module: a dozen identical warnings out of a
#: single ``import seaborn`` would bury the one sentence that matters.
_warned = False


def check_seaborn_version() -> bool:
    """Whether the installed seaborn is one the patches can wrap.

    Warns, once per process, when it is not.

    Returns
    -------
    bool
        True when seaborn is at least :data:`MIN_SEABORN`, or its version
        cannot be read; False when it is older, or not importable.

    Warns
    -----
    UserWarning
        The first time an unsupported seaborn is found, naming the version
        installed, the version needed, and how to install it.
    """
    global _warned

    try:
        import seaborn
    except ImportError:
        # Nothing to patch. The hooks only run once seaborn has imported,
        # so this is a seaborn that failed partway; its own error says why.
        return False

    installed = getattr(seaborn, "__version__", "")
    if is_supported(installed):
        return True

    if not _warned:
        _warned = True
        warnings.warn(
            f"maidr: seaborn {installed} is installed, but maidr's seaborn "
            f"support needs seaborn >= {min_seaborn_version()}, so maidr has "
            f"left seaborn unpatched. seaborn charts are read only through "
            f"the matplotlib calls seaborn makes, which can miss or misread "
            f"them, so maidr will not render a chart seaborn drew. To read "
            f'them, upgrade with: pip install -U "maidr[seaborn]" '
            f'(or pip install -U "seaborn>={min_seaborn_version()}").',
            UserWarning,
            stacklevel=2,
        )
    return False


def when_seaborn_imported(hook: Callable[[Any], None]) -> Callable[[Any], None]:
    """Run ``hook`` once seaborn is imported, if that seaborn is supported.

    ``wrapt.when_imported("seaborn")`` with the version check in front, so
    an unsupported seaborn is left unpatched rather than half patched.

    Parameters
    ----------
    hook : callable
        Takes the seaborn module, as a ``wrapt`` post-import hook does.

    Returns
    -------
    callable
        ``hook`` itself, so this can be used as a decorator.
    """

    def gated(module: Any) -> None:
        if check_seaborn_version():
            hook(module)

    wrapt.when_imported("seaborn")(gated)
    return hook


def _note_figure(wrapped: Any, instance: Any, args: Any, kwargs: Any) -> Any:
    result = wrapped(*args, **kwargs)
    # A grid's ``__init__`` returns None; the grid is the instance.  A
    # plotting call that returned None would note nothing either way.
    note_drawn(instance if result is None else result)
    return result


def _note_unpatched_charts(seaborn: Any) -> None:
    """On a seaborn too old to patch, note the figures its calls draw."""
    if check_seaborn_version():
        return
    for name in _PLOTTING_CALLS:
        if callable(getattr(seaborn, name, None)):
            wrapt.wrap_function_wrapper(seaborn, name, _note_figure)
    for name in _GRIDS:
        if isinstance(getattr(seaborn, name, None), type):
            wrapt.wrap_function_wrapper(seaborn, f"{name}.__init__", _note_figure)


# Registered once, when this module is first imported -- before any patch
# module registers through `when_seaborn_imported`, so the import warning
# still comes out of this hook first.
wrapt.when_imported("seaborn")(_note_unpatched_charts)


__all__ = ["MIN_SEABORN", "check_seaborn_version", "when_seaborn_imported"]
