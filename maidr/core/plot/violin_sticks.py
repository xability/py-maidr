"""Read the sticks ``seaborn.violinplot(inner="stick")`` draws in a violin."""

from __future__ import annotations

import math
import uuid
from typing import Sequence

import numpy as np
from matplotlib.axes import Axes
from matplotlib.axis import Axis
from matplotlib.collections import LineCollection

from maidr.core.plot.scatterplot import ScatterPlot
from maidr.exception import ExtractionError

#: How far apart two coordinates may be, as a share of the widest stick, and
#: still be the one position every stick of a violin is drawn about.
_SHARED = 1e-9


def read_sticks(
    collection: LineCollection, along_y: bool, split: bool
) -> tuple[float, list[float]] | None:
    """
    The violin position and the observations one stick collection marks.

    ``inner="stick"`` draws one segment per observation. Measured on seaborn
    0.13.2, a vertical violin at category position 0::

        [[-0.3818, -0.2874], [0.3818, -0.2874]]

    The segment is level at the observation and runs across the violin as
    far as the density reaches there. So the coordinate both ends share is
    the observation, and the other axis carries the violin's position and a
    width that restates the density curve.

    The position is read from all the sticks together:

    - a whole violin's sticks are centred on it, so their midpoints agree.
      The midpoint is taken in the axis's own scale, where a stick on a
      logarithmic position axis is symmetric;
    - a split violin's sticks run from its flat edge to the density on one
      side, so one end is the same for every stick, and that edge is where
      ``inner="point"`` draws the same observations.

    Parameters
    ----------
    collection : LineCollection
        The sticks of one violin.
    along_y : bool
        True when the observations lie along y (a vertical violin).
    split : bool
        Whether the call drew half violins (``split=True``).

    Returns
    -------
    tuple of (float, list of float) or None
        The position on the category axis and one value per stick, in draw
        order. ``None`` when a segment is not a level two-point stick, or
        when the sticks share no position: neither a midpoint nor, for a
        split violin, exactly one end. All sticks of a split violin having
        the same width leaves both ends shared and does not say which is the
        flat edge, so that is declined as well.
    """
    segments = collection.get_segments()
    if not segments or any(np.shape(segment) != (2, 2) for segment in segments):
        return None
    ends = np.asarray(segments, dtype=float)
    if not np.all(np.isfinite(ends)):
        return None

    value_column = 1 if along_y else 0
    values = ends[:, :, value_column]
    # Compared exactly: seaborn stacks one array of observations twice to
    # make the two ends, so they are the same floats.
    if not np.array_equal(values[:, 0], values[:, 1]):
        return None

    across = ends[:, :, 1 - value_column]
    if split:
        position = _flat_edge(across)
    else:
        axes = collection.axes
        axis = None if axes is None else (axes.xaxis if along_y else axes.yaxis)
        position = _centre(across, axis)
    if position is None:
        return None
    return position, values[:, 0].tolist()


def _centre(across: np.ndarray, axis: Axis | None) -> float | None:
    """
    The position every stick of a whole violin is centred on.

    Parameters
    ----------
    across : numpy.ndarray, shape (N, 2)
        Both ends of each stick on the category axis.
    axis : matplotlib.axis.Axis or None
        That axis, for its scale.

    Returns
    -------
    float or None
        The shared midpoint, or ``None`` when the midpoints differ.
    """
    scale = axis.get_transform() if axis is not None else None
    scaled = across
    if scale is not None:
        scaled = np.asarray(scale.transform(across.reshape(-1))).reshape(-1, 2)
        if not np.all(np.isfinite(scaled)):
            return None

    middles = scaled.mean(axis=1)
    widest = float(np.abs(scaled[:, 1] - scaled[:, 0]).max())
    if np.ptp(middles) > _SHARED * max(widest, float(np.abs(middles).max())):
        return None

    centre = float(np.median(middles))
    if scale is not None:
        centre = float(scale.inverted().transform(np.asarray([centre]))[0])
    if not math.isfinite(centre):
        return None
    # Tidied in data units, after the scale is undone: rounding a logarithm
    # moved a position of 5 to 4.9999999996.
    return _tidy(centre, float(np.abs(across[:, 1] - across[:, 0]).max()))


def _flat_edge(across: np.ndarray) -> float | None:
    """
    The flat edge every stick of a half violin starts from.

    Parameters
    ----------
    across : numpy.ndarray, shape (N, 2)
        Both ends of each stick on the category axis.

    Returns
    -------
    float or None
        The coordinate one end of every stick shares, or ``None`` when
        neither end or both ends are shared.
    """
    widest = float(np.abs(across[:, 1] - across[:, 0]).max())
    allowed = _SHARED * max(widest, float(np.abs(across).max()))
    shared = [bool(np.ptp(across[:, end]) <= allowed) for end in (0, 1)]
    if shared[0] == shared[1]:
        return None
    return _tidy(float(np.median(across[:, 0 if shared[0] else 1])), widest)


def _tidy(position: float, widest: float) -> float:
    """
    A position without the rounding error of the arithmetic that drew it.

    Seaborn draws a stick from ``p - s`` to ``p + s`` and a half violin's
    edge at ``p - w + w``, so the position read back is ``p`` give or take
    the last bits of a float. Measured: ``5.551115123125783e-17`` and
    ``1.0000000000000002`` for edges at 0 and 1. Rounded to nine digits
    below the widest stick, which keeps every position the chart can show.

    Parameters
    ----------
    position : float
        The position as read.
    widest : float
        The width of the widest stick, which sets the scale of the axis.

    Returns
    -------
    float
        The rounded position, or the input when the sticks have no width.
    """
    if not widest > 0 or not math.isfinite(widest):
        return position
    return float(np.round(position, 9 - int(math.floor(math.log10(widest)))))


class ViolinStickPlot(ScatterPlot):
    """
    One violin's sticks, read as the observations they mark.

    A ``point`` layer: each stick is stated as its observation on the value
    axis at the violin's position on the category axis, which is what
    :class:`~maidr.core.plot.scatterplot.ScatterPlot` states for the dots
    ``inner="point"`` draws from the same data. The stick's width is not
    read. It is the density at the observation, which the violin's own
    ``violin_kde`` layer already states.

    Not a ``rug``, though :func:`maidr.core.plot.rugplot.read_rug` accepts
    these segments: that layer puts every tick at 0 across the ticks and
    names that axis "Rug", and for a stick the coordinate across is the
    violin's category, which the chart names on a real axis.

    Parameters
    ----------
    ax : Axes
        The axes the violin is drawn on.
    collection : LineCollection
        The sticks of one violin.
    position : float
        The violin's position on the category axis, from :func:`read_sticks`.
    values : sequence of float
        One observation per stick, in draw order, from :func:`read_sticks`.
    along_y : bool
        True when the observations lie along y (a vertical violin).
    **kwargs : dict
        Passed to :class:`~maidr.core.plot.scatterplot.ScatterPlot`, which
        reads the layer's name from ``GROUP_NAME``.
    """

    def __init__(
        self,
        ax: Axes,
        collection: LineCollection,
        position: float,
        values: Sequence[float],
        along_y: bool,
        **kwargs,
    ) -> None:
        super().__init__(ax, **kwargs)
        self._sticks = collection
        self._position = float(position)
        self._values = [float(value) for value in values]
        self._along_y = along_y

        # Assigned here because matplotlib writes a gid only at draw time and
        # the schema is built before that, as `RugPlot` notes.
        if collection.get_gid() is None:
            collection.set_gid(f"maidr-{uuid.uuid4()}")

    def _extract_plot_data(self) -> list[dict]:
        """
        One point per stick, in the order the collection holds them.

        Returns
        -------
        list of dict
            The observations, each at the violin's position and named after
            its category where the axis names one.

        Raises
        ------
        ExtractionError
            When the layer was built with no observation.
        """
        if not self._values:
            raise ExtractionError(self.type, self._sticks)

        x_ticks = self._category_tick_labels(self.ax, "x")
        y_ticks = self._category_tick_labels(self.ax, "y")
        x_slots, y_slots = sorted(x_ticks), sorted(y_ticks)

        samples: list[dict] = []
        for value in self._values:
            x, y = (self._position, value) if self._along_y else (value, self._position)
            samples.append(self._sample_on(x, y, x_ticks, y_ticks, x_slots, y_slots))
        return samples

    def _get_selector(self) -> str:
        """
        Address every stick of this violin, in draw order.

        matplotlib writes a ``LineCollection`` as one ``<g>`` holding one
        ``<path>`` per segment, in the order of the segments, which is the
        order of the points. One selector for the layer, because the
        frontend's point trace reads ``selectors`` as a single string.

        Returns
        -------
        str
            The selector.
        """
        return f"g[id='{self._sticks.get_gid()}'] > path"
