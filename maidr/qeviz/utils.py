from __future__ import annotations

import sys
from typing import Any


def is_qeviz_plot(obj: Any) -> bool:
    """
    Whether ``obj`` is a qeviz plot, without importing qeviz.

    A ``QEPlot`` cannot exist unless the package is loaded, so
    ``sys.modules`` settles the negative case for free -- the same probe
    :func:`maidr.bokeh.utils.is_bokeh_model` uses, and for the same reason.

    Parameters
    ----------
    obj : Any
        The object to check.

    Returns
    -------
    bool
        True for a ``qeviz.QEPlot``, which ``qeviz.plot``, ``qeviz.from_ena``
        and every method chained onto them return.
    """
    plot_class = getattr(sys.modules.get("qeviz"), "QEPlot", None)
    return isinstance(plot_class, type) and isinstance(obj, plot_class)
