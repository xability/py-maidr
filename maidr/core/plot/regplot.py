from __future__ import annotations

import uuid
from typing import Optional

from matplotlib.axes import Axes
from matplotlib.collections import PolyCollection
from matplotlib.lines import Line2D
from maidr.core.plot.maidr_plot import MaidrPlot, group_name_of
from maidr.exception.extraction_error import ExtractionError
import numpy as np
from maidr.core.enum.plot_type import PlotType
from maidr.core.enum.maidr_key import MaidrKey
from maidr.util.resample_utils import resample_curve
from maidr.util.confidence_band import band_edges_at
from maidr.util.line_selector import line_selector
from maidr.util.regression_line_utils import find_regression_line
from maidr.util.svg_utils import (
    data_to_svg_coords,
    from_scaled_coords,
    settle_layout,
    to_scaled_coords,
)

#: Default maximum number of output points per smooth curve.
_DEFAULT_MAX_SMOOTH_POINTS = 30

#: The keyword a patch sets to hand over the shaded regions the call that
#: drew this curve drew, as a tuple; an empty tuple says it drew none. The
#: curve's interval is read only from these.
#:
#: Without it the layer asked every shaded region on the axes whether it
#: brackets the curve, which is right for a ``regplot`` and its own band and
#: wrong for every other curve on the axes. Measured on seaborn 0.13.2 with a
#: ``regplot`` of twelve observations: ``regplot(ci=None)``,
#: ``ax.plot(..., label="linear fit")`` and, in 18 of 80 charts,
#: ``residplot(lowess=True)`` drawn beside it were each announced with its
#: interval; a ``histplot(kde=True)`` curve took a ``lineplot``'s band, which
#: the ``lineplot`` line then lost; and of two ``regplot`` calls with bands
#: on one axes, the first region that bracketed was given to both curves, so
#: one of them carried the other's interval.
#:
#: A recorded region is also marked as taken (:data:`BAND_OWNED`), so a curve
#: registered without this keyword does not take it either.
#: Named once and imported at both ends, as ``DRAWN_POINTS`` is.
DRAWN_BANDS = "_maidr_drawn_bands"

#: Attribute :class:`SmoothPlot` sets on every region handed to it under
#: :data:`DRAWN_BANDS`: the region is the interval of a curve some call drew
#: and registered, and no other curve reads it. The ``seaborn.lineplot``
#: patch sets it on the bands that call drew, which its line reads.
BAND_OWNED = "_maidr_band_owned"


class SmoothPlot(MaidrPlot):
    """
    Extracts and represents a regression line as a smooth plot for MAIDR.

    Parameters
    ----------
    ax : Axes
        The matplotlib axes object containing the regression line.
    """

    def __init__(self, ax: Axes, **kwargs):
        """
        Initialize a SmoothPlot for a regression line.

        Parameters
        ----------
        ax : Axes
            The matplotlib axes object containing the regression line.
        """
        # The hue group this curve belongs to, when the patch could name it.
        # A `kdeplot(hue=...)` draws one curve per level and both were
        # announced identically before (#558). Opted into here rather than
        # read by `MaidrPlot`; see `GROUP_NAME` for why that is per class.
        # A string names the group now; a callable names it at render, which
        # is what a `pairplot` needs -- its legend does not exist until every
        # panel has been drawn (#561).
        # `pop` here where this read `get` before, which changes nothing:
        # nothing reads the key again, and `super().__init__` is called
        # without the keyword arguments.
        self._group_name = group_name_of(kwargs)
        super().__init__(ax, PlotType.SMOOTH)
        self._smooth_gid = None
        self._smooth_line: Optional[Line2D] = None
        self._regression_line = kwargs.get("regression_line", None)
        self._poly_gid = kwargs.get("poly_gid", None)
        self._is_polycollection = kwargs.get("is_polycollection", False)
        drawn = kwargs.get(DRAWN_BANDS)
        # None: no producer said which regions its call drew (see
        # `_band_at`). A tuple, empty or not: exactly the regions it drew.
        self._drawn_bands = None if drawn is None else tuple(drawn)
        for region in self._drawn_bands or ():
            setattr(region, BAND_OWNED, True)

    def render(self) -> dict:
        """
        Add the group's name when the curve is one of several.

        The same field, and for the same reason, as ``HistPlot``: several
        ``smooth`` layers over one axis with nothing to tell them apart leave
        a reader hearing the identical announcement twice.
        """
        schema = super().render()
        if schema.get(MaidrKey.SELECTOR) is None:
            # Nothing of this layer's own to name; see `_get_selector`.
            schema.pop(MaidrKey.SELECTOR, None)
        name = self._group_name() if callable(self._group_name) else self._group_name
        if name:
            schema[MaidrKey.NAME] = name
        return schema

    def _get_selector(self) -> Optional[list[str]]:
        """
        Return the CSS selector for highlighting the regression line or PolyCollection in the SVG output.

        A filled KDE names the fill as matplotlib drew it: a ``<path>`` in
        its group, or, for a fill with an edge colour -- seaborn's default --
        the ``<use>`` that draws the template matplotlib puts in ``<defs>``.
        It named the template, and maidr.js puts the markers it reads at each
        point's ``svg_x``/``svg_y`` beside the element named, so they went
        into ``<defs>`` and never drew: every point announced, none outlined.

        A line is named by its gid, which extraction gives it when it has
        none. Every patch that registers a ``smooth`` sets one; only a layer
        built by hand, with ``FigureManager.create_maidr``, handed over a line
        without one, and the selector it was then given, ``g[id^='maidr-']
        path``, matched every path of every maidr group in the figure:
        measured, 13 paths beside a three-point scatter and three bars (#1030).
        A fill registered without the gid of its group is declined: the line
        read for it is its boundary, which is never drawn, so its gid would
        name nothing either.

        Returns
        -------
        list of str or None
            One selector, or None to emit no selector.
        """
        if self._is_polycollection:
            gid = self._poly_gid
            if not gid:
                return None
            return [f"g[id='{gid}'] > path, g[id='{gid}'] > g > use"]
        if self._smooth_gid:
            return [line_selector(self._smooth_gid, self._smooth_line)]
        return None

    def _thin_to_even_steps(
        self, x_data: np.ndarray, y_data: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        """
        Thin the curve to points that step evenly across the plot.

        The points are navigated and auto-played one at a time at a fixed rate,
        so the sweep only tracks the drawn line while the steps look even on
        screen.  Shape-based simplification gives the opposite: it collapses a
        straight fit to its two endpoints and spends fewer steps on the flat
        stretches of a curved one than on the bends.

        Thinning happens in scale space, so a log axis paces by the distance it
        draws rather than by raw data distance — on a linear axis the two are
        the same thing and this costs nothing.

        Parameters
        ----------
        x_data, y_data : np.ndarray
            Vertices of the fitted line, in data coordinates.

        Returns
        -------
        tuple of np.ndarray
            The retained vertices, in data coordinates.
        """
        if len(x_data) <= _DEFAULT_MAX_SMOOTH_POINTS:
            # Nothing to thin, so hand the vertices straight back.  Mapping
            # them into scale space and out again would return them shifted by
            # the round trip's last bit or two, for no gain.
            return x_data, y_data

        scaled = to_scaled_coords(self.ax, x_data, y_data)
        if scaled is None:
            # The scale cannot represent this data, leaving data coordinates as
            # the only ordering to thin along.
            xy = resample_curve(
                np.column_stack([x_data, y_data]),
                target=_DEFAULT_MAX_SMOOTH_POINTS,
            )
            return xy[:, 0], xy[:, 1]

        xy = resample_curve(np.column_stack(scaled), target=_DEFAULT_MAX_SMOOTH_POINTS)
        return from_scaled_coords(self.ax, xy[:, 0], xy[:, 1])

    def fitted_line(self) -> Optional[Line2D]:
        """
        The line this layer reads.

        The line the registering patch handed over, or, when none was, the
        first labelled line with data on the axes. The second is a guess, and
        ``Maidr`` does not act on it: it asks :meth:`recorded_line` instead.

        Returns
        -------
        Line2D or None
            The fitted curve, or None when the axes holds no candidate.
        """
        if self._regression_line is not None:
            return self._regression_line
        return find_regression_line(self.ax)

    def recorded_line(self) -> Optional[Line2D]:
        """
        The line the registering patch handed over, if it handed one over.

        Every patch that registers a ``smooth`` hands over the ``Line2D`` it
        drew (``regplot``, ``residplot``, ``lmplot`` through ``regplot``,
        ``kdeplot``, ``displot``, ``histplot(kde=True)``, and ``ax.plot`` with
        a smooth keyword in its label); measured, no seaborn or matplotlib
        call reaches the :func:`find_regression_line` guess. A layer built
        without one guesses the first labelled line on the axes, which can be
        a caller's own series. ``Maidr`` leaves a line out of a ``line``
        layer only on this answer, so a guess never removes the caller's
        line: both layers are kept rather than the wrong one dropped.

        The extraction keeps the guess. Taking it out would turn the reading
        of a layer built without a line into an ``ExtractionError``, which is
        fatal to the whole figure.

        Returns
        -------
        Line2D or None
            The line handed over at registration, or None.
        """
        return self._regression_line

    def band_region(self) -> Optional[PolyCollection]:
        """
        The shaded region this layer reads as its curve's interval.

        The region :meth:`_confidence_band_at` finds, asked the same way, at
        the same thinned positions. ``Maidr`` hands it to the ``line`` layers
        on this axes as already claimed: a line the caller draws beside a
        ``regplot`` is otherwise bracketed by the regression's band and
        announced with its interval. Measured on ``sns.regplot`` of 90
        observations and ``ax.plot([-2, 2], [0, 0])`` over it: both points of
        the line carried the fit's ``yMin``/``yMax``.

        Returns
        -------
        PolyCollection or None
            The region, or None when the curve has no band or no recorded
            line (see :meth:`recorded_line`).
        """
        line = self.recorded_line()
        if line is None:
            return None
        xydata = np.asarray(line.get_xydata())
        if xydata.ndim != 2 or not len(xydata):
            return None
        x_data, y_data = self._thin_to_even_steps(xydata[:, 0], xydata[:, 1])
        return self._band_at(x_data, y_data)[2]

    def _band_at(self, x_data: np.ndarray, y_data: np.ndarray) -> tuple:
        """
        The region this curve's interval is read from, and its edges.

        A curve takes only the band its own call drew. Every patch that
        registers a ``smooth`` from seaborn hands over the shaded regions its
        call drew (:data:`DRAWN_BANDS`): ``regplot``, and ``lmplot`` through
        it, the regions added to the axes by the draw; ``residplot``,
        ``kdeplot``, ``histplot(kde=True)`` and ``displot`` none, since they
        shade no interval. Only those are asked whether they bracket the
        curve, so a band another call drew is never this curve's.

        A curve whose registration handed over nothing -- ``ax.plot`` with a
        fit's keyword in its label, or a layer built by hand -- is read as a
        plain ``line`` is: any region that brackets it, except one another
        curve or a ``seaborn.lineplot`` line recorded as its own
        (:data:`BAND_OWNED`). The ``ax.plot`` call
        draws no band, but neither does the call that draws any line whose
        band a chart shades: ``ax.plot(x, fit, label="linear fit")`` followed
        by ``ax.fill_between(x, lo, hi)`` is the usual way to draw a fit with
        its interval by hand, and was read with it. Reading no band for these
        would drop that interval, and the ``line`` layer that would otherwise
        carry it is superseded by the ``smooth``.

        Parameters
        ----------
        x_data, y_data : numpy.ndarray
            The curve at the positions it is emitted at.

        Returns
        -------
        tuple
            ``(lower, upper, region)``, or ``(None, None, None)``.
        """
        collections = list(self.ax.collections)
        if self._drawn_bands is None:
            taken = tuple(c for c in collections if getattr(c, BAND_OWNED, False))
        elif not self._drawn_bands:
            return None, None, None
        else:
            # Every region on the axes but this call's own is taken, so the
            # sweep asks exactly the regions the call drew, in draw order.
            own = set(self._drawn_bands)
            taken = tuple(c for c in collections if c not in own)
        return band_edges_at(self.ax, x_data, y_data, taken)

    def _extract_plot_data(self) -> list:
        """
        Extract XY data from the regression line for serialization, including SVG coordinates.

        Returns
        -------
        list
            A list of lists containing dictionaries with X and Y coordinates, and SVG coordinates.
        """
        regression_line = self.fitted_line()
        if regression_line is None:
            raise ExtractionError(PlotType.SMOOTH, self.ax)
        self._elements.append(regression_line)
        # As `MultiLinePlot` does for its series: a line with no gid is given
        # one, so the selector names this line alone (see `_get_selector`).
        if regression_line.get_gid() is None:
            regression_line.set_gid(f"maidr-{uuid.uuid4()}")
        self._smooth_gid = regression_line.get_gid()
        self._smooth_line = regression_line
        xydata = np.asarray(regression_line.get_xydata())
        x_data, y_data = xydata[:, 0], xydata[:, 1]

        x_data, y_data = self._thin_to_even_steps(x_data, y_data)

        settle_layout(self.ax.figure)
        x_svg, y_svg = data_to_svg_coords(self.ax, x_data, y_data)
        lower, upper = self._confidence_band_at(x_data, y_data)
        points = []
        for i, (x, y, sx, sy) in enumerate(zip(x_data, y_data, x_svg, y_svg)):
            point = {
                MaidrKey.X: float(x),
                MaidrKey.Y: float(y),
                "svg_x": float(sx),
                "svg_y": float(sy),
            }
            if lower is not None and upper is not None:
                point["yMin"] = float(lower[i])
                point["yMax"] = float(upper[i])
            points.append(point)
        return [points]

    def _confidence_band_at(self, x_data, y_data):
        """
        Read the interval ``regplot`` shades around its fit, at the given x.

        ``ci=95`` is seaborn's default, and the band is the reason a regression
        is drawn rather than a bare line: it says how much of the trend the
        data supports. It reached the schema as nothing at all -- the fitted
        line was announced alone, so a reader was told the trend without being
        told how well determined it is.

        The reading lives in :mod:`maidr.util.confidence_band`, which a plain
        line now shares (#562); every measurement behind it is recorded there.

        Parameters
        ----------
        x_data : numpy.ndarray
            The x positions the curve is emitted at.
        y_data : numpy.ndarray
            The fitted values at those positions, which a candidate region
            has to bracket to be this fit's band.

        Returns
        -------
        tuple
            Lower and upper bounds at each x, or ``(None, None)`` when the
            chart draws no band (``ci=None``).
        """
        lower, upper, _ = self._band_at(x_data, y_data)
        return lower, upper
