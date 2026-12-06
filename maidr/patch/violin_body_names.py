"""Name the density bodies ``seaborn.violinplot`` draws after their groups.

The ``violin_kde`` layer used to name its violins from the category axis
alone: one tick label per body when the counts agreed, ``Group 1``,
``Group 2``, ... when they did not. seaborn draws no body for a group without
variance (a flat line instead), and draws one body per hue level at each
category, so the counts disagreed whenever either happened. Measured on
seaborn 0.13.2, three categories ``a``, ``c``, ``b`` with ``b`` constant::

    violin_box  a, c, b
    violin_kde  Group 1, Group 2

and, with ``hue="h"``, ``a_u`` ... ``b_v`` against ``Group 1`` ... ``Group 6``.

:func:`body_names` names each body after the group seaborn drew it for, as
the ``violin_box`` layer names its boxes, and returns ``None`` when the bodies
cannot be paired with the groups; the layer then names them as before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

import numpy as np
from matplotlib.axes import Axes

from maidr.patch.violin_observations import _violins
from maidr.util.mixin import LineExtractorMixin

if TYPE_CHECKING:
    import pandas as pd


def _drawn_as_a_body(values: np.ndarray) -> bool:
    """
    Whether seaborn draws a density body for these observations.

    seaborn fits a Gaussian KDE per group and, when the fit has no density
    (fewer than two observations, or no variance), draws a flat line at the
    group's mean instead of a body. Measured on seaborn 0.13.2 with
    ``[1.0] * 20``, ``[5.0]`` and ``[]``.

    Parameters
    ----------
    values : numpy.ndarray
        The group's finite observations.

    Returns
    -------
    bool
        True when the group has at least two distinct values.
    """
    return len(values) >= 2 and bool(np.ptp(values) > 0)


def _centre(body: Any, along_y: bool) -> float | None:
    """
    The middle of a body's extent across the category axis.

    Parameters
    ----------
    body : PolyCollection
        One density body.
    along_y : bool
        True for a vertical violin, whose categories lie along x.

    Returns
    -------
    float or None
        ``None`` when the body has no finite vertex.
    """
    vertices = np.asarray(body.get_paths()[0].vertices, dtype=float)
    across = vertices[:, 0 if along_y else 1]
    across = across[np.isfinite(across)]
    if not len(across):
        return None
    return float((across.min() + across.max()) / 2)


def body_names(
    ax: Axes,
    panel: pd.DataFrame,
    plotter: Any,
    bodies: Sequence[Any],
) -> list[str] | None:
    """
    The name of each density body one panel's violin call drew.

    The groups come from seaborn's frame in the order seaborn drew them
    (``violin_observations._violins``, named as the ``violin_box`` layer
    names its boxes). A group with no variance is dropped, because seaborn
    drew no body for it, and the rest are paired with the bodies in draw
    order. The pairing is then checked against the chart: where the category
    axis names its ticks, each body must sit at its group's category.

    Parameters
    ----------
    ax : Axes
        The panel the violins were drawn on.
    panel : pandas.DataFrame
        The panel's rows of ``plotter.plot_data``.
    plotter : Any
        The ``_CategoricalPlotter`` that drew them.
    bodies : sequence of PolyCollection
        The bodies this call drew on ``ax``, in draw order.

    Returns
    -------
    list of str or None
        One name per body, or ``None`` when the groups do not account for
        the bodies one for one or a body sits at another category's tick.
        Also ``None`` for a violin with no category (one distribution, or
        one per hue level only), which this does not name.
    """
    violins = _violins(panel, plotter)
    if not violins or any(v.category is None or v.name is None for v in violins):
        return None

    drawn = [violin for violin in violins if _drawn_as_a_body(violin.values)]
    if len(drawn) != len(bodies):
        return None

    along_y = getattr(plotter, "orient", "x") != "y"
    ticks = LineExtractorMixin._category_tick_labels(ax, "x" if along_y else "y")
    if ticks:
        for body, violin in zip(bodies, drawn):
            centre = _centre(body, along_y)
            if centre is None:
                return None
            at = LineExtractorMixin._named_coordinate(centre, ticks)
            if at != violin.category:
                return None

    return [str(violin.name) for violin in drawn]
