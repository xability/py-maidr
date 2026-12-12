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
keep working for them.  So an unsupported seaborn is not an error.  maidr
warns once, naming the version installed, the version needed and the
install that fixes it, and applies none of its seaborn patches -- a seaborn
chart then reads only through the matplotlib calls seaborn makes, as it
would with no maidr seaborn support at all.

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

#: The release that introduced the internals the patches wrap.
MIN_SEABORN = (0, 13)

#: Whether the warning has been given in this process.  One warning per
#: process, not one per patch module: a dozen identical warnings out of a
#: single ``import seaborn`` would bury the one sentence that matters.
_warned = False


def _parse(version: str) -> tuple[int, ...]:
    """Return the leading numeric components of a version string.

    Deliberately tolerant: a version this cannot read is let through rather
    than guessed at, so it never costs a working install its patches.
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
    parsed = _parse(installed)
    if not parsed or parsed >= MIN_SEABORN:
        return True

    if not _warned:
        _warned = True
        needed = ".".join(str(part) for part in MIN_SEABORN)
        warnings.warn(
            f"maidr: seaborn {installed} is installed, but maidr's seaborn "
            f"support needs seaborn >= {needed}, so maidr has left seaborn "
            f"unpatched. seaborn charts are read only through the matplotlib "
            f"calls seaborn makes, which can miss or misread them. To read "
            f'them fully, upgrade with: pip install -U "maidr[seaborn]" '
            f'(or pip install -U "seaborn>={needed}").',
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


__all__ = ["MIN_SEABORN", "check_seaborn_version", "when_seaborn_imported"]
