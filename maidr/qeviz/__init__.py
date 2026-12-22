"""qeviz support: ``maidr.show(p)`` for an epistemic network analysis plot.

qeviz (the ``qe-viz`` package) draws the plots of qe-ena, the Python
implementation of Epistemic Network Analysis. ``QevizMaidr`` is resolved on
first use rather than here, since :mod:`maidr.api` imports this package's
probe for every figure it is handed.
"""

from __future__ import annotations

from typing import Any

from maidr.qeviz.utils import is_qeviz_plot

__all__ = ["QevizMaidr", "is_qeviz_plot"]


def __getattr__(name: str) -> Any:
    """
    Import :class:`QevizMaidr` on first use, so ``maidr.qeviz`` stays light.

    Parameters
    ----------
    name : str
        The attribute asked for.

    Returns
    -------
    Any
        The ``QevizMaidr`` class.

    Raises
    ------
    AttributeError
        For any other name.
    """
    if name == "QevizMaidr":
        from maidr.qeviz.qeviz_maidr import QevizMaidr

        return QevizMaidr
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
