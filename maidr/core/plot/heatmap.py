from __future__ import annotations

import logging
import math
import re
import uuid
from typing import Any

import numpy as np
import numpy.ma as ma
from lxml import etree
from matplotlib.axes import Axes
from matplotlib.cm import ScalarMappable
from matplotlib.collections import PolyQuadMesh, QuadMesh
from matplotlib.image import AxesImage, PcolorImage

from maidr.core.enum import MaidrKey, PlotType
from maidr.core.plot import MaidrPlot
from maidr.core.plot.maidr_plot import group_name_of
from maidr.exception import ExtractionError
from maidr.util.heat_clusters import COL_CLUSTERS, ROW_CLUSTERS, resolve_clusters
from maidr.util.mixin import (
    DictMergerMixin,
    LevelExtractorMixin,
    ScalarMappableExtractorMixin,
)

_logger = logging.getLogger(__name__)

#: Key the patch passes the artist its own call drew under. Named like
#: ``scatterplot.DRAWN_POINTS`` and read the same way.
DRAWN_GRID = "_maidr_grid"

#: One number in an SVG ``transform`` attribute.
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


class HeatPlot(
    MaidrPlot, LevelExtractorMixin, ScalarMappableExtractorMixin, DictMergerMixin
):
    def __init__(self, ax: Axes, **kwargs) -> None:
        self._z_label = kwargs.pop("z_label", "Z")
        self._fmt = kwargs.pop("fmt", "")
        # The grid this layer's own call drew, when the patch could say.
        # `None` falls back to searching the axes, which resolves *per axes*
        # and so hands every heatmap on one axes the same artist: two
        # `ax.pcolormesh()` calls were both announced with the first mesh's
        # values, the second chart's numbers appearing nowhere and nothing
        # raising (#527).
        #
        # Guarded on the type rather than on presence, the way
        # `ScatterPlot._own_points` is: `seaborn.heatmap` is patched through
        # the same wrapper and returns an `Axes`, not the mesh.
        own_grid = kwargs.pop(DRAWN_GRID, None)
        self._own_grid = (
            own_grid
            if isinstance(own_grid, (QuadMesh, PolyQuadMesh, AxesImage))
            else None
        )
        # The hue level this layer's mesh belongs to, when the patch could
        # name it: a bivariate `histplot(hue=...)` draws one mesh per level.
        # A string, or a callable resolved at render for a chart whose legend
        # does not exist yet when the layer registers (a `pairplot`). `None`
        # for every other heatmap. Opted into here; see `GROUP_NAME`.
        self._group_name = group_name_of(kwargs)
        # Names a reader of the whole chart gave the rows and columns -- see
        # `name_cells`. Empty unless one did.
        self._given_names: dict[MaidrKey, list[str]] = {}
        # The clusters the author grouped the columns and rows into -- see
        # `cluster_cells`. Empty unless they did.
        self._given_clusters: dict[MaidrKey, Any] = {}
        self.cluster_cells(
            kwargs.pop(COL_CLUSTERS, None), kwargs.pop(ROW_CLUSTERS, None)
        )
        # Whether the emitted rows and columns are the artist's turned over,
        # decided when the data is read (see `_rows_drawn_upward` and
        # `_columns_drawn_leftward`), and the grid's shape then: `finish_svg`
        # puts a mesh's cells in the same order.
        self._rows_reversed = False
        self._columns_reversed = False
        self._grid_shape: tuple[int, int] = (0, 0)
        super().__init__(ax, PlotType.HEAT)

    def name_cells(self, x: list[str], y: list[str]) -> None:
        """
        Name every column and row, for a caller that knows them all.

        The axis names a cell only where it carries a label for every one, and
        seaborn thins the labels of a large heatmap -- measured, a 60-row
        ``seaborn.clustermap`` labels every other row -- so each row was named
        by its center, ``0.5``, ``1.5``, ... A caller that drew the grid from
        labelled data, such as the ``clustermap`` patch, hands the labels over
        here instead. A list whose length does not match the grid is ignored.

        Parameters
        ----------
        x : list of str
            One name per column, in the order the artist holds the columns
            (its column 0 first). They are turned over with the columns when
            the columns are emitted the other way round; see
            :meth:`_columns_drawn_leftward`.
        y : list of str
            One name per row, in the order the artist holds the rows (its
            row 0 first). They are turned over with the rows when the rows
            are emitted the other way up; see :meth:`_rows_drawn_upward`.
        """
        self._given_names = {MaidrKey.X: list(x), MaidrKey.Y: list(y)}
        self._schema = {}

    def cluster_cells(self, x: Any, y: Any) -> None:
        """
        Say which cluster each column and row is in.

        Emitted as ``xClusters`` and ``yClusters`` beside ``x`` and ``y``, and
        turned over with them. A side without clusters is left out.

        Parameters
        ----------
        x : list or Mapping or None
            One name per column in the order the artist holds them, ``None``
            for a column in no cluster; or a mapping of column name, as it is
            announced, to cluster.
        y : list or Mapping or None
            The same for the rows.
        """
        self._given_clusters = {MaidrKey.X: x, MaidrKey.Y: y}
        self._schema = {}

    def _cell_clusters(
        self, key: MaidrKey, names: list[str] | None, count: int
    ) -> list[str | None] | None:
        """
        The cluster of each column or row, in the artist's order.

        Parameters
        ----------
        key : MaidrKey
            Which axis, ``X`` or ``Y``.
        names : list of str or None
            What each cell along it is called, in the artist's order.
        count : int
            How many cells the grid has along it.

        Returns
        -------
        list of (str or None) or None
            One name per cell, or ``None`` when there are no clusters.
        """
        return resolve_clusters(
            self._given_clusters.get(key),
            count,
            COL_CLUSTERS if key == MaidrKey.X else ROW_CLUSTERS,
            names,
        )

    def render(self) -> dict:
        """
        The base schema, plus the ``z`` label and the group's name if it has one.

        ``name`` is the field maidr.js reads for every layer type and announces
        as the layer's label, so two heat layers over one grid can be told
        apart. It is left out when the layer was given none, which is every
        heatmap that is not one hue level of several. ``title`` names the
        chart and ``axes.z`` what a cell holds; neither is changed.
        """
        base_maidr = super().render()
        heat_maidr = {
            MaidrKey.LABELS: {
                MaidrKey.Z: self._z_label,
            },
        }
        name = self._group_name() if callable(self._group_name) else self._group_name
        if name:
            heat_maidr[MaidrKey.NAME] = name
        return self.merge_dict(base_maidr, heat_maidr)

    def _extract_axes_data(self) -> dict:
        """
        Extend the base per-axis ``AxisConfig`` mapping with a ``z`` axis
        describing the colormap / fill dimension.

        The base class already supplies ``x`` and ``y`` as ``AxisConfig`` dicts
        (``{"label": ...}``). Here we simply add ``z`` with its label.
        """
        axes_data = super()._extract_axes_data()
        axes_data[MaidrKey.Z] = self._axis_config(label=self._z_label)
        return axes_data

    def _get_selector(self) -> str:
        """
        Name the image a grid was drawn as, or every cell of a mesh.

        Returns
        -------
        str
            ``image[id=...]`` for an image, which maidr.js reads as one
            ``<image>`` to divide into cells; otherwise the mesh's cell paths.
        """
        for element in self._elements:
            if isinstance(element, AxesImage):
                return f"image[id='{element.get_gid()}']"
        return super()._get_selector()

    def finish_svg(self, tree: Any) -> None:
        """
        Give the grid's ``<image>`` its place on the page in its own attributes.

        maidr.js highlights a heatmap drawn as one ``<image>`` by laying a
        rectangle over each cell, worked out from the image's ``x``, ``y``,
        ``width`` and ``height`` in the coordinates of the group it sits in,
        with the first row of ``data.points`` along the top. matplotlib places
        an image with its ``transform``, so those attributes are not its box.
        Read as written, the default image's grid is laid out higher than the
        picture by twice its distance from the top of the page -- measured on
        a 7 x 7 grid, the outline for the bottom row straddled the fifth and
        sixth -- and an image drawn with ``interpolation="none"`` gives no
        ``x`` or ``y`` and its size in pixels, so each outline was one pixel
        square in the page's corner.

        The image is restated, not changed: the same picture at the same place,
        its ``x``, ``y``, ``width`` and ``height`` now its box on the page and
        its ``transform`` only the flip about that box's middle the picture
        needs. An image written in any other form is left as it was but for
        its ``id``, which it loses: its attributes would not be its box, and
        maidr.js would outline cells it did not draw there. Without the id the
        selector names nothing, and the cells are announced without an
        outline, as they were before the image was named. An image whose
        axes no longer pass :meth:`_cells_overlay_image` as drawn loses its
        id too: the schema is built once, at the first render, and a view
        zoomed in since cuts the picture that the overlay would divide into
        the whole grid.

        A mesh whose rows or columns were emitted turned over (see
        :meth:`_rows_drawn_upward` and :meth:`_columns_drawn_leftward`) has
        its cells' ``<path>`` elements put in the same order. maidr.js pairs
        the ``k``-th path the selector resolves to with cell ``k`` of
        ``data.points`` read row by row, and matplotlib writes a mesh's cells
        in the artist's order; see :func:`_turn_mesh_over`.

        Parameters
        ----------
        tree : lxml.etree._Element
            The rendered SVG, modified in place.
        """
        for element in self._elements:
            if isinstance(element, (QuadMesh, PolyQuadMesh)):
                if self._rows_reversed or self._columns_reversed:
                    _turn_mesh_over(
                        tree,
                        str(element.get_gid()),
                        self._grid_shape,
                        self._rows_reversed,
                        self._columns_reversed,
                    )
                continue
            if not isinstance(element, AxesImage):
                continue
            drawn = tree.xpath(
                "//*[local-name()='image'][@id=$gid]", gid=str(element.get_gid())
            )
            if len(drawn) != 1:
                continue
            if not (self._cells_overlay_image(element) and _place_upright(drawn[0])):
                del drawn[0].attrib["id"]

    def _cells_overlay_image(self, sm: ScalarMappable | None) -> bool:
        """
        Whether maidr.js can find this image's cells by dividing it evenly.

        It lays ``data.points[r][c]`` over the ``r``-th band from the top and
        the ``c``-th from the left of the image as drawn. That pairs each cell
        with its own value only when the image has evenly sized cells (an
        ``AxesImage``, not one of its subclasses with cells of their own
        sizes), is drawn in the axes' data coordinates and drawn whole -- a
        part cut off by the axes limits is not in the picture matplotlib
        writes -- and when its first *emitted* row is at the top and its first
        column at the left. The rows are emitted top row first as drawn (see
        :meth:`_rows_drawn_upward`), so ``origin="lower"`` on an upright axis
        passes; the check is made again here because the schema is built once
        and the axes can be turned over after it. The columns are emitted left
        to right as drawn (see :meth:`_columns_drawn_leftward`), so an
        inverted x axis passes too, for the same reason. It must also be
        the axes' only image: writing an SVG, matplotlib can merge the images
        of one axes into a single picture (``image.composite_image``), which
        carries none of their ids, and the selector would name nothing.

        Parameters
        ----------
        sm : ScalarMappable or None
            The artist that drew the grid.

        Returns
        -------
        bool
            True when the image's cells can be outlined.
        """
        if type(sm) is not AxesImage or sm.get_transform() is not self.ax.transData:
            return False
        # Written on its own, with its id: see above.
        if len(self.ax.get_images()) > 1:
            return False
        left, right, bottom, top = (float(edge) for edge in sm.get_extent())

        # Drawn whole: the extent inside the view limits.
        for low, high, (start, end) in (
            (min(left, right), max(left, right), sorted(self.ax.get_xlim())),
            (min(bottom, top), max(bottom, top), sorted(self.ax.get_ylim())),
        ):
            slack = 1e-9 * max(abs(end - start), 1.0)
            if low < start - slack or high > end + slack:
                return False

        # The edge the first emitted row is drawn against: the artist's row 0
        # unless the rows were turned over.
        first, last = _image_row_ends(sm)
        if self._rows_reversed:
            first, last = last, first
        # Likewise the edge its first emitted column is: column 0 is drawn
        # against `left` however the image is drawn.
        if self._columns_reversed:
            left, right = right, left
        (x0, y0), (x1, y1) = self.ax.transData.transform([(left, first), (right, last)])
        # Display y grows upwards.
        return bool(x0 < x1 and y0 > y1)

    def _extract_plot_data(self) -> dict:
        # The artist this layer was registered for, not whichever one a search
        # of the axes turns up first. `extract_scalar_mappable` resolves per
        # axes and therefore cannot tell two meshes apart -- it is still the
        # fallback, for a producer that registers a heatmap without saying
        # which artist drew it.
        plot = self._own_grid
        if plot is None:
            plot = self.extract_scalar_mappable(self.ax)
        # Decided before the cells are read: whether an image can be outlined
        # depends on which of its rows and columns comes first.
        self._rows_reversed = self._rows_drawn_upward(plot)
        self._columns_reversed = self._columns_drawn_leftward(plot)
        data = self._extract_scalar_mappable_data(plot)

        if data is None:
            raise ExtractionError(self.type, plot)

        rows = len(data)
        cols = len(data[0]) if rows else 0
        self._grid_shape = (rows, cols)
        x_names = self._cell_names(plot, MaidrKey.X, cols)
        y_names = self._cell_names(plot, MaidrKey.Y, rows)
        x_clusters = self._cell_clusters(MaidrKey.X, x_names, cols)
        y_clusters = self._cell_clusters(MaidrKey.Y, y_names, rows)

        # Top row first as drawn, which is the order maidr.js reads `points`
        # and `y` in (#985). The names are in the artist's row order, so they
        # turn over with the rows.
        if self._rows_reversed:
            data = data[::-1]
            if y_names is not None:
                y_names = y_names[::-1]
            if y_clusters is not None:
                y_clusters = y_clusters[::-1]
        # And each row left to right as drawn, the order maidr.js reads the
        # columns and `x` in (#989).
        if self._columns_reversed:
            data = [row[::-1] for row in data]
            if x_names is not None:
                x_names = x_names[::-1]
            if x_clusters is not None:
                x_clusters = x_clusters[::-1]

        heat = {
            MaidrKey.POINTS: data,
            MaidrKey.X: x_names,
            MaidrKey.Y: y_names,
        }
        if x_clusters is not None:
            heat[MaidrKey.X_CLUSTERS] = x_clusters
        if y_clusters is not None:
            heat[MaidrKey.Y_CLUSTERS] = y_clusters
        return heat

    @staticmethod
    def _columns_drawn_leftward(sm: ScalarMappable | None) -> bool:
        """
        Whether the artist's column 0 is drawn to the right of its last one.

        The counterpart of :meth:`_rows_drawn_upward`: maidr.js reads a heat
        layer's columns and ``x`` left to right as drawn, and the artists hold
        their columns in the order the x values increase. Measured before
        #989, an inverted x axis (``imshow``, ``pcolormesh``,
        ``sns.heatmap`` with ``invert_xaxis()``) and a mesh drawn from
        decreasing x edges put the first column on the right, so ArrowRight
        moved left (#989). Read the same way: the first and last column edges
        through the artist's transform to the display.

        Parameters
        ----------
        sm : ScalarMappable or None
            The artist that drew the grid.

        Returns
        -------
        bool
            True when the columns have to be turned over to come left first;
            False when they already do, or when the artist does not say where
            its columns are drawn.
        """
        if isinstance(sm, (QuadMesh, PolyQuadMesh)):
            coordinates = np.asarray(ma.getdata(sm.get_coordinates()), dtype=float)
            if coordinates.ndim != 3 or coordinates.shape[1] < 2:
                return False
            first, last = coordinates[:, 0], coordinates[:, -1]
        elif isinstance(sm, AxesImage):
            _, _, bottom, top = (float(edge) for edge in sm.get_extent())
            left, right = _image_column_ends(sm)
            middle = (bottom + top) / 2
            first = np.array([[left, middle]])
            last = np.array([[right, middle]])
        else:
            return False
        return _display_mean(sm, first, 0) > _display_mean(sm, last, 0)

    @staticmethod
    def _rows_drawn_upward(sm: ScalarMappable | None) -> bool:
        """
        Whether the artist's row 0 is drawn below its last row.

        maidr.js reads a heat layer's ``points`` and ``y`` top row first, as
        the chart is drawn, and reverses both so that its own row 0 is the
        bottom one and ArrowUp moves up the chart. The artists hold their rows
        in the order the y values increase, which is top first only where the
        y axis runs downward: measured before #985, ``sns.heatmap`` and
        ``imshow()`` (inverted axis) were read the right way up, and
        ``sns.histplot(x=, y=)``, ``hist2d``, ``pcolormesh``, ``pcolor``,
        ``pcolorfast`` and ``imshow(origin="lower")`` (upright axis) upside
        down, so ArrowUp moved down the chart (#985).

        So the answer is read from where the rows are drawn rather than from
        the call: the first and last row edges are taken through the artist's
        transform to the display, where y grows upwards. That covers an axis
        inverted after the call, a log scale, and an image whose ``origin``
        and axis direction cancel out.

        Parameters
        ----------
        sm : ScalarMappable or None
            The artist that drew the grid.

        Returns
        -------
        bool
            True when the rows have to be turned over to come top first;
            False when they already do, or when the artist does not say where
            its rows are drawn.
        """
        if isinstance(sm, (QuadMesh, PolyQuadMesh)):
            coordinates = np.asarray(ma.getdata(sm.get_coordinates()), dtype=float)
            if coordinates.ndim != 3 or coordinates.shape[0] < 2:
                return False
            first, last = coordinates[0], coordinates[-1]
        elif isinstance(sm, AxesImage):
            left, right, _, _ = (float(edge) for edge in sm.get_extent())
            row_first, row_last = _image_row_ends(sm)
            middle = (left + right) / 2
            first = np.array([[middle, row_first]])
            last = np.array([[middle, row_last]])
        else:
            return False
        return _display_mean(sm, first, 1) < _display_mean(sm, last, 1)

    def _cell_names(
        self, sm: ScalarMappable | None, key: MaidrKey, count: int
    ) -> list[str] | None:
        """
        What each column or row of the grid is called.

        The axis ticks are the answer when they *are* the cells, which is the
        case a categorical heatmap draws: ``sns.heatmap`` puts one fixed tick
        at the center of every cell and labels it, so the axis already names
        the grid.

        On a numeric axis they are not. A tick locator chooses positions that
        look tidy on an axis, with no relation to where the cells fall, and
        there are usually more of them: measured on matplotlib 3.9.4, a 2 x 3
        ``ax.hist2d(a, b, bins=(3, 2))`` produced nine x labels and seven y
        labels. Nothing raises and the values are right, so a reader moving
        to the second of three columns hears a number off the locator and has
        no way to tell it is somebody else's coordinate (#526).

        So the ticks are checked against the cells rather than assumed to be
        them, and the artist is asked when they disagree. Every one of these
        artists knows its own boundaries -- a mesh carries them as its
        coordinates, an image as its extent.

        A cell is named by its **center**, not by the range it covers. That
        follows ``HexbinPoint``, which carries a bin's center for the same
        reason: the grammar has one label per column, the label is announced
        on every move of the cursor, and a range doubles the length of an
        announcement to say something consecutive centers already give -- the
        spacing between them *is* the cell width.

        A grid whose cells cannot be located -- a curvilinear mesh, whose
        columns share no one x, or an image of uneven cells whose edges
        cannot be read -- is named by each cell's index in the artist's
        array, ``"0"``, ``"1"``, ..., the names ``imshow`` gives an array's
        cells by default. That is what the cell is, and it is one name per
        cell. The axis ticks were handed over instead, which measured as 9 x
        names for a sheared mesh of 4 columns, so the ``c``-th name belonged
        to no column; and an even division of the extent would give a
        coordinate the cell is not at (#993).

        Parameters
        ----------
        sm : ScalarMappable or None
            The artist that drew the grid.
        key : MaidrKey
            Which axis, ``X`` or ``Y``.
        count : int
            How many cells the grid has along that axis.

        Returns
        -------
        list of str or None
            One name per cell, in the artist's order.
        """
        given = self._given_names.get(key)
        if given is not None and len(given) == count:
            return list(given)
        ticks = self.extract_level(self.ax, key)
        centers = self._cell_centers(sm, key, count)
        if centers is None:
            return [str(index) for index in range(count)]

        at = self.extract_level_positions(self.ax, key)
        # Both lengths, not just the labels': `zip` stops at the shorter of
        # its arguments, so a positions list shorter than the cells would
        # leave the tail of the comparison unmade and pass on a prefix.
        if (
            ticks is not None
            and at is not None
            and len(ticks) == len(centers)
            and len(at) == len(centers)
            and all(
                np.isclose(position, center) for position, center in zip(at, centers)
            )
        ):
            return ticks

        return self._as_names(centers)

    @staticmethod
    def _as_names(centers: list[float]) -> list[str]:
        """
        Write the centers out at the shortest precision that keeps them apart.

        Six significant figures to begin with, and deliberately not
        ``self._fmt``: that is the caller's format for the cell *values* --
        what ``sns.heatmap`` annotates a cell with -- and a coordinate is not
        one of those. Six is short enough to be said on every move of the
        cursor and separates the cells of any ordinary grid.

        Not of every grid, though. Cells a millionth of their own magnitude
        apart -- centers around 1e9 spaced by 1 -- all round to the same six
        figures, and two cells with one name are worse than a long one: a
        reader moving between them is told they have not moved. So the
        precision is raised until the names differ, rather than assumed to be
        enough.

        Parameters
        ----------
        centers : list of float
            One center per cell.

        Returns
        -------
        list of str
            One name per cell, distinct wherever the centers are.
        """
        for precision in (6, 12, 17):
            names = [f"{center:.{precision}g}" for center in centers]
            if len(set(names)) == len(set(centers)):
                return names
        return names

    @staticmethod
    def _cell_centers(
        sm: ScalarMappable | None, key: MaidrKey, count: int
    ) -> list[float] | None:
        """
        Where the grid's cells sit along one axis, in the order they are read.

        Read from the artist rather than the axis, and in the order the
        emitted rows are already in, so the names pair with the values
        without reordering either. Which end row 0 is at is the artist's
        answer too: an image's ``origin`` decides it, and ``get_extent()``
        reports the two ends in a fixed order rather than in that one.

        Parameters
        ----------
        sm : ScalarMappable or None
            The artist that drew the grid.
        key : MaidrKey
            Which axis, ``X`` or ``Y``.
        count : int
            How many cells the grid has along that axis.

        Returns
        -------
        list of float or None
            One center per cell, or ``None`` when the artist does not say.
        """
        if count <= 0:
            return None

        if isinstance(sm, (QuadMesh, PolyQuadMesh)):
            coordinates = np.asarray(ma.getdata(sm.get_coordinates()))
            if coordinates.ndim != 3:
                return None
            # Row 0's x and column 0's y stand for the whole grid only when
            # the mesh is axis-aligned. `pcolormesh(X, Y, Z)` accepts a
            # curvilinear one, and a sheared 2 x 3 measured as x edges of
            # [0, 1, 2, 3] on row 0 and [0.3, 1.3, 2.3, 3.3] on row 1 -- a
            # grid whose columns do not share an x, and so has no one name
            # per column. Say so by declining rather than by naming every
            # column after the row that happens to be first.
            xs, ys = coordinates[:, :, 0], coordinates[:, :, 1]
            if not (
                np.allclose(xs, xs[0, :], equal_nan=True)
                and np.allclose(ys, ys[:, :1], equal_nan=True)
            ):
                return None
            edges = xs[0, :] if key == MaidrKey.X else ys[:, 0]
        elif isinstance(sm, AxesImage):
            if type(sm) is not AxesImage:
                # Cells of their own sizes (`pcolorfast` with uneven edges):
                # dividing the extent evenly named a 4-column image with
                # edges [0, 1, 3, 4, 7] at 0.875, 2.625, ... rather than at
                # 0.5, 2, 3.5, 5.5 (#993). Named from the edges it holds, or
                # not by their centres at all.
                edges = _held_edges(sm, key)
                if edges is None:
                    return None
            elif key == MaidrKey.X:
                left, right = _image_column_ends(sm)
                edges = np.linspace(left, right, count + 1)
            else:
                first, last = _image_row_ends(sm)
                edges = np.linspace(first, last, count + 1)
        else:
            return None

        # One coordinate per cell rather than one per boundary is what
        # `shading="gouraud"` gives: the values sit *at* the coordinates
        # instead of filling the quads between them, so each coordinate is
        # already a cell's position and there is no midpoint to take.
        # Measured on a 2 x 3:
        # `pcolormesh(z, shading="gouraud")` returns coordinates of shape
        # (2, 3, 2) against the flat-shaded (3, 4, 2).
        if len(edges) == count:
            return [float(edge) for edge in edges]
        if len(edges) != count + 1:
            return None
        return [float((edges[i] + edges[i + 1]) / 2) for i in range(count)]

    def _extract_scalar_mappable_data(
        self, sm: ScalarMappable | None
    ) -> list[list] | None:
        if sm is None:
            return None
        array = self._array_of(sm)
        if array is None:
            return None

        # The masked array, not the buffer beneath it. `.data` is what is
        # left when the mask is stripped, and for a cell the caller hid --
        # `sns.heatmap(corr, mask=np.triu(...))`, `imshow` of a
        # `np.ma.masked_where` -- that is a number nobody drew: the mask
        # blanks six cells of a 3 x 3 correlation and the full symmetric
        # matrix was announced (#696).
        array = ma.asarray(array)
        if isinstance(sm, (QuadMesh, PolyQuadMesh)):
            # The two mesh classes disagree about the shape they keep their
            # values in: `pcolormesh`'s QuadMesh flattens them, while
            # `pcolor`'s PolyQuadMesh keeps the grid. Reshaping unconditionally
            # would fail on the one that is already two-dimensional, so the
            # recovery is driven by the array rather than by the class.
            if array.ndim == 1:
                m, n, _ = ma.shape(sm.get_coordinates())
                # Coordinates shape is (M + 1, N + 1)
                if array.size != (m - 1) * (n - 1):
                    # An array that does not fit the grid cannot be laid
                    # onto it, and `reshape` would say so with a ValueError
                    # out of the middle of a render. Left unread instead,
                    # the way a mesh with no array is.
                    _logger.debug(
                        "maidr: %s holds %d values for a %d x %d grid; not read",
                        type(sm).__name__,
                        array.size,
                        m - 1,
                        n - 1,
                    )
                    return None
                array = array.reshape(m - 1, n - 1)

            # Tag the elements for highlighting
            self._elements.append(sm)
        elif self._cells_overlay_image(sm):
            # One `<image>` for the whole grid, which maidr.js divides into
            # cells itself -- see `finish_svg`. Named by its gid, which
            # matplotlib writes as the image's `id`; assigned here because the
            # schema is built before the draw. A gid the caller set is kept,
            # and named instead.
            if sm.get_gid() is None:
                sm.set_gid(f"maidr-{uuid.uuid4()}")
            self._elements.append(sm)
        else:
            self._support_highlighting = False

        # A mask is a grid of numbers as much as a grid of counts is, and
        # `ax.spy()` draws nothing else: its whole purpose is to show where a
        # matrix is non-zero. It only failed at the default format --
        # `self._fmt` is `""` unless seaborn's caller set one, and
        # `format(np.True_, "")` is `"True"`, which `float` refuses. With any
        # numeric format it already worked: `format(np.True_, ".2f")` is
        # `"1.00"`. Converting first gives the same 1 and 0 under every
        # format instead of only some of them (#564).
        if array.dtype == bool:
            array = array.astype(float)

        # A masked cell becomes a NaN here, so from this point the two ways a
        # cell can have no value -- a NaN in the input and a mask over it --
        # are one case, and `_cell` turns both into a gap. Only a float can
        # hold the NaN, and `ma.filled` refuses to write one into an integer
        # grid even where nothing is masked, so the cast is made for the
        # grids that need it and the others keep their dtype -- which the
        # fast path below and the format step both read.
        if ma.is_masked(array):
            if array.dtype.kind != "f":
                array = array.astype(float)
            array = ma.filled(array, np.nan)
        else:
            array = ma.getdata(array)

        # `format(x, "")` is `repr` for a float64 or an integer, and `float`
        # of that round-trips exactly, so at the default format the per-cell
        # loop is an identity costing a Python call per cell. Measured on
        # this method for a 1000 x 1000 float64 `imshow`, min of 3 on a
        # shared box under load: 2.0 s for the loop against 0.09 s for the
        # path below. The gate is on the dtype rather than on the format alone
        # because numpy 1.x, which `numpy>=1.26` still allows, formats a
        # float32 at its *own* shortest repr, so only float64 and the integer
        # kinds are known to round-trip.
        if self._fmt == "" and (array.dtype.kind in "iu" or array.dtype == np.float64):
            # An integer grid is still widened, so its cells come out as the
            # `1.0` the format loop wrote rather than as `1`; a float64 one
            # is already what `tolist` needs.
            if array.dtype != np.float64:
                array = array.astype(float)
            # A grid with nothing missing -- the common one -- is handed over
            # as `tolist` made it, without a second pass in Python to look
            # for gaps that a vectorised check has already said are not
            # there.
            if np.isfinite(array).all():
                return array.tolist()
            rows = array.tolist()
        else:
            rows = [[float(format(x, self._fmt)) for x in row] for row in array]

        return [[self._cell(value) for value in row] for row in rows]

    @staticmethod
    def _array_of(sm: ScalarMappable) -> np.ndarray | None:
        """
        The grid as the artist holds it, masked cells and all.

        For every artist but one that is ``sm.get_array()``. matplotlib 3.8
        and 3.9 make ``pcolor``'s ``PolyQuadMesh`` the exception: a mesh
        drawn from a masked array hands back ``np.ma.compressed`` of it --
        the masked cells *dropped*, with a deprecation warning -- so a 2 x 2
        grid with one cell masked arrived here as three values, and laying
        them onto the grid raised ``ValueError: cannot reshape array of size
        3 into shape (2,2)``. The base class still holds the full
        two-dimensional masked array, which is what 3.10 returns once the
        deprecation expires, so it is read from there; matplotlib itself
        reads around the same compression in ``_get_unmasked_polys``.

        Parameters
        ----------
        sm : ScalarMappable
            The artist that drew the grid.

        Returns
        -------
        numpy.ndarray or None
            Its array, in the shape the caller gave it, or ``None`` when it
            has none.
        """
        if isinstance(sm, PolyQuadMesh):
            return ScalarMappable.get_array(sm)
        return sm.get_array()

    @staticmethod
    def _cell(value: float) -> float | None:
        """
        One cell's value, or ``None`` where it has none.

        A NaN in the input and a masked cell both arrive here as NaN, and
        neither is a reading; an infinite value is no reading either, and
        ``json.dumps`` spells it ``Infinity``. Emitted as it stands, a NaN is
        written as a bare ``NaN`` token -- legal JavaScript, invalid JSON -- and the
        core parses the SVG's ``maidr`` attribute with ``JSON.parse``, so one
        such cell stops the chart initializing at all (#427, #696).

        ``None`` serializes to ``null``, which ``HeatmapData.points`` is typed
        to carry and the core's ``toBarValue`` reads as a gap: it stays out of
        the range, sounds as the empty tone and announces as "missing". The
        same rule ``barplot._magnitude`` and ``hexbinplot._count`` apply.

        Parameters
        ----------
        value : float
            The cell's value after formatting.

        Returns
        -------
        float or None
            The value, or ``None`` for a cell without one.
        """
        return value if math.isfinite(value) else None


def _held_edges(image: AxesImage, key: MaidrKey) -> np.ndarray | None:
    """
    The x or y edges an image of uneven cells holds, paired with its array.

    ``pcolorfast`` draws a grid of uneven cells as a ``PcolorImage``, which
    keeps its edges in ``_Ax`` and ``_Ay`` (``NonUniformImage`` keeps its
    cell centres there) and has no public getter for them; matplotlib 3.9.4
    and 3.11.2 both hold them so. ``set_data`` sorts them increasing and
    turns the array round to match, so column 0 of ``get_array()`` is at
    ``_Ax[0]`` and row 0 at ``_Ay[0]`` whatever order the caller gave --
    while ``get_extent()`` keeps the caller's order: measured, edges
    ``[7, 4, 3, 1, 0]`` are held as ``[0, 1, 3, 4, 7]`` with an extent
    starting at 7. Read defensively, being private: anything but an
    increasing run of finite numbers is no answer.

    Parameters
    ----------
    image : AxesImage
        The image.
    key : MaidrKey
        Which axis, ``X`` or ``Y``.

    Returns
    -------
    numpy.ndarray or None
        The edges (or centres), lowest first; ``None`` for an ``AxesImage``
        itself, whose cells are even, or when the image does not hold them.
    """
    if type(image) is AxesImage:
        return None
    held = getattr(image, "_Ax" if key == MaidrKey.X else "_Ay", None)
    try:
        edges = np.asarray(held, dtype=float)
    except (TypeError, ValueError):
        return None
    if (
        edges.ndim != 1
        or edges.size < 1
        or not np.all(np.isfinite(edges))
        or np.any(np.diff(edges) <= 0)
    ):
        return None
    return edges


def held_turned_over(sm: Any) -> tuple[bool, bool]:
    """
    Whether the artist holds its rows, and its columns, turned over from the call.

    Only ``pcolorfast`` with uneven, decreasing edges does: ``PcolorImage``
    sorts its edges and turns the array round to match, while ``get_extent()``
    keeps the caller's order (see :func:`_held_edges`).

    Parameters
    ----------
    sm : Any
        The artist that drew the grid.

    Returns
    -------
    tuple of bool
        For the rows, then the columns.
    """
    if not isinstance(sm, PcolorImage):
        return False, False
    left, right, bottom, top = (float(edge) for edge in sm.get_extent())
    return bottom > top, left > right


def grid_shape(sm: Any) -> tuple[int, int] | None:
    """
    How many rows and columns of values an artist holds.

    Parameters
    ----------
    sm : Any
        The mesh or image a call drew.

    Returns
    -------
    tuple of int or None
        ``(rows, columns)``, or ``None`` when it holds no grid.
    """
    array = None if sm is None else HeatPlot._array_of(sm)
    if array is None:
        return None
    if array.ndim == 1 and isinstance(sm, (QuadMesh, PolyQuadMesh)):
        # Coordinates shape is (M + 1, N + 1).
        rows, columns, _ = ma.shape(sm.get_coordinates())
        return rows - 1, columns - 1
    return (array.shape[0], array.shape[1]) if array.ndim == 2 else None


def _image_column_ends(image: AxesImage) -> tuple[float, float]:
    """
    The x edges an image's column 0 and last column are drawn against.

    The extent's first two numbers, in that order, whatever the image's
    ``origin`` (which turns rows over, not columns) -- except for an image
    of uneven cells, whose array is paired with its held edges rather than
    with the extent (see :func:`_held_edges`). A ``PcolorImage`` whose edges
    cannot be read is still held increasing, so column 0 is against the
    lower x end of the extent (see :func:`_held_increasing`).

    Parameters
    ----------
    image : AxesImage
        The image.

    Returns
    -------
    tuple of float
        The edge column 0 is drawn against, then the edge the last one is.
    """
    edges = _held_edges(image, MaidrKey.X)
    if edges is not None:
        return float(edges[0]), float(edges[-1])
    left, right, _, _ = (float(edge) for edge in image.get_extent())
    if _held_increasing(image):
        return min(left, right), max(left, right)
    return left, right


def _image_row_ends(image: AxesImage) -> tuple[float, float]:
    """
    The y edges an image's row 0 and last row are drawn against, in data.

    ``get_extent()`` names its ends bottom-then-top whichever way up the
    image is drawn, so which of them row 0 sits against comes from ``origin``
    and not from their order. Measured on a 2 x 3: ``origin="upper"`` gives
    (-0.5, 2.5, 1.5, -0.5) and ``origin="lower"`` gives (-0.5, 2.5, -0.5,
    1.5), and row 0 is at -0.5 in both. The subclasses ``pcolorfast`` returns
    for unevenly spaced edges (``PcolorImage``) report ``origin="upper"`` but
    draw row 0 against their lowest y edge, which they hold (see
    :func:`_held_edges`): measured on matplotlib 3.11 by the colour of the
    pixels at the top of the axes. Without the held edges, the lower y end
    of the extent stands in for it (see :func:`_held_increasing`).

    Parameters
    ----------
    image : AxesImage
        The image.

    Returns
    -------
    tuple of float
        The edge row 0 is drawn against, then the edge the last row is.
    """
    edges = _held_edges(image, MaidrKey.Y)
    if edges is not None:
        return float(edges[0]), float(edges[-1])
    _, _, bottom, top = (float(edge) for edge in image.get_extent())
    if _held_increasing(image):
        return min(bottom, top), max(bottom, top)
    if type(image) is AxesImage and image.origin == "upper":
        return top, bottom
    return bottom, top


def _held_increasing(image: AxesImage) -> bool:
    """
    Whether the image holds its array in the order its edges increase.

    ``PcolorImage.set_data`` sorts the edges it is given increasing and turns
    the array round to match (matplotlib 3.9.4 and 3.11.2, read in the
    source and measured by pixel colour), so column 0 is drawn against the
    lowest x edge and row 0 against the lowest y edge whatever order the
    caller gave. ``get_extent()`` keeps the caller's order, so where the held
    edges cannot be read (see :func:`_held_edges`) the order is taken from
    the lower and upper ends of the extent, not from its order. Measured
    before this was read so, with ``_Ax`` and ``_Ay`` deleted: decreasing x
    edges, decreasing y edges, both, and both with the axes inverted came out
    with the columns, the rows or both the wrong way round.

    ``NonUniformImage`` keeps its centres in the caller's order and is not
    covered.

    Parameters
    ----------
    image : AxesImage
        The image.

    Returns
    -------
    bool
        True for a ``PcolorImage``.
    """
    return isinstance(image, PcolorImage)


def _display_mean(sm: ScalarMappable, points: np.ndarray, axis: int) -> float:
    """
    Where some points of an artist are drawn along one display axis, on
    average; NaN when none of them lands anywhere finite.

    Parameters
    ----------
    sm : ScalarMappable
        The artist, whose transform takes the points to the display.
    points : numpy.ndarray
        Points in the artist's coordinates, shape ``(n, 2)``.
    axis : int
        0 for display x, which grows to the right; 1 for display y, which
        grows upwards.

    Returns
    -------
    float
        The mean, or NaN. Every comparison with NaN is False, so a grid
        drawn nowhere finite is left in the artist's order.
    """
    drawn = sm.get_transform().transform(points)[:, axis]
    drawn = drawn[np.isfinite(drawn)]
    return float(drawn.mean()) if drawn.size else math.nan


def _turn_mesh_over(
    tree: Any, gid: str, shape: tuple[int, int], rows: bool, columns: bool
) -> None:
    """
    Put a mesh's cell paths in the order its cells are emitted.

    matplotlib writes one ``<path>`` per cell into the mesh's group, row by
    row from the artist's row 0, and maidr.js pairs the ``k``-th of them
    with cell ``k`` of ``data.points``, read the same way. When the rows or
    the columns are emitted turned over, the paths are put in that order
    too, each into a slot another path held, so the outline lands on the
    cell being announced: emitted cell ``(i, j)`` is the artist's
    ``(R - 1 - i if rows else i, C - 1 - j if columns else j)``. Cells of one
    mesh do not overlap, so only the order their shared edges are stroked in
    changes.

    A group that is not found once, or whose paths are not one per cell --
    ``pcolor`` leaves masked cells out, ``shading="gouraud"`` draws
    triangles -- is left as drawn: maidr.js does not pair such a group with
    the grid either.

    Parameters
    ----------
    tree : lxml.etree._Element
        The rendered SVG, modified in place.
    gid : str
        The mesh's gid, which matplotlib writes as its group's ``id``.
    shape : tuple of int
        The grid's rows and columns.
    rows, columns : bool
        Whether the rows, and the columns, were emitted turned over.
    """
    count, cols = shape
    groups = tree.xpath("//*[local-name()='g'][@id=$gid]", gid=gid)
    if len(groups) != 1:
        return
    paths = [
        child
        for child in groups[0]
        if isinstance(child.tag, str) and etree.QName(child).localname == "path"
    ]
    if len(paths) != count * cols:
        return
    row_order = range(count - 1, -1, -1) if rows else range(count)
    column_order = range(cols - 1, -1, -1) if columns else range(cols)
    turned = [paths[r * cols + c] for r in row_order for c in column_order]
    # Every slot is marked before anything moves, as `_order_tagged_groups`
    # does: an index shifts as soon as a sibling ahead of it moves.
    slots = []
    for path in paths:
        slot = etree.Comment("maidr slot")
        path.addprevious(slot)
        slots.append(slot)
    for slot, path in zip(slots, turned):
        slot.getparent().replace(slot, path)


def _place_upright(image: Any) -> bool:
    """
    Restate an ``<image>`` matplotlib wrote so its attributes are its box.

    matplotlib places an image with its ``transform``, in one of two forms
    (``RendererSVG.draw_image``):

    - resampled, the default: ``transform="scale(1 -1) translate(0 -h)"``
      with ``x``, ``y``, ``width`` and ``height``. The picture is drawn upside
      down and flipped into place, so ``y`` is measured in the flipped frame:
      the box's top is at ``-y``.
    - unsampled, for ``interpolation="none"``: ``transform="matrix(a 0 0 d e
      f)"`` with the picture's own ``width`` and ``height`` in pixels and no
      ``x`` or ``y``. The box runs from ``e`` to ``e + a * width`` across and
      from ``f`` to ``f + d * height`` down, either way round.

    Either becomes ``x``, ``y``, ``width`` and ``height`` giving the box, and
    a ``transform`` holding only the flip about the box's middle the picture
    needs, if any, so every point of it lands where it did. The unsampled
    form also takes ``preserveAspectRatio="none"``, since its picture is
    stretched into a box of another shape. Anything else is left as it was.

    Parameters
    ----------
    image : lxml.etree._Element
        The ``<image>`` element, modified in place.

    Returns
    -------
    bool
        True when the image was restated; False when it was in neither form.
    """
    transform = image.get("transform", "")
    numbers = [float(number) for number in _NUMBER.findall(transform)]
    try:
        width = float(image.get("width"))
        height = float(image.get("height"))
    except (TypeError, ValueError):
        return False

    if transform.startswith("scale(") and len(numbers) == 4:
        sx, sy, tx, ty = numbers
        if (sx, sy, tx) != (1.0, -1.0, 0.0) or not math.isclose(ty, -height):
            return False
        try:
            x = float(image.get("x", 0))
            y = -float(image.get("y", 0))
        except ValueError:
            return False
        flips = (False, True)
    elif transform.startswith("matrix(") and len(numbers) == 6:
        a, b, c, d, e, f = numbers
        if b != 0 or c != 0 or a == 0 or d == 0:
            return False
        x, y = min(e, e + a * width), min(f, f + d * height)
        width, height = abs(a) * width, abs(d) * height
        flips = (a < 0, d < 0)
        image.set("preserveAspectRatio", "none")
    else:
        return False

    image.set("x", _number(x))
    image.set("y", _number(y))
    image.set("width", _number(width))
    image.set("height", _number(height))
    if any(flips):
        # A flip about the box's middle takes a point at u across the box to
        # 2 * x + width - u, and likewise down it.
        sx, tx = (-1, 2 * x + width) if flips[0] else (1, 0.0)
        sy, ty = (-1, 2 * y + height) if flips[1] else (1, 0.0)
        image.set("transform", f"matrix({sx} 0 0 {sy} {_number(tx)} {_number(ty)})")
    else:
        del image.attrib["transform"]
    return True


def _number(value: float) -> str:
    """
    One coordinate, written as matplotlib's SVG backend writes it.

    Parameters
    ----------
    value : float
        The coordinate.

    Returns
    -------
    str
        Six decimals at most, with trailing zeros dropped.
    """
    text = f"{value:f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text
