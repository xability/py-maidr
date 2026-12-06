from __future__ import annotations

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType
from maidr.plotly.plotly_plot import PlotlyPlot, as_list, axis_title, paired_axes
from maidr.plotly.step_shape import renders_through_webgl


class PlotlyScatterPlot(PlotlyPlot):
    """Extract data from a Plotly scatter trace with mode='markers'."""

    def __init__(
        self,
        trace: dict,
        layout: dict,
        *,
        scatter_position: int | None = None,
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
        **kwargs : str
            The subplot's axis names.
        """
        if scatter_position is not None:
            PlotlyPlot._validate_scatter_positions([scatter_position], 1)
        self._scatter_position = scatter_position
        super().__init__(trace, layout, PlotType.SCATTER, **kwargs)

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

        Returns
        -------
        str
            A CSS selector, or an empty string for a WebGL trace.
        """
        if renders_through_webgl(self._trace):
            return ""
        if self._scatter_position is None:
            return f"{self._subplot_css_prefix()}.trace.scatter .point"
        return (
            f"{self._subplot_css_prefix()}.scatterlayer > "
            f".trace.scatter:nth-child({self._scatter_position + 1}) .point"
        )

    def _extract_axes_data(self) -> dict:
        """Extract axes data as canonical per-axis ``AxisConfig`` objects.

        Always returns per-axis objects with ``label`` (and ``format`` when
        available). When the grid navigation preconditions hold (linear
        scales, uniform ticks, valid bounds), ``min``, ``max``, and
        ``tickStep`` are additionally included on both axes. If any
        precondition fails, those numeric fields are omitted (silently
        disabling grid navigation) while still complying with the canonical
        axes shape.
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
        x_data, y_data = paired_axes(self._trace)
        x_min, x_max = self._get_axis_range(xaxis, x_data)
        y_min, y_max = self._get_axis_range(yaxis, y_data)

        # Get tick step from dtick (linear mode) or tickvals (array mode)
        x_tick_step = self._get_tick_step(xaxis)
        y_tick_step = self._get_tick_step(yaxis)

        # If grid config is invalid, emit bare AxisConfig objects (no
        # min/max/tickStep). This keeps the canonical per-axis shape.
        if not self._is_valid_grid_config(
            xaxis, yaxis, x_min, x_max, x_tick_step, y_min, y_max, y_tick_step
        ):
            return {
                MaidrKey.X: self._axis_config(label=x_label, format=x_fmt),
                MaidrKey.Y: self._axis_config(label=y_label, format=y_fmt),
            }

        return {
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
        x, y = paired_axes(self._trace)
        kx, ky = MaidrKey.X.value, MaidrKey.Y.value
        return [
            {kx: xv, ky: yv} for xv, yv in zip(self._natives(x), self._natives(y))
        ]
