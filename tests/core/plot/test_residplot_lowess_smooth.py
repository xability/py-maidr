"""``sns.residplot(lowess=True)`` reads its fitted curve as a ``smooth`` layer.

``residplot`` was not wrapped, so the matplotlib patches read it: the residual
scatter through ``Axes.scatter`` and the lowess curve through ``Axes.plot``,
which types every line ``line``. Measured on seaborn 0.13.2, 90 observations::

    sns.regplot(lowess=True)     point (90), smooth (1 x 30)
    sns.residplot()              point (90)
    sns.residplot(lowess=True)   point (90), line (1 x 90)     <- before
    sns.residplot(lowess=True)   point (90), smooth (1 x 30)   <- now

``maidr/patch/regplot.py`` now wraps ``residplot`` at both of its names. It
snapshots the axes before the draw, hands the scatter this call drew to the
``Axes.scatter`` patch -- the reader it had before -- and registers the curve
through the registration ``regplot`` uses.

Pinned here: the layers of each spelling, the curve's sampling, the selectors
resolved against the rendered SVG, the figure-level spellings, and what is not
read -- the zero line, a line drawn beforehand, a curve moved out of data
space, and another call's confidence band.

``lowess=True`` needs statsmodels. It is in the ``visualization`` extra that
the test environment installs, and the lowess tests already in the suite
(``test_smooth_sampling.py``, ``test_regplot_binned_estimates.py``) use it
without a guard, so this module does the same.
"""

from __future__ import annotations

import inspect
import re

import matplotlib
import numpy as np
import pandas as pd
import pytest

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
import seaborn.regression  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402  # activates patches
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.regplot import _DEFAULT_MAX_SMOOTH_POINTS  # noqa: E402
from maidr.patch.scatterplot import scatter as scatter_patch  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    """Ninety observations, the frame the measurements above were taken on."""
    rng = np.random.default_rng(0)
    n = 90
    return pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "y": rng.normal(size=n),
            "h": rng.choice(["u", "v"], n),
        }
    )


def _panels(fig) -> list[list[dict]]:
    """The emitted layers of each panel of a figure, in grid order."""
    schema = FigureManager.get_maidr(fig)._flatten_maidr()
    return [
        cell.get("layers", [])
        for row in schema["subplots"]
        for cell in row
        if cell.get("layers")
    ]


def _types(layers: list[dict]) -> list[str]:
    return [layer["type"].value for layer in layers]


def _emitted(fig) -> list[list[str]]:
    """The emitted layer types of each panel of a figure."""
    return [_types(layers) for layers in _panels(fig)]


def _registered(fig) -> list:
    """The layers registered against a figure, before any is superseded."""
    return list(FigureManager.get_maidr(fig)._plots)


def _xy(layer: dict) -> list[tuple[float, float]]:
    """The (x, y) pairs of a point layer, or of a smooth layer's one curve."""
    data = layer["data"]
    points = data[0] if data and isinstance(data[0], list) else data
    return [(point["x"], point["y"]) for point in points]


def _added_curve(ax):
    """The one line in data space on an axes: the fit, not the zero line."""
    (line,) = [one for one in ax.lines if one.get_transform() is ax.transData]
    return line


# --------------------------------------------------------------------------
# The binding
# --------------------------------------------------------------------------


def test_both_names_are_wrapped():
    # `jointplot(kind="resid")` imports `residplot` from `seaborn.regression`
    # inside the function body, so the re-export alone would leave it unread.
    for holder in (sns, seaborn.regression):
        assert type(holder.residplot).__name__ == "FunctionWrapper"


def test_seaborn_still_takes_ax_by_keyword():
    # The pre-draw snapshot reads `ax` from the keyword arguments alone.
    kind = inspect.signature(sns.residplot).parameters["ax"].kind

    assert kind is inspect.Parameter.KEYWORD_ONLY


# --------------------------------------------------------------------------
# The reading
# --------------------------------------------------------------------------


def test_a_lowess_residplot_is_point_and_smooth():
    # Fails on origin/main, which emitted ["point", "line"].
    ax = sns.residplot(_frame(), x="x", y="y", lowess=True)

    assert _emitted(ax.figure) == [["point", "smooth"]]
    assert [plot.type for plot in _registered(ax.figure)] == [
        PlotType.SCATTER,
        PlotType.SMOOTH,
    ]


def test_a_residplot_without_lowess_is_one_point_layer():
    # The zero line registers nothing, with or without a curve beside it
    # (`test_reference_lines.py` pins the same from the other side).
    ax = sns.residplot(_frame(), x="x", y="y")

    assert _emitted(ax.figure) == [["point"]]
    assert [plot.type for plot in _registered(ax.figure)] == [PlotType.SCATTER]


@pytest.mark.parametrize(
    "kwargs",
    [{"order": 2}, {"robust": True}],
    ids=["order=2", "robust"],
)
def test_a_fit_option_that_draws_no_curve_is_one_point_layer(kwargs):
    # `order` and `robust` change how the residuals are computed. Neither
    # draws a curve, so neither adds a layer.
    ax = sns.residplot(_frame(), x="x", y="y", **kwargs)

    assert len(ax.lines) == 1  # the zero line
    assert _emitted(ax.figure) == [["point"]]


def test_robust_with_lowess_reads_the_lowess_curve():
    ax = sns.residplot(_frame(), x="x", y="y", robust=True, lowess=True)

    assert _emitted(ax.figure) == [["point", "smooth"]]
    # Lowess returns the fit at the 90 observed x values.
    assert len(_added_curve(ax).get_xdata()) == 90


def test_order_two_with_lowess_reads_the_curve_seaborn_drew():
    # seaborn 0.13.2 tests `order > 1` before `lowess`, so this spelling
    # draws the order-2 polynomial fit of the residuals on a 100-point grid
    # -- flat at zero, since those residuals are orthogonal to it -- and not
    # a lowess. The layer reads the curve that was drawn.
    ax = sns.residplot(_frame(), x="x", y="y", order=2, lowess=True)
    curve = _added_curve(ax)

    assert len(curve.get_xdata()) == 100
    ((_, smooth),) = _panels(ax.figure)
    assert smooth["type"].value == "smooth"
    assert np.allclose([y for _, y in _xy(smooth)], 0.0, atol=1e-9)
    assert np.allclose(curve.get_ydata(), 0.0, atol=1e-9)


def test_seaborn_draws_the_zero_line_outside_data_space():
    # The wrapper tells the zero line from a fit by its transform alone. This
    # pins what that rests on: seaborn draws the zero line with `axhline`,
    # so it is the one line a plain `residplot` adds and it is not positioned
    # by the data transform. A seaborn that draws it another way fails here,
    # and `test_a_residplot_without_lowess_is_one_point_layer` fails with it.
    ax = sns.residplot(_frame(), x="x", y="y")
    (zero,) = ax.lines

    assert zero.get_transform() is not ax.transData
    assert list(zero.get_xdata()) == [0, 1]
    assert list(zero.get_ydata()) == [0, 0]


def test_a_two_observation_fit_is_read_though_it_is_flat_at_zero():
    # Why the zero line is not also recognized by its shape. The residuals of
    # a line through two observations are zero, so the lowess seaborn draws
    # over them is a two-vertex segment at y = 0 from the first x to the
    # last -- measured, y = [2.2e-16, 0.0] -- which is the shape of a zero
    # line drawn in data space. A shape test would decline this fit.
    ax = sns.residplot(x=np.array([0.0, 1.0]), y=np.array([1.0, 3.0]), lowess=True)
    curve = _added_curve(ax)
    ((_, smooth),) = _panels(ax.figure)

    assert list(curve.get_xdata()) == [0.0, 1.0]
    assert np.allclose(curve.get_ydata(), 0.0, atol=1e-12)
    assert smooth["type"].value == "smooth"
    assert [x for x, _ in _xy(smooth)] == [0.0, 1.0]


# --------------------------------------------------------------------------
# The smooth is built as regplot(lowess=True)'s is
# --------------------------------------------------------------------------


def test_the_curve_is_thinned_to_evenly_spaced_points():
    ax = sns.residplot(_frame(), x="x", y="y", lowess=True)
    curve = np.asarray(_added_curve(ax).get_xydata())
    ((_, smooth),) = _panels(ax.figure)
    xs, ys = (np.array(column) for column in zip(*_xy(smooth)))

    # The source curve sits on the observed x values, which are not evenly
    # spaced; the emitted points are, and they lie on the drawn segments.
    source_gaps = np.diff(curve[:, 0])
    assert len(curve) == 90
    assert source_gaps.max() / source_gaps.min() > 50
    assert len(xs) == _DEFAULT_MAX_SMOOTH_POINTS
    assert np.allclose(np.diff(xs), np.diff(xs)[0])
    assert (xs[0], xs[-1]) == (curve[0, 0], curve[-1, 0])
    assert np.allclose(ys, np.interp(xs, curve[:, 0], curve[:, 1]))


def test_it_is_the_smooth_a_lowess_regplot_of_the_residuals_gives():
    frame = _frame()
    ax = sns.residplot(frame, x="x", y="y", lowess=True)
    residuals = np.asarray(ax.collections[0].get_offsets())
    ((_, smooth),) = _panels(ax.figure)

    _, other = plt.subplots()
    sns.regplot(x=residuals[:, 0], y=residuals[:, 1], lowess=True, ax=other)
    ((_, expected),) = _panels(other.figure)

    assert expected["type"].value == "smooth"
    assert np.allclose(_xy(smooth), _xy(expected))
    assert set(smooth["data"][0][0]) == set(expected["data"][0][0])


# --------------------------------------------------------------------------
# The residual scatter reads as the Axes.scatter patch read it
# --------------------------------------------------------------------------


@pytest.mark.parametrize("lowess", [False, True], ids=["plain", "lowess"])
def test_the_scatter_reads_as_the_same_points_drawn_by_ax_scatter(lowess):
    ax = sns.residplot(_frame(), x="x", y="y", lowess=lowess, label="resid")
    points = ax.collections[0]
    (layers,) = _panels(ax.figure)
    scatter = layers[0]

    # The same offsets through the matplotlib call that drew them before
    # `residplot` was wrapped, on axes with the same labels and limits.
    _, other = plt.subplots()
    offsets = np.asarray(points.get_offsets())
    other.scatter(offsets[:, 0], offsets[:, 1], label="resid")
    other.set(
        xlabel=ax.get_xlabel(),
        ylabel=ax.get_ylabel(),
        xlim=ax.get_xlim(),
        ylim=ax.get_ylim(),
    )
    other.xaxis.set_major_locator(ax.xaxis.get_major_locator())
    ((expected,),) = _panels(other.figure)

    assert scatter["type"].value == "point"
    assert len(scatter["data"]) == 90
    assert scatter["data"] == expected["data"]
    assert scatter["axes"] == expected["axes"]
    assert scatter.get("name") == expected.get("name") == "resid"
    # Same selector form, each naming its own collection.
    strip = re.compile(r"[0-9a-f-]{36}")
    assert strip.sub("ID", scatter["selectors"]) == strip.sub(
        "ID", expected["selectors"]
    )


def test_the_scatter_patch_reads_a_collection_handed_to_it_by_hand():
    # The wrapper calls the `Axes.scatter` patch itself, as
    # `scatter(wrapped, instance, args, kwargs)` with a `wrapped` that returns
    # the collection already drawn and the axes as `instance`. This pins that
    # contract apart from `residplot`: the four parameters by name, and that
    # the layer reads the collection `wrapped` returned rather than the first
    # one on the axes.
    assert list(inspect.signature(scatter_patch).parameters) == [
        "wrapped",
        "instance",
        "args",
        "kwargs",
    ]

    from maidr.core.context_manager import ContextManager

    fig, ax = plt.subplots()
    with ContextManager.set_internal_context():
        ax.scatter([1, 2, 3], [1, 2, 3])
        second = ax.scatter([4, 5], [6, 7])
    scatter_patch(lambda *a, **k: second, ax, (), {})
    (plot,) = _registered(fig)

    assert plot.type is PlotType.SCATTER
    assert plot.ax is ax
    assert _xy(plot.schema) == [(4.0, 6.0), (5.0, 7.0)]


def test_reading_the_scatter_adds_no_axes_to_another_current_figure():
    # The scatter patch is handed the axes as `instance`. Handed anything
    # else it asks pyplot for the current axes, which creates one on a
    # current figure that has none (#755).
    fig, ax = plt.subplots()
    current = plt.figure()
    sns.residplot(_frame(), x="x", y="y", lowess=True, ax=ax)

    assert plt.gcf() is current
    assert current.axes == []
    assert _emitted(fig) == [["point", "smooth"]]


def test_scatter_kws_reach_the_scatter_and_change_no_layer():
    ax = sns.residplot(
        _frame(),
        x="x",
        y="y",
        lowess=True,
        scatter_kws={"s": 80, "marker": "x", "alpha": 0.3},
    )

    assert _emitted(ax.figure) == [["point", "smooth"]]


# --------------------------------------------------------------------------
# Selectors resolve to what was drawn
# --------------------------------------------------------------------------


def _render(fig):
    """Render a figure and return its SVG with namespaces stripped."""
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _to_svg(fig, ax, points) -> np.ndarray:
    """Data coordinates to the SVG's points, y running down from the top."""
    at = ax.transData.transform(np.asarray(points, dtype=float)) * 72 / fig.dpi
    at[:, 1] = fig.get_figheight() * 72 - at[:, 1]
    return at


@pytest.mark.parametrize(
    "line_kws",
    [None, {"color": "red", "lw": 1, "ls": "--"}],
    ids=["default", "line_kws"],
)
def test_the_selectors_resolve_to_the_drawn_markers_and_curve(line_kws):
    fig, ax = plt.subplots()
    sns.residplot(_frame(), x="x", y="y", lowess=True, line_kws=line_kws, ax=ax)
    root = _render(fig)
    scatter, smooth = (plot.schema for plot in _registered(fig))
    curve = _added_curve(ax)

    # One marker per residual.
    assert len(CSSSelector(scatter["selectors"])(root)) == 90

    # One path, outside <defs>, with the curve's 90 vertices and its ends.
    (selector,) = smooth["selectors"]
    assert selector == f"g[id='{curve.get_gid()}'] > path"
    (path,) = CSSSelector(selector)(root)
    assert not any(ancestor.tag == "defs" for ancestor in path.iterancestors())
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.get("d"))]
    vertices = np.array(list(zip(numbers[0::2], numbers[1::2])))
    drawn = _to_svg(fig, ax, curve.get_xydata())
    assert len(vertices) == 90
    assert np.allclose(vertices[[0, -1]], drawn[[0, -1]], atol=1e-3)

    # Each emitted point's svg position is its (x, y) as drawn.
    points = smooth["data"][0]
    assert np.allclose(
        [(point["svg_x"], point["svg_y"]) for point in points],
        _to_svg(fig, ax, [(point["x"], point["y"]) for point in points]),
        atol=1e-6,
    )


def test_the_zero_line_is_named_by_no_selector():
    fig, ax = plt.subplots()
    sns.residplot(_frame(), x="x", y="y", lowess=True, ax=ax)
    (zero,) = [line for line in ax.lines if line.get_transform() is not ax.transData]
    _render(fig)
    selectors = [str(plot.schema["selectors"]) for plot in _registered(fig)]

    # The highlight patch gives every drawn line an id; no layer names this
    # one's.
    assert zero.get_gid() is not None
    assert not any(zero.get_gid() in selector for selector in selectors)


# --------------------------------------------------------------------------
# Nothing registers twice
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line_kws",
    [None, {"label": "trend"}, {"label": "lowess"}],
    ids=["no label", "plain label", "smooth keyword label"],
)
def test_the_curve_registers_once(line_kws):
    # A label carrying a smooth keyword is what the `Axes.plot` patch
    # registers a `smooth` layer for; the draw runs in the internal context,
    # so it does not register the curve a second time.
    ax = sns.residplot(_frame(), x="x", y="y", lowess=True, line_kws=line_kws)
    plots = _registered(ax.figure)

    assert [plot.type for plot in plots] == [PlotType.SCATTER, PlotType.SMOOTH]
    assert plots[1]._regression_line is _added_curve(ax)
    assert _emitted(ax.figure) == [["point", "smooth"]]


def test_two_residplots_on_one_axes_each_read_their_own_artists():
    frame = _frame()
    fig, ax = plt.subplots()
    sns.residplot(frame[frame.h == "u"], x="x", y="y", lowess=True, ax=ax)
    sns.residplot(frame[frame.h == "v"], x="x", y="y", lowess=True, ax=ax)
    plots = _registered(fig)

    assert [plot.type for plot in plots] == [
        PlotType.SCATTER,
        PlotType.SMOOTH,
        PlotType.SCATTER,
        PlotType.SMOOTH,
    ]
    curves = [plot._regression_line for plot in plots if plot.type is PlotType.SMOOTH]
    assert curves[0] is not curves[1]
    counts = [len(layer["data"]) for layer in _panels(fig)[0][::2]]
    assert counts == [int((frame.h == "u").sum()), int((frame.h == "v").sum())]


def test_a_call_made_inside_another_patch_registers_nothing():
    from maidr.core.context_manager import ContextManager

    fig, ax = plt.subplots()
    with ContextManager.set_internal_context():
        sns.residplot(_frame(), x="x", y="y", lowess=True, ax=ax)

    with pytest.raises(KeyError):
        FigureManager.get_maidr(fig)


def test_the_unwrapped_function_still_registers_no_probe_and_no_zero_line():
    # `test_reference_lines.py` pins that a residual plot registers no line
    # layer for seaborn's color probe or for the zero line. The wrapper now
    # answers that for `sns.residplot`; this is the same chart read by the
    # matplotlib patches alone, which is the path that pinned it before.
    ax = sns.residplot.__wrapped__(_frame(), x="x", y="y")

    assert [plot.type for plot in _registered(ax.figure)] == [PlotType.SCATTER]
    assert _emitted(ax.figure) == [["point"]]


# --------------------------------------------------------------------------
# What else is on the axes
# --------------------------------------------------------------------------


def test_a_user_supplied_axes_is_the_one_read():
    fig, (left, right) = plt.subplots(1, 2)
    sns.residplot(_frame(), x="x", y="y", lowess=True, ax=right)

    assert {plot.ax for plot in _registered(fig)} == {right}
    assert _emitted(fig) == [["point", "smooth"]]
    assert len(left.lines) == 0


def test_a_line_drawn_first_is_not_claimed_as_the_fit():
    fig, ax = plt.subplots()
    (mine,) = ax.plot([-2, 2], [1, -1], label="mine")
    sns.residplot(_frame(), x="x", y="y", lowess=True, ax=ax)
    line, scatter, smooth = _registered(fig)

    # The caller's line stays the line layer's one series, and the smooth
    # layer holds the curve `residplot` drew.
    assert [plot.type for plot in (line, scatter, smooth)] == [
        PlotType.LINE,
        PlotType.SCATTER,
        PlotType.SMOOTH,
    ]
    assert [len(series) for series in line.schema["data"]] == [2]
    assert smooth._regression_line is not mine
    assert smooth._regression_line is _added_curve_after(ax, mine)

    # What is emitted follows the per-axes rule in the core
    # (`Maidr._superseded_line_layers`): a `line` layer is dropped only where
    # every series it reads is a line a `smooth` on the axes reads. The
    # caller's line is not the fit, so it is emitted, in registration order --
    # as beside a `regplot`, pinned in
    # `tests/core/test_superseded_curve_layers.py`. Until that rule compared
    # artists, any `smooth` dropped the axes' `line` layers and this emitted
    # `point, smooth`; before this patch the curve was the second series of
    # that line layer.
    assert _emitted(fig) == [["line", "point", "smooth"]]


def _added_curve_after(ax, earlier):
    """The data-space line on an axes other than one drawn beforehand."""
    (line,) = [
        one
        for one in ax.lines
        if one is not earlier and one.get_transform() is ax.transData
    ]
    return line


def test_a_curve_moved_out_of_data_space_is_declined():
    # `line_kws={"transform": ...}` positions the curve by something other
    # than the data transform, so its coordinates are not values of the
    # chart. It is left out, as the zero line is, rather than read as one.
    fig, ax = plt.subplots()
    sns.residplot(
        _frame(),
        x="x",
        y="y",
        lowess=True,
        ax=ax,
        line_kws={"transform": ax.transAxes},
    )

    assert _emitted(fig) == [["point"]]


@pytest.mark.parametrize("first", ["regplot", "residplot"])
def test_a_regplot_on_the_same_axes_reads_as_before(first):
    frame = _frame()

    _, alone = plt.subplots()
    sns.regplot(frame, x="x", y="y", ci=None, ax=alone)
    (expected,) = _panels(alone.figure)

    fig, ax = plt.subplots()
    calls = [
        lambda: sns.regplot(frame, x="x", y="y", ci=None, ax=ax),
        lambda: sns.residplot(frame, x="x", y="y", lowess=True, ax=ax),
    ]
    for call in calls if first == "regplot" else reversed(calls):
        call()
    (layers,) = _panels(fig)

    # Before this change the residual curve was a `line` here and so was
    # dropped: three layers, the lowess absent.
    assert _types(layers) == ["point", "smooth", "point", "smooth"]
    regression = layers[:2] if first == "regplot" else layers[2:]
    assert _types(expected) == ["point", "smooth"]
    for got, want in zip(regression, expected):
        assert np.allclose(_xy(got), _xy(want))


@pytest.mark.parametrize("first", ["regplot", "residplot"])
def test_the_residual_curve_takes_no_band_from_a_regplot(first):
    # `residplot` fits with `ci=None` and shades nothing. A smooth layer
    # otherwise asks every shaded region on the axes whether it brackets the
    # curve, and with few observations a `regplot`'s interval does: measured
    # over twelve observations, the residual curve was given the regression's
    # `yMin`/`yMax` in 18 of 80 charts. Seed 32 is one of them.
    rng = np.random.default_rng(32)
    x, y = rng.normal(size=12), rng.normal(size=12) * 0.3

    fig, ax = plt.subplots()
    calls = [
        lambda: sns.regplot(x=x, y=y, seed=0, ax=ax),
        lambda: sns.residplot(x=x, y=y, lowess=True, ax=ax),
    ]
    for call in calls if first == "regplot" else reversed(calls):
        call()
    (layers,) = _panels(fig)
    smooths = [layer for layer in layers if layer["type"].value == "smooth"]
    regression, residual = smooths if first == "regplot" else reversed(smooths)

    assert "yMin" in regression["data"][0][0]
    assert "yMin" not in residual["data"][0][0]
    assert "yMax" not in residual["data"][0][0]


# --------------------------------------------------------------------------
# Figure-level spellings
# --------------------------------------------------------------------------


def test_a_resid_jointplot_without_lowess_is_unchanged():
    grid = sns.jointplot(_frame(), x="x", y="y", kind="resid")

    assert _emitted(grid.figure) == [["hist"], ["point"], ["hist"]]


@pytest.mark.parametrize(
    "kwargs",
    [{"lowess": True}, {"joint_kws": {"lowess": True}}],
    ids=["keyword", "joint_kws"],
)
def test_a_resid_jointplot_passes_lowess_through(kwargs):
    # `jointplot` folds its extra keywords into `joint_kws`, so both
    # spellings reach `residplot`. Before: hist, point + line, hist.
    grid = sns.jointplot(_frame(), x="x", y="y", kind="resid", **kwargs)

    assert _emitted(grid.figure) == [["hist"], ["point", "smooth"], ["hist"]]
    assert sum(plot.type is PlotType.SMOOTH for plot in _registered(grid.figure)) == 1


def test_a_facet_grid_reads_each_panel():
    frame = _frame()
    grid = sns.FacetGrid(frame, col="h").map(sns.residplot, "x", "y", lowess=True)
    panels = _panels(grid.figure)

    assert [_types(layers) for layers in panels] == [["point", "smooth"]] * 2
    assert [len(layers[0]["data"]) for layers in panels] == [
        int((frame.h == "u").sum()),
        int((frame.h == "v").sum()),
    ]
    assert [len(layers[1]["data"][0]) for layers in panels] == [30, 30]


def test_a_facet_grid_without_lowess_is_unchanged():
    grid = sns.FacetGrid(_frame(), col="h").map(sns.residplot, "x", "y")

    assert _emitted(grid.figure) == [["point"], ["point"]]


def test_a_facet_grid_hue_names_each_curve_from_the_legend():
    # One call per level on one axes. Before, the two curves were the two
    # series of a single `line` layer; now each is a `smooth` named as a
    # `regplot` curve is, from the legend swatch of its color.
    grid = sns.FacetGrid(_frame(), hue="h").map(sns.residplot, "x", "y", lowess=True)
    grid.add_legend()
    (layers,) = _panels(grid.figure)

    assert _types(layers) == ["point", "smooth", "point", "smooth"]
    assert [layer.get("name") for layer in layers] == ["u", "u", "v", "v"]


def test_a_pair_grid_reads_each_off_diagonal_panel():
    grid = sns.PairGrid(_frame()[["x", "y"]]).map_offdiag(sns.residplot, lowess=True)

    assert _emitted(grid.figure) == [["point", "smooth"]] * 2
    assert [plot.type for plot in _registered(grid.figure)] == [
        PlotType.SCATTER,
        PlotType.SMOOTH,
    ] * 2


def test_a_pair_grid_without_lowess_is_unchanged():
    grid = sns.PairGrid(_frame()[["x", "y"]]).map_offdiag(sns.residplot)

    assert _emitted(grid.figure) == [["point"], ["point"]]
