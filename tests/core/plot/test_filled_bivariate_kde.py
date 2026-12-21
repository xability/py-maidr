"""
A filled bivariate density reads as the level curves of the grid it draws.

Measured on seaborn 0.13.2 before this, on the frame below::

    sns.kdeplot(df, x="x", y="y")                          -> contour
    sns.kdeplot(df, x="x", y="y", fill=True)               -> nothing
    sns.displot(df, x="x", y="y", kind="kde", fill=True)   -> nothing
    sns.jointplot(df, x="x", y="y", kind="kde", fill=True) -> the two marginals

The decline was sound for the drawn artist. ``Axes.contourf`` draws the bands
*between* levels, so a band's outline runs along two level curves and is not
either of them (``tests/core/plot/test_unread_families.py``). That is still
true and ``ax.contourf`` is still unread.

What changed is what is read. seaborn computes the density on a grid and hands
``(x, y, density, levels=...)`` to ``contourf``. The level curves of that grid
are well defined, and they are what the same call draws with ``fill=False``.
``maidr/patch/filled_density.py`` records what seaborn hands over, and
``maidr/core/plot/filled_density.py`` cuts the curves from it with
``contourpy``, the library matplotlib itself cuts contours with.

Three things are pinned here.

**The reading is the unfilled reading.** For every spelling, the filled
chart's layers hold the levels and the curves of the unfilled chart of the
same data, point for point.

**The highlight names what was drawn.** Band ``i`` lies between level ``i``
and level ``i + 1``, so level ``i``'s curve is the outer edge of band ``i``.
Each curve names the region of its band whose outer edge it is; a band of
several regions is written as one ``<path>`` per region, so an island has an
element of its own. maidr.js places a series' points along the element it
names by fitting the points' extent to the element's and moving each to the
nearest edge, so what is asserted is what that needs: the element's extent is
the curve's, and every point of the curve is a vertex of its outer subpath.
The placement itself is measured in a browser by
``tests/browser/test_filled_density_highlight.py``.

**What is still declined.** ``ax.contourf``, ``ax.tricontourf`` and
``ax.tripcolor`` register nothing. A set whose bands are not the ones the
recorded grid gives is not read. A curve that is not the outer edge of a
region, and every curve on a log axis, is read without a highlight.
"""

from __future__ import annotations

import io
import re

import matplotlib
import numpy as np
import pandas as pd
import pytest

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
from lxml import etree  # noqa: E402

import maidr  # noqa: E402
from maidr.core.enum import MaidrKey, PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.filled_density import FilledDensityPlot, read_field  # noqa: E402
from maidr.exception import UnsupportedPlotError  # noqa: E402
from maidr.patch import filled_density  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    """Ninety points whose lowest level has an island of its own."""
    rng = np.random.default_rng(0)
    n = 90
    return pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "y": rng.normal(size=n),
            "g": rng.choice(list("abc"), n),
            "h": rng.choice(["u", "v"], n),
        }
    )


def _two_peaks() -> pd.DataFrame:
    """Two separated clusters, so that most levels are crossed twice."""
    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "x": np.r_[rng.normal(-3, 1, 60), rng.normal(3, 1, 60)],
            "y": rng.normal(size=120),
        }
    )


def _plots(fig) -> list:
    try:
        return FigureManager.get_maidr(fig).plots
    except UnsupportedPlotError:
        return []


def _types(fig) -> list:
    return [plot.type for plot in _plots(fig)]


def _contours(fig) -> list:
    return [plot for plot in _plots(fig) if plot.type == PlotType.CONTOUR]


def _reading(plot) -> dict:
    """What a layer says, without what names its elements."""
    schema = plot.schema
    return {
        "type": schema[MaidrKey.TYPE],
        "title": schema[MaidrKey.TITLE],
        "axes": schema[MaidrKey.AXES],
        "name": schema.get("name"),
        "data": schema[MaidrKey.DATA],
    }


#: Every spelling of the chart, each taking ``fill``. The frame is passed in
#: so that the filled and the unfilled chart are drawn from the same data.
SPELLINGS = {
    "kdeplot": lambda df, fill: sns.kdeplot(df, x="x", y="y", fill=fill),
    "kdeplot hue": lambda df, fill: sns.kdeplot(df, x="x", y="y", hue="h", fill=fill),
    "kdeplot hue common_norm=False": lambda df, fill: sns.kdeplot(
        df, x="x", y="y", hue="h", common_norm=False, fill=fill
    ),
    "kdeplot levels=5 thresh=0.2": lambda df, fill: sns.kdeplot(
        df, x="x", y="y", levels=5, thresh=0.2, fill=fill
    ),
    "kdeplot levels=[...]": lambda df, fill: sns.kdeplot(
        df, x="x", y="y", levels=[0.2, 0.5, 0.8], fill=fill
    ),
    "kdeplot thresh=0": lambda df, fill: sns.kdeplot(
        df, x="x", y="y", thresh=0, fill=fill
    ),
    "kdeplot cut=0": lambda df, fill: sns.kdeplot(df, x="x", y="y", cut=0, fill=fill),
    "kdeplot cbar": lambda df, fill: sns.kdeplot(
        df, x="x", y="y", cbar=True, fill=fill
    ),
    "kdeplot log_scale": lambda df, fill: sns.kdeplot(
        df.assign(x=np.exp(df.x), y=np.exp(df.y)),
        x="x",
        y="y",
        log_scale=True,
        fill=fill,
    ),
    "displot": lambda df, fill: sns.displot(df, x="x", y="y", kind="kde", fill=fill),
    "displot hue": lambda df, fill: sns.displot(
        df, x="x", y="y", hue="h", kind="kde", fill=fill
    ),
    "displot col": lambda df, fill: sns.displot(
        df, x="x", y="y", col="h", kind="kde", fill=fill
    ),
    "displot cbar": lambda df, fill: sns.displot(
        df, x="x", y="y", kind="kde", cbar=True, fill=fill
    ),
    "jointplot": lambda df, fill: sns.jointplot(
        df, x="x", y="y", kind="kde", fill=fill
    ),
    "jointplot hue": lambda df, fill: sns.jointplot(
        df, x="x", y="y", hue="h", kind="kde", fill=fill
    ),
    "pairplot": lambda df, fill: sns.pairplot(
        df[["x", "y"]], kind="kde", plot_kws=dict(fill=fill)
    ),
    "pairplot hue": lambda df, fill: sns.pairplot(
        df[["x", "y", "h"]], hue="h", kind="kde", plot_kws=dict(fill=fill)
    ),
    "JointGrid.plot_joint": lambda df, fill: sns.JointGrid(df, x="x", y="y").plot_joint(
        sns.kdeplot, fill=fill
    ),
}

#: How many ``contour`` layers each spelling gives, filled or not: one per
#: contour set drawn, so one per hue level and per panel.
CONTOUR_LAYERS = {
    "kdeplot": 1,
    "kdeplot hue": 2,
    "kdeplot hue common_norm=False": 2,
    "kdeplot levels=5 thresh=0.2": 1,
    "kdeplot levels=[...]": 1,
    "kdeplot thresh=0": 1,
    "kdeplot cut=0": 1,
    "kdeplot cbar": 1,
    "kdeplot log_scale": 1,
    "displot": 1,
    "displot hue": 2,
    "displot col": 2,
    "displot cbar": 1,
    "jointplot": 1,
    "jointplot hue": 2,
    "pairplot": 2,
    "pairplot hue": 4,
    "JointGrid.plot_joint": 1,
}


def _draw(name: str, fill: bool, frame: pd.DataFrame | None = None):
    plt.close("all")
    SPELLINGS[name](_frame() if frame is None else frame, fill)
    return plt.gcf()


class TestTheReadingIsTheUnfilledReading:
    @pytest.mark.parametrize("name", list(SPELLINGS))
    def test_a_filled_density_reads_one_contour_layer_per_set(self, name):
        # Fails on origin/main for every spelling: a filled set registered
        # nothing. The count is also what says nothing registered twice --
        # `kdeplot` and the plotter beneath it are both patched.
        fig = _draw(name, fill=True)

        assert len(_contours(fig)) == CONTOUR_LAYERS[name]

    @pytest.mark.parametrize("name", list(SPELLINGS))
    def test_levels_and_curves_equal_the_unfilled_spelling(self, name):
        # Level by level and point by point, with `==` on the floats: the
        # curves are cut from the same grid by the same generator, so there
        # is no tolerance to state. seaborn hands both spellings the same
        # `levels`, so the two never differ in how many levels they hold.
        filled = [_reading(plot) for plot in _contours(_draw(name, fill=True))]
        unfilled = [_reading(plot) for plot in _contours(_draw(name, fill=False))]

        assert len(unfilled) == CONTOUR_LAYERS[name]
        assert filled == unfilled

    @pytest.mark.parametrize("name", list(SPELLINGS))
    def test_the_other_layers_are_the_ones_the_unfilled_chart_has(self, name):
        # A jointplot's and a pairplot's marginals read as `smooth` either
        # way, and the filled panel adds nothing else beside them.
        filled = _types(_draw(name, fill=True))
        unfilled = _types(_draw(name, fill=False))

        assert sorted(filled, key=str) == sorted(unfilled, key=str)

    @pytest.mark.parametrize("name", ["kdeplot hue", "displot hue", "jointplot hue"])
    def test_hue_layers_are_named_as_the_unfilled_ones_are(self, name):
        # This pinned that neither was named, which is what the unfilled
        # layers did when the filled ones were first read. Both carry their
        # hue level now, by one rule (`maidr/patch/kdeplot.py::_set_names`);
        # `tests/core/plot/test_bivariate_kde_hue_names.py` pins the rule.
        # `_reading` holds `name`, so the equality above covers it for every
        # spelling; here it is stated on its own.
        filled = [plot.schema.get("name") for plot in _contours(_draw(name, True))]
        unfilled = [plot.schema.get("name") for plot in _contours(_draw(name, False))]

        assert filled == unfilled
        assert sorted(filled) == ["u", "v"]

    def test_two_peaks_give_the_unfilled_chart_s_islands(self):
        frame = _two_peaks()
        (filled,) = _contours(_draw("kdeplot", True, frame))
        (unfilled,) = _contours(_draw("kdeplot", False, frame))

        levels = [curve[0]["level"] for curve in filled.schema[MaidrKey.DATA]]
        assert len(levels) > len(set(levels)), "no level was crossed twice"
        assert filled.schema[MaidrKey.DATA] == unfilled.schema[MaidrKey.DATA]

    def test_the_axes_hold_only_x_and_y(self):
        (layer,) = _contours(_draw("kdeplot", fill=True))

        axes = layer.schema[MaidrKey.AXES]
        assert {str(getattr(key, "value", key)) for key in axes} == {"x", "y"}
        assert axes[MaidrKey.X] == {MaidrKey.LABEL: "x"}
        assert axes[MaidrKey.Y] == {MaidrKey.LABEL: "y"}

    def test_the_layer_is_a_contour_layer_and_no_new_type(self):
        (layer,) = _plots(_draw("kdeplot", fill=True))

        assert isinstance(layer, FilledDensityPlot)
        assert layer.type == PlotType.CONTOUR

    @pytest.mark.parametrize("fill", [True, False])
    def test_a_univariate_density_is_still_a_smooth(self, fill):
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", fill=fill, ax=ax)

        assert _types(fig) == [PlotType.SMOOTH]


class TestEachCallReadsItsOwnSets:
    def test_two_filled_densities_on_one_axes_read_one_layer_each(self):
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", fill=True, ax=ax)
        sns.kdeplot(_frame(), x="y", y="x", fill=True, ax=ax)

        first, second = _contours(fig)
        assert first._contour_set is not second._contour_set
        assert first.schema[MaidrKey.DATA] != second.schema[MaidrKey.DATA]

    def test_lines_over_bands_read_the_same_curves_twice(self):
        # The usual way to outline a filled density. Each call reads the set
        # it drew, and the two sets are cut from the same grid.
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", fill=True, ax=ax)
        sns.kdeplot(_frame(), x="x", y="y", color="k", ax=ax)

        filled, lines = _contours(fig)
        assert isinstance(filled, FilledDensityPlot)
        assert not isinstance(lines, FilledDensityPlot)
        assert filled.schema[MaidrKey.DATA] == lines.schema[MaidrKey.DATA]

    def test_a_contourf_drawn_beforehand_is_not_claimed(self):
        fig, ax = plt.subplots()
        ax.contourf(np.arange(9.0).reshape(3, 3))
        sns.kdeplot(_frame(), x="x", y="y", fill=True, ax=ax)

        (layer,) = _plots(fig)
        assert layer._contour_set is ax.collections[1]

    def test_nothing_is_recorded_once_the_call_returns(self):
        # The recorder is a context variable set for the length of the
        # seaborn call. Left set, every later `contourf` would be collected
        # and its grid kept alive.
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", fill=True, ax=ax)
        sns.displot(_frame(), x="x", y="y", kind="kde", fill=True)

        assert filled_density._RECORDED.get() is None


class TestWhatIsStillDeclined:
    @pytest.mark.parametrize("draw", ["contourf", "pyplot", "tricontourf", "tripcolor"])
    def test_matplotlib_s_own_filled_calls_register_nothing(self, draw):
        # `Axes.contourf` is wrapped now, to record what seaborn hands it.
        # Called by anyone else it is the original call.
        axis = np.linspace(-2, 2, 9)
        x, y = np.meshgrid(axis, axis)
        z = x**2 + y**2

        fig, ax = plt.subplots()
        if draw == "contourf":
            drawn = ax.contourf(x, y, z, levels=[1, 2, 4])
            assert drawn.filled and len(drawn.get_paths()) == 2
        elif draw == "pyplot":
            plt.contourf(x, y, z)
        elif draw == "tricontourf":
            ax.tricontourf(x.ravel(), y.ravel(), z.ravel())
        else:
            ax.tripcolor(x.ravel(), y.ravel(), z.ravel())

        assert _plots(fig) == []
        assert len(maidr.render(fig)._repr_html_()) > 0

    def test_a_contourf_after_a_filled_density_registers_nothing(self):
        fig, ax = plt.subplots()
        sns.kdeplot(_frame(), x="x", y="y", fill=True, ax=ax)
        ax.contourf(np.arange(9.0).reshape(3, 3))

        assert _types(fig) == [PlotType.CONTOUR]

    def test_a_grid_that_is_not_the_one_drawn_is_not_read(self):
        # The check the reading rests on. The bands are cut again from what
        # was recorded and held against the drawn paths, so a recording that
        # does not account for the drawing gives nothing, not other curves.
        axis = np.linspace(-2, 2, 30)
        x, y = np.meshgrid(axis, axis)
        z = np.exp(-(x**2 + y**2))
        levels = [0.2, 0.5, 0.8]

        fig, ax = plt.subplots()
        drawn = ax.contourf(axis, axis, z, levels=levels)

        assert read_field(drawn, (axis, axis, z), {"levels": levels}) is not None
        assert read_field(drawn, (axis, axis, z * 1.01), {"levels": levels}) is None
        assert read_field(drawn, (axis, axis * 2, z), {"levels": levels}) is None
        assert read_field(drawn, (axis, axis, z), {"levels": [0.2, 0.5]}) is None
        assert read_field(drawn, (z,), {"levels": levels}) is None
        assert read_field(drawn, (axis, axis, z), {}) is None

    @staticmethod
    def _bump() -> tuple:
        axis = np.linspace(-2, 2, 30)
        x, y = np.meshgrid(axis, axis)
        return axis, np.exp(-(x**2 + y**2)), np.array([0.2, 0.5, 0.8])

    def test_a_grid_changed_after_the_call_does_not_change_the_reading(self):
        # What `contourf` was given is copied as the call returns, and the
        # curves are cut from the copy once the seaborn call is over. Without
        # the copy this set would be declined -- the bands of the changed
        # grid are not the drawn ones -- and never read as the changed grid.
        axis, z, levels = self._bump()

        lines, line_ax = plt.subplots()
        line_ax.contour(axis.copy(), axis.copy(), z.copy(), levels=levels)
        (unfilled,) = _plots(lines)

        fig, ax = plt.subplots()
        with filled_density.recording() as calls:
            ax.contourf(axis, axis, z, levels=levels)
        z *= 3.0
        axis += 1.0
        filled_density.register_filled(calls)

        (filled,) = _plots(fig)
        assert filled.schema[MaidrKey.DATA] == unfilled.schema[MaidrKey.DATA]

    def test_levels_changed_after_the_call_are_declined(self):
        # matplotlib keeps the caller's own levels array, measured: changed
        # in place, `ContourSet.levels` changes with it and no longer states
        # the levels the bands were cut at. The recorded copy does, and the
        # two disagreeing is a set that is not read.
        axis, z, levels = self._bump()

        fig, ax = plt.subplots()
        with filled_density.recording() as calls:
            drawn = ax.contourf(axis, axis, z, levels=levels)
        levels[:] = [0.1, 0.2, 0.3]
        filled_density.register_filled(calls)

        assert list(drawn.levels) == [0.1, 0.2, 0.3]
        assert list(calls[0][2]["levels"]) == [0.2, 0.5, 0.8]
        assert _plots(fig) == []

    def test_a_floor_at_the_field_s_minimum_is_cut_as_drawn(self):
        # matplotlib lowers the first band's floor when it equals the field's
        # minimum, so that the lowest values are filled, and `read_field`
        # does the same before it holds its bands against the drawn ones.
        # No seaborn spelling above reaches the rule: measured on this
        # module's frame, `thresh=0` gives a first level of 2.8e-13 over a
        # minimum of 8.1e-16. So it is drawn directly. If matplotlib changes
        # the rule the set is declined, and this says so: the set reads, and
        # its first band is not the band of the unlowered floor. (With the
        # lowering taken out of `read_field`, this is the one test here that
        # fails.)
        import contourpy

        axis = np.linspace(-2, 2, 30)
        x, y = np.meshgrid(axis, axis)
        z = np.exp(-(x**2 + y**2))
        levels = [float(z.min()), 0.3, 0.6]

        fig, ax = plt.subplots()
        drawn = ax.contourf(axis, axis, z, levels=levels)
        field = read_field(drawn, (axis, axis, z), {"levels": levels})

        assert field is not None
        first = np.concatenate([ring for region in field.pieces[0] for ring in region])
        assert np.array_equal(first, drawn.get_paths()[0].vertices)

        unlowered, _ = contourpy.contour_generator(
            axis,
            axis,
            z,
            name=matplotlib.rcParams["contour.algorithm"],
            corner_mask=matplotlib.rcParams["contour.corner_mask"],
            fill_type=contourpy.FillType.OuterCode,
        ).filled(levels[0], levels[1])
        assert not (
            sum(len(v) for v in unlowered) == len(first)
            and np.array_equal(np.concatenate(unlowered), first)
        )

    def test_a_set_that_crosses_none_of_its_levels_registers_nothing(self):
        axis = np.linspace(-2, 2, 30)
        x, y = np.meshgrid(axis, axis)
        z = np.exp(-(x**2 + y**2))

        fig, ax = plt.subplots()
        with filled_density.recording() as calls:
            ax.contourf(axis, axis, z, levels=[2.0, 3.0])
        filled_density.register_filled(calls)

        assert len(calls) == 1
        assert _plots(fig) == []


def _svg(fig):
    """The SVG maidr renders for a figure, namespaces dropped."""
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _subpaths(element) -> list[np.ndarray]:
    """The vertices of each ``M ... z`` subpath of a ``<path>``."""
    return [
        np.array(re.findall(r"-?\d+(?:\.\d+)?", piece), dtype=float).reshape(-1, 2)
        for piece in re.findall(r"M[^M]*", element.get("d", ""))
    ]


def _to_svg(fig, ax, points) -> np.ndarray:
    """Data coordinates to the SVG's points, y running down from the top."""
    at = ax.transData.transform(np.asarray(points, dtype=float)) * 72 / fig.dpi
    at[:, 1] = fig.get_figheight() * 72 - at[:, 1]
    return at


def _named(root, selector: str) -> list:
    """The elements a ``path[id='...']`` selector names."""
    match = re.fullmatch(r"path\[id='([^']+)'\]", selector)
    assert match is not None, f"not a region's selector: {selector!r}"
    return root.xpath("//path[@id=$id]", id=match.group(1))


def _on(points: np.ndarray, vertices: np.ndarray) -> bool:
    """Whether every point is a vertex, to the six places matplotlib writes."""
    gaps = np.abs(points[:, None, :] - vertices[None, :, :]).max(axis=2)
    return bool(gaps.min(axis=1).max() < 1e-4)


def _layer_and_svg(name: str, frame: pd.DataFrame | None = None):
    fig = _draw(name, True, frame)
    (layer,) = _contours(fig)
    return fig, layer, _svg(fig)


class TestTheHighlightNamesTheDrawnBand:
    @pytest.mark.parametrize(
        "name",
        ["kdeplot", "kdeplot levels=5 thresh=0.2", "kdeplot cbar", "displot"],
    )
    def test_every_curve_names_one_drawn_path(self, name):
        fig, layer, root = _layer_and_svg(name)
        selectors = layer.schema[MaidrKey.SELECTOR]

        assert len(selectors) == len(layer.schema[MaidrKey.DATA])
        for selector in selectors:
            (element,) = _named(root, selector)
            # Inside the contour set's own group, and drawn: not a template.
            assert element.getparent().get("id") == layer._contour_set.get_gid()
            assert not any(a.tag == "defs" for a in element.iterancestors())

    @pytest.mark.parametrize(
        ("name", "frame"),
        [("kdeplot", None), ("kdeplot hue", None), ("kdeplot", "two peaks")],
    )
    def test_a_curve_is_the_outer_edge_of_the_path_it_names(self, name, frame):
        # What maidr.js needs to put a point where it is drawn: the named
        # element spans what the curve spans, and each point of the curve is
        # a vertex of its first subpath, the region's outer edge. The second
        # holds the first to the edge's own vertices and not merely its box.
        fig = _draw(name, True, _two_peaks() if frame else None)
        root = _svg(fig)

        checked = 0
        for layer in _contours(fig):
            schema = layer.schema
            for selector, curve in zip(
                schema[MaidrKey.SELECTOR], schema[MaidrKey.DATA]
            ):
                if not selector:
                    continue
                (element,) = _named(root, selector)
                outer, *holes = _subpaths(element)
                points = _to_svg(fig, layer.ax, [[p["x"], p["y"]] for p in curve])

                everything = np.concatenate([outer, *holes])
                assert np.allclose(
                    points.min(axis=0), everything.min(axis=0), atol=1e-4
                )
                assert np.allclose(
                    points.max(axis=0), everything.max(axis=0), atol=1e-4
                )
                assert _on(points, outer)
                checked += 1
        assert checked >= 9

    def test_an_island_has_a_path_of_its_own(self):
        # The lowest level of this frame is crossed twice, so its band is two
        # regions. matplotlib writes them as one `<path>`; named whole, the
        # extent of that path is not the extent of either curve.
        fig, layer, root = _layer_and_svg("kdeplot")
        data, selectors = layer.schema[MaidrKey.DATA], layer.schema[MaidrKey.SELECTOR]

        assert data[0][0]["level"] == data[1][0]["level"]
        assert selectors[0] != selectors[1]
        first, second = (_named(root, selector)[0] for selector in selectors[:2])
        assert first is not second
        assert first.get("id").endswith("-band-0-0")
        assert second.get("id").endswith("-band-0-1")

    def test_writing_a_band_as_its_regions_draws_the_same_subpaths(self):
        # The same vertices in the same order with the same style, held
        # against what matplotlib writes for the figure with no maidr in the
        # way. Only which `<path>` a subpath sits in differs.
        fig, layer, root = _layer_and_svg("kdeplot", _two_peaks())
        gid = layer._contour_set.get_gid()

        plain = io.StringIO()
        fig.savefig(plain, format="svg")
        before = etree.fromstring(plain.getvalue().encode())
        for element in before.iter():
            if isinstance(element.tag, str) and "}" in element.tag:
                element.tag = element.tag.split("}", 1)[1]

        (was,) = before.xpath("//g[@id=$gid]", gid=gid)
        (now,) = root.xpath("//g[@id=$gid]", gid=gid)
        was_paths = [child for child in was if child.tag == "path"]
        now_paths = [child for child in now if child.tag == "path"]

        assert len(now_paths) > len(was_paths)

        def drawn(paths):
            return [
                (re.sub(r"\s+", " ", piece).strip(), path.get("style"))
                for path in paths
                for piece in re.findall(r"M[^M]*", path.get("d", ""))
            ]

        assert drawn(now_paths) == drawn(was_paths)
        # The clip's id is new on every save, so only that each band had one
        # clip and each region still has one is comparable.
        assert len({path.get("clip-path") for path in was_paths}) == 1
        assert len({path.get("clip-path") for path in now_paths}) == 1
        assert now_paths[0].get("clip-path") is not None

    def test_a_top_level_with_no_band_above_names_the_last_band(self):
        # `levels=[0.2, 0.5, 0.8]` stops short of the density's maximum, so
        # three curves are read and two bands are drawn. The top curve is the
        # inner edge of the last band. It shares that band's path with the
        # curve below it, and maidr.js pairs the series naming one element
        # with its subpaths in order: the element must have exactly the two.
        fig, layer, root = _layer_and_svg("kdeplot levels=[...]")
        data, selectors = layer.schema[MaidrKey.DATA], layer.schema[MaidrKey.SELECTOR]

        assert len(data) == 3 and len(layer._contour_set.get_paths()) == 2
        assert selectors[1] == selectors[2] != selectors[0]

        (element,) = _named(root, selectors[1])
        rings = _subpaths(element)
        assert len(rings) == 2
        for curve, ring in zip(data[1:], rings):
            points = _to_svg(fig, layer.ax, [[p["x"], p["y"]] for p in curve])
            assert _on(points, ring)

    def test_only_a_curve_that_is_a_region_s_whole_outer_edge_is_named(self):
        # `cut=0` ends the grid at the data, and the lowest level leaves it:
        # measured, three open curves on a band that is one region, whose
        # outer edge runs along all three and the border between them. The
        # rule is asserted for every curve, not a count of the unnamed ones:
        # which curves span their region depends on where the density's last
        # digits put a curve's end against the border. (With numpy 2.0.2 and
        # scipy 1.13.1 the longest curve ends one unit in the last place
        # inside it, which is why the extents are compared within a
        # billionth and not with `==`.)
        fig, layer, root = _layer_and_svg("kdeplot cut=0")
        data, selectors = layer.schema[MaidrKey.DATA], layer.schema[MaidrKey.SELECTOR]
        levels = list(np.asarray(layer._contour_set.levels, dtype=float))
        pieces = layer._field.pieces

        def spans(curve, outer) -> bool:
            reach = 1e-9 * float(np.ptp(outer, axis=0).max())
            return bool(
                np.allclose(curve.min(axis=0), outer.min(axis=0), rtol=0, atol=reach)
                and np.allclose(
                    curve.max(axis=0), outer.max(axis=0), rtol=0, atol=reach
                )
            )

        def runs_along(curve, outer) -> bool:
            return set(map(tuple, curve.tolist())) <= set(map(tuple, outer.tolist()))

        named = unnamed = 0
        for selector, series in zip(selectors, data):
            band = levels.index(series[0]["level"])
            curve = np.array([[p["x"], p["y"]] for p in series])
            edged = [
                index
                for index, rings in enumerate(pieces[band])
                if runs_along(curve, rings[0]) and spans(curve, rings[0])
            ]
            if selector:
                (element,) = _named(root, selector)
                region = int(element.get("id").rsplit("-", 1)[1])
                assert edged == [region]
                named += 1
            else:
                assert edged == []
                unnamed += 1

        # The case is here: three open curves on the one region of the lowest
        # band, of which at most one can span it.
        lowest = [series for series in data if series[0]["level"] == levels[0]]
        assert len(lowest) == 3 and len(pieces[0]) == 1
        assert all(series[0] != series[-1] for series in lowest)
        assert unnamed >= 2
        assert named >= len(data) - 3

    def test_a_log_axis_is_read_without_a_highlight(self):
        # maidr.js fits the points' extent to the element's linearly. On a
        # log axis that is not where a point is drawn: measured in Chromium
        # with the selectors forced on, markers sat up to 252 points away.
        fig = _draw("kdeplot log_scale", fill=True)
        (layer,) = _contours(fig)

        assert len(layer.schema[MaidrKey.DATA]) > 1
        assert layer.schema[MaidrKey.SELECTOR] == []
        # And the bands are left as matplotlib wrote them.
        (group,) = _svg(fig).xpath("//g[@id=$gid]", gid=layer._contour_set.get_gid())
        assert [child.get("id") for child in group if child.tag == "path"] == [
            None
        ] * len(layer._contour_set.get_paths())

    def test_a_second_render_names_the_same_paths(self):
        # `finish_svg` runs on each render's own SVG.
        fig = _draw("kdeplot", fill=True)
        (layer,) = _contours(fig)
        selectors = layer.schema[MaidrKey.SELECTOR]

        for _ in range(2):
            root = _svg(fig)
            assert [len(_named(root, selector)) for selector in selectors] == [1] * len(
                selectors
            )

    def test_one_edged_band_is_named_only_where_it_is_drawn_as_a_path(self):
        # One band with an edge colour. matplotlib 3.11 writes it as a
        # template in `<defs>` and a `<use>` of it; 3.9 and 3.10 write a plain
        # `<path>`, measured. The rule follows what was written, not the
        # version. A template leaves the group without a `<path>` per band,
        # so nothing is given an id and the selectors name nothing -- no
        # highlight, where naming the template would put it at 0,0. A plain
        # path is a band like any other: each curve names the region whose
        # outer edge it is.
        fig, ax = plt.subplots()
        sns.kdeplot(
            _frame(), x="x", y="y", fill=True, levels=2, linewidths=1, edgecolors="k"
        )
        (layer,) = _contours(fig)
        root = _svg(fig)
        data, selectors = layer.schema[MaidrKey.DATA], layer.schema[MaidrKey.SELECTOR]
        (group,) = root.xpath("//g[@id=$gid]", gid=layer._contour_set.get_gid())

        assert len(data) == 2 and len(selectors) == 2
        if group.xpath("./defs") or group.xpath(".//use"):
            assert [child for child in group if child.tag == "path"] == []
            for selector in selectors:
                assert _named(root, selector) == []
            return

        for selector, curve in zip(selectors, data):
            (element,) = _named(root, selector)
            assert element.getparent() is group
            (outer,) = _subpaths(element)
            points = _to_svg(fig, layer.ax, [[p["x"], p["y"]] for p in curve])
            assert np.allclose(points.min(axis=0), outer.min(axis=0), atol=1e-4)
            assert np.allclose(points.max(axis=0), outer.max(axis=0), atol=1e-4)
            assert _on(points, outer)
