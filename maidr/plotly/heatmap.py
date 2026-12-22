from __future__ import annotations

import math
from typing import Any

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType
from maidr.plotly.date_bins import instants
from maidr.plotly.plotly_plot import PlotlyPlot, as_list, colorbar_title
from maidr.util.heat_clusters import cluster_name


class PlotlyHeatmapPlot(PlotlyPlot):
    """Extract data from a Plotly heatmap trace.

    A two-level ``x`` or ``y`` (``[[outer, ...], [inner, ...]]``) puts the
    trace on a *multicategory* axis, which plotly draws as the inner labels
    with the outer ones bracketing them. The inner level names the columns or
    rows, and the outer one is their cluster (``xClusters``, ``yClusters``).
    """

    def __init__(
        self,
        trace: dict,
        layout: dict,
        *,
        layer_position: int = 0,
        **kwargs: str,
    ) -> None:
        """
        Parameters
        ----------
        trace : dict
            A plotly ``heatmap`` (or ``histogram2d``) trace dictionary.
        layout : dict
            The figure's layout dictionary.
        layer_position : int, optional
            This trace's zero-based position among the traces sharing the
            subplot's ``heatmaplayer``, from
            :func:`~maidr.plotly.candlestick.layer_position`. Defaults to the
            first, which is what a subplot with one image has.
        **kwargs : str
            Axis names and other options passed to :class:`PlotlyPlot`.
        """
        self._layer_position = layer_position
        super().__init__(trace, layout, PlotType.HEAT, **kwargs)

    def _get_selector(self) -> str:
        """Return the selector for this trace's own image.

        Plotly appends one ``<g class="hm">`` per image-drawing trace to the
        subplot's ``heatmaplayer``, in declaration order, and each holds
        exactly one ``<image>``. Until #647 this named
        ``.heatmaplayer image`` -- the first image on the subplot rather than
        this trace's -- so a subplot holding two of them had both layers
        outlining the first: a highlight that resolves to a real element and
        the wrong one.

        The group is what carries the position, not the image.
        ``image:nth-of-type(N)`` counts among an element's *siblings*, and
        each image is the only one inside its own ``g.hm``, so measured in
        Chromium on a subplot with two:
        ``image:nth-of-type(1)`` matched **both** and ``:nth-of-type(2)``
        matched none. ``g.hm:nth-of-type(N) image`` matched exactly one each.

        ``:nth-of-type`` counts by tag among all siblings rather than among
        the ones matching the class beside it, so it is exact only where the
        siblings are homogeneous -- the caution :meth:`contour's selector
        <maidr.plotly.contour.PlotlyContourPlot._get_selector>` spells out.
        Measured across five configurations (two heatmaps, either order of a
        heatmap and a ``histogram2d``, two ``histogram2d``, and a heatmap
        beside a contour), a ``heatmaplayer`` held nothing but ``g.hm``.
        """
        return (
            f"{self._subplot_css_prefix()}.heatmaplayer > "
            f"g.hm:nth-of-type({self._layer_position + 1}) image"
        )

    @staticmethod
    def _to_native(val: Any) -> Any:
        """Convert numpy scalars to native Python types.

        Extends the base implementation to also convert numeric strings
        and non-numpy numeric types to floats.
        """
        if hasattr(val, "item"):
            return val.item()
        if isinstance(val, str):
            return val
        try:
            return float(val)
        except (TypeError, ValueError):
            return val

    def _native_row(self, row: Any) -> list:
        """
        One ``z`` row as :meth:`_to_native` converts it, cell by cell.

        A decoded row is Python floats, and :meth:`_to_native` gives
        ``float(v)`` for a float or an int, so such a row is copied or
        converted in one pass rather than one call per cell -- a million
        calls for a 1000 x 1000 heatmap. Anything else -- a NumPy row, a
        ``bool``, a string, ``None``, or a row of a subclass that overrides
        :meth:`_to_native` -- is converted cell by cell, as before.

        Parameters
        ----------
        row : Any
            One row of the decoded ``z``.

        Returns
        -------
        list
            ``[self._to_native(v) for v in row]``, as a new list.
        """
        # Read once: the type scan and the conversion both walk the row, and
        # a row handed in as an iterator would be empty by the second.
        cells = list(row)
        if type(self)._to_native is PlotlyHeatmapPlot._to_native:
            kinds = set(map(type, cells))
            if kinds <= {float}:
                return cells
            if kinds <= {float, int}:
                return [float(v) for v in cells]
        return [self._to_native(v) for v in cells]

    def _cell_position(self, letter: str, index: int) -> Any:
        """Where plotly places cell ``index`` of a trace that names no cells.

        Parameters
        ----------
        letter : str
            ``"x"`` or ``"y"``.
        index : int
            The cell's index in the trace's ``z``.

        Returns
        -------
        Any
            ``x0 + index * dx`` (``y0``/``dy`` on y), or ``index`` when
            either is not a number -- a date ``x0``, which this does not
            place.
        """
        start = self._trace.get(f"{letter}0", 0)
        step = self._trace.get(f"d{letter}", 1)
        if not (self._looks_numeric(start) and self._looks_numeric(step)):
            return index
        return self._to_native(start) + index * self._to_native(step)

    def _extract_plot_data(self) -> dict:
        # ``z`` is the one two-dimensional array a trace carries, so it is
        # also the one whose exported spec names a ``shape``; decoding it
        # restores the rows the loop below reads.
        z = as_list(self._trace.get("z"))
        x = self._trace.get("x", None)
        y = self._trace.get("y", None)

        # Convert z matrix to list of lists of native floats
        points = [self._native_row(row) for row in z]
        if self._trace.get("transpose"):
            points = _transposed(points)

        width = len(points[0]) if points else 0
        x_levels = self._category_levels("x", self._xaxis_name, width)
        y_levels = self._category_levels("y", self._yaxis_name, len(points))
        if x_levels is not None:
            x_labels = [_level_name(v) for v in x_levels[1]]
        else:
            x_labels = (
                [self._to_native(v) for v in as_list(x)] if x is not None else None
            )
        if y_levels is not None:
            y_labels = [_level_name(v) for v in y_levels[1]]
        else:
            y_labels = (
                [self._to_native(v) for v in as_list(y)] if y is not None else None
            )

        # A ragged grid has no column to move a value to, so nothing touches
        # its columns -- neither the sort below nor the reversal. Plotly would
        # not draw a rectangle from it either.
        rectangular = all(len(row) == width for row in points)

        y_backwards = self._axis_runs_backwards(self._yaxis_name)
        x_backwards = self._axis_runs_backwards(self._xaxis_name)
        y_descends = self._coordinates_descend("y", self._yaxis_name, len(points))
        x_descends = rectangular and self._coordinates_descend(
            "x", self._xaxis_name, width
        )

        # The trace's order is not necessarily the drawn one: ``categoryorder``
        # sorts an axis and leaves ``x``, ``y`` and ``z`` alone (#489). Both of
        # these count from the axis origin -- bottom for y, left for x.
        rows = list(range(len(points)))
        if y_levels is not None:
            rows = _multicategory_order(y_levels)
        elif y_labels is not None and len(y_labels) == len(rows):
            resolved = self._drawn_category_order(self._yaxis_name, y_labels)
            if resolved is not None:
                rows = resolved
        if y_descends:
            rows.reverse()

        cols = list(range(width))
        if rectangular:
            if x_levels is not None:
                cols = _multicategory_order(x_levels)
            elif x_labels is not None and len(x_labels) == width:
                resolved = self._drawn_category_order(self._xaxis_name, x_labels)
                if resolved is not None:
                    cols = resolved
            if x_descends:
                cols.reverse()
            # Inside the guard with the sort: reversing a ragged grid's columns
            # would index past the end of its short rows.
            if x_backwards:
                cols.reverse()

        # The schema's rows run top-first, and the core reverses them so its
        # own row 0 is the bottom of the drawn grid -- which is what makes
        # ArrowUp move visually up. So the rows turn over unless the y axis is
        # drawn reversed and already counts from the top (#487); the columns,
        # which start at the left, turn over only when the x axis is (#489).
        if not y_backwards:
            rows.reverse()

        # A row whose columns do not move keeps the list already built for it.
        columns_moved = any(col != index for index, col in enumerate(cols))
        points = [
            [points[row][col] for col in cols] if columns_moved else points[row]
            for row in rows
        ]

        result: dict = {MaidrKey.POINTS: points}

        # A label list that does not describe the grid cannot be permuted onto
        # it, so it keeps the plain reversal it would have had.
        if x_labels is not None:
            if len(x_labels) == width:
                result[MaidrKey.X] = [x_labels[col] for col in cols]
            elif x_backwards != x_descends:
                result[MaidrKey.X] = list(reversed(x_labels))
            else:
                result[MaidrKey.X] = x_labels
        if y_labels is not None:
            if len(y_labels) == len(rows):
                result[MaidrKey.Y] = [y_labels[row] for row in rows]
            elif y_backwards != y_descends:
                result[MaidrKey.Y] = y_labels
            else:
                result[MaidrKey.Y] = list(reversed(y_labels))

        # maidr.js cannot open a heat layer that lacks either: measured with
        # the bundled 4.18.1, a page for ``go.Heatmap(z=...)`` or
        # ``px.imshow(array)`` stopped with "t.x is not iterable" and no
        # key reached the chart. Plotly places such a trace's cells at
        # ``x0 + i * dx`` (``0, 1, 2, ...`` by default) and ticks them so.
        if x_labels is None:
            result[MaidrKey.X] = [self._cell_position("x", col) for col in cols]
        if y_labels is None:
            result[MaidrKey.Y] = [self._cell_position("y", row) for row in rows]

        for key, levels, order in (
            (MaidrKey.X_CLUSTERS, x_levels, cols),
            (MaidrKey.Y_CLUSTERS, y_levels, rows),
        ):
            if levels is not None:
                clusters = [cluster_name(levels[0][index]) for index in order]
                if any(name is not None for name in clusters):
                    result[key] = clusters

        return result

    def _category_levels(
        self, letter: str, axis_name: str, count: int
    ) -> tuple[list, list] | None:
        """The two levels of a trace's coordinates on a multicategory axis.

        plotly.js makes an axis ``multicategory`` when the first two entries
        of the coordinates are themselves arrays, and reads those two as the
        outer and the inner level; measured, a third is ignored. An axis whose
        type the layout declares as anything else is not one.

        Parameters
        ----------
        letter : str
            ``"x"`` or ``"y"``.
        axis_name : str
            The layout key for the axis, e.g. ``"xaxis2"``.
        count : int
            How many cells the grid has along this axis.

        Returns
        -------
        tuple of list or None
            The outer and the inner level, one entry per cell, or ``None``
            when the axis has one level or its levels do not fit the grid.
        """
        axis = self._layout.get(axis_name, {})
        declared = axis.get("type") if isinstance(axis, dict) else None
        if declared not in (None, "-", "multicategory"):
            return None
        levels = as_list(self._trace.get(letter))
        if len(levels) < 2:
            return None
        outer, inner = as_list(levels[0]), as_list(levels[1])
        if not count or len(outer) != count or len(inner) != count:
            return None
        return outer, inner

    def _coordinates_descend(self, letter: str, axis_name: str, count: int) -> bool:
        """Whether the trace places its cells from the far end of an axis back.

        Plotly draws a heatmap's cell ``i`` at its ``i``-th coordinate, not at
        the ``i``-th place from the axis origin. On a numeric or date axis a
        coordinate list that falls -- ``y=[2020, 2010]``, or a ``dy`` below
        zero -- puts the first row at the top and the first column at the
        right. Measured in Chromium on plotly.js: ``go.Heatmap(z=[[1, 2, 3],
        [4, 5, 6]], y=[10, 0])`` draws ``[1, 2, 3]`` on top, and
        ``x=[3, 2, 1]`` draws each row right to left.

        A category axis places its categories in the order the trace names
        them whatever their values (measured: ``y=[10, 5, 0]`` with
        ``type="category"`` draws ``10`` at the bottom), and its sorts are
        :meth:`_drawn_category_order`'s. A list that neither rises nor falls
        throughout draws cells that overlap one another, which has no single
        order to read, so it is left as the trace gives it.

        Parameters
        ----------
        letter : str
            ``"x"`` or ``"y"``.
        axis_name : str
            The layout key for the axis, e.g. ``"yaxis2"``.
        count : int
            How many cells the grid has along this axis.

        Returns
        -------
        bool
            True when the coordinates fall all the way along the axis.
        """
        axis = self._layout.get(axis_name, {})
        if isinstance(axis, dict) and axis.get("type") == "category":
            return False

        coordinates = self._trace.get(letter)
        if coordinates is None or self._trace.get(f"{letter}type") == "scaled":
            # Placed from ``x0``/``dx`` (``y0``/``dy``): one step per cell.
            try:
                return float(self._trace.get(f"d{letter}", 1)) < 0
            except (TypeError, ValueError):
                return False

        if self._category_levels(letter, axis_name, count) is not None:
            return False

        labels = as_list(coordinates)
        # Centres, one per cell, or edges, one more than the cells.
        if count < 2 or len(labels) not in (count, count + 1):
            return False
        if all(self._looks_numeric(label) for label in labels):
            positions = [float(label) for label in labels]
        else:
            positions = [float(v) for v in instants(coordinates)]
            if any(math.isnan(v) for v in positions):
                return False
        return all(a > b for a, b in zip(positions, positions[1:]))

    def _extract_axes_data(self) -> dict:
        """Extract per-axis ``AxisConfig`` objects, including ``z`` for heatmaps.

        The ``z`` axis label is sourced from the trace's colorbar title
        (formerly emitted as ``axes.fill``). Emitted as a canonical
        ``AxisConfig`` dict ``{"label": ...}``.
        """
        base = super()._extract_axes_data()
        z_label = colorbar_title(self._trace)
        if z_label:
            base[MaidrKey.Z] = self._axis_config(label=z_label)
        return base


def _level_name(value: Any) -> str:
    """One label of a multicategory axis as plotly writes it on a tick.

    Parameters
    ----------
    value : Any
        The label.

    Returns
    -------
    str
        Its text, empty for a missing one.
    """
    return cluster_name(value) or ""


def _multicategory_order(levels: tuple[list, list]) -> list[int]:
    """Where plotly draws each cell of a multicategory axis, from its origin.

    plotly.js gathers each outer label's cells together, the outer labels in
    the order they first appear and, inside one, the inner labels in the order
    *they* first appear anywhere on the axis. Measured in Chromium: ``x=[["A",
    "B", "A", "B"], ["a", "a", "b", "b"]]`` is drawn ``A a, A b, B a, B b``.
    ``categoryorder`` and ``categoryarray`` do nothing on such an axis.

    Parameters
    ----------
    levels : tuple of list
        The outer and the inner level, one entry per cell.

    Returns
    -------
    list of int
        Indices into the levels, in drawn order. The trace's own order when a
        label is missing, since plotly gives such a cell no place.
    """
    outer, inner = ([str(v) for v in level] for level in levels)
    if any(v is None for level in levels for v in level):
        return list(range(len(outer)))
    first_outer = {v: i for i, v in reversed(list(enumerate(outer)))}
    first_inner = {v: i for i, v in reversed(list(enumerate(inner)))}
    return sorted(
        range(len(outer)),
        key=lambda i: (first_outer[outer[i]], first_inner[inner[i]]),
    )


def _transposed(rows: list[list]) -> list[list]:
    """A ``transpose=True`` trace's grid as plotly draws it.

    Plotly reads such a trace's ``z[i][j]`` as the cell in column ``i`` and
    row ``j``, and labels the drawn columns with ``x``. A short row leaves the
    cells it lacks blank, as plotly draws them (measured:
    ``[[1, 2], [3], [5, 6]]`` draws a blank between ``2`` and ``6``).

    Parameters
    ----------
    rows : list of list
        The trace's ``z``, one list per entry.

    Returns
    -------
    list of list
        The drawn grid, row ``0`` at the axis origin.
    """
    height = max((len(row) for row in rows), default=0)
    return [
        [row[index] if index < len(row) else None for row in rows]
        for index in range(height)
    ]
