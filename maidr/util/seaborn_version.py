"""Which seaborn maidr's seaborn support can read, and a warning at a render.

seaborn is the ``maidr[seaborn]`` extra, so pip enforces its floor only for
someone who asked for that extra, and an older seaborn installed for
something else is left in place.  maidr then leaves it unpatched
(``maidr/patch/_seaborn_version.py``) and warns once, at the import.  That
warning comes out of ``import seaborn`` or ``import maidr``, often in a
notebook's first cell, long before a chart is shown -- and what it warns
about, a seaborn chart read only through the matplotlib calls seaborn made,
is not noticed by looking at the chart.  :func:`warn_if_seaborn_unpatched`
says it again where the chart is rendered.

A leaf module: it imports nothing from maidr's model or patches, so both the
patches and ``maidr.core.maidr`` can import it.
"""

from __future__ import annotations

import sys

from maidr.util.caller_warning import warn_at_caller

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


def needed() -> str:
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


def warn_if_seaborn_unpatched() -> None:
    """Warn, at the caller's line, that a seaborn chart may be read partly.

    Called once per render.  The warning names the caller's own line, so
    Python shows it once for each line that renders -- each notebook cell,
    each call site of a script -- rather than once for the process.
    """
    version = unpatched_seaborn()
    if version is None:
        return
    warn_at_caller(
        f"maidr: seaborn {version} is older than {needed()}, which maidr's "
        f"seaborn support needs, so maidr left seaborn unpatched. If this "
        f"chart was drawn with seaborn, it is read only through the "
        f"matplotlib calls seaborn made, which can miss or misread it. To "
        f'read it fully, upgrade with: pip install -U "maidr[seaborn]".',
        through=("matplotlib",),
    )


__all__ = [
    "MIN_SEABORN",
    "is_supported",
    "needed",
    "parse",
    "unpatched_seaborn",
    "warn_if_seaborn_unpatched",
]
