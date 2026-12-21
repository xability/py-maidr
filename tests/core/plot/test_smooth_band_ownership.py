"""A smooth curve took a confidence band another call drew.

``SmoothPlot`` read its interval by asking every shaded region on its axes
whether it brackets the curve, and took the first that did. That is right for
a ``regplot`` alone with its own band and wrong for every other curve on the
axes. Measured on seaborn 0.13.2, matplotlib 3.11.2, on ``origin/main``:

* ``regplot(ci=None)`` beside a ``regplot`` with a band was announced with the
  other fit's interval, in either draw order;
* of two ``regplot`` calls with bands on one axes, both curves read the first
  region that bracketed them, so one carried the other's interval;
  ``lmplot(hue=...)`` is that chart, and with 90 observations split in two
  levels the second level read the first level's band;
* a ``kdeplot`` curve, a ``kdeplot(fill=True)`` outline, a
  ``histplot(kde=True)`` curve and ``ax.plot(..., label="linear fit")`` beside
  a wide ``regplot`` band were each given that band;
* a ``histplot(kde=True)`` curve beside a ``lineplot`` took the lineplot's
  band, and the lineplot's own line then lost it, because a band a smooth
  reads is held as claimed against the ``line`` layers.

Each registration now hands over the shaded regions its own call drew
(``DRAWN_BANDS``): ``regplot`` the regions added by the draw, the density
patches none. The curve reads its interval from those alone. A recorded region
is marked as owned, so a curve registered without a record -- ``ax.plot`` with
a fit keyword in its label, or a layer built by hand -- reads any bracketing
region except an owned one, which is how a plain ``line`` reads its band and
keeps ``ax.plot(x, fit, label="linear fit")`` with the caller's own
``fill_between`` reading that band, as it did.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

sns = pytest.importorskip("seaborn")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402

from maidr.core.enum import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.regplot import BAND_OWNED, DRAWN_BANDS, SmoothPlot  # noqa: E402
from maidr.core.plot.lineplot import MultiLinePlot  # noqa: E402
from maidr.util.confidence_band import band_edges_at, edges_of  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 90
    frame = pd.DataFrame(
        {
            "x": rng.normal(size=n),
            "y": rng.normal(size=n),
            "g": rng.choice(list("abc"), n),
            "h": rng.choice(["u", "v"], n),
        }
    )
    frame["y2"] = frame.x * 0.3 + rng.normal(size=n) * 0.2
    return frame


DF = _frame()
SMALL = DF.iloc[:12]
#: Eight points scattered a whole unit either side of 0.2: a band wide enough
#: to bracket a standard normal density drawn on the same axes.
WIDE = pd.DataFrame(
    {
        "x": np.linspace(-2, 2, 8),
        "y": 0.2 + np.array([1, -1, 0.8, -0.9, 1.1, -1.2, 0.9, -0.8]),
    }
)
NORMAL = np.random.default_rng(1).normal(size=200)


def _drawn(ax, fn) -> tuple:
    """Call ``fn(ax)`` and return the shaded regions it added to ``ax``."""
    before = set(ax.collections)
    fn(ax)
    return tuple(
        c for c in ax.collections if isinstance(c, PolyCollection) and c not in before
    )


def _plots(fig, cls) -> list:
    maidr = FigureManager.figs.get(fig)
    if maidr is None:
        return []
    return [p for p in maidr._plots if isinstance(p, cls)]


def _points(plot) -> list[dict]:
    data = plot.schema["data"]
    return data[0] if data and isinstance(data[0], list) else data


def _band_of(ax, points: list[dict]):
    """The region, among ``ax``'s, whose edges a series' bounds were read from."""
    if not points or "yMin" not in points[0]:
        return None
    x = np.array([p["x"] for p in points], dtype=float)
    y = np.array([p["y"] for p in points], dtype=float)
    lower = np.array([p["yMin"] for p in points], dtype=float)
    upper = np.array([p["yMax"] for p in points], dtype=float)
    hits = [
        c
        for c in ax.collections
        if isinstance(c, PolyCollection)
        and (edges := edges_of(c, x, y)) is not None
        and np.array_equal(edges[0], lower)
        and np.array_equal(edges[1], upper)
    ]
    assert len(hits) == 1, f"bounds match {len(hits)} regions"
    return hits[0]


def _regplot(data, **kwargs):
    return lambda ax: sns.regplot(data=data, x="x", y="y", ax=ax, seed=0, **kwargs)


def _lineplot(ax):
    return sns.lineplot(
        x=[-2, 0, 2] * 3, y=[0.2, 0.3, 0.2, 0.0, 0.5, 0.1, 0.4, 0.1, 0.3], ax=ax
    )


#: Two calls on one axes: (name, first, first's curve has a band,
#: second, second's curve has a band). Each smooth must read exactly the band
#: its own call drew, or none.
PAIRS = [
    ("regplot+ci_none", _regplot(SMALL), True, _regplot(SMALL, ci=None), False),
    ("regplot+lowess", _regplot(SMALL), True, _regplot(SMALL, lowess=True), False),
    (
        "regplot+regplot",
        _regplot(SMALL),
        True,
        lambda ax: sns.regplot(data=DF, x="x", y="y2", ax=ax, seed=0),
        True,
    ),
    (
        "regplot+kdeplot",
        _regplot(WIDE),
        True,
        lambda ax: sns.kdeplot(x=NORMAL, ax=ax),
        False,
    ),
    (
        "regplot+kdeplot_fill",
        _regplot(WIDE),
        True,
        lambda ax: sns.kdeplot(x=NORMAL, fill=True, ax=ax),
        False,
    ),
    (
        "regplot+histplot_kde",
        _regplot(WIDE),
        True,
        lambda ax: sns.histplot(x=NORMAL, stat="density", kde=True, ax=ax),
        False,
    ),
    (
        "regplot+plot_linear_fit",
        _regplot(SMALL),
        True,
        lambda ax: ax.plot([-1, 1], [0, 0.1], label="linear fit"),
        False,
    ),
    (
        "regplot+residplot_lowess",
        _regplot(SMALL),
        True,
        lambda ax: sns.residplot(data=SMALL, x="x", y="y", lowess=True, ax=ax),
        False,
    ),
]


def _pair_ids():
    return [p[0] for p in PAIRS]


@pytest.mark.parametrize("swap", [False, True], ids=["in_order", "swapped"])
@pytest.mark.parametrize(
    "name,first,first_band,second,second_band", PAIRS, ids=_pair_ids()
)
def test_each_curve_reads_only_the_band_its_own_call_drew(
    name, first, first_band, second, second_band, swap
):
    calls = [(first, first_band), (second, second_band)]
    if swap:
        calls.reverse()
    fig, ax = plt.subplots()
    expected = []
    for fn, has_band in calls:
        before = list(_plots(fig, SmoothPlot))
        drawn = _drawn(ax, fn)
        added = [p for p in _plots(fig, SmoothPlot) if p not in before]
        assert len(added) == 1, f"one smooth per call, got {len(added)}"
        expected.append((added[0], drawn[0] if has_band else None))
        if has_band:
            assert len(drawn) == 1

    for plot, own in expected:
        assert _band_of(ax, _points(plot)) is own


def test_lmplot_hue_levels_each_read_their_own_band():
    # Measured on main: with two levels, `v` read `u`'s band; with three,
    # `b` read `c`'s. A level's band is the region drawn in its color.
    for hue in ("h", "g"):
        grid = sns.lmplot(data=DF, x="x", y="y2", hue=hue, seed=0)
        ax = grid.ax
        smooths = _plots(grid.figure, SmoothPlot)
        assert len(smooths) == DF[hue].nunique()
        bands = [_band_of(ax, _points(plot)) for plot in smooths]
        assert len({id(b) for b in bands}) == len(bands)
        for plot, band in zip(smooths, bands):
            curve = np.asarray(matplotlib.colors.to_rgb(plot.fitted_line().get_color()))
            assert np.allclose(band.get_facecolor()[0][:3], curve)
        plt.close("all")


@pytest.mark.parametrize(
    "draw",
    [
        lambda: sns.regplot(data=DF, x="x", y="y2", seed=0),
        lambda: sns.regplot(data=SMALL, x="x", y="y", seed=0),
        lambda: sns.regplot(data=DF, x="x", y="y2", seed=0, order=2),
        lambda: sns.regplot(
            data=DF.assign(x=DF.x.round()), x="x", y="y2", seed=0, x_estimator=np.mean
        ),
        lambda: sns.regplot(data=DF, x="x", y="y2", seed=0, x_bins=5),
        lambda: sns.regplot(data=DF, x="x", y="y2", seed=0, truncate=False),
        lambda: sns.lmplot(data=DF, x="x", y="y2", seed=0),
        lambda: sns.lmplot(data=DF, x="x", y="y2", col="h", seed=0),
        lambda: sns.lmplot(data=DF, x="x", y="y2", row="h", col="g", seed=0),
        lambda: sns.jointplot(
            data=DF, x="x", y="y2", kind="reg", joint_kws={"seed": 0}
        ),
        lambda: sns.pairplot(DF[["x", "y2"]], kind="reg", plot_kws={"seed": 0}),
    ],
    ids=[
        "regplot",
        "regplot_small",
        "order2",
        "x_estimator",
        "x_bins",
        "truncate_false",
        "lmplot",
        "lmplot_col",
        "lmplot_row_col",
        "jointplot_reg",
        "pairplot_reg",
    ],
)
def test_a_regression_alone_on_its_axes_reads_as_the_sweep_read_it(draw):
    # One fit per axes: the band its call drew is the only region there, so
    # the reading is the sweep's, value for value -- the reading main gave.
    # `jointplot`'s marginal densities are smooths too, with no band either
    # way.
    draw()
    smooths = _plots(plt.gcf(), SmoothPlot)
    banded = 0
    for plot in smooths:
        points = _points(plot)
        x = np.array([p["x"] for p in points])
        y = np.array([p["y"] for p in points])
        lower, upper, region = band_edges_at(plot.ax, x, y)
        if region is None:
            assert not any("yMin" in p for p in points)
            continue
        banded += 1
        assert all("yMin" in p and "yMax" in p for p in points)
        assert [p["yMin"] for p in points] == [float(v) for v in lower]
        assert [p["yMax"] for p in points] == [float(v) for v in upper]
    # Every curve whose call drew a band reads it; no other curve reads one.
    assert banded == sum(bool(p._drawn_bands) for p in smooths) >= 1


def test_a_lineplot_keeps_its_band_beside_a_density_curve():
    # Measured on main: the kde curve took the lineplot's band and the line,
    # handed that band as claimed, lost it.
    for order in (False, True):
        fig, ax = plt.subplots()
        steps = [
            (_lineplot, "line"),
            (lambda a: sns.histplot(x=SMALL.x, stat="density", kde=True, ax=a), "kde"),
        ]
        if order:
            steps.reverse()
        own = {}
        for fn, key in steps:
            own[key] = _drawn(ax, fn)
        (line_layer,) = _plots(fig, MultiLinePlot)
        (smooth,) = _plots(fig, SmoothPlot)
        assert _band_of(ax, _points(smooth)) is None
        (series,) = line_layer.schema["data"]
        assert _band_of(ax, series) is own["line"][0]
        plt.close("all")


@pytest.mark.parametrize("band_first", [False, True], ids=["fit_first", "band_first"])
def test_a_fit_drawn_by_hand_keeps_the_band_drawn_by_hand(band_first):
    # `ax.plot` records no band: it never draws one, but neither does the call
    # that draws any line whose band a chart shades. A fit and its interval
    # drawn by hand read together, as on main.
    fig, ax = plt.subplots()
    plot = lambda a: a.plot([0, 1, 2], [0, 1, 2], label="linear fit")  # noqa: E731
    fill = lambda a: a.fill_between([0, 1, 2], [-1, 0, 1], [1, 2, 3])  # noqa: E731
    steps = [fill, plot] if band_first else [plot, fill]
    drawn = [_drawn(ax, fn) for fn in steps]
    region = drawn[0][0] if band_first else drawn[1][0]
    (smooth,) = _plots(fig, SmoothPlot)
    assert smooth._drawn_bands is None
    assert _band_of(ax, _points(smooth)) is region


def test_a_hand_built_smooth_reads_an_unowned_band_and_not_an_owned_one():
    # A layer built without a record of its call's regions keeps the sweep,
    # minus regions another call recorded as its own curve's band.
    fig, ax = plt.subplots()
    reg = _drawn(ax, _regplot(SMALL))
    (line,) = ax.plot([-1, 1], [0, 0.1])
    FigureManager.create_maidr(ax, PlotType.SMOOTH, regression_line=line)
    hand = [p for p in _plots(fig, SmoothPlot) if p.fitted_line() is line]
    assert len(hand) == 1
    assert getattr(reg[0], BAND_OWNED, False)
    # Measured on main: the regplot's band was this curve's.
    assert _band_of(ax, _points(hand[0])) is None

    fig, ax = plt.subplots()
    (line,) = ax.plot([0, 1, 2], [0, 1, 2])
    own = ax.fill_between([0, 1, 2], [-1, 0, 1], [1, 2, 3])
    FigureManager.create_maidr(ax, PlotType.SMOOTH, regression_line=line)
    (hand,) = _plots(fig, SmoothPlot)
    assert _band_of(ax, _points(hand)) is own


def test_a_line_labelled_as_a_fit_leaves_a_lineplot_its_band():
    # Pinned before #1028 as the other way round: `lineplot` recorded no
    # ownership of its band, so an unrecorded smooth bracketed by it took it
    # and the lineplot's line lost it. The `lineplot` patch now marks the band
    # its call drew as owned (`BAND_OWNED`), so the smooth reads none and the
    # line keeps its own. More spellings: test_lineplot_band_ownership.py.
    fig, ax = plt.subplots()
    lp = _drawn(ax, _lineplot)
    ax.plot([-2, 0, 2], [0.2, 0.25, 0.2], label="kde")
    (smooth,) = _plots(fig, SmoothPlot)
    assert getattr(lp[0], BAND_OWNED, False)
    layers = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"][0][0]["layers"]
    assert [layer["type"] for layer in layers] == ["line", "smooth"]
    (series,) = layers[0]["data"]
    assert _band_of(ax, series) is lp[0]
    assert _band_of(ax, layers[1]["data"][0]) is None
    assert _band_of(ax, _points(smooth)) is None


@pytest.mark.parametrize(
    "draw",
    [
        lambda ax: sns.regplot(data=SMALL, x="x", y="y", ax=ax, ci=None),
        lambda ax: sns.residplot(data=SMALL, x="x", y="y", lowess=True, ax=ax),
        lambda ax: sns.kdeplot(x=NORMAL, ax=ax),
        lambda ax: sns.kdeplot(x=NORMAL, fill=True, ax=ax),
        lambda ax: sns.histplot(x=NORMAL, kde=True, ax=ax),
    ],
    ids=["regplot_ci_none", "residplot", "kdeplot", "kdeplot_fill", "histplot_kde"],
)
def test_a_call_that_shades_no_interval_records_none(draw):
    fig, ax = plt.subplots()
    draw(ax)
    smooths = _plots(fig, SmoothPlot)
    assert smooths
    assert all(plot._drawn_bands == () for plot in smooths)


def test_a_regplot_records_the_band_it_drew_and_marks_it_owned():
    fig, ax = plt.subplots()
    drawn = _drawn(ax, _regplot(SMALL))
    (smooth,) = _plots(fig, SmoothPlot)
    assert smooth._drawn_bands == drawn
    assert getattr(drawn[0], BAND_OWNED, False)
    assert smooth.band_region() is drawn[0]


def test_figure_level_density_reads_no_band_beside_a_regression():
    # `displot` panels are fresh, so the curve is the first thing a band could
    # be read against only once something else is drawn into the panel.
    grid = sns.displot(x=NORMAL, kind="hist", stat="density", kde=True)
    reg = _drawn(grid.ax, _regplot(WIDE))
    smooths = _plots(grid.figure, SmoothPlot)
    assert len(smooths) == 2
    bands = [_band_of(grid.ax, _points(p)) for p in smooths]
    assert bands.count(None) == 1
    assert reg[0] in bands

    grid = sns.displot(x=NORMAL, kind="kde")
    _drawn(grid.ax, _regplot(WIDE))
    smooths = _plots(grid.figure, SmoothPlot)
    assert [p._drawn_bands for p in smooths].count(()) == 1


def test_the_band_keyword_is_named_once():
    # Imported at both ends, as `DRAWN_POINTS` is.
    from maidr.patch import histogram, kdeplot, regplot

    assert regplot.DRAWN_BANDS is DRAWN_BANDS
    assert kdeplot.DRAWN_BANDS is DRAWN_BANDS
    assert histogram.DRAWN_BANDS is DRAWN_BANDS
