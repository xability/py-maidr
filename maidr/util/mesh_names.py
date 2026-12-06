"""
Name the layers of a hue-split bivariate distribution from the legend.

The meshes of a bivariate ``histplot(hue=...)`` (:func:`mesh_names`) and the
contour sets of a bivariate ``kdeplot(hue=...)`` (:func:`contour_set_names`).
Both are drawn in a color ramp seaborn builds from the level's color, which
is what :func:`_swatch_colors` matches.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable

import numpy as np
from matplotlib.axes import Axes
from matplotlib.colors import ListedColormap

from maidr.core.plot.scatterplot import _handle_color, _rgba
from maidr.util.legend_names import legend_of, names_for_panel

#: How far apart two ramps may be, per channel, and still be the same ramp.
#: A swatch's color is rounded to six decimals before its ramp is rebuilt, so
#: the two differ by rounding alone; 1e-3 is under half of one 8-bit step, so
#: two ramps this close are drawn in the same colors.
_RAMP_TOLERANCE = 1e-3


def mesh_names(ax: Axes | None, meshes: list, faceted: bool = False) -> list:
    """
    Name each mesh of a bivariate ``histplot(hue=...)`` from the legend.

    seaborn draws one ``QuadMesh`` per hue level and one legend swatch per
    level. Measured on seaborn 0.13.2 for two levels::

        swatch  (0.122, 0.467, 0.706, 1.0)  'u'
        swatch  (1.0, 0.498, 0.055, 1.0)    'v'
        mesh    ListedColormap of 256 colors, light blue to dark blue
        mesh    ListedColormap of 256 colors, light orange to dark orange

    A mesh has no single color to compare with a swatch, and the swatch's
    color is not one of the 256: seaborn builds the ramp from the swatch
    color's hue and saturation and discards its lightness. So the comparison
    is made the other way round -- the ramp seaborn builds from each swatch is
    rebuilt and compared with the colormap each mesh carries -- and a mesh is
    given the color of the one swatch whose ramp it carries. From there the
    match is :func:`~maidr.util.legend_names.names_for_panel`, which every
    other hue-split layer uses, with its declines unchanged.

    Not by position: the legend lists the levels and the meshes are in draw
    order, and nothing ties the two orders together.

    A mesh is left unnamed, rather than named by a guess, when

    - there is no legend (``legend=False``);
    - its colormap is not a ramp any swatch gives, or is the ramp two
      swatches give (two levels whose colors differ in lightness alone are
      drawn in one ramp, and the drawing does not tell them apart either);
    - seaborn's ramp cannot be rebuilt (:func:`_seaborn_ramp`);
    - it is the only mesh on a chart of one panel.

    Parameters
    ----------
    ax : Axes or None
        The axes drawn on, for its legend.
    meshes : list
        The meshes one call drew on it, in draw order.
    faceted : bool
        Whether this panel is one of several, which lets a panel holding one
        mesh still be named.

    Returns
    -------
    list
        One name per mesh, or ``None``.
    """
    if ax is None:
        return [None] * len(meshes)
    return names_for_panel(ax, _swatch_colors(ax, meshes), faceted)


def contour_set_names(ax: Axes | None, sets: list, faceted: bool = False) -> list:
    """
    Name each contour set of a bivariate ``kdeplot(hue=...)`` from the legend.

    seaborn draws one contour set per hue level. Measured on seaborn 0.13.2
    for two levels, the color a set carries depends on ``fill``::

        swatch            (0.122, 0.467, 0.706, 1.0)  'u'
        fill=False  set   every level's curve in that one color
                          (seaborn passes ``colors=[color]``)
        fill=True   set   a ListedColormap of 256 colors, light to dark blue
                          (seaborn passes ``cmap=_cmap_from_color(color)``)

    So an unfilled set is matched as a KDE curve is, by the one color its
    curves are drawn in, and a filled one as a bivariate histogram's mesh is,
    by the ramp seaborn builds from each swatch (:func:`_swatch_colors`,
    unchanged). Either way the set is given a swatch's color and the match
    from there is :func:`~maidr.util.legend_names.names_for_panel`, with its
    declines.

    Not by position. Measured, the legend lists these levels in the order
    the sets are drawn -- unlike the univariate curves, whose legend runs the
    other way -- but seaborn skips a level whose density it cannot estimate
    and still lists it: three levels, the first of one point, give two sets
    and three swatches, and pairing them off names both sets wrongly.

    A set is left unnamed when

    - there is no legend (``legend=False``);
    - no swatch claims it, or two do: an unfilled set drawn in several
      colors, a ramp no swatch gives or two swatches give;
    - it is the only set on a chart of one panel.

    Parameters
    ----------
    ax : Axes or None
        The axes drawn on, for its legend.
    sets : list
        The contour sets one call drew on it, in draw order.
    faceted : bool
        Whether this panel is one of several, which lets a panel holding one
        set still be named.

    Returns
    -------
    list
        One name per set, or ``None``.
    """
    if ax is None:
        return [None] * len(sets)
    ramps = iter(_swatch_colors(ax, [drawn for drawn in sets if drawn.filled]))
    colors = [next(ramps) if drawn.filled else _line_color(drawn) for drawn in sets]
    return names_for_panel(ax, colors, faceted)


def _line_color(contour_set: Any) -> tuple | None:
    """
    The one color an unfilled contour set draws its curves in, if it has one.

    Parameters
    ----------
    contour_set : ContourSet
        An unfilled set.

    Returns
    -------
    tuple or None
        The rounded RGBA, or ``None`` when the levels are drawn in several
        colors -- ``ax.contour`` with a colormap -- or in none.
    """
    try:
        colors = {_rgba(row) for row in contour_set.get_edgecolor()}
    except (TypeError, ValueError):
        return None
    return colors.pop() if len(colors) == 1 else None


def _swatch_colors(ax: Axes, meshes: list) -> list:
    """
    The legend swatch color each mesh's colormap was built from.

    Parameters
    ----------
    ax : Axes
        The axes drawn on, for its legend.
    meshes : list
        The meshes, in draw order.

    Returns
    -------
    list
        One rounded RGBA per mesh, or ``None`` where no single swatch gives
        the mesh's colormap.
    """
    unknown: list = [None] * len(meshes)
    legend = legend_of(ax)
    ramp_of = _seaborn_ramp()
    if legend is None or ramp_of is None:
        return unknown

    ramps: dict[tuple, np.ndarray] = {}
    for handle in legend.legend_handles:
        color = _handle_color(handle)
        if color is None or color in ramps:
            continue
        ramp = _colors_of(ramp_of(color))
        if ramp is not None:
            ramps[color] = ramp

    colors: list = []
    for mesh in meshes:
        drawn = _colors_of(getattr(mesh, "get_cmap", lambda: None)())
        claimed = [
            color
            for color, ramp in ramps.items()
            if drawn is not None
            and ramp.shape == drawn.shape
            and np.allclose(ramp, drawn, atol=_RAMP_TOLERANCE, rtol=0)
        ]
        colors.append(claimed[0] if len(claimed) == 1 else None)
    return colors


def _colors_of(cmap: Any) -> np.ndarray | None:
    """
    The RGB rows of a listed colormap.

    Parameters
    ----------
    cmap : Any
        A colormap, or anything else.

    Returns
    -------
    numpy.ndarray or None
        An ``(N, 3)`` array, or ``None`` when ``cmap`` is not a
        ``ListedColormap`` of colors -- a ramp seaborn builds always is.
    """
    if not isinstance(cmap, ListedColormap):
        return None
    try:
        colors = np.asarray(cmap.colors, dtype=float)
    except (TypeError, ValueError):
        return None
    if colors.ndim != 2 or colors.shape[1] < 3:
        return None
    return colors[:, :3]


def _seaborn_ramp() -> Callable[[Any], Any] | None:
    """
    The function seaborn builds a hue level's colormap with.

    ``_DistributionPlotter._cmap_from_color`` is private, and seaborn offers
    no public function that returns the same ramp. It is reached by module
    path, as ``maidr/patch/histogram.py`` reaches the same class to wrap its
    plotting methods, and called without a plotter because it reads nothing
    from one. If seaborn moves it, or makes it read the plotter, this returns
    a function that answers ``None`` or ``None`` itself, no ramp matches and
    the meshes go unnamed rather than misnamed.

    Which seaborn versions this was checked against, and how:

    - **run** on 0.13.2 alone, which is what the tests install;
    - **read, not run**, in the published wheels of 0.11.0, 0.12.2 and
      0.13.0 (the floor ``pyproject.toml`` declares): the method is defined
      on the class in each, and its body in 0.11.0 and 0.13.0 is the one
      0.13.2 has, line for line, reading nothing from ``self``. The 0.10.1
      wheel has no ``_DistributionPlotter``.

    Nothing later than 0.13.2 was looked at.

    Returns
    -------
    callable or None
        Takes a color, returns the colormap or ``None``.
    """
    try:
        module = importlib.import_module("seaborn.distributions")
        build = module._DistributionPlotter._cmap_from_color
    except (ImportError, AttributeError):
        return None

    def ramp(color: Any) -> Any:
        try:
            return build(None, color)
        except Exception:
            # Whatever went wrong, the ramp cannot be said.
            return None

    return ramp
