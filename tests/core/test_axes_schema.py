"""Tests that the canonical ``axes`` payload shape is emitted by real plots.

The MAIDR schema's ``axes`` object must follow the canonical per-axis form:

- Keys are a subset of ``{x, y, z}``.
- Each value is an ``AxisConfig`` dict (never a bare string).
- ``format``/``min``/``max``/``tickStep``/``fill``/``level`` never appear as
  siblings of ``x``/``y``/``z``.

These tests exercise real matplotlib/seaborn emitters end-to-end so the
contract is enforced without a runtime validator.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import seaborn as sns  # noqa: E402

import maidr  # noqa: F401,E402  # activates patches
from maidr.core.figure_manager import FigureManager  # noqa: E402


FORBIDDEN_TOP_LEVEL_KEYS = ("format", "min", "max", "tickStep", "fill", "level")
ALLOWED_AXIS_CONFIG_KEYS = {"label", "min", "max", "tickStep", "format", "scale"}


def _stringify_keys(d: dict) -> dict:
    """Normalize MaidrKey enum keys to plain strings for assertions."""
    out = {}
    for k, v in d.items():
        key = k.value if hasattr(k, "value") else k
        out[key] = _stringify_keys(v) if isinstance(v, dict) else v
    return out


def _first_schema(fig) -> dict:
    m = FigureManager.get_maidr(fig)
    plot = m._plots[0]
    return _stringify_keys(plot.schema)


def _assert_canonical_axes(axes: dict) -> None:
    """Assert an ``axes`` dict adheres to the canonical contract."""
    assert isinstance(axes, dict), f"axes must be a dict, got {type(axes).__name__}"

    # Keys are a subset of {x, y, z}.
    assert set(axes.keys()) <= {"x", "y", "z"}, f"unexpected axes keys: {axes.keys()}"

    # No forbidden sibling keys.
    for forbidden in FORBIDDEN_TOP_LEVEL_KEYS:
        assert forbidden not in axes, (
            f"'{forbidden}' must not be a sibling of x/y/z"
        )

    # Each value is an AxisConfig dict with only allowed keys.
    for axis_key, cfg in axes.items():
        assert isinstance(cfg, dict), (
            f"axes['{axis_key}'] must be a dict, got {type(cfg).__name__}"
        )
        for cfg_key in cfg.keys():
            assert cfg_key in ALLOWED_AXIS_CONFIG_KEYS, (
                f"axes['{axis_key}']['{cfg_key}'] is not an allowed AxisConfig key"
            )


class TestMatplotlibCanonicalShape:
    def test_bar(self):
        fig, ax = plt.subplots()
        try:
            ax.bar(["a", "b", "c"], [1, 2, 3])
            ax.set_xlabel("Category")
            ax.set_ylabel("Count")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["x"]["label"] == "Category"
            assert axes["y"]["label"] == "Count"
        finally:
            plt.close(fig)

    def test_errorbar(self):
        fig, ax = plt.subplots()
        try:
            ax.errorbar([0, 1, 2], [4.2, 5.1, 7.3], yerr=0.5)
            ax.set_xlabel("Group")
            ax.set_ylabel("Response")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["x"]["label"] == "Group"
            assert axes["y"]["label"] == "Response"
        finally:
            plt.close(fig)

    def test_errorbar_horizontal_keeps_axes_screen_aligned(self):
        # The layer's data is orientation-invariant while its axis labels are
        # not, so the canonical shape has to hold for the orientation where
        # the two disagree, not only the one where they happen to line up.
        fig, ax = plt.subplots()
        try:
            ax.errorbar([4.2, 5.1, 7.3], ["a", "b", "c"], xerr=0.3)
            ax.set_xlabel("Response")
            ax.set_ylabel("Group")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["x"]["label"] == "Response"
            assert axes["y"]["label"] == "Group"
        finally:
            plt.close(fig)

    def test_stackplot(self):
        # A nested-data layer, whose series are lists of points rather than
        # points -- the canonical axes shape has to hold for that too.
        fig, ax = plt.subplots()
        try:
            ax.stackplot([1, 2, 3], [1.0, 2.0, 3.0], [2.0, 1.0, 4.0])
            ax.set_xlabel("Year")
            ax.set_ylabel("Revenue")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["x"]["label"] == "Year"
            assert axes["y"]["label"] == "Revenue"
        finally:
            plt.close(fig)

    def test_pointplot(self):
        # The same layer type reached by a different route: seaborn builds the
        # axes itself, so the canonical shape has to survive a chart this
        # package did not lay out.
        frame = pd.DataFrame({"g": ["a", "a", "b", "b"], "v": [1.0, 3.0, 5.0, 9.0]})
        fig, ax = plt.subplots()
        try:
            sns.pointplot(frame, x="g", y="v", ax=ax)
            ax.set_xlabel("Group")
            ax.set_ylabel("Response")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["x"]["label"] == "Group"
            assert axes["y"]["label"] == "Response"
        finally:
            plt.close(fig)

    def test_scatter_emits_per_axis_object(self):
        fig, ax = plt.subplots()
        try:
            ax.scatter([1, 2, 3], [4, 5, 6])
            ax.set_xlabel("X")
            ax.set_ylabel("Y")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert isinstance(axes["x"], dict)
            assert isinstance(axes["y"], dict)
            assert axes["x"]["label"] == "X"
            assert axes["y"]["label"] == "Y"
        finally:
            plt.close(fig)

    def test_step_keeps_level_names_out_of_axes(self):
        # A hypnogram carries its ordinal level names per point, never as
        # extra keys on the axes payload.
        fig, ax = plt.subplots()
        try:
            ax.step([0, 1, 2, 3], [4, 2, 1, 0], where="post")
            ax.set_yticks([0, 1, 2, 3, 4], labels=["N3", "N2", "N1", "REM", "Awake"])
            ax.set_xlabel("Time (h)")
            ax.set_ylabel("Sleep stage")
            schema = _first_schema(fig)

            _assert_canonical_axes(schema["axes"])
            assert schema["axes"]["x"]["label"] == "Time (h)"
            assert schema["axes"]["y"]["label"] == "Sleep stage"
            # stepDirection is a layer-level sibling of axes, not an axis key.
            assert schema["stepDirection"] == "hv"
        finally:
            plt.close(fig)

    def test_pie(self):
        # A pie has no scale, so its two axes name what a slice is and what
        # it measures -- still as AxisConfig objects, never bare strings.
        fig, ax = plt.subplots()
        try:
            ax.pie([30, 50, 20], labels=["Apples", "Bananas", "Cherries"])
            ax.set_xlabel("Fruit")
            ax.set_ylabel("Units")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["x"]["label"] == "Fruit"
            assert axes["y"]["label"] == "Units"
            assert "z" not in axes
        finally:
            plt.close(fig)

    def test_pie_without_authored_labels(self):
        fig, ax = plt.subplots()
        try:
            ax.pie([1, 2, 3])
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
        finally:
            plt.close(fig)

    def test_heatmap_has_z_axis_config(self):
        fig, ax = plt.subplots()
        try:
            data = np.arange(9).reshape(3, 3)
            sns.heatmap(data, ax=ax)
            ax.set_xlabel("Col")
            ax.set_ylabel("Row")
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert "z" in axes
            if "label" in axes["z"]:
                assert isinstance(axes["z"]["label"], str)
        finally:
            plt.close(fig)

    def test_no_format_sibling_with_currency_axis(self):
        from matplotlib.ticker import FuncFormatter

        fig, ax = plt.subplots()
        try:
            ax.bar(["a", "b"], [1000, 2000])
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: f"${v:,.0f}"))
            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            # If format was detected, it's nested inside y AxisConfig
            if isinstance(axes.get("y"), dict) and "format" in axes["y"]:
                assert isinstance(axes["y"]["format"], dict)
        finally:
            plt.close(fig)


class TestGroupedBarAxesZ:
    def test_extract_axes_has_z_from_legend(self):
        # Exercise GroupedBarPlot._extract_axes_data directly.
        from maidr.core.enum.plot_type import PlotType
        from maidr.core.plot.grouped_barplot import GroupedBarPlot

        fig, ax = plt.subplots()
        try:
            ax.bar(["A", "B"], [1, 2], label="g1")
            ax.bar(["A", "B"], [3, 4], label="g2")
            ax.set_xlabel("cat")
            ax.set_ylabel("val")
            ax.legend(title="grp")

            plot = GroupedBarPlot(ax, PlotType.DODGED)
            axes = _stringify_keys(plot._extract_axes_data())

            _assert_canonical_axes(axes)
            assert axes["z"]["label"] == "grp"
        finally:
            plt.close(fig)


class TestSharedAxisLabels:
    """Faceted/shared-axis plots must inherit the authored axis label.

    When ``sharey``/``sharex`` groups axes and the label is set on only one
    member (a common matplotlib idiom), the sibling axes must recover that
    label from the shared group instead of emitting the generic ``"Y"``/``"X"``
    placeholder. Mirrors the upstream maidr fix where a shared axis exported an
    empty/placeholder label.
    """

    def test_shared_ylabel_recovered_from_sibling(self):
        # Left column carries the y-label; right column shares the y-axis but
        # has no y-label of its own. Both must report the authored label.
        fig, axs = plt.subplots(1, 2, sharey=True)
        try:
            axs[0].plot([0, 1, 2], [1, 2, 3])
            axs[1].bar(["a", "b", "c"], [1, 2, 3])
            axs[0].set_ylabel("Values")

            left = _first_schema(fig)
            m = FigureManager.get_maidr(fig)
            right = _stringify_keys(m._plots[1].schema)

            assert left["axes"]["y"]["label"] == "Values"
            # Regression: previously this emitted the placeholder "Y".
            assert right["axes"]["y"]["label"] == "Values"
        finally:
            plt.close(fig)

    def test_shared_ylabel_recovered_from_figure_text(self):
        # A single shared y-label supplied via fig.text() on the left margin.
        fig, axs = plt.subplots(1, 2, sharey=True)
        try:
            axs[0].bar(["a", "b"], [1, 2])
            axs[1].bar(["a", "b"], [3, 4])
            fig.text(0.02, 0.5, "Shared Values", rotation="vertical")

            m = FigureManager.get_maidr(fig)
            right = _stringify_keys(m._plots[1].schema)

            assert right["axes"]["y"]["label"] == "Shared Values"
        finally:
            plt.close(fig)

    def test_shared_ylabel_recovered_from_supylabel(self):
        # A shared y-label supplied via fig.supylabel().
        fig, axs = plt.subplots(1, 2, sharey=True)
        try:
            axs[0].bar(["a", "b"], [1, 2])
            axs[1].bar(["a", "b"], [3, 4])
            fig.supylabel("Shared Values")

            m = FigureManager.get_maidr(fig)
            right = _stringify_keys(m._plots[1].schema)

            assert right["axes"]["y"]["label"] == "Shared Values"
        finally:
            plt.close(fig)

    def test_whitespace_only_sibling_label_falls_back_to_placeholder(self):
        # A blank (whitespace-only) sibling label must not short-circuit the
        # placeholder fallback.
        fig, axs = plt.subplots(1, 2, sharey=True)
        try:
            axs[0].bar(["a", "b"], [1, 2])
            axs[1].bar(["a", "b"], [3, 4])
            axs[0].set_ylabel("   ")

            m = FigureManager.get_maidr(fig)
            right = _stringify_keys(m._plots[1].schema)

            assert right["axes"]["y"]["label"] == "Y"
        finally:
            plt.close(fig)

    def test_a_caption_is_not_read_as_the_x_label_of_unshared_axes(self):
        """A bottom caption labels the figure, not anyone's x axis (#514).

        The margin scan exists for a faceted figure that labels the group
        once. Without a sharing condition it also fired here, and the
        caption was announced on every data point of both panels as if it
        were the x axis -- with nothing marking it as a guess.
        """
        # Deliberately no sharex/sharey: these two panels share nothing.
        fig, axs = plt.subplots(1, 2)
        try:
            axs[0].bar(["a", "b"], [1, 2])
            axs[1].bar(["a", "b"], [3, 4])
            fig.text(0.5, 0.02, "Milliseconds of overhead", ha="center")

            m = FigureManager.get_maidr(fig)
            for index in (0, 1):
                schema = _stringify_keys(m._plots[index].schema)
                assert schema["axes"]["x"]["label"] == "X"
        finally:
            plt.close(fig)

    def test_a_margin_text_is_not_read_as_the_y_label_of_unshared_axes(self):
        """The mirror of the case above, on the left margin."""
        fig, axs = plt.subplots(1, 2)
        try:
            axs[0].bar(["a", "b"], [1, 2])
            axs[1].bar(["a", "b"], [3, 4])
            fig.text(0.02, 0.5, "a note in the margin", rotation="vertical")

            m = FigureManager.get_maidr(fig)
            for index in (0, 1):
                schema = _stringify_keys(m._plots[index].schema)
                assert schema["axes"]["y"]["label"] == "Y"
        finally:
            plt.close(fig)

    def test_supxlabel_labels_an_axes_that_shares_with_nobody(self):
        """``supxlabel`` says what it means, so it needs no sharing.

        The distinction the sharing condition draws is between a text whose
        purpose is declared and one whose purpose is inferred from where it
        sits -- not between shared and unshared figures.
        """
        fig, ax = plt.subplots()
        try:
            ax.bar(["a", "b"], [1, 2])
            fig.supxlabel("Categories")
            fig.supylabel("Values")

            schema = _first_schema(fig)

            assert schema["axes"]["x"]["label"] == "Categories"
            assert schema["axes"]["y"]["label"] == "Values"
        finally:
            plt.close(fig)

    def test_a_faceted_figure_still_recovers_both_margin_labels(self):
        """The shape the margin scan was written for keeps working.

        ``example/facet-subplots/matplotlib/example_mpl_facet_bar_plot.py``
        is exactly this: a shared 2x2 whose axis labels are written once
        with ``fig.text`` in each margin.
        """
        fig, axs = plt.subplots(2, 2, sharex=True, sharey=True)
        try:
            for ax in axs.flat:
                ax.bar(["a", "b"], [1, 2])
            fig.text(0.5, 0.04, "Categories", ha="center", va="center")
            fig.text(0.04, 0.5, "Values", va="center", rotation="vertical")

            m = FigureManager.get_maidr(fig)
            labels = [
                (
                    _stringify_keys(plot.schema)["axes"]["x"]["label"],
                    _stringify_keys(plot.schema)["axes"]["y"]["label"],
                )
                for plot in m._plots
            ]

            assert labels == [("Categories", "Values")] * 4
        finally:
            plt.close(fig)

    def test_scatterplot_recovers_shared_ylabel(self):
        # Exercise ScatterPlot._extract_axes_data directly.
        from maidr.core.plot.scatterplot import ScatterPlot

        fig, axs = plt.subplots(1, 2, sharey=True)
        try:
            axs[0].scatter([1, 2, 3], [4, 5, 6])
            axs[1].scatter([1, 2, 3], [7, 8, 9])
            axs[0].set_ylabel("Values")

            plot = ScatterPlot(axs[1])
            axes = _stringify_keys(plot._extract_axes_data())

            _assert_canonical_axes(axes)
            assert axes["y"]["label"] == "Values"
        finally:
            plt.close(fig)

    def test_candlestickplot_recovers_shared_ylabel(self):
        # Exercise CandlestickPlot._extract_axes_data directly.
        from maidr.core.plot.candlestick import CandlestickPlot

        fig, axs = plt.subplots(2, 1, sharey=True)
        try:
            axs[0].set_ylabel("Price")

            plot = CandlestickPlot([axs[1]])
            axes = _stringify_keys(plot._extract_axes_data())

            _assert_canonical_axes(axes)
            assert axes["y"]["label"] == "Price"
        finally:
            plt.close(fig)

    def test_unlabeled_yaxis_still_falls_back_to_placeholder(self):
        # No y-label anywhere -> canonical placeholder is preserved.
        fig, ax = plt.subplots()
        try:
            ax.bar(["a", "b"], [1, 2])

            axes = _first_schema(fig)["axes"]

            _assert_canonical_axes(axes)
            assert axes["y"]["label"] == "Y"
        finally:
            plt.close(fig)


class TestFigureLevelCanonicalShape:
    """The figure-wide `axes` emitted at the top of the MAIDR schema is
    built via the same `_axis_config` helper as per-plot axes and must
    stay bound by the same canonical contract."""

    def test_figure_wide_axes_follow_canonical_shape(self):
        fig, axs = plt.subplots(1, 2)
        try:
            axs[0].bar(["a", "b"], [1, 2])
            axs[1].bar(["a", "b"], [3, 4])
            fig.supxlabel("Year")
            fig.supylabel("Revenue")

            m = FigureManager.get_maidr(fig)
            schema = _stringify_keys(m._flatten_maidr())

            _assert_canonical_axes(schema["axes"])
            assert schema["axes"]["x"]["label"] == "Year"
            assert schema["axes"]["y"]["label"] == "Revenue"
        finally:
            plt.close(fig)


def _bokeh_figures() -> dict:
    """One Bokeh figure per layer type the Bokeh path emits, by type."""
    from math import pi

    from bokeh.models import ColumnDataSource
    from bokeh.plotting import figure
    from bokeh.transform import cumsum, dodge, linear_cmap

    def build(draw, **kwargs):
        p = figure(x_axis_label="Across", y_axis_label="Up", **kwargs)
        draw(p)
        return p

    days = pd.date_range("2024-01-01", periods=3)
    grid = pd.DataFrame(
        {"x": ["a", "b", "a", "b"], "y": ["u", "u", "v", "v"], "v": [1, 2, 3, 4]}
    )
    shares = ColumnDataSource(
        {"k": ["p", "q"], "n": [1, 3], "a": [pi / 2, 3 * pi / 2]}
    )
    wide = {"c": ["a", "b"], "s1": [1, 2], "s2": [3, 4]}
    return {
        "bar": build(lambda p: p.vbar(x=["a", "b"], top=[1, 2]), x_range=["a", "b"]),
        "stacked_bar": build(
            lambda p: p.vbar_stack(["s1", "s2"], x="c", source=wide),
            x_range=["a", "b"],
        ),
        "dodged_bar": build(
            lambda p: [
                p.vbar(x=dodge("c", offset, range=p.x_range), top=col, source=wide,
                       width=0.3)
                for offset, col in ((-0.2, "s1"), (0.2, "s2"))
            ],
            x_range=["a", "b"],
        ),
        "hist": build(
            lambda p: p.quad(top=[1, 2], bottom=0, left=[0, 1], right=[1, 2])
        ),
        "line": build(lambda p: p.line([1, 2], [3, 4])),
        "step": build(lambda p: p.step([1, 2], [3, 4])),
        "point": build(lambda p: p.scatter([1, 2], [3, 4])),
        "heat": build(
            lambda p: p.rect(
                x="x", y="y", width=1, height=1, source=grid,
                fill_color=linear_cmap("v", "Viridis256", 1, 4),
            ),
            x_range=["a", "b"], y_range=["u", "v"],
        ),
        "area": build(lambda p: p.harea(y=[1, 2], x1=0, x2=[3, 4])),
        "stacked_area": build(
            lambda p: p.varea_stack(["s1", "s2"], x="x",
                                    source={"x": [1, 2], "s1": [1, 2], "s2": [3, 4]})
        ),
        "pie": build(
            lambda p: p.wedge(
                x=0, y=0, radius=1, source=shares, legend_field="k",
                start_angle=cumsum("a", include_zero=True), end_angle=cumsum("a"),
            )
        ),
        "candlestick": build(
            lambda p: (
                p.segment(days, [3, 4, 5], days, [1, 2, 3]),
                p.vbar(days, 4e7, [2, 3.5, 3], [2.5, 3, 4.5]),
            ),
            x_axis_type="datetime",
        ),
        "gantt": build(
            lambda p: p.hbar(y=["t"], left=[days[0]], right=[days[2]]),
            y_range=["t"], x_axis_type="datetime",
        ),
        "hexbin": build(
            lambda p: p.hexbin(np.array([0.0, 1, 2]), np.array([0.0, 1, 0]), 0.5)
        ),
    }


class TestBokehCanonicalShape:
    """The Bokeh path builds its schema in Python, like Plotly; every layer
    type it emits is held to the same canonical ``axes`` contract."""

    @pytest.fixture(scope="class")
    def bokeh_layers(self) -> dict:
        pytest.importorskip("bokeh")
        from maidr.bokeh.bokeh_maidr import BokehMaidr

        layers = {}
        for plot_type, p in _bokeh_figures().items():
            schema = _stringify_keys(BokehMaidr(p)._flatten_maidr())
            (layer,) = [
                layer
                for row in schema["subplots"]
                for cell in row
                for layer in cell["layers"]
            ]
            assert layer["type"] == plot_type
            layers[plot_type] = layer
        return layers

    @pytest.mark.parametrize(
        "plot_type",
        [
            "bar", "stacked_bar", "dodged_bar", "hist", "line", "step", "point",
            "heat", "area", "stacked_area", "pie", "candlestick", "gantt", "hexbin",
        ],
    )
    def test_every_layer_type(self, bokeh_layers, plot_type):
        axes = bokeh_layers[plot_type]["axes"]

        _assert_canonical_axes(axes)
        assert set(axes) >= {"x", "y"}

    def test_labels_come_from_the_figure(self, bokeh_layers):
        assert bokeh_layers["bar"]["axes"]["x"]["label"] == "Across"
        assert bokeh_layers["bar"]["axes"]["y"]["label"] == "Up"

    def test_a_gantt_date_format_is_nested_in_its_axis(self, bokeh_layers):
        axes = bokeh_layers["gantt"]["axes"]

        assert "format" in axes["x"]
        assert "format" not in axes

    def test_a_colour_scale_is_a_z_axis_config(self, bokeh_layers):
        assert bokeh_layers["heat"]["axes"]["z"] == {"label": "v"}


def _plotnine_plots() -> dict:
    """One ``ggplot`` per layer type the plotnine path emits, by type."""
    from plotnine import (
        aes,
        geom_bar,
        geom_boxplot,
        geom_col,
        geom_histogram,
        geom_line,
        geom_point,
        geom_smooth,
        geom_tile,
        ggplot,
        labs,
    )

    split = pd.DataFrame(
        {"c": ["a", "a", "b", "b"], "g": ["p", "q", "p", "q"], "v": [1.0, 2, 3, 4]}
    )
    xy = pd.DataFrame({"x": [1.0, 2, 3, 4], "y": [2.0, 1, 4, 3]})
    tiles = pd.DataFrame({"a": ["x", "x", "y"], "b": ["u", "v", "u"], "z": [1, 2, 3]})
    by_fill = aes("c", "v", fill="g")
    return {
        "bar": ggplot(split, aes("c")) + geom_bar() + labs(x="Across", y="Up"),
        "stacked_bar": ggplot(split, by_fill) + geom_col(),
        "dodged_bar": ggplot(split, by_fill) + geom_col(position="dodge"),
        "stacked_normalized_bar": ggplot(split, by_fill) + geom_col(position="fill"),
        "hist": ggplot(xy, aes("y")) + geom_histogram(bins=2),
        "point": ggplot(xy, aes("x", "y")) + geom_point(),
        "line": ggplot(xy, aes("x", "y")) + geom_line(),
        "smooth": ggplot(xy, aes("x", "y")) + geom_smooth(method="lm"),
        "box": ggplot(split, aes("g", "v")) + geom_boxplot(),
        "heat": ggplot(tiles, aes("a", "b", fill="z")) + geom_tile(),
    }


class TestPlotnineCanonicalShape:
    """The plotnine path builds its schema from plotnine's layer data rather
    than from the axes; every layer type it emits is held to the same
    canonical ``axes`` contract."""

    @pytest.fixture(scope="class")
    def plotnine_layers(self) -> dict:
        pytest.importorskip("plotnine")
        from maidr.plotnine.plotnine_maidr import PlotnineMaidr

        layers = {}
        for plot_type, p in _plotnine_plots().items():
            schema = _stringify_keys(PlotnineMaidr(p)._flatten_maidr())
            (layer,) = [
                layer
                for row in schema["subplots"]
                for cell in row
                for layer in cell["layers"]
            ]
            assert layer["type"] == plot_type
            layers[plot_type] = layer
        return layers

    @pytest.mark.parametrize(
        "plot_type",
        [
            "bar", "stacked_bar", "dodged_bar", "stacked_normalized_bar", "hist",
            "point", "line", "smooth", "box", "heat",
        ],
    )
    def test_every_layer_type(self, plotnine_layers, plot_type):
        axes = plotnine_layers[plot_type]["axes"]

        _assert_canonical_axes(axes)
        assert set(axes) >= {"x", "y"}

    def test_labels_come_from_the_plots_labs(self, plotnine_layers):
        assert plotnine_layers["bar"]["axes"]["x"]["label"] == "Across"
        assert plotnine_layers["bar"]["axes"]["y"]["label"] == "Up"

    def test_a_fill_is_a_z_axis_config(self, plotnine_layers):
        assert plotnine_layers["heat"]["axes"]["z"] == {"label": "z"}
        assert plotnine_layers["stacked_bar"]["axes"]["z"] == {"label": "g"}
