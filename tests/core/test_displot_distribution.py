"""`sns.displot` read as a dodged bar chart and lost its bin edges (#446).

`displot` is seaborn's figure-level interface for distributions, and its
default `kind="hist"` draws a histogram. It does not import `histplot` -- it
drives `_DistributionPlotter` directly -- so neither name `wrap_seaborn`
patches was ever bound, and the panel was seen only by `Axes.bar`, which
cannot know it is drawing a histogram.

Measured on the same data through the two interfaces:

    sns.displot(df, x="v", bins=3)
      dodged_bar   {'x': '-1.61082', 'z': '_container0', 'y': 9.0}
    sns.histplot(df, x="v", bins=3)
      hist         {'y': 9.0, 'x': -1.6108, 'xMin': -2.3250, 'xMax': -0.8966, ...}

Three losses at once, each worse than the last:

* the **type** names a chart that compares groups side by side, which a
  distribution is not, so the reader is oriented to a chart that is not there;
* the **bin edges** are gone, so the bin *center* is announced where a bar
  chart puts its category name -- a precise-looking number that is neither an
  observation nor a boundary, and nothing marks it as a midpoint;
* **`z` carried `_container0`**, maidr's own internal identifier for a
  `BarContainer`, announced as the name a reader hears to tell series apart.

`kind="kde"` had the smaller version of the same problem: `line` where the
axes-level `kdeplot` gives `smooth`. A fitted curve is not a series of
observations, and only one of the two types says so.

The fix patches the plotter method both interfaces drive, which is the idiom
`maidr/patch/boxplot.py` already uses for `_CategoricalPlotter.plot_boxes`.
`histplot` and `kdeplot` set the internal context before calling through, so
the inner patch declines for them and nothing registers twice.
"""

from __future__ import annotations

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import maidr  # noqa: F401,E402  # activates the patches
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.exception import UnsupportedPlotError  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "v": rng.normal(size=60),
            "w": rng.normal(size=60),
            "g": list("ab") * 30,
        }
    )


def layers(fig=None) -> list[str]:
    """The types registered for a figure, or [] when nothing was."""
    try:
        registered = FigureManager.get_maidr(fig if fig is not None else plt.gcf())
    except UnsupportedPlotError:
        return []
    return [plot.type.value for plot in registered._plots]


def samples(fig=None) -> list[dict]:
    registered = FigureManager.get_maidr(fig if fig is not None else plt.gcf())
    data = registered._plots[0].schema["data"]
    return data[0] if data and isinstance(data[0], list) else data


class TestADistributionReadsAsOne:
    def test_displot_is_a_histogram(self):
        sns.displot(frame(), x="v", bins=3)

        assert layers() == ["hist"]

    def test_it_carries_the_bin_interval(self):
        # The half that matters most to a reader. A histogram bar means "9
        # observations fell between -2.325 and -0.897"; without the bounds the
        # center is all that is left, and a center is not a value anything was
        # measured at.
        sns.displot(frame(), x="v", bins=3)
        first = {str(key): value for key, value in samples()[0].items()}

        assert {"xMin", "xMax"} <= set(first)
        assert first["xMin"] < first["x"] < first["xMax"]

    def test_it_agrees_with_the_axes_level_function(self):
        # The two interfaces draw the same chart from the same data, so they
        # should describe it the same way. This is what makes the defect
        # legible: nothing about `displot`'s reading looked wrong on its own.
        sns.displot(frame(), x="v", bins=3)
        figure_level = [
            {str(key): value for key, value in sample.items()} for sample in samples()
        ]

        plt.close("all")
        _, ax = plt.subplots()
        sns.histplot(frame(), x="v", bins=3, ax=ax)
        axes_level = [
            {str(key): value for key, value in sample.items()}
            for sample in samples(ax.get_figure())
        ]

        assert figure_level == axes_level

    def test_no_internal_container_name_is_announced(self):
        # `_container0` is maidr's own identifier for a `BarContainer`. A
        # reader was being handed it as a group name.
        sns.displot(frame(), x="v", bins=3)

        assert not any(
            "_container" in str(value)
            for sample in samples()
            for value in sample.values()
        )

    def test_a_kde_is_a_fitted_curve(self):
        sns.displot(frame(), x="v", kind="kde")

        assert layers() == ["smooth"]

    def test_an_ecdf_is_unchanged(self):
        # The one `kind` that was already right, pinned so the change does not
        # move it on the way past.
        sns.displot(frame(), x="v", kind="ecdf")

        assert layers() == ["step"]


class TestEveryPanelIsRead:
    """One call to the plotter method covers the whole grid."""

    def test_each_faceted_histogram_panel_registers(self):
        # `plot_univariate_histogram` is reached *once* and draws both panels,
        # and `plotter.ax` is None in exactly this case -- so a wrapper that
        # read only `ax` would register nothing at all here.
        sns.displot(frame(), x="v", col="g", bins=3)

        assert layers() == ["hist", "hist"]

    def test_each_faceted_kde_panel_registers(self):
        sns.displot(frame(), x="v", kind="kde", col="g")

        assert layers() == ["smooth", "smooth"]


class TestWhatMustNotChange:
    def test_histplot_still_registers_exactly_once(self):
        # The recursion guard. `histplot` drives the same plotter method, so
        # without the internal-context check every panel would register twice.
        _, ax = plt.subplots()
        sns.histplot(frame(), x="v", bins=3, ax=ax)

        assert layers(ax.get_figure()) == ["hist"]

    def test_kdeplot_still_registers_exactly_once(self):
        _, ax = plt.subplots()
        sns.kdeplot(frame(), x="v", ax=ax)

        assert layers(ax.get_figure()) == ["smooth"]

    def test_histplot_with_a_kde_overlay_is_unchanged(self):
        _, ax = plt.subplots()
        sns.histplot(frame(), x="v", bins=3, kde=True, ax=ax)

        assert layers(ax.get_figure()) == ["hist", "smooth"]

    def test_a_bivariate_histogram_still_declines_to_be_a_histogram(self):
        # `sns.histplot(x=..., y=...)` is a 2D histogram drawn as a QuadMesh,
        # not as bars. `hist` promises one bin per bar with a count, which
        # such a layer has neither of, so registering it would promise a
        # reading nothing can produce (#388). That decline stands.
        #
        # What it no longer costs is the chart: a mesh of joint counts is a
        # heatmap, and is now read as one rather than being lost with the
        # `hist` it is not (#522).
        _, ax = plt.subplots()
        sns.histplot(frame(), x="v", y="w", ax=ax)

        assert layers(ax.get_figure()) == ["heat"]

    def test_a_histogram_does_not_claim_someone_elses_bars(self):
        # The per-axes snapshot. An axes that already holds bars must not have
        # them read as this histogram's, which is the difference between
        # declining and lying.
        _, ax = plt.subplots()
        sns.barplot(frame(), x="g", y="v", ax=ax)
        sns.histplot(frame(), x="v", y="w", ax=ax)

        # No `hist`, which is what this case is about. The `heat` beside it is
        # the mesh that call drew, asked the same ownership question (#522).
        assert layers(ax.get_figure()) == ["bar", "heat"]

    def test_a_jointplot_is_unchanged(self):
        # It reaches the defining-module binding rather than the plotter
        # class, so it takes a different path and must not shift.
        grid = sns.jointplot(data=frame(), x="v", y="w")

        assert layers(grid.figure) == ["point", "hist", "hist"]


class TestEveryElementDisplotDraws:
    """`element=` is a visual choice, and `displot` read only one of them.

    ``element="step"`` and ``"poly"`` draw a ``PolyCollection`` when filled
    and a bare ``Line2D`` when not, so a panel with either holds no
    ``BarContainer`` and the bar registrar passed over it. Both readings
    already existed for ``histplot`` (#583, #587); what was missing was the
    branch that reaches them from the plotter, and the figure came out with
    no HTML at all rather than with a wrong announcement (#590)::

        histplot(x="v", element="step")               hist
        displot(x="v", element="step")                nothing
        displot(x="v", element="step", fill=False)    nothing
        displot(x="v", element="poly", fill=False)    nothing
    """

    @pytest.mark.parametrize("element", ["bars", "step", "poly"])
    @pytest.mark.parametrize("fill", [True, False])
    @pytest.mark.parametrize("axis", ["x", "y"])
    def test_displot_says_what_histplot_says(self, element, fill, axis):
        # The whole assertion in one: the two interfaces draw the same chart
        # from the same data, so they have to describe it identically --
        # orientation, bin bounds and counts alike. It cannot be satisfied by
        # inventing numbers, because `histplot`'s reading is pinned already.
        data = frame()
        _, ax = plt.subplots()
        sns.histplot(data, bins=4, ax=ax, element=element, fill=fill, **{axis: "v"})
        axes_level = [
            (plot.schema.get("orientation"), plot.schema["data"])
            for plot in FigureManager.get_maidr(ax.get_figure())._plots
        ]

        plt.close("all")
        grid = sns.displot(data, bins=4, element=element, fill=fill, **{axis: "v"})
        figure_level = [
            (plot.schema.get("orientation"), plot.schema["data"])
            for plot in FigureManager.get_maidr(grid.figure)._plots
        ]

        assert figure_level == axes_level

    @pytest.mark.parametrize("element", ["step", "poly"])
    def test_a_hue_grouped_outline_names_its_groups(self, element):
        # The names come from the legend by color, as the bars' do.
        grid = sns.displot(frame(), x="v", hue="g", bins=3, element=element, fill=False)
        names = [
            plot.schema.get("name")
            for plot in FigureManager.get_maidr(grid.figure)._plots
        ]

        assert sorted(name for name in names if name) == ["a", "b"]

    def test_an_outline_panel_does_not_claim_a_neighbour_s_outline(self):
        # The per-axes snapshot, asked of collections and lines the way it is
        # already asked of containers.
        _, ax = plt.subplots()
        sns.histplot(frame(), x="v", bins=3, element="step", ax=ax)
        sns.histplot(frame(), x="w", bins=3, element="step", ax=ax)

        assert layers(ax.get_figure()) == ["hist", "hist"]


class TestAFacetedHistogramNamesEachPanelFromItself:
    """Every panel's names used to resolve from the last panel's (#591).

    ``deferred_names`` stores its resolver and runs it at *render*, which is
    what makes a ``pairplot``'s legend readable (#561). Built inside the
    per-panel loop it closed over the loop variables, so by the time it ran
    they held the final panel's axes and containers and every panel was named
    from that one.

    Measured on a grid whose panels hold different groups: three layers, all
    ``None``, because the last panel held a single container and a lone
    artist is exactly what ``names_for`` declines. Asked panel by panel the
    same figure gave ``['b', 'a']`` and ``[None]``.

    That last ``[None]`` is no longer what the panel answers -- #608 lifted
    the lone-artist floor for a panel of a grid, so the third layer is now
    named ``'c'``. This class still pins the binding: a resolver closing over
    the loop variables would name **every** layer from the last panel, and
    the last panel holds `c` alone, so the failure it guards against is now
    three layers reading ``'c'``, ``'c'``, ``'c'`` rather than three
    ``None``s. Either way the names would not be each panel's own.
    """

    @staticmethod
    def _split_frame() -> pd.DataFrame:
        # Panel "p" holds groups a and b; panel "q" holds only c. The panels
        # must differ in *shape*, or the last one's answer happens to fit.
        return pd.DataFrame(
            {
                "v": list(np.linspace(0, 1, 30)),
                "g": ["a"] * 10 + ["b"] * 10 + ["c"] * 10,
                "c": ["p"] * 20 + ["q"] * 10,
            }
        )

    def test_each_panel_is_named_from_its_own_groups(self):
        grid = sns.displot(self._split_frame(), x="v", hue="g", col="c", bins=3)
        named = [
            (plot.schema.get("name"), [point["y"] for point in plot.schema["data"]])
            for plot in FigureManager.get_maidr(grid.figure)._plots
        ]

        # The counts say which group each layer holds, so the names can be
        # checked against them rather than against registration order.
        assert named == [
            ("b", [0.0, 10.0, 0.0]),
            ("a", [10.0, 0.0, 0.0]),
            ("c", [0.0, 0.0, 10.0]),
        ]


class TestTheShapesOnlyDisplotCanReach:
    def test_a_horizontal_poly_outline_is_not_read_transposed(self):
        """The tie-break #585 added, reached through the plotter this time.

        A ``poly`` outline repeats no value, so on a ``y=`` chart whose counts
        climb, both of its columns ascend and both read as bins. The
        orientation settles it, and through ``displot`` it cannot come from a
        ``y=`` keyword -- ``displot`` forwards neither ``x`` nor ``y`` to the
        plotter method. It comes from ``data_variable`` instead.

        Two bins is the everyday case: a single gap is evenly spaced whatever
        it holds.
        """
        counts = pd.DataFrame({"v": [0.1, 0.2, 0.6, 0.7, 0.8, 0.9, 0.95]})
        grid = sns.displot(counts, y="v", bins=2, element="poly", fill=False)
        schema = FigureManager.get_maidr(grid.figure)._plots[0].schema

        assert schema.get("orientation") == "horz"
        # The bins run up y and the counts sit on x, not the other way about.
        for point in schema["data"]:
            assert point["yMin"] < point["yMax"]
            assert point["x"] == int(point["x"])

    @pytest.mark.parametrize("element", ["step", "poly"])
    def test_a_hue_grouped_filled_outline_names_its_groups(self, element):
        # The filled branch, which the unfilled test above does not reach:
        # `fill=True` draws a `PolyCollection` per group and the name comes
        # off its face color (#587).
        grid = sns.displot(frame(), x="v", hue="g", bins=3, element=element)
        names = [
            plot.schema.get("name")
            for plot in FigureManager.get_maidr(grid.figure)._plots
        ]

        assert sorted(name for name in names if name) == ["a", "b"]

    @pytest.mark.parametrize("element", ["step", "poly"])
    def test_a_density_overlay_decides_which_outline_is_readable(self, element):
        """`kde=` has to be observed here, and it is not a `displot` keyword.

        The plotter method takes it under its own name, so this reads the
        *inner* call's kwargs -- measured, ``kde=True`` arrives there as a
        keyword for every spelling. Worth pinning rather than assuming, since
        the neighbouring `x`/`y` arguments are **not** forwarded that way and
        the orientation had to come off the plotter instead.

        What it decides: an unfilled ``poly`` outline and a density curve are
        both ``drawstyle="default"`` and differ only in vertex count, which
        both ``gridsize=`` and the bin count move -- so a ``poly`` drawn
        beside a density is declined rather than guessed at (#583). A
        ``step`` outline is unambiguous by drawstyle and is read. A `kde` that
        arrived silently `False` would announce that density as a
        distribution.

        That was the reading when this was written: ``step`` gave ``hist``
        and ``poly`` gave nothing. Both now give ``hist, smooth``. The
        density is identified by the support seaborn evaluated it at, not by
        drawstyle or vertex count, so the ``poly`` outline is no longer
        guessed at and the curve is read over either
        (``tests/core/plot/test_outlined_histogram_kde.py``). ``kde`` still
        has to arrive: without it the density would be looked for nowhere
        and read as an outline.
        """
        grid = sns.displot(
            frame(), x="v", bins=4, element=element, fill=False, kde=True
        )

        assert layers(grid.figure) == ["hist", "smooth"]

    def test_the_same_pair_reads_the_same_way_through_histplot(self):
        # The asymmetry this whole class is about, asserted in the one place
        # the two interfaces were meant to agree on a *decline*. They now
        # agree on a reading instead: see the test above.
        _, ax = plt.subplots()
        sns.histplot(
            frame(), x="v", bins=4, element="poly", fill=False, kde=True, ax=ax
        )

        assert layers(ax.get_figure()) == ["hist", "smooth"]


class TestAPanelHoldingOneGroupIsStillNamed:
    """`names_for` declines a lone artist, and a facet panel is not one (#608).

    The floor asks whether an artist is alone **on its axes**: "a lone
    container needs nothing to tell it apart from". That is right about one
    chart and wrong about one panel of a grid, where the two questions come
    apart -- the figure holds several distributions and the panel holds one
    of them.

    Measured before the fix, on a grid whose panels hold different numbers of
    groups, all three shapes a `displot` panel can arrive in:

        displot(hue=, col=, bins=3)                  ['b', 'a', None]
        displot(hue=, col=, bins=3, element="step")  ['b', 'a', None]
        displot(hue=, col=, kind="kde")              ['b', 'a', None]
        displot(hue=, bins=3)   # unfaceted control  ['c', 'b', 'a']

    A reader walking the layers heard two named distributions and then one
    that would not say which group it was, on a chart whose legend names it
    plainly -- and the same data drawn unfaceted named all three.
    """

    @staticmethod
    def _split_frame() -> pd.DataFrame:
        # Panel "p" holds groups a and b; panel "q" holds only c. The panels
        # must differ in *shape* or the lone-container case never arises.
        return pd.DataFrame(
            {
                "v": list(np.linspace(0, 1, 30)),
                "g": ["a"] * 10 + ["b"] * 10 + ["c"] * 10,
                "c": ["p"] * 20 + ["q"] * 10,
            }
        )

    @staticmethod
    def _names(fig) -> list:
        return [plot.schema.get("name") for plot in FigureManager.get_maidr(fig)._plots]

    def test_a_lone_container_in_a_panel_is_named(self):
        """Bars, the default `element`."""
        grid = sns.displot(self._split_frame(), x="v", hue="g", col="c", bins=3)

        assert sorted(self._names(grid.figure)) == ["a", "b", "c"]

    def test_a_lone_outline_in_a_panel_is_named(self):
        """`element="step"` draws a `PolyCollection`, not a `BarContainer`, so
        it reaches the floor through `_register_outlines` rather than through
        `_group_names`. Same rule, a different resolver -- and a fix applied
        to one and not the other would leave a reader's experience depending
        on which `element=` the author picked."""
        grid = sns.displot(
            self._split_frame(), x="v", hue="g", col="c", bins=3, element="step"
        )

        assert sorted(self._names(grid.figure)) == ["a", "b", "c"]

    def test_a_lone_kde_curve_in_a_panel_is_named(self):
        """`kind="kde"` reaches it through `_curve_names`, one module over."""
        grid = sns.displot(self._split_frame(), x="v", hue="g", col="c", kind="kde")

        assert sorted(self._names(grid.figure)) == ["a", "b", "c"]

    def test_the_panels_holding_two_groups_are_unchanged(self):
        """Additive: the fix moves the floor for a lone artist and nothing
        else. Asserted in order here rather than sorted, because what must
        hold is that each name is still on the layer whose counts it belongs
        to -- the thing #591 was about."""
        grid = sns.displot(self._split_frame(), x="v", hue="g", col="c", bins=3)
        named = [
            (plot.schema.get("name"), [point["y"] for point in plot.schema["data"]])
            for plot in FigureManager.get_maidr(grid.figure)._plots
        ]

        assert named == [
            ("b", [0.0, 10.0, 0.0]),
            ("a", [10.0, 0.0, 0.0]),
            ("c", [0.0, 0.0, 10.0]),
        ]

    @staticmethod
    def _one_level() -> pd.DataFrame:
        return pd.DataFrame({"v": list(np.linspace(0, 1, 10)), "g": ["a"] * 10})

    def test_a_single_panel_holding_one_group_is_still_unnamed(self):
        """The floor is right about one chart and has to stay right there.

        A chart drawing one distribution has nothing to tell it apart from,
        and a name would read as though it held more. Both spellings emit
        `None` today and both must keep doing so -- naming only the `displot`
        one would put the axes-level and figure-level spellings of one chart
        out of step, which is the asymmetry #522, #446 and #590 were each
        about.

        This is also why the predicate is the panel count and not where the
        legend was hung: seaborn's `FacetGrid` builds a *figure* legend for a
        single panel too, so "the legend is figure-level" would name this one.
        """
        grid = sns.displot(self._one_level(), x="v", hue="g", bins=3)
        assert self._names(grid.figure) == [None]

        plt.close("all")
        _, ax = plt.subplots()
        sns.histplot(self._one_level(), x="v", hue="g", bins=3, ax=ax)
        assert self._names(ax.get_figure()) == [None]

    @staticmethod
    def _one_level_faceted() -> pd.DataFrame:
        # `g` has one level across the whole frame; `c` facets it into two
        # panels. So every panel holds one artist, and all of them are the
        # same group.
        return pd.DataFrame(
            {
                "v": list(np.linspace(0, 1, 20)),
                "g": ["only"] * 20,
                "c": ["p"] * 10 + ["q"] * 10,
            }
        )

    def test_a_grid_whose_hue_has_one_level_names_every_panel_alike(self):
        """The panel count is a proxy for "the figure holds more than this
        panel does", and this is where the two come apart.

        Measured, `['only', 'only']` where it gave `[None, None]`. Kept
        rather than guarded against, because the name is **true**: the legend
        says which group these are, a sighted reader sees it, and the panels
        are told apart by their `col` level rather than by hue -- so the
        redundancy costs nothing. The case the floor is right about is the
        other one, pinned above: a single-panel chart, where a name implies a
        companion layer that does not exist.

        Pinned so the approximation is visible rather than inferred, and so
        that a later decision to decline it is a deliberate change to a test
        rather than a silent one.
        """
        grid = sns.displot(self._one_level_faceted(), x="v", hue="g", col="c", bins=3)

        assert self._names(grid.figure) == ["only", "only"]
