"""A line drawn beside a fitted curve is read; a fit read twice is read once.

``Maidr._superseded_line_layers`` used to drop every ``line`` layer on an
axes that held a ``smooth`` layer. It was written when ``regplot`` drew its
fit through the patched ``ax.plot``, so one curve registered both. Today
``regplot``, ``residplot``, ``kdeplot``, ``histplot(kde=True)`` and the
``displot``/``lmplot`` paths through them draw in the internal context and
register only the ``smooth``, so what the rule dropped was the caller's own
line. Measured on seaborn 0.13.2, matplotlib 3.11.2, before this change::

    regplot; ax.plot                     point, smooth          (line dropped)
    ax.plot; residplot(lowess=True)      point, smooth          (line dropped)
    regplot; sns.lineplot                point, smooth          (line dropped)
    lmplot(col=); ax.plot on each panel  point, smooth per panel
    kdeplot; ax.plot                     smooth                 (line dropped)
    histplot(kde=True); ax.plot          hist, smooth           (line dropped)
    ax.plot("Revenue"); ax.plot("linear fit")
                                         smooth                 (Revenue dropped)

The one path that still registers a single ``Line2D`` twice is a line whose
label names it a fit: both patches of ``Axes.plot`` see it, the line patch
adds it to the axes' ``line`` layer and the smooth patch registers it as a
``smooth`` (``maidr.patch.regplot.patched_plot``). The rule now compares
artists: a ``line`` layer is dropped when every series it reads is a line a
``smooth`` on the same axes reads, and a ``line`` layer holding a fit beside
other series stops describing the fit and keeps the rest.
"""

from __future__ import annotations

import re

import matplotlib
import numpy as np
import pandas as pd
import pytest

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402
from maidr.core.context_manager import ContextManager  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.mplfinance_lineplot import MplfinanceLinePlot  # noqa: E402
from maidr.exception.extraction_error import ExtractionError  # noqa: E402
from maidr.patch.lineplot import DRAWN_SERIES  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    """Ninety observations with a two-level column to facet or split on."""
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "x": rng.normal(size=90),
            "y": rng.normal(size=90),
            "h": rng.choice(["u", "v"], 90),
        }
    )


#: The line the caller draws: y = 0 across the data.
ZERO = ([-2, 2], [0, 0])

#: A small summary for ``sns.lineplot``, kept positive so it sits on a density.
SUMMARY = pd.DataFrame({"x": [-2.0, 0.0, 2.0], "y": [0.05, 0.3, 0.05]})


def _user_line(ax) -> None:
    ax.plot(*ZERO, label="zero")


def _regplot_then_plot():
    _user_line(sns.regplot(_frame(), x="x", y="y"))


def _plot_then_regplot():
    _, ax = plt.subplots()
    _user_line(ax)
    sns.regplot(_frame(), x="x", y="y", ax=ax)


def _plot_then_residplot():
    _, ax = plt.subplots()
    _user_line(ax)
    sns.residplot(_frame(), x="x", y="y", lowess=True, ax=ax)


def _residplot_then_plot():
    _user_line(sns.residplot(_frame(), x="x", y="y", lowess=True))


def _regplot_then_lineplot():
    ax = sns.regplot(_frame(), x="x", y="y")
    sns.lineplot(SUMMARY, x="x", y="y", ax=ax)


def _residplot_then_lineplot():
    ax = sns.residplot(_frame(), x="x", y="y", lowess=True)
    sns.lineplot(SUMMARY, x="x", y="y", ax=ax)


def _lmplot_then_plot():
    grid = sns.lmplot(_frame(), x="x", y="y", col="h")
    for ax in grid.axes.flat:
        _user_line(ax)


def _facetgrid_map_regplot_then_plot():
    grid = sns.FacetGrid(_frame(), col="h")
    grid.map(sns.regplot, "x", "y")
    grid.map(plt.plot, "x", "y")


def _facetgrid_map_regplot_then_lineplot():
    grid = sns.FacetGrid(_frame(), col="h")
    grid.map(sns.regplot, "x", "y")
    grid.map(sns.lineplot, "x", "y")


def _kdeplot_then_plot():
    ax = sns.kdeplot(_frame(), x="x")
    ax.plot([0, 0], [0, 0.4], label="mean")


def _plot_then_kdeplot():
    _, ax = plt.subplots()
    ax.plot([0, 0], [0, 0.4], label="mean")
    sns.kdeplot(_frame(), x="x", ax=ax)


def _kdeplot_hue_then_plot():
    ax = sns.kdeplot(_frame(), x="x", hue="h")
    ax.plot([0, 0], [0, 0.4], label="mean")


def _kdeplot_then_lineplot():
    ax = sns.kdeplot(_frame(), x="x")
    sns.lineplot(SUMMARY, x="x", y="y", ax=ax)


def _histplot_kde_then_plot():
    ax = sns.histplot(_frame(), x="x", kde=True)
    ax.plot([0, 0], [0, 10], label="mean")


def _displot_kde_then_plot():
    grid = sns.displot(_frame(), x="x", kind="kde")
    grid.ax.plot([0, 0], [0, 0.4], label="mean")


def _displot_hist_kde_then_plot():
    grid = sns.displot(_frame(), x="x", kde=True)
    grid.ax.plot([0, 0], [0, 10], label="mean")


def _pointplot_then_regplot():
    _, ax = plt.subplots()
    sns.pointplot(x=[0, 1, 2], y=[1, 2, 3], errorbar=None, native_scale=True, ax=ax)
    sns.regplot(_frame(), x="x", y="y", ax=ax)


#: Each spelling: what it registers (unchanged by this change), what it
#: emitted on main, and what it emits now, per panel in grid order.
SPELLINGS = {
    "regplot, then ax.plot": (
        _regplot_then_plot,
        ["point", "smooth", "line"],
        [["point", "smooth"]],
        [["point", "smooth", "line"]],
    ),
    "ax.plot, then regplot": (
        _plot_then_regplot,
        ["line", "point", "smooth"],
        [["point", "smooth"]],
        [["line", "point", "smooth"]],
    ),
    "ax.plot, then residplot(lowess=True)": (
        _plot_then_residplot,
        ["line", "point", "smooth"],
        [["point", "smooth"]],
        [["line", "point", "smooth"]],
    ),
    "residplot(lowess=True), then ax.plot": (
        _residplot_then_plot,
        ["point", "smooth", "line"],
        [["point", "smooth"]],
        [["point", "smooth", "line"]],
    ),
    "regplot, then sns.lineplot": (
        _regplot_then_lineplot,
        ["point", "smooth", "line"],
        [["point", "smooth"]],
        [["point", "smooth", "line"]],
    ),
    "residplot(lowess=True), then sns.lineplot": (
        _residplot_then_lineplot,
        ["point", "smooth", "line"],
        [["point", "smooth"]],
        [["point", "smooth", "line"]],
    ),
    "lmplot(col=), then ax.plot on each panel": (
        _lmplot_then_plot,
        ["point", "smooth", "point", "smooth", "line", "line"],
        [["point", "smooth"], ["point", "smooth"]],
        [["point", "smooth", "line"], ["point", "smooth", "line"]],
    ),
    "FacetGrid.map(regplot), then map(plt.plot)": (
        _facetgrid_map_regplot_then_plot,
        ["point", "smooth", "point", "smooth", "line", "line"],
        [["point", "smooth"], ["point", "smooth"]],
        [["point", "smooth", "line"], ["point", "smooth", "line"]],
    ),
    "FacetGrid.map(regplot), then map(sns.lineplot)": (
        _facetgrid_map_regplot_then_lineplot,
        ["point", "smooth", "point", "smooth", "line", "line"],
        [["point", "smooth"], ["point", "smooth"]],
        [["point", "smooth", "line"], ["point", "smooth", "line"]],
    ),
    "kdeplot, then ax.plot": (
        _kdeplot_then_plot,
        ["smooth", "line"],
        [["smooth"]],
        [["smooth", "line"]],
    ),
    "ax.plot, then kdeplot": (
        _plot_then_kdeplot,
        ["line", "smooth"],
        [["smooth"]],
        [["line", "smooth"]],
    ),
    "kdeplot(hue=), then ax.plot": (
        _kdeplot_hue_then_plot,
        ["smooth", "smooth", "line"],
        [["smooth", "smooth"]],
        [["smooth", "smooth", "line"]],
    ),
    "kdeplot, then sns.lineplot": (
        _kdeplot_then_lineplot,
        ["smooth", "line"],
        [["smooth"]],
        [["smooth", "line"]],
    ),
    "histplot(kde=True), then ax.plot": (
        _histplot_kde_then_plot,
        ["hist", "smooth", "line"],
        [["hist", "smooth"]],
        [["hist", "smooth", "line"]],
    ),
    "displot(kind='kde'), then ax.plot": (
        _displot_kde_then_plot,
        ["smooth", "line"],
        [["smooth"]],
        [["smooth", "line"]],
    ),
    "displot(kde=True), then ax.plot": (
        _displot_hist_kde_then_plot,
        ["hist", "smooth", "line"],
        [["hist", "smooth"]],
        [["hist", "smooth", "line"]],
    ),
    "pointplot(errorbar=None), then regplot": (
        _pointplot_then_regplot,
        ["line", "point", "smooth"],
        [["point", "smooth"]],
        [["line", "point", "smooth"]],
    ),
}


def _registered(fig) -> list[str]:
    return [plot.type.value for plot in FigureManager.get_maidr(fig).plots]


def _emitted(fig) -> list[list[str]]:
    """The layer types of every panel, in row-major order."""
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    return [
        [layer["type"].value for layer in cell.get("layers", [])]
        for row in grid
        for cell in row
    ]


def _line_layers(fig) -> list[dict]:
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    return [
        layer
        for row in grid
        for cell in row
        for layer in cell.get("layers", [])
        if layer["type"] == PlotType.LINE
    ]


@pytest.mark.parametrize("spelling", list(SPELLINGS))
def test_each_spelling_registers_as_before(spelling):
    # Nothing here changes what a call registers, only what the drop pass
    # keeps: each spelling registers one layer per thing it drew, and none
    # twice.
    draw, registered, _, _ = SPELLINGS[spelling]
    draw()
    assert _registered(plt.gcf()) == registered


@pytest.mark.parametrize("spelling", list(SPELLINGS))
def test_the_line_beside_the_fit_is_emitted(spelling):
    # Fails on main, where each emitted the `before` column of the table.
    draw, _, _, emitted = SPELLINGS[spelling]
    draw()
    assert _emitted(plt.gcf()) == emitted


@pytest.mark.parametrize(
    "spelling",
    [
        "regplot, then ax.plot",
        "ax.plot, then regplot",
        "ax.plot, then residplot(lowess=True)",
        "lmplot(col=), then ax.plot on each panel",
    ],
)
def test_the_kept_line_carries_the_callers_values(spelling):
    # The kept layer is the caller's line, one series of two points at y = 0,
    # not the fit read again.
    SPELLINGS[spelling][0]()
    for layer in _line_layers(plt.gcf()):
        assert [[(point["x"], point["y"]) for point in s] for s in layer["data"]] == [
            [(-2.0, 0.0), (2.0, 0.0)]
        ]


def _bounded(layer) -> int:
    """How many points of a layer carry an interval."""
    data = layer["data"]
    series = data if data and isinstance(data[0], list) else [data]
    return sum(1 for points in series for point in points if "yMin" in point)


@pytest.mark.parametrize(
    "spelling",
    [
        "regplot, then ax.plot",
        "ax.plot, then regplot",
        "lmplot(col=), then ax.plot on each panel",
    ],
)
def test_the_kept_line_is_not_given_the_fits_band(spelling):
    # The regression's confidence band brackets y = 0 across the data, and
    # the line reader asks every shaded region on the axes whether it
    # brackets the series. Measured with the line kept and nothing else
    # changed: both points of the caller's line carried the regression's
    # yMin/yMax. The band is the fit's, so the line is handed it as claimed
    # (`SmoothPlot.band_region`); the smooth keeps it at every point.
    SPELLINGS[spelling][0]()
    grid = FigureManager.get_maidr(plt.gcf())._flatten_maidr()["subplots"]
    for row in grid:
        for cell in row:
            counts = {layer["type"].value: _bounded(layer) for layer in cell["layers"]}
            assert counts == {"point": 0, "smooth": 30, "line": 0}


@pytest.mark.parametrize("line_first", [False, True])
def test_a_lineplot_beside_a_regplot_keeps_its_own_band(line_first):
    # Its own band is a region the smooth does not read, so it is still the
    # line's: three x values, each with an interval, and the fit keeps its.
    rng = np.random.default_rng(1)
    repeated = pd.DataFrame(
        {"x": np.repeat([-1.0, 0.0, 1.0], 10), "y": rng.normal(size=30) + 3}
    )
    fig, ax = plt.subplots()
    calls = [
        lambda: sns.lineplot(repeated, x="x", y="y", ax=ax),
        lambda: sns.regplot(_frame(), x="x", y="y", ax=ax),
    ]
    for call in calls if line_first else calls[::-1]:
        call()

    (cell,) = [
        cell
        for row in FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
        for cell in row
    ]
    counts = {layer["type"].value: _bounded(layer) for layer in cell["layers"]}
    assert counts == {"point": 0, "smooth": 30, "line": 3}


# --------------------------------------------------------------------------
# The duplicate that still arrives: a line labelled as a fit
# --------------------------------------------------------------------------


def test_a_line_labelled_as_a_fit_is_read_once_as_a_smooth():
    # Both `Axes.plot` patches see this line, so it registers as a `line` and
    # a `smooth` holding the same `Line2D`. The `line` is the duplicate.
    fig, ax = plt.subplots()
    (fit,) = ax.plot([0, 1, 2], [0, 1, 2], label="linear fit")

    figure_maidr = FigureManager.get_maidr(fig)
    line, smooth = figure_maidr.plots
    assert (line.type, smooth.type) == (PlotType.LINE, PlotType.SMOOTH)
    assert line._series() == [fit] and smooth.fitted_line() is fit

    assert _emitted(fig) == [["smooth"]]


@pytest.mark.parametrize("fit_first", [False, True])
def test_a_series_beside_a_labelled_fit_keeps_its_layer(fit_first):
    # One `line` layer per axes holds every `ax.plot` series, so the fit and
    # the caller's Revenue are two series of one layer. Main dropped the
    # layer, Revenue with it. Now the layer stops describing the fit, which
    # the smooth layer reads, and keeps Revenue.
    fig, ax = plt.subplots()
    calls = [
        lambda: ax.plot([0, 1, 2], [0, 1, 2], label="linear fit"),
        lambda: ax.plot([0, 1, 2], [0, 1.2, 1.8], label="Revenue"),
    ]
    for call in calls if fit_first else calls[::-1]:
        call()
    ax.legend()

    assert _registered(fig) == ["line", "smooth"]
    assert _emitted(fig) == [["line", "smooth"]]
    (layer,) = _line_layers(fig)
    assert [[point["y"] for point in s] for s in layer["data"]] == [[0, 1.2, 1.8]]
    # Named from its own label: the legend's two entries no longer pair with
    # the layer's one series by position.
    assert layer["data"][0][0]["z"] == "Revenue"


def test_the_axes_series_list_is_left_as_the_patch_keeps_it():
    # The `line` layer's series list is the axes' own, which later `ax.plot`
    # calls append to. Leaving the fit out must not edit that list.
    fig, ax = plt.subplots()
    (fit,) = ax.plot([0, 1, 2], [0, 1, 2], label="linear fit")
    (mine,) = ax.plot([0, 1, 2], [2, 1, 0], label="mine")

    FigureManager.get_maidr(fig)._flatten_maidr()

    assert getattr(ax, DRAWN_SERIES) == [fit, mine]


def test_two_labelled_fits_and_no_other_series_drop_the_line_layer():
    fig, ax = plt.subplots()
    ax.plot([0, 1, 2], [0, 1, 2], label="linear fit")
    ax.plot([0, 1, 2], [0, 2, 3], label="kde")

    assert _registered(fig) == ["line", "smooth", "smooth"]
    assert _emitted(fig) == [["smooth", "smooth"]]


def test_a_labelled_fit_on_one_axes_leaves_the_others_line_alone():
    # Per axes (#378): the fit on the left leaves the right's line whole.
    fig, (left, right) = plt.subplots(1, 2)
    left.plot([0, 1, 2], [0, 1, 2], label="linear fit")
    right.plot([0, 1, 2], [0, 1, 2], label="plain")

    assert _emitted(fig) == [["smooth"], ["line"]]


def test_a_line_seaborn_objects_draws_through_polyfit_is_a_line():
    # `so.Line()` over `so.PolyFit()` registers a `line`, and no `smooth`, so
    # this rule never sees it -- before or after.
    import seaborn.objects as so

    fig = plt.figure()
    so.Plot(_frame(), x="x", y="y").add(so.Dot()).add(so.Line(), so.PolyFit()).on(
        fig
    ).plot()

    assert _emitted(fig) == [["point", "line"]]


def test_a_line_drawn_before_a_histplot_kde_is_kept():
    # This pinned `hist, smooth, smooth` until the histogram patch read only
    # the lines its own call drew. It registered every line on the axes as a
    # density curve, the caller's earlier line included, so that line was
    # both a `line` and a `smooth` holding one `Line2D` and was read once, as
    # a density. The patch now takes the lines it added against a snapshot
    # (`tests/core/plot/test_histplot_kde_own_lines.py`), so the line is the
    # caller's alone and this rule keeps it.
    fig, ax = plt.subplots()
    ax.plot([0, 0], [0, 10], label="mean")
    sns.histplot(_frame(), x="x", kde=True, ax=ax)

    assert _registered(fig) == ["line", "hist", "smooth"]
    assert _emitted(fig) == [["line", "hist", "smooth"]]


# --------------------------------------------------------------------------
# A line layer of another class
# --------------------------------------------------------------------------


def _mplfinance_layer(ax) -> MplfinanceLinePlot:
    """Register a moving-average layer, which reads every line on ``ax``."""
    FigureManager.create_maidr(ax, PlotType.LINE, _maidr_date_nums=np.arange(3.0))
    (layer,) = [
        one
        for one in FigureManager.get_maidr(ax.figure).plots
        if isinstance(one, MplfinanceLinePlot)
    ]
    return layer


@pytest.mark.parametrize("with_other", [False, True])
def test_an_mplfinance_line_layer_is_compared_by_every_line_it_reads(with_other):
    # Constructed: no real mplfinance call puts a fit on its axes. The layer
    # reads every line on the axes and cannot be narrowed, so it is kept
    # unless every one of them is a line a smooth reads.
    fig, ax = plt.subplots()
    with ContextManager.set_internal_context():
        ax.plot([0, 1, 2], [0, 1, 2], label="linear fit")
        if with_other:
            ax.plot([0, 1, 2], [2, 1, 0], label="MA 3")
    (fit,) = [line for line in ax.lines if line.get_label() == "linear fit"]
    layer = _mplfinance_layer(ax)
    FigureManager.create_maidr(ax, PlotType.SMOOTH, regression_line=fit)

    kept = FigureManager.get_maidr(fig)
    kept._drop_superseded_layers()

    assert (layer in kept.plots) is with_other


# --------------------------------------------------------------------------
# Selectors
# --------------------------------------------------------------------------


def _render(fig):
    """Render ``fig`` and return its flattened layers and its SVG tree."""
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    layers = [layer for row in grid for cell in row for layer in cell["layers"]]
    return layers, root


def _matches(layer, root) -> list:
    selectors = layer["selectors"]
    if isinstance(selectors, str):
        selectors = [selectors]
    return [
        element for selector in selectors for element in CSSSelector(selector)(root)
    ]


def _group_id(element) -> str:
    """The id of the nearest ancestor group carrying one."""
    for ancestor in element.iterancestors("g"):
        if ancestor.get("id", "").startswith("maidr-"):
            return ancestor.get("id")
    return ""


@pytest.mark.parametrize(
    "spelling",
    [
        "regplot, then ax.plot",
        "ax.plot, then residplot(lowess=True)",
        "kdeplot, then ax.plot",
    ],
)
def test_the_kept_line_and_the_fit_select_their_own_paths(spelling):
    SPELLINGS[spelling][0]()
    fig = plt.gcf()
    (user,) = [
        line for line in fig.axes[0].lines if line.get_label() in ("zero", "mean")
    ]
    smooth = next(
        plot
        for plot in FigureManager.get_maidr(fig).plots
        if plot.type == PlotType.SMOOTH
    )
    layers, root = _render(fig)
    (line_layer,) = [layer for layer in layers if layer["type"] == PlotType.LINE]
    (smooth_layer,) = [layer for layer in layers if layer["type"] == PlotType.SMOOTH]

    line_paths = _matches(line_layer, root)
    smooth_paths = _matches(smooth_layer, root)

    assert len(line_paths) == 1
    assert {_group_id(path) for path in line_paths} == {user.get_gid()}
    assert len(smooth_paths) == 1
    assert {_group_id(path) for path in smooth_paths} == {
        smooth.fitted_line().get_gid()
    }
    assert user.get_gid() != smooth.fitted_line().get_gid()


def test_a_narrowed_layer_selects_only_the_series_it_kept():
    fig, ax = plt.subplots()
    (fit,) = ax.plot([0, 1, 2], [0, 1, 2], label="linear fit")
    (revenue,) = ax.plot([0, 1, 2], [0, 1.2, 1.8], label="Revenue")

    layers, root = _render(fig)
    (line_layer,) = [layer for layer in layers if layer["type"] == PlotType.LINE]
    (smooth_layer,) = [layer for layer in layers if layer["type"] == PlotType.SMOOTH]

    assert {_group_id(path) for path in _matches(line_layer, root)} == {
        revenue.get_gid()
    }
    assert {_group_id(path) for path in _matches(smooth_layer, root)} == {fit.get_gid()}


# --------------------------------------------------------------------------
# Only the line a smooth was handed supersedes anything
# --------------------------------------------------------------------------


def _revenue(ax):
    """A labelled series of the caller's, drawn before any fit."""
    (line,) = ax.plot([-2, 0, 2], [1, 2, 1.5], label="Revenue")
    return line


#: Every patch that registers a smooth, each over a labelled line of the
#: caller's drawn first -- the line `find_regression_line` would guess.
PRODUCERS = {
    "regplot": lambda ax: sns.regplot(_frame(), x="x", y="y", ax=ax),
    "regplot(lowess=True)": lambda ax: sns.regplot(
        _frame(), x="x", y="y", lowess=True, ax=ax
    ),
    "residplot(lowess=True)": lambda ax: sns.residplot(
        _frame(), x="x", y="y", lowess=True, ax=ax
    ),
    "kdeplot": lambda ax: sns.kdeplot(_frame(), x="x", ax=ax),
    "kdeplot(fill=True)": lambda ax: sns.kdeplot(_frame(), x="x", fill=True, ax=ax),
    "histplot(element='step', kde=True)": lambda ax: sns.histplot(
        _frame(), x="x", element="step", kde=True, ax=ax
    ),
    "ax.plot(label='linear fit')": lambda ax: ax.plot(
        [0, 1, 2], [0, 1, 2], label="linear fit"
    ),
}


@pytest.mark.parametrize("producer", list(PRODUCERS))
def test_every_smooth_a_call_registers_records_its_line(producer):
    # Measured: no real call leaves a smooth to guess its line. Each one is
    # handed the `Line2D` it drew, and the caller's labelled line drawn first
    # is neither that line nor left out of the line layer.
    fig, ax = plt.subplots()
    mine = _revenue(ax)
    PRODUCERS[producer](ax)

    smooths = [
        p for p in FigureManager.get_maidr(fig).plots if p.type == PlotType.SMOOTH
    ]
    assert smooths
    assert all(smooth.recorded_line() is not None for smooth in smooths)
    assert all(smooth.recorded_line() is not mine for smooth in smooths)
    (layer,) = _line_layers(fig)
    assert [[point["y"] for point in s] for s in layer["data"]] == [[1, 2, 1.5]]


@pytest.mark.parametrize("hue", [None, "h"])
def test_an_lmplot_with_a_labelled_line_keeps_it(hue):
    grid = sns.lmplot(_frame(), x="x", y="y", hue=hue)
    _revenue(grid.ax)

    emitted = _emitted(grid.figure)
    assert emitted[0][-1] == "line"
    (layer,) = _line_layers(grid.figure)
    assert [[point["y"] for point in s] for s in layer["data"]] == [[1, 2, 1.5]]


def test_a_smooth_without_a_recorded_line_supersedes_nothing():
    # Constructed: no real call registers a smooth without its line (above).
    # Such a layer guesses, at read time, the first labelled line on the
    # axes -- here the caller's Revenue. Asked of that guess, the rule left
    # Revenue out of the line layer and dropped the layer, so the chart read
    # as one fitted curve. It now acts only on a recorded line, and keeps
    # both: Revenue as the series it is, and the smooth as it reads.
    fig, ax = plt.subplots()
    mine = _revenue(ax)
    FigureManager.create_maidr(ax, PlotType.SMOOTH)

    assert _emitted(fig) == [["line", "smooth"]]
    (layer,) = _line_layers(fig)
    assert [[point["y"] for point in s] for s in layer["data"]] == [[1, 2, 1.5]]
    # The smooth's own reading is unchanged: it still reads the guess.
    smooth = next(
        plot
        for plot in FigureManager.get_maidr(fig).plots
        if plot.type == PlotType.SMOOTH
    )
    assert smooth.recorded_line() is None and smooth.fitted_line() is mine


# --------------------------------------------------------------------------
# A line layer that reads no line
# --------------------------------------------------------------------------


def _fit_on(ax):
    with ContextManager.set_internal_context():
        (fit,) = ax.plot([0, 1, 2], [0, 1, 2], label="linear fit")
    FigureManager.create_maidr(ax, PlotType.SMOOTH, regression_line=fit)


@pytest.mark.parametrize(
    "layer",
    [
        lambda ax: FigureManager.create_maidr(ax, PlotType.LINE, lines=[]),
        lambda ax: FigureManager.create_maidr(
            ax, PlotType.LINE, _maidr_date_nums=np.arange(3.0)
        ),
    ],
    ids=["MultiLinePlot", "MplfinanceLinePlot"],
)
def test_a_line_layer_with_no_line_of_its_own_is_dropped_beside_a_fit(layer):
    # Constructed: a patch declines a line layer that drew nothing. A layer
    # reading no line of its own raises `ExtractionError` when read, which is
    # fatal to the whole figure (first half); beside a smooth it is dropped,
    # as main dropped every line layer there (second half).
    fig, ax = plt.subplots()
    layer(ax)
    with pytest.raises(ExtractionError):
        FigureManager.get_maidr(fig)._flatten_maidr()
    plt.close(fig)

    fig, ax = plt.subplots()
    layer(ax)
    _fit_on(ax)
    assert _emitted(fig) == [["smooth"]]
