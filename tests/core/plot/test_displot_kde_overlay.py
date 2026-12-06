"""`sns.displot(kde=True)` reads the density curve it draws.

`histplot(kde=True)` registers its overlay as a `smooth` layer in `sns_hist`.
`displot` never calls `histplot`: it drives
`_DistributionPlotter.plot_univariate_histogram`, whose patch
(`sns_distribution_hist`) registered the bars and nothing for the curve.
Measured on seaborn 0.13.2, on the frame below:

    sns.histplot(df, x="x", kde=True)   hist (8 bins), smooth (1 curve, 30 points)
    sns.displot(df, x="x", kde=True)    hist (8 bins)

The `Line2D` of the density was on the panel's axes with no layer for it.

The rule these tests hold the fix to is the one the neighbouring displot
tests use: the figure-level spelling reads as the axes-level one does. So the
main assertion is equality with `histplot`'s reading of the same data, layer
by layer: type, order, name, orientation, `axes`, the bins and the curve's
points. Only the SVG coordinates and the selector ids are left out, since
they depend on the figure's size and on a random id.

When this was written, a curve over an outline (`element="step"` or
`"poly"`) was read by neither spelling, and that was pinned here as a decline
kept in step with `histplot`. Both spellings now read it; the tests below
were changed to say so, and `tests/core/plot/test_outlined_histogram_kde.py`
holds the reading itself.
"""

from __future__ import annotations

import re

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")
pytest.importorskip("lxml")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.exception import UnsupportedPlotError  # noqa: E402
from maidr.patch.histogram import (  # noqa: E402
    _drew_density_lines,
    _lines_of,
    sns_distribution_hist,
)


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    """The frame the measurements above were taken on."""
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


def split_frame() -> pd.DataFrame:
    """Panel "p" holds groups a and b; panel "q" holds only c."""
    return pd.DataFrame(
        {
            "v": list(np.linspace(0, 1, 30)),
            "g": ["a"] * 10 + ["b"] * 10 + ["c"] * 10,
            "c": ["p"] * 20 + ["q"] * 10,
        }
    )


def registered(fig) -> list[str]:
    """The types registered for a figure, before any layer is dropped.

    Read off ``_plots`` rather than off the emitted schema: the schema drops
    a `line` layer that shares an axes with a `smooth`, which would hide a
    curve registered a second time as a line.
    """
    try:
        return [plot.type.value for plot in FigureManager.get_maidr(fig)._plots]
    except UnsupportedPlotError:
        return []


def read(fig) -> list[list[dict]]:
    """What each panel emits, row-major: one dict per layer, in order.

    A curve is reduced to its ``(x, y)`` pairs. Its ``svg_x``/``svg_y`` depend
    on the figure's size, which differs between `displot` and `plt.subplots`.
    """
    schema = FigureManager.get_maidr(fig)._flatten_maidr()
    panels = []
    for row in schema["subplots"]:
        for cell in row:
            layers = []
            for layer in cell.get("layers", []):
                kind = layer["type"].value
                data = layer["data"]
                if kind == "smooth":
                    data = [
                        [(point["x"], point["y"]) for point in curve] for curve in data
                    ]
                layers.append(
                    {
                        "type": kind,
                        "name": layer.get("name"),
                        "orientation": layer.get("orientation"),
                        "axes": layer.get("axes"),
                        "data": data,
                    }
                )
            panels.append(layers)
    return panels


def named(panel: list[dict]) -> list[tuple]:
    """Each layer's type and name, in order."""
    return [(layer["type"], layer["name"]) for layer in panel]


def displot(data: pd.DataFrame, **kwargs) -> list[list[dict]]:
    return read(sns.displot(data, **kwargs).figure)


def histplot(data: pd.DataFrame, **kwargs) -> list[dict]:
    fig, ax = plt.subplots()
    sns.histplot(data, ax=ax, **kwargs)
    return read(fig)[0]


# ---------------------------------------------------------------------------
# The reading, and its agreement with `histplot`.
# ---------------------------------------------------------------------------


def test_displot_reads_the_curve_it_draws():
    """The measurement in the module docstring, after the fix."""
    grid = sns.displot(frame(), x="x", kde=True)

    assert registered(grid.figure) == ["hist", "smooth"]
    (panel,) = read(grid.figure)
    hist, smooth = panel
    assert len(hist["data"]) == 8
    assert [len(curve) for curve in smooth["data"]] == [30]


#: Spellings whose reading must equal `histplot`'s, keyed by a readable name.
SPELLINGS = {
    "plain": dict(x="x"),
    "hue": dict(x="x", hue="g"),
    "y": dict(y="x"),
    "y hue": dict(y="x", hue="g"),
    "stat=density": dict(x="x", stat="density"),
    "multiple=stack": dict(x="x", hue="g", multiple="stack"),
    "multiple=dodge": dict(x="x", hue="g", multiple="dodge"),
    "multiple=fill": dict(x="x", hue="g", multiple="fill"),
    "bars fill=False": dict(x="x", fill=False),
    "bins": dict(x="x", bins=5, binrange=(-3, 3)),
    "cumulative": dict(x="x", cumulative=True),
    "kde_kws": dict(x="x", kde_kws={"gridsize": 20, "cut": 1}),
    "line_kws": dict(x="x", line_kws={"color": "black", "linestyle": "--"}),
    "hue line_kws": dict(x="x", hue="g", line_kws={"linewidth": 3}),
    "hue legend=False": dict(x="x", hue="g", legend=False),
    "log_scale": dict(x="y_positive", log_scale=True),
}


@pytest.mark.parametrize("spelling", list(SPELLINGS))
def test_it_reads_as_histplot_does(spelling):
    data = frame().assign(y_positive=lambda df: np.exp(df["y"]))
    kwargs = dict(SPELLINGS[spelling], kde=True)

    (figure_level,) = displot(data, **kwargs)
    axes_level = histplot(data, **kwargs)

    assert "smooth" in [layer["type"] for layer in figure_level]
    assert figure_level == axes_level


def test_a_hue_gives_the_bars_and_then_the_curves_each_named():
    (panel,) = displot(frame(), x="x", hue="g", kde=True)

    assert named(panel) == [
        ("hist", "b"),
        ("hist", "c"),
        ("hist", "a"),
        ("smooth", "b"),
        ("smooth", "c"),
        ("smooth", "a"),
    ]


def test_a_suppressed_legend_leaves_the_curves_unnamed():
    """Nothing names the colors, so nothing is named: `histplot`'s answer."""
    (panel,) = displot(frame(), x="x", hue="g", legend=False, kde=True)

    assert named(panel) == [("hist", None)] * 3 + [("smooth", None)] * 3


def test_a_horizontal_distribution_carries_the_curve_sideways():
    """`y=` puts the counts on x, and the curve's points follow."""
    grid = sns.displot(frame(), y="x", kde=True)
    (panel,) = read(grid.figure)
    hist, smooth = panel
    (line,) = grid.ax.lines

    assert hist["orientation"] == "horz"
    assert smooth["axes"] == {"x": {"label": "Count"}, "y": {"label": "x"}}
    # The curve's first vertex as drawn: the density on x, the value on y.
    assert smooth["data"][0][0] == tuple(line.get_xydata()[0])
    assert smooth["data"][0][0][1] == frame()["x"].min()


def test_a_group_with_no_density_gets_no_curve():
    """A hue level of one observation has no density, and seaborn draws none.

    Three containers and two lines, so the names cannot be paired off by
    position: the curves are `b` and `a`, not `c` and `b`.
    """
    data = pd.DataFrame(
        {
            "v": list(np.linspace(0, 1, 20)) + [0.5],
            "g": ["a"] * 10 + ["b"] * 10 + ["c"],
        }
    )
    grid = sns.displot(data, x="v", hue="g", bins=4, kde=True)
    (panel,) = read(grid.figure)

    assert len(grid.ax.containers) == 3
    assert len(grid.ax.lines) == 2
    assert named(panel) == [
        ("hist", "c"),
        ("hist", "b"),
        ("hist", "a"),
        ("smooth", "b"),
        ("smooth", "a"),
    ]
    assert panel == histplot(data, x="v", hue="g", bins=4, kde=True)


def test_one_hue_level_on_one_panel_stays_unnamed():
    """A lone curve on a lone panel has nothing to be told apart from.

    Both spellings leave it unnamed, as they leave the bars beneath it.
    """
    data = pd.DataFrame({"v": list(np.linspace(0, 1, 10)), "g": ["a"] * 10})

    (panel,) = displot(data, x="v", hue="g", bins=3, kde=True)

    assert named(panel) == [("hist", None), ("smooth", None)]
    assert panel == histplot(data, x="v", hue="g", bins=3, kde=True)


# ---------------------------------------------------------------------------
# Grids: each panel reads its own curve.
# ---------------------------------------------------------------------------


def _on_the_line(curve: list[tuple], line, horizontal: bool = False) -> bool:
    """Whether every emitted point lies on the drawn line.

    The layer thins the 200 vertices seaborn draws to 30, so the points are
    compared with the line interpolated at their positions, and the two ends
    with the line's own ends.
    """
    drawn = np.asarray(line.get_xydata())
    points = np.asarray(curve)
    along, across = (1, 0) if horizontal else (0, 1)
    expected = np.interp(points[:, along], drawn[:, along], drawn[:, across])
    return bool(
        np.allclose(points[:, across], expected, rtol=1e-6, atol=1e-9)
        and np.allclose(points[0], drawn[0])
        and np.allclose(points[-1], drawn[-1])
    )


@pytest.mark.parametrize(("facet", "shape"), [("col", (1, 2)), ("row", (2, 1))])
def test_each_panel_of_a_grid_reads_its_own_curve(facet, shape):
    grid = sns.displot(frame(), x="x", kde=True, **{facet: "h"})
    schema = FigureManager.get_maidr(grid.figure)._flatten_maidr()
    panels = read(grid.figure)

    assert (len(schema["subplots"]), len(schema["subplots"][0])) == shape
    assert [named(panel) for panel in panels] == [
        [("hist", None), ("smooth", None)],
        [("hist", None), ("smooth", None)],
    ]
    curves = []
    for panel, ax in zip(panels, grid.axes.flat):
        (line,) = ax.lines
        (curve,) = panel[1]["data"]
        assert len(curve) == 30
        assert _on_the_line(curve, line)
        curves.append(curve)
    # Two subsets, two densities: neither panel was read off the other.
    assert curves[0] != curves[1]


@pytest.mark.parametrize("facet", ["col", "row"])
def test_a_panel_with_its_own_bins_reads_as_histplot_of_its_subset(facet):
    """Panel by panel against `histplot`, where the two draw the same chart.

    By default a grid shares one binning and one density support across its
    panels, which `histplot` of a subset does not have, so the curves differ
    as drawn. `common_bins=False` gives each panel its own, and then each
    panel is the chart `histplot` draws of that subset.
    """
    data = frame()
    panels = displot(data, x="x", kde=True, common_bins=False, **{facet: "h"})

    assert len(panels) == 2
    for panel, level in zip(panels, ["u", "v"]):
        assert panel == histplot(data[data["h"] == level], x="x", kde=True)


def test_a_hue_in_a_grid_names_each_panels_curves_from_that_panel():
    """The late-binding trap `sns_distribution_hist` records for the bars.

    The names are resolved at render, after the loop over panels has ended.
    A resolver closing over the loop variables would ask the last panel,
    which holds one curve, for every panel's names. Each panel is asked for
    its own instead, and a panel holding a single group still names it
    (#608).
    """
    grid = sns.displot(split_frame(), x="v", hue="g", col="c", bins=3, kde=True)
    panels = read(grid.figure)

    assert [named(panel) for panel in panels] == [
        [("hist", "b"), ("hist", "a"), ("smooth", "b"), ("smooth", "a")],
        [("hist", "c"), ("smooth", "c")],
    ]


def test_each_curve_in_a_grid_carries_the_name_of_the_bars_in_its_color():
    """Named by color, checked against the artists rather than the legend.

    The layers follow draw order, so a panel's `hist` layers pair with its
    containers and its `smooth` layers with its lines. A curve must carry the
    name of the bars drawn in its color, and its points must be that line's.
    """
    grid = sns.displot(frame(), x="x", hue="g", col="h", kde=True)
    panels = read(grid.figure)

    assert len(panels) == 2
    for panel, ax in zip(panels, grid.axes.flat):
        hists = [layer for layer in panel if layer["type"] == "hist"]
        smooths = [layer for layer in panel if layer["type"] == "smooth"]
        assert named(panel) == named(hists) + named(smooths)
        assert len(hists) == len(ax.containers) == 3
        assert len(smooths) == len(ax.lines) == 3

        name_of_color = {
            to_rgb(container[0].get_facecolor()): layer["name"]
            for container, layer in zip(ax.containers, hists)
        }
        assert sorted(name_of_color.values()) == ["a", "b", "c"]
        for line, layer in zip(ax.lines, smooths):
            assert layer["name"] == name_of_color[to_rgb(line.get_color())]
            assert _on_the_line(layer["data"][0], line)


# ---------------------------------------------------------------------------
# Over an outline, in step with `histplot`.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "outline",
    [
        dict(element="step"),
        dict(element="poly"),
        dict(element="step", fill=False),
        dict(element="step", fill=False, hue="g"),
    ],
    ids=["step", "poly", "step unfilled", "step unfilled hue"],
)
def test_a_curve_over_an_outline_is_read_by_both_spellings(outline):
    """`histplot` used to register the overlay only where it drew bars.

    Over an outline both spellings registered the histogram and no curve,
    and this test pinned `displot` to that. `histplot` now reads the curve
    over an outline, so `displot` does too: the rule was that the two agree,
    and it still is.
    """
    data = frame()
    grid = sns.displot(data, x="x", kde=True, **outline)
    (figure_level,) = read(grid.figure)
    axes_level = histplot(data, x="x", kde=True, **outline)

    assert {layer["type"] for layer in figure_level} == {"hist", "smooth"}
    assert figure_level == axes_level


def test_an_unfilled_poly_under_a_density_is_read_by_both_spellings():
    """The decline `_drew_outline_lines` records, no longer the last word.

    The outline and the density are both `drawstyle="default"` lines, so
    nothing on them tells one from the other, and nothing was registered.
    The density is now identified by the support seaborn evaluated it at
    (`_densities_by_support`), which leaves the other line as the outline.
    """
    grid = sns.displot(frame(), x="x", element="poly", fill=False, kde=True)
    assert registered(grid.figure) == ["hist", "smooth"]

    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", element="poly", fill=False, kde=True, ax=ax)
    assert registered(fig) == ["hist", "smooth"]


@pytest.mark.parametrize("kwargs", [dict(), dict(kde=False)], ids=["default", "False"])
def test_no_density_asked_for_registers_no_smooth(kwargs):
    grid = sns.displot(frame(), x="x", hue="g", **kwargs)

    assert registered(grid.figure) == ["hist", "hist", "hist"]


# ---------------------------------------------------------------------------
# Nothing registers twice, and the neighbouring spellings are unchanged.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (dict(), ["hist", "smooth"]),
        (dict(hue="g"), ["hist"] * 3 + ["smooth"] * 3),
        (dict(col="h"), ["hist", "smooth"] * 2),
        (dict(hue="g", col="h"), (["hist"] * 3 + ["smooth"] * 3) * 2),
        (dict(row="g", col="h"), ["hist", "smooth"] * 6),
    ],
    ids=["plain", "hue", "col", "hue col", "row col"],
)
def test_each_curve_registers_exactly_once(kwargs, expected):
    """One `smooth` per drawn line, and no `line` for the same curve.

    seaborn draws the density through `Axes.plot`, which is patched; the
    internal context around the plotter call keeps it from registering.
    """
    grid = sns.displot(frame(), x="x", kde=True, **kwargs)
    plots = FigureManager.get_maidr(grid.figure)._plots

    assert [plot.type.value for plot in plots] == expected
    drawn = [line for ax in grid.axes.flat for line in ax.lines]
    assert expected.count("smooth") == len(drawn)
    # Every line was tagged for exactly one layer's selector.
    gids = [line.get_gid() for line in drawn]
    assert all(gid and gid.startswith("maidr-") for gid in gids)
    assert len(set(gids)) == len(gids)


def test_a_line_already_on_the_panel_is_not_claimed():
    """The snapshot the overlay is compared against.

    `displot` builds its own grid, so its panels arrive empty and no chart
    reaches this through it. Asked of the helper directly.
    """
    _, ax = plt.subplots()
    (earlier,) = ax.plot([0, 1], [0, 1])
    before = _lines_of(ax)
    (density,) = ax.plot([0, 1, 2], [0, 2, 0])

    assert _drew_density_lines(ax, before) == [density]
    assert _drew_density_lines(ax, []) == [earlier, density]
    assert _drew_density_lines(None, []) == []


@pytest.mark.parametrize(
    ("kde", "expected"), [(False, ["hist"]), (True, ["hist", "smooth"])]
)
def test_a_line_over_the_bars_is_a_density_only_when_one_was_asked_for(kde, expected):
    """The `kde` keyword decides, not the presence of a line.

    seaborn 0.13.2 adds a line to a panel of bars only for the density, so no
    chart separates the two. A stand-in plotter that draws bars and a line
    does: with ``kde=False`` the line is not announced as a density.
    """
    fig, ax = plt.subplots()

    class Plotter:
        data_variable = "x"

    plotter = Plotter()
    plotter.ax = ax

    def draw(**kwargs):
        ax.bar([0.5, 1.5, 2.5], [1, 2, 1], width=1.0)
        ax.plot([0, 1.5, 3], [1, 2, 1])

    sns_distribution_hist(draw, plotter, (), {"kde": kde})

    assert registered(fig) == expected


def test_histplot_with_an_overlay_is_unchanged():
    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", kde=True, ax=ax)
    assert registered(fig) == ["hist", "smooth"]

    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", hue="g", kde=True, ax=ax)
    assert registered(fig) == ["hist"] * 3 + ["smooth"] * 3
    assert named(read(fig)[0]) == [
        ("hist", "b"),
        ("hist", "c"),
        ("hist", "a"),
        ("smooth", "b"),
        ("smooth", "c"),
        ("smooth", "a"),
    ]


def test_histplot_mapped_onto_a_grid_is_unchanged():
    """`FacetGrid.map_dataframe(histplot)` reaches `sns_hist`, panel by panel."""
    grid = sns.FacetGrid(frame(), col="h").map_dataframe(sns.histplot, x="x", kde=True)

    assert registered(grid.figure) == ["hist", "smooth", "hist", "smooth"]


def test_displot_kind_kde_is_unchanged():
    grid = sns.displot(frame(), x="x", kind="kde")
    assert registered(grid.figure) == ["smooth"]

    grid = sns.displot(frame(), x="x", kind="kde", hue="g", col="h")
    assert registered(grid.figure) == ["smooth"] * 6


def test_kdeplot_is_unchanged():
    fig, ax = plt.subplots()
    sns.kdeplot(frame(), x="x", ax=ax)

    assert registered(fig) == ["smooth"]


# ---------------------------------------------------------------------------
# The schema and the selectors.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [dict(x="x"), dict(y="x"), dict(x="x", hue="g", col="h")],
    ids=["x", "y", "hue col"],
)
def test_the_curve_layers_axes_are_canonical(kwargs):
    grid = sns.displot(frame(), kde=True, **kwargs)
    panels = read(grid.figure)

    assert all("smooth" in [layer["type"] for layer in panel] for panel in panels)
    for panel in panels:
        for layer in panel:
            if layer["type"] != "smooth":
                continue
            axes = layer["axes"]
            assert set(axes) <= {"x", "y", "z"}
            for config in axes.values():
                assert isinstance(config, dict)
                assert isinstance(config["label"], str)
                assert set(config) <= {"label", "min", "max", "tickStep", "format"}
            # The curve is drawn on the bars' axes and is labeled as they are.
            assert axes == panel[0]["axes"]


def _svg_of(fig):
    """The exported SVG, parsed, with namespaces stripped for CSS matching."""
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


@pytest.mark.parametrize(
    ("kwargs", "curves"),
    [
        (dict(x="x"), 1),
        (dict(y="x"), 1),
        (dict(x="x", hue="g"), 3),
        (dict(x="x", col="h"), 2),
        (dict(x="x", hue="g", col="h"), 6),
    ],
    ids=["x", "y", "hue", "col", "hue col"],
)
def test_each_curve_selector_resolves_to_the_path_drawn_for_it(kwargs, curves):
    grid = sns.displot(frame(), kde=True, **kwargs)
    root = _svg_of(grid.figure)
    smooths = [
        plot.schema
        for plot in FigureManager.get_maidr(grid.figure)._plots
        if plot.type.value == "smooth"
    ]

    assert len(smooths) == curves
    matched = []
    for schema in smooths:
        (selector,) = schema["selectors"]
        found = CSSSelector(selector)(root)
        assert len(found) == 1, f"{selector!r} matched {len(found)} elements"
        # The path starts where the layer says its first point is drawn, so
        # it is this curve's path and not another panel's or group's.
        start = [float(value) for value in found[0].get("d").split()[1:3]]
        first = schema["data"][0][0]
        assert start == pytest.approx([first["svg_x"], first["svg_y"]], abs=1e-3)
        matched.append(found[0])

    assert len({id(element) for element in matched}) == curves
