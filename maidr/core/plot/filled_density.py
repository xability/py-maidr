"""FilledDensityPlot -- a filled bivariate density read as its level curves."""

from __future__ import annotations

import logging
import re
from typing import Any, NamedTuple

import numpy as np
from matplotlib.axes import Axes
from matplotlib.contour import ContourSet
from matplotlib.path import Path

from maidr.core.plot.contour import ContourPlot, _polylines

_logger = logging.getLogger(__name__)

#: How far apart, as a share of a ring's extent, two vertices that are the
#: same point may be computed. A band's lower edge is its level's curve bit
#: for bit, but its upper edge is the next level's curve computed a second
#: time: measured on seaborn's default density, about a quarter of those
#: vertices differ in the last place.
_SAME_POINT = 1e-9


class DensityField(NamedTuple):
    """
    What one filled density draws, read from the grid seaborn drew it from.

    Attributes
    ----------
    curves : list of Path
        One path per level, holding that level's curves: what ``Axes.contour``
        would have drawn for the same grid and levels.
    pieces : list of list of list of ndarray
        The drawn bands. One entry per band, each a list of the separate
        regions the band is made of, each region a list of rings: its outer
        edge first, then the holes in it. Joined in that order they are the
        vertices of the band's drawn path.
    """

    curves: list
    pieces: list


def read_field(
    contour_set: ContourSet, args: tuple, kwargs: dict
) -> DensityField | None:
    """
    Read a filled contour set's level curves from the grid it was drawn from.

    A filled contour draws the bands between levels, so its drawn paths are
    not level curves: each runs along two of them
    (``tests/core/plot/test_unread_families.py``). The grid the bands were
    cut from does hold the curves. seaborn hands ``(x, y, density,
    levels=...)`` to ``Axes.contourf``, and matplotlib cuts both a
    ``contour`` and a ``contourf`` from such a grid with ``contourpy``, so the
    same generator, asked for ``lines(level)``, gives what ``Axes.contour``
    draws for that grid. Measured on seaborn 0.13.2 with matplotlib 3.11.2:
    the paths are equal vertex for vertex and code for code to the unfilled
    ``kdeplot`` of the same data.

    ``contourpy`` is a dependency of matplotlib (3.6 and later), and the set
    being read was cut by it, so it is importable whenever there is a set to
    read. Its ``contour_generator``, ``lines`` and ``filled`` are public; no
    private matplotlib attribute is read.

    Nothing is taken on trust. The bands are cut again from the captured grid
    and held against ``ContourSet.get_paths()``; a set whose drawn bands are
    not those -- another grid, a transform, ``extend=``, a log norm -- is not
    read.

    Parameters
    ----------
    contour_set : ContourSet
        The filled set ``Axes.contourf`` returned.
    args : tuple
        The positional arguments of that call: ``(x, y, z)``.
    kwargs : dict
        Its keyword arguments, ``levels`` among them.

    Returns
    -------
    DensityField or None
        The curves and the drawn bands, or ``None`` when the captured call
        does not account for what was drawn.
    """
    if len(args) != 3 or "levels" not in kwargs or "transform" in kwargs:
        return None
    try:
        return _trace(contour_set, args[0], args[1], args[2], kwargs)
    except Exception:
        # A grid or a keyword this was not measured on. Declining costs one
        # layer; an exception escaping a patch would cost the caller's plot.
        _logger.debug("maidr: could not trace a filled density", exc_info=True)
        return None


def _trace(
    contour_set: ContourSet, x: Any, y: Any, z: Any, kwargs: dict
) -> DensityField | None:
    """
    Cut the curves and the bands of one grid as matplotlib cuts them.

    Parameters
    ----------
    contour_set : ContourSet
        The drawn set, for its levels and its paths.
    x, y, z : array-like
        The grid: the two supports and the density over them.
    kwargs : dict
        The keyword arguments ``contourf`` was given.

    Returns
    -------
    DensityField or None
        ``None`` when the bands cut here are not the bands drawn.
    """
    # Not a declared dependency of maidr: matplotlib (3.6 and later) requires
    # it, and the set being read was cut by it. Were it missing all the same,
    # the ImportError is caught by `read_field` and the set is left unread --
    # the figure falls back as it did before filled densities were read.
    import contourpy
    import matplotlib as mpl

    levels = np.asarray(kwargs["levels"], dtype=float)
    drawn = contour_set.get_paths()
    if (
        levels.ndim != 1
        or not np.array_equal(levels, np.asarray(contour_set.levels, dtype=float))
        or len(drawn) != len(levels) - 1
    ):
        return None

    # The settings `QuadContourSet` gives its own generator.
    algorithm = kwargs.get("algorithm") or mpl.rcParams["contour.algorithm"]
    corner_mask = kwargs.get("corner_mask")
    if corner_mask is None:
        corner_mask = algorithm != "mpl2005" and mpl.rcParams["contour.corner_mask"]
    field = np.ma.masked_invalid(np.ma.asarray(z, dtype=float))
    generator = contourpy.contour_generator(
        np.asarray(x, dtype=float),
        np.asarray(y, dtype=float),
        field,
        name=algorithm,
        corner_mask=corner_mask,
        line_type=contourpy.LineType.SeparateCode,
        fill_type=contourpy.FillType.OuterCode,
        chunk_size=kwargs.get("nchunk", 0),
    )

    # matplotlib lowers the first band's floor when it is the field's own
    # minimum, so that the lowest values are filled too
    # (`ContourSet._get_lowers_and_uppers`, with this same `==`). Should it
    # stop, the first band cut here is no longer the one drawn and the set is
    # declined below; `test_a_floor_at_the_field_s_minimum_is_cut_as_drawn`
    # (`tests/core/plot/test_filled_bivariate_kde.py`) fails then.
    lowers = levels[:-1].copy()
    if field.min() == lowers[0]:
        lowers[0] -= 1

    pieces = []
    for lower, upper, band in zip(lowers, levels[1:], drawn):
        vertices, codes = generator.filled(lower, upper)
        joined = np.concatenate(vertices) if len(vertices) else np.empty((0, 2))
        if not np.array_equal(joined, np.asarray(band.vertices, dtype=float)):
            return None
        pieces.append([_rings(v, c) for v, c in zip(vertices, codes)])

    curves = []
    for level in levels:
        vertices, codes = generator.lines(level)
        if len(vertices):
            curves.append(Path(np.concatenate(vertices), np.concatenate(codes)))
        else:
            curves.append(Path(np.empty((0, 2))))
    return DensityField(curves, pieces)


def _rings(vertices: np.ndarray, codes: np.ndarray) -> list[np.ndarray]:
    """
    Split one region of a band into its rings.

    Parameters
    ----------
    vertices : ndarray
        The region's vertices: its outer edge, then each hole.
    codes : ndarray
        Their path codes; a ``MOVETO`` starts each ring.

    Returns
    -------
    list of ndarray
        One ``(n, 2)`` array per ring, the outer edge first.
    """
    starts = np.flatnonzero(np.asarray(codes) == Path.MOVETO)
    return np.split(np.asarray(vertices, dtype=float), starts[1:])


class FilledDensityPlot(ContourPlot):
    """
    A filled bivariate density: one curve per level, as the unfilled one reads.

    ``seaborn.kdeplot(x=, y=, fill=True)`` draws the density's bands with
    ``Axes.contourf``. The bands are not read: a band's outline runs along two
    level curves, which is why ``ax.contourf`` stays unread. What is read is
    the level curves of the grid seaborn drew the bands from
    (:func:`read_field`), so the layer's levels and curves are those of the
    same call with ``fill=False``.

    The drawn bands are used for the highlight only. Band ``i`` is drawn
    between level ``i`` and level ``i + 1``, so level ``i``'s curve is the
    outer edge of band ``i``. A band is one ``<path>`` holding every separate
    region of it, each with its holes. maidr.js (4.18.1, the bundled one)
    places a series' points on the element its selector names by fitting the
    extent of the points to the extent of the element, then moving each to
    the nearest edge; a selector several series name must match an element
    with one subpath per series. Both were read in the bundle and measured
    in Chromium. So:

    - A curve names the region of its band whose outer edge it is. The
      region's extent is the curve's, and the points sit on its outer edge.
      :meth:`finish_svg` writes a band of several regions as one ``<path>``
      per region, which draws the same shapes, so that an island of a level
      has an element of its own.
    - The top level has no band above it when seaborn's levels stop short of
      the density's maximum (``levels=[0.2, 0.5, 0.8]``). Its curve is drawn
      as the inner edge of the last band, so it names that band's region
      together with the curve of the level below, and maidr.js gives each
      the subpath that is its own.
    - A curve that is not such an edge -- one cut off by the grid's border
      with others, or around a dip -- gets no selector, and is read without a
      highlight. So is every curve on an axis that is not linear, where the
      fit would not put a point where it is drawn.

    Parameters
    ----------
    ax : Axes
        The axes the density was drawn on.
    contour_set : ContourSet
        The filled set the call drew.
    field : DensityField
        Its level curves and its drawn bands, from :func:`read_field`.
    **kwargs : dict
        Ignored; accepted as :class:`ContourPlot` accepts them.
    """

    def __init__(
        self, ax: Axes, contour_set: ContourSet, field: DensityField, **kwargs: Any
    ) -> None:
        self._field = field
        #: The regions :meth:`finish_svg` gives an id, as ``(band, region)``.
        self._named: set[tuple[int, int]] = set()
        super().__init__(ax, contour_set, **kwargs)

    def _level_paths(self) -> list[Path]:
        """
        The level curves of the grid the bands were drawn from.

        Returns
        -------
        list of Path
            One path per level, in the order of ``ContourSet.levels``.
        """
        return self._field.curves

    def _get_selector(self) -> list[str]:
        """
        Return one selector per emitted series, naming a region of a band.

        Returns
        -------
        list of str
            The ``<path>`` :meth:`finish_svg` writes for the region whose edge
            the series' curve is, or ``""`` for a series with no such region.
            An empty list when no series has one.
        """
        self._named = set()
        gid = self._contour_set.get_gid()
        if gid is None or not self._on_linear_axes():
            return []

        # The curve behind each series, as `_extract_plot_data` emitted them.
        series = [
            (level, curve)
            for level in sorted(set(self._series_levels))
            for curve in _polylines(self._field.curves[level])
        ]
        if [level for level, _ in series] != self._series_levels:
            return []

        pieces = self._field.pieces
        homes: list[tuple[int, int] | None] = [None] * len(series)
        claimed: dict[tuple[int, int], list[int]] = {}
        for index, (level, curve) in enumerate(series):
            if level < len(pieces):
                region = _region_edged_by(curve, pieces[level])
                if region is not None:
                    claimed.setdefault((level, region), []).append(index)
        # Two curves on one region's edge cannot both span it.
        for home, indices in claimed.items():
            if len(indices) == 1:
                homes[indices[0]] = home

        self._name_top_level(series, homes)

        self._named = {home for home in homes if home is not None}
        if not self._named:
            return []
        return [
            "" if home is None else f"path[id='{_region_id(gid, *home)}']"
            for home in homes
        ]

    def _name_top_level(self, series: list, homes: list) -> None:
        """
        Give the curves of a top level with no band above it the last band.

        Such a curve is a hole of a region of the last band. The region's
        ``<path>`` is then named by the curve of the level below, which is
        its outer edge, and by the curves that are its holes; maidr.js pairs
        the series naming one element with its subpaths in order, so the
        region is shared only when it has exactly those rings in that order.

        Parameters
        ----------
        series : list of tuple
            ``(level, curve)`` per emitted series, in emission order.
        homes : list
            The region each series names so far; filled in here.
        """
        pieces = self._field.pieces
        top = len(pieces)
        if not top:
            return
        on_top = [index for index, (level, _) in enumerate(series) if level == top]
        for region, rings in enumerate(pieces[top - 1]):
            holes = rings[1:]
            if not holes or (top - 1, region) not in homes:
                continue
            start = next(
                (
                    position
                    for position, index in enumerate(on_top)
                    if _same_ring(series[index][1], holes[0])
                ),
                None,
            )
            if start is None:
                continue
            run = on_top[start : start + len(holes)]
            if len(run) == len(holes) and all(
                _same_ring(series[index][1], hole) for index, hole in zip(run, holes)
            ):
                for index in run:
                    homes[index] = (top - 1, region)

    def _on_linear_axes(self) -> bool:
        """
        Whether both axes are linear, which the highlight's placement needs.

        Returns
        -------
        bool
            ``False`` on a log or other scaled axis.
        """
        return self.ax.get_xscale() == "linear" and self.ax.get_yscale() == "linear"

    def finish_svg(self, tree: Any) -> None:
        """
        Give each named region of a band a ``<path>`` and an id of its own.

        matplotlib writes a band as one ``<path>`` whose subpaths are the
        rings of all its regions, region by region. A band with one region
        keeps its element and gains an id. A band with several is written as
        one ``<path>`` per region, each a copy of the band's with that
        region's subpaths: the regions do not overlap, so the same shapes
        are filled the same way. A band no selector names, and a group that
        is not written as one plain ``<path>`` per band with a subpath per
        ring, are left as matplotlib wrote them; the selectors then name
        nothing and the curves are read without a highlight.

        Parameters
        ----------
        tree : lxml.etree._Element
            The rendered SVG, modified in place.
        """
        # The selectors decide which regions are named.
        _ = self.schema
        gid = self._contour_set.get_gid()
        if gid is None or not self._named:
            return
        groups = tree.xpath("//*[local-name()='g'][@id=$gid]", gid=str(gid))
        if len(groups) != 1:
            return
        group = groups[0]
        drawn = [
            child
            for child in group
            if isinstance(child.tag, str) and child.tag.rpartition("}")[2] == "path"
        ]
        pieces = self._field.pieces
        if len(drawn) != len(pieces):
            return

        for band in sorted({band for band, _ in self._named}):
            element = drawn[band]
            subpaths = re.findall(r"M[^M]*", element.get("d", ""))
            counts = [len(rings) for rings in pieces[band]]
            if len(subpaths) != sum(counts):
                continue
            if len(counts) == 1:
                element.set("id", _region_id(gid, band, 0))
                continue
            start = 0
            for region, count in enumerate(counts):
                piece = group.makeelement(element.tag, dict(element.attrib))
                piece.set("d", "".join(subpaths[start : start + count]).strip())
                piece.set("id", _region_id(gid, band, region))
                piece.tail = element.tail
                element.addprevious(piece)
                start += count
            group.remove(element)


def _region_id(gid: Any, band: int, region: int) -> str:
    """
    The id of the ``<path>`` one region of a band is written as.

    Parameters
    ----------
    gid : Any
        The contour set's gid.
    band : int
        The band's index.
    region : int
        The region's index within the band.

    Returns
    -------
    str
        The id.
    """
    return f"{gid}-band-{band}-{region}"


def _region_edged_by(curve: np.ndarray, regions: list) -> int | None:
    """
    The region of a band whose outer edge a curve runs along and spans.

    Parameters
    ----------
    curve : ndarray
        One curve of the band's lower level, ``(n, 2)``.
    regions : list of list of ndarray
        The band's regions, each a list of rings with the outer edge first.

    Returns
    -------
    int or None
        The region's index, or ``None`` when no region's outer edge holds
        every point of the curve and has the curve's extent, or when more
        than one does.
    """
    points = set(map(tuple, curve.tolist()))
    low, high = curve.min(axis=0), curve.max(axis=0)
    found = None
    for index, rings in enumerate(regions):
        outer = rings[0]
        # Within `_SAME_POINT`, not `==`: where a curve ends on the grid's
        # border, its end and the border are the same place computed two
        # ways. Measured with numpy 2.0.2 and scipy 1.13.1, one such end sat
        # one unit in the last place inside the border the region runs along.
        reach = _SAME_POINT * float(np.ptp(outer, axis=0).max())
        if not (
            np.allclose(outer.min(axis=0), low, rtol=0, atol=reach)
            and np.allclose(outer.max(axis=0), high, rtol=0, atol=reach)
        ):
            continue
        if points <= set(map(tuple, outer.tolist())):
            if found is not None:
                return None
            found = index
    return found


def _same_ring(curve: np.ndarray, ring: np.ndarray) -> bool:
    """
    Whether a closed curve and a ring of a band are the same points.

    Compared as sets within :data:`_SAME_POINT`, as the two may start at
    different vertices and run in opposite directions.

    Parameters
    ----------
    curve : ndarray
        A level's curve, ``(n, 2)``, closed by repeating its first point.
    ring : ndarray
        A ring of a band, ``(m, 2)``, closed the same way.

    Returns
    -------
    bool
        Whether each has a vertex at every vertex of the other.
    """
    if len(curve) != len(ring) or len(curve) < 3:
        return False
    if not np.array_equal(curve[0], curve[-1]):
        return False
    reach = _SAME_POINT * float(np.ptp(ring, axis=0).max())
    gaps = np.abs(curve[:, None, :] - ring[None, :, :]).max(axis=2)
    return bool(gaps.min(axis=1).max() <= reach and gaps.min(axis=0).max() <= reach)
