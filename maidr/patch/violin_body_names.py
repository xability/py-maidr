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
cannot be paired with the groups; the layer then names them as before. A
violin with a hue and no category (``sns.violinplot(df, y="y", hue="h")``) is
named by its hue level, as its box is.

:func:`drawn_bodies` leaves out a body with no extent along the value axis.
seaborn draws one for a group whose observations are all equal but whose
variance comes out a few units in the last place above zero (constant 5.0 on
a linear axis, 7.0 on a log axis): the KDE fits, and the body is a polygon
about 4e-15 tall at the value, drawn as a flat line. An exactly constant
group (1.0, 2.0) gets the flat line itself and no body. Read as a body, it
was a violin whose every point had the same value, and the group, having no
variance, was not one of the groups the bodies are paired with, so the
pairing failed and the layer fell back to ``Group 1``, ``Group 2``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Sequence

import numpy as np
from matplotlib.axes import Axes
from matplotlib.collections import PolyCollection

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


def _is_flat(body: Any, along_y: bool) -> bool:
    """
    Whether a body spans no more than float rounding along the value axis.

    Parameters
    ----------
    body : PolyCollection
        One density body.
    along_y : bool
        True for a vertical violin, whose values lie along y.

    Returns
    -------
    bool
        True when the body's finite vertices lie within 64 units in the last
        place of their magnitude. The flat bodies measured span 4.
    """
    paths = body.get_paths()
    if not paths:
        return False
    values = np.asarray(paths[0].vertices, dtype=float)[:, 1 if along_y else 0]
    values = values[np.isfinite(values)]
    if not len(values):
        return False
    return bool(np.ptp(values) <= 64 * np.spacing(np.abs(values).max()))


def drawn_bodies(collections: Sequence[Any], orientation: str) -> list[Any]:
    """
    The collections a violin call drew, less its flat density bodies.

    Parameters
    ----------
    collections : sequence
        The collections the call added to the panel, in draw order.
    orientation : str
        ``"vert"`` or ``"horz"``.

    Returns
    -------
    list
        ``collections`` in the same order, without each ``PolyCollection``
        that :func:`_is_flat` holds to be a line.
    """
    along_y = orientation != "horz"
    return [
        collection
        for collection in collections
        if not (
            isinstance(collection, PolyCollection) and _is_flat(collection, along_y)
        )
    ]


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
        Also ``None`` for a single violin with no category or hue, which
        this does not name. With a hue and no category there is no category
        tick to check, and the bodies are paired with the hue levels in
        draw order.
    """
    violins = _violins(panel, plotter)
    if not violins or any(v.name is None for v in violins):
        return None
    hue_only = all(v.category is None for v in violins)
    if not hue_only and any(v.category is None for v in violins):
        return None

    drawn = [violin for violin in violins if _drawn_as_a_body(violin.values)]
    if len(drawn) != len(bodies):
        return None

    along_y = getattr(plotter, "orient", "x") != "y"
    ticks = LineExtractorMixin._category_tick_labels(ax, "x" if along_y else "y")
    if ticks and not hue_only:
        for body, violin in zip(bodies, drawn):
            centre = _centre(body, along_y)
            if centre is None:
                return None
            at = LineExtractorMixin._named_coordinate(centre, ticks)
            if at != violin.category:
                return None

    return [str(violin.name) for violin in drawn]
