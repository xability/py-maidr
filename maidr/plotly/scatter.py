from __future__ import annotations

import math
import re
from typing import Any

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType
from maidr.plotly.plotly_plot import (
    PlotlyPlot,
    as_list,
    axis_title,
    colorbar_title,
    paired_axes,
    plain_text,
    title_text,
)
from maidr.plotly.step_shape import renders_through_webgl

#: The marker attributes a numeric third variable can ride on, in the order
#: they are tried: the colour scale first and the marker size second, which
#: is the precedence the matplotlib reader gives ``c=`` over ``s=``.
_DEPTH_SOURCES = ("color", "size")


def _numeric_column(values: Any) -> list | None:
    """
    A marker attribute as one number per point, or None when it is not data.

    A constant (``marker.size=12``), a colour string and an array of colour
    strings are styling: the data that chose them is not in them. A numeric
    array is the data itself -- plotly maps ``marker.color`` through the
    colour scale and scales ``marker.size`` by ``sizeref`` when it draws, and
    leaves the array as the author gave it.

    Parameters
    ----------
    values : Any
        ``marker.color`` or ``marker.size``: a scalar, a list, a numpy array
        or plotly's typed-array spec.

    Returns
    -------
    list or None
        The numbers, with None where a point has no finite value, or None
        when the attribute is not a numeric array with a value in it.
    """
    column = []
    for value in as_list(values):
        value = PlotlyPlot._to_native(value)
        if value is None:
            column.append(None)
        elif isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        else:
            column.append(value if math.isfinite(value) else None)
    return column if any(value is not None for value in column) else None


def _depth_label(trace: dict, layout: dict, source: str) -> str:
    """
    The name of the variable a numeric ``marker.color`` or ``marker.size`` holds.

    A colour scale is named by its colour bar, the trace's own or the shared
    ``layout.coloraxis`` it points at. Marker size has no legend in plotly,
    so its name is read from the hover template, where ``plotly.express``
    writes ``<column>=%{marker.size}`` (and ``%{marker.color}`` likewise).

    Parameters
    ----------
    trace : dict
        The scatter trace.
    layout : dict
        The figure's layout dictionary.
    source : str
        ``"color"`` or ``"size"``.

    Returns
    -------
    str
        The variable's name, or ``"Color"``/``"Size"`` when the chart names
        none.
    """
    marker = trace.get("marker") or {}
    label = ""
    if source == "color":
        shared = layout.get(marker.get("coloraxis") or "") or {}
        label = plain_text(colorbar_title(marker) or colorbar_title(shared))
    if not label:
        named = re.search(
            r"(?:^|<br>)([^<>={}]+)=%\{marker\." + source + r"(?::[^}]*)?\}",
            trace.get("hovertemplate") or "",
        )
        label = plain_text(named.group(1)) if named else ""
    return label.strip() or source.capitalize()


def legend_grouping(traces: list[dict]) -> list[dict]:
    """
    The traces of one subplot that are the groups of one scatter.

    ``px.scatter(..., color="species")`` draws one markers-only trace per
    species, each named for it. Those are one cloud of points split by a
    legend, and maidr.js reads them as one from a single ``point`` layer
    whose points say which group they are in. A trace is taken as a group
    when it carries a name; one without is a scatter of its own.

    Nothing is grouped unless it can be done exactly:

    - fewer than two named traces are not a grouping;
    - two traces sharing a name are not told apart by it;
    - SVG and WebGL traces do not share elements a selector could name;
    - a trace drawing no markers (``mode="text"``) or holding a point
      without a position has fewer ``.point`` elements than points, and one
      selector over several traces would carry that shift into the next.

    Parameters
    ----------
    traces : list of dict
        The drawn markers-only scatter traces of one subplot, in trace order.

    Returns
    -------
    list of dict
        The traces to merge into one layer, in trace order, or an empty list.
    """
    named = [trace for trace in traces if _group_name(trace)]
    names = [_group_name(trace) for trace in named]
    if len(named) < 2 or len(set(names)) != len(names):
        return []
    if len({renders_through_webgl(trace) for trace in named}) != 1:
        return []
    for trace in named:
        if "markers" not in (trace.get("mode") or ""):
            return []
        for values in paired_axes(trace):
            if any(v is None or v != v for v in map(PlotlyPlot._to_native, values)):
                return []
    return named


def _group_name(trace: dict) -> str:
    """The legend name of a trace, as text, or an empty string."""
    name = trace.get("name")
    return plain_text(name).strip() if isinstance(name, str) else ""


class PlotlyScatterPlot(PlotlyPlot):
    """Extract data from a Plotly scatter trace with mode='markers'."""

    def __init__(
        self,
        trace: dict,
        layout: dict,
        *,
        scatter_position: int | None = None,
        grouped: list[tuple[dict, int]] | None = None,
        **kwargs: str,
    ) -> None:
        """
        Parameters
        ----------
        trace : dict
            A plotly ``scatter`` or ``scattergl`` trace drawing markers only.
        layout : dict
            The figure's layout dictionary.
        scatter_position : int, optional
            The trace's zero-based position among the scatter-family traces
            plotly draws into the subplot's ``scatterlayer``, as
            ``PlotlyMaidr._extract_plots`` numbers them for lines. None when
            the caller cannot know it -- ``PlotlyPlotFactory`` sees one
            trace -- and the selector then names every marker on the
            subplot, which is this trace's only when it is the only one.
        grouped : list of (dict, int), optional
            Every trace of the legend grouping this layer reads, ``trace``
            first among them, each with its ``scatter_position``; see
            :func:`legend_grouping`. The layer then holds all their points
            in trace order, each naming its trace as its ``zGroup``.
        **kwargs : str
            The subplot's axis names.
        """
        if scatter_position is not None:
            PlotlyPlot._validate_scatter_positions([scatter_position], 1)
        self._scatter_position = scatter_position
        #: The traces read, in the order plotly draws them, with the
        #: position each takes in the ``scatterlayer``.
        self._members: list[tuple[dict, int | None]] = (
            list(grouped) if grouped else [(trace, scatter_position)]
        )
        #: The legend's names, one per member, or empty for an ungrouped
        #: scatter. `levels` starts as the same list and is widened by
        #: `PlotlyMaidr._extract_plots` to the whole figure's legend, so a
        #: group keeps its instrument from one facet to the next.
        self._names = [_group_name(t) for t, _ in self._members] if grouped else []
        self.levels: list[str] = list(self._names)
        super().__init__(trace, layout, PlotType.SCATTER, **kwargs)
        self._depth = self._read_depth()

    @property
    def legend(self) -> str:
        """The layout key of the legend this layer's traces are listed in."""
        return self._trace.get("legend") or "legend"

    def _read_depth(self) -> tuple[str, list[list | None]] | None:
        """
        The numeric third variable the markers show, and what it is called.

        Read from the first of ``marker.color`` and ``marker.size`` that is a
        numeric array on any trace of the layer; see :func:`_numeric_column`.

        Returns
        -------
        tuple of (str, list) or None
            The variable's name and one column per trace -- None for a trace
            that carries none -- or None when no trace has one.
        """
        for source in _DEPTH_SOURCES:
            columns = [
                _numeric_column((trace.get("marker") or {}).get(source))
                for trace, _ in self._members
            ]
            for (trace, _), column in zip(self._members, columns):
                if column is not None:
                    return _depth_label(trace, self._layout, source), columns
        return None

    def render(self) -> dict:
        """
        The base schema, plus the legend of a grouped scatter.

        ``scatterGroups`` is what maidr.js (5.2 and later) orders the groups'
        instruments and views by, and ``label`` names the variable the groups
        are levels of -- the legend's title, when the chart gives one.
        """
        schema = super().render()
        if self._names:
            legend: dict = {MaidrKey.LEVELS: list(self.levels)}
            block = self._layout.get(self.legend) or {}
            label = plain_text(title_text(block.get("title"))).strip()
            if label:
                legend = {MaidrKey.LABEL: label, **legend}
            schema[MaidrKey.SCATTER_GROUPS] = legend
        return schema

    def _get_selector(self) -> str:
        """
        Return the selector matching this trace's rendered marker elements.

        Plotly draws each scatter-family trace of a subplot as one
        ``g.trace.scatter`` child of its ``scatterlayer``, its markers as
        ``path.point`` inside it, so ``:nth-child`` of the trace's group
        names this trace's markers alone. Measured in Chromium on
        ``px.scatter(frame, x, y, color=...)`` with three colours:
        ``.trace.scatter .point`` matched all 7 markers for every layer,
        while ``.scatterlayer > .trace.scatter:nth-child(k) .point`` matched
        2, 3 and 2 -- each layer's own. A lines-only trace takes a group too
        (holding no ``.point``), and so does a lines-and-markers one, so the
        position counts every scatter-family trace plotly draws, as a line's
        does. The outline copies maidr.js makes are appended to the
        ``scatterlayer`` itself, after every trace group and outside them,
        so they neither move the count nor match.

        A ``scattergl`` trace gets none. Its markers are painted into the
        subplot's shared ``<canvas>``, so there is no ``.point`` element to
        match — and a selector that resolves to nothing is a highlight that
        silently never appears.

        A grouped layer names each of its traces' groups in one
        comma-separated selector. ``querySelectorAll`` returns the matches of
        a selector list in document order, which is trace order, and that is
        the order the layer's points are in.

        Returns
        -------
        str
            A CSS selector, or an empty string for a WebGL trace.
        """
        if renders_through_webgl(self._trace):
            return ""
        if self._scatter_position is None and not self._names:
            return f"{self._subplot_css_prefix()}.trace.scatter .point"
        return ", ".join(
            f"{self._subplot_css_prefix()}.scatterlayer > "
            f".trace.scatter:nth-child({position + 1}) .point"
            for _, position in self._members
        )

    def _extract_axes_data(self) -> dict:
        """Extract axes data as canonical per-axis ``AxisConfig`` objects.

        Always returns per-axis objects with ``label`` (and ``format`` when
        available). When the grid navigation preconditions hold (linear
        scales, uniform ticks, valid bounds), ``min``, ``max``, and
        ``tickStep`` are additionally included on both axes. If any
        precondition fails, those numeric fields are omitted, and maidr.js
        cuts the grid from the points instead; a logarithmic axis carries
        ``scale: "log"`` for that.
        """
        xaxis = self._layout.get(self._xaxis_name, {})
        yaxis = self._layout.get(self._yaxis_name, {})

        # Get labels
        x_label = axis_title(self._layout, self._xaxis_name) or "X"
        y_label = axis_title(self._layout, self._yaxis_name) or "Y"

        # Per-axis format (nested into each AxisConfig).
        format_config = self._extract_format(xaxis, yaxis) or {}
        x_fmt = format_config.get("x")
        y_fmt = format_config.get("y")

        # Get range: explicit from layout OR compute from trace data.
        # Through `paired_axes`, so a trace that omits an axis is measured
        # over the positions plotly generates for it rather than over an
        # empty list. Reading the raw arrays left `x_min`/`x_max` at `None`
        # for such a trace, which fails the grid precondition below and
        # silently drops `min`/`max`/`tickStep` -- announcing points the
        # axes then claimed no range for (#418).
        # Over every trace of the layer, so a grouped scatter's grid spans
        # all of its groups and not the first.
        x_data: list = []
        y_data: list = []
        for trace, _ in self._members:
            x_values, y_values = paired_axes(trace)
            x_data.extend(x_values)
            y_data.extend(y_values)
        x_min, x_max = self._get_axis_range(xaxis, x_data)
        y_min, y_max = self._get_axis_range(yaxis, y_data)

        # Get tick step from dtick (linear mode) or tickvals (array mode)
        x_tick_step = self._get_tick_step(xaxis)
        y_tick_step = self._get_tick_step(yaxis)

        # If grid config is invalid, emit bare AxisConfig objects (no
        # min/max/tickStep). This keeps the canonical per-axis shape.
        # The measurement the markers' colour or size shows, named on `z`.
        depth = (
            {MaidrKey.Z: self._axis_config(label=self._depth[0])}
            if self._depth
            else {}
        )

        if not self._is_valid_grid_config(
            xaxis, yaxis, x_min, x_max, x_tick_step, y_min, y_max, y_tick_step
        ):
            return {
                MaidrKey.X: self._axis_config(
                    label=x_label,
                    format=x_fmt,
                    scale="log" if xaxis.get("type") == "log" else None,
                ),
                MaidrKey.Y: self._axis_config(
                    label=y_label,
                    format=y_fmt,
                    scale="log" if yaxis.get("type") == "log" else None,
                ),
                **depth,
            }

        return {
            **depth,
            MaidrKey.X: self._axis_config(
                label=x_label,
                min=float(x_min),
                max=float(x_max),
                tick_step=float(x_tick_step),
                format=x_fmt,
            ),
            MaidrKey.Y: self._axis_config(
                label=y_label,
                min=float(y_min),
                max=float(y_max),
                tick_step=float(y_tick_step),
                format=y_fmt,
            ),
        }

    @staticmethod
    def _get_axis_range(axis: dict, data: list) -> tuple[float | None, float | None]:
        """Get axis range from layout or compute from data.

        Parameters
        ----------
        axis : dict
            Plotly axis configuration dict.
        data : list
            Data points for this axis from the trace.

        Returns
        -------
        tuple[float | None, float | None]
            (min, max) tuple, or (None, None) if unavailable.
        """
        # Try explicit range from layout first
        axis_range = axis.get("range")
        if axis_range and len(axis_range) >= 2:
            try:
                return float(axis_range[0]), float(axis_range[1])
            except (TypeError, ValueError):
                pass

        # Fall back to data min/max
        if data:
            try:
                numeric_data = [float(v) for v in data if v is not None]
                if numeric_data:
                    return min(numeric_data), max(numeric_data)
            except (TypeError, ValueError):
                pass

        return None, None

    @staticmethod
    def _get_tick_step(axis: dict) -> float | None:
        """Compute tick step from Plotly axis configuration.

        Parameters
        ----------
        axis : dict
            Plotly axis configuration dict.

        Returns
        -------
        float | None
            The tick interval if determinable, otherwise None.
        """
        # Method 1: dtick (if tickmode is 'linear' or dtick is explicitly set)
        dtick = axis.get("dtick")
        if dtick is not None:
            try:
                return float(dtick)
            except (TypeError, ValueError):
                pass

        # Method 2: Compute from tickvals (if tickmode is 'array'). Through
        # `as_list`, because a numpy `tickvals` is exported as a typed-array
        # spec whose two keys pass the length test and then fail `float`,
        # which silently dropped the grid from both axes.
        tickvals = as_list(axis.get("tickvals"))
        if len(tickvals) >= 2:
            try:
                vals = [float(v) for v in tickvals]
                diffs = [vals[i + 1] - vals[i] for i in range(len(vals) - 1)]
                # Check if uniformly spaced
                if diffs and all(abs(d - diffs[0]) < 1e-9 for d in diffs):
                    return diffs[0]
            except (TypeError, ValueError, IndexError):
                pass

        return None

    def _is_valid_grid_config(
        self,
        xaxis: dict,
        yaxis: dict,
        x_min: float | None,
        x_max: float | None,
        x_tick_step: float | None,
        y_min: float | None,
        y_max: float | None,
        y_tick_step: float | None,
    ) -> bool:
        """Validate that all grid navigation parameters are present and sane.

        Checks:
        - Both axes must be linear (not 'log', 'date', 'category').
        - All 6 numeric values present (not None).
        - min < max for both axes.
        - tickStep > 0 for both axes.
        - tickStep <= (max - min) for both axes (at least 1 bin).
        """
        # Both axes must be linear scale
        x_type = xaxis.get("type", "linear")
        y_type = yaxis.get("type", "linear")
        if x_type not in (None, "-", "linear") or y_type not in (None, "-", "linear"):
            return False

        # All values must be present
        if any(v is None for v in [x_min, x_max, x_tick_step, y_min, y_max, y_tick_step]):
            return False

        # min < max
        if x_min >= x_max or y_min >= y_max:
            return False

        # tickStep > 0
        if x_tick_step <= 0 or y_tick_step <= 0:
            return False

        # tickStep <= range (at least 1 bin)
        if x_tick_step > (x_max - x_min) or y_tick_step > (y_max - y_min):
            return False

        return True

    def _extract_plot_data(self) -> list[dict]:
        """
        One entry per point, trace by trace, in the order plotly draws them.

        A point carries ``z`` when the layer has a numeric third variable
        and the point a finite value of it -- the key is left out otherwise,
        never sent empty -- and ``zGroup``, its trace's legend name, when the
        layer is a grouped scatter.
        """
        kx, ky = MaidrKey.X.value, MaidrKey.Y.value
        kz, kgroup = MaidrKey.Z.value, MaidrKey.Z_GROUP.value
        points: list[dict] = []
        for index, (trace, _) in enumerate(self._members):
            x, y = paired_axes(trace)
            start = len(points)
            points.extend(
                {kx: xv, ky: yv} for xv, yv in zip(self._natives(x), self._natives(y))
            )
            column = self._depth[1][index] if self._depth else None
            for point, value in zip(points[start:], column or []):
                if value is not None:
                    point[kz] = value
            if self._names:
                for point in points[start:]:
                    point[kgroup] = self._names[index]
        return points
