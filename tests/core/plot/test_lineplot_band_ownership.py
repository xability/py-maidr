"""A line labelled as a fit took the band a ``seaborn.lineplot`` drew (#1028).

A ``smooth`` registered without a record of its call's shaded regions --
``ax.plot(..., label="kde")`` or ``label="linear fit"`` -- reads any region
that brackets it except one marked ``BAND_OWNED``. ``seaborn.lineplot`` marked
nothing, so such a line drawn inside a lineplot's band took it, and the
lineplot's line, handed that band as claimed by the smooth, lost it. Measured
on seaborn 0.13.2, matplotlib 3.11.2, on ``origin/main``: ``lineplot`` with
the default band, ``errorbar="sd"``, ``hue`` (the level whose band brackets
the fit), ``relplot(kind="line")``, in either draw order; and
``lineplot(estimator="median", errorbar=("pi", 80))``, whose band is read by a
``percentile_band`` layer, gave the smooth that band as well.

The ``lineplot`` patch now marks the regions its call drew as owned. A band
the caller draws with ``fill_between`` is not marked, so a fit drawn by hand
with its interval reads as before.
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

from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.regplot import BAND_OWNED  # noqa: E402
from maidr.util.confidence_band import band_edges_at, edges_of  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


X = [-2, 0, 2] * 3
Y = [0.2, 0.3, 0.2, 0.0, 0.5, 0.1, 0.4, 0.1, 0.3]
#: Two hue levels three units apart, so each band brackets only its own line.
HUE = pd.DataFrame(
    {"x": X * 2, "y": Y + [v + 3 for v in Y], "h": ["u"] * 9 + ["v"] * 9}
)


def _bands(ax) -> list:
    return [c for c in ax.collections if isinstance(c, PolyCollection)]


def _layers(fig) -> list[dict]:
    schema = FigureManager.get_maidr(fig)._flatten_maidr()
    return [
        layer for row in schema["subplots"] for cell in row for layer in cell["layers"]
    ]


def _band_of(ax, points: list[dict]):
    """The region whose edges a series' bounds were read from, or None."""
    if not points or "yMin" not in points[0]:
        return None
    x = np.array([p["x"] for p in points], dtype=float)
    y = np.array([p["y"] for p in points], dtype=float)
    lower = np.array([p["yMin"] for p in points], dtype=float)
    upper = np.array([p["yMax"] for p in points], dtype=float)
    hits = [
        c
        for c in _bands(ax)
        if (edges := edges_of(c, x, y)) is not None
        and np.allclose(np.asarray(edges[0], dtype=float), lower)
        and np.allclose(np.asarray(edges[1], dtype=float), upper)
    ]
    assert len(hits) == 1, f"bounds match {len(hits)} regions"
    return hits[0]


def _fit(label: str, y: float = 0.2):
    return lambda ax: ax.plot([-2, 0, 2], [y, y + 0.05, y], label=label)


LINEPLOTS = {
    "default": lambda ax: sns.lineplot(x=X, y=Y, ax=ax),
    "errorbar_sd": lambda ax: sns.lineplot(x=X, y=Y, errorbar="sd", ax=ax),
    "no_ax": lambda ax: sns.lineplot(x=X, y=Y),
}


@pytest.mark.parametrize("label", ["kde", "linear fit"])
@pytest.mark.parametrize(
    "fit_first", [False, True], ids=["lineplot_first", "fit_first"]
)
@pytest.mark.parametrize("spelling", list(LINEPLOTS))
def test_the_lineplot_line_keeps_its_band_and_the_fit_reads_none(
    spelling, fit_first, label
):
    fig, ax = plt.subplots()
    steps = [LINEPLOTS[spelling], _fit(label)]
    if fit_first:
        steps.reverse()
    for step in steps:
        step(ax)
    (band,) = _bands(ax)
    assert getattr(band, BAND_OWNED, False)

    layers = _layers(fig)
    # One line layer holding the lineplot's series, one smooth: nothing twice.
    assert [layer["type"] for layer in layers] == ["line", "smooth"]
    (series,) = layers[0]["data"]
    assert _band_of(ax, series) is band
    (curve,) = layers[1]["data"]
    assert _band_of(ax, curve) is None


def test_each_hue_level_keeps_its_band_beside_a_fit_inside_one():
    # Measured on main: the fit inside level `v`'s band took it, and `v` was
    # read with no interval while `u` kept its own.
    fig, ax = plt.subplots()
    sns.lineplot(HUE, x="x", y="y", hue="h", ax=ax)
    _fit("kde", y=3.2)(ax)
    bands = _bands(ax)
    assert len(bands) == 2
    assert all(getattr(band, BAND_OWNED, False) for band in bands)

    line, smooth = _layers(fig)
    assert (line["type"], smooth["type"]) == ("line", "smooth")
    assert len(line["data"]) == 2
    read = [_band_of(ax, series) for series in line["data"]]
    assert None not in read
    assert {id(band) for band in read} == {id(band) for band in bands}
    assert _band_of(ax, smooth["data"][0]) is None


def test_a_relplot_line_keeps_its_band_in_every_panel():
    grid = sns.relplot(data=HUE.assign(y=Y * 2), x="x", y="y", col="h", kind="line")
    for ax in grid.axes.flat:
        _fit("kde")(ax)
    layers = _layers(grid.figure)
    assert [layer["type"] for layer in layers] == ["line", "smooth"] * 2
    for ax, (line, smooth) in zip(grid.axes.flat, zip(layers[::2], layers[1::2])):
        (band,) = _bands(ax)
        assert getattr(band, BAND_OWNED, False)
        (series,) = line["data"]
        assert _band_of(ax, series) is band
        assert _band_of(ax, smooth["data"][0]) is None


def test_a_percentile_band_lineplot_keeps_its_band_from_a_fit():
    # The band is read by the `percentile_band` layer, not by the sweep; on
    # main the fit inside it was announced with it as well.
    fig, ax = plt.subplots()
    sns.lineplot(x=X, y=Y, estimator="median", errorbar=("pi", 80), ax=ax)
    _fit("kde")(ax)
    (band,) = _bands(ax)
    assert getattr(band, BAND_OWNED, False)
    percentile, smooth = _layers(fig)
    assert (percentile["type"], smooth["type"]) == ("percentile_band", "smooth")
    assert _band_of(ax, smooth["data"][0]) is None


def test_a_lineplot_alone_reads_its_band_as_the_sweep_does():
    # The mark changes what an unrecorded smooth may read, not what the line
    # reads: alone on its axes the line's bounds are the sweep's, value for
    # value.
    fig, ax = plt.subplots()
    sns.lineplot(HUE, x="x", y="y", hue="h", ax=ax)
    (line,) = _layers(fig)
    claimed: list = []
    for series in line["data"]:
        x = np.array([p["x"] for p in series], dtype=float)
        y = np.array([p["y"] for p in series], dtype=float)
        lower, upper, region = band_edges_at(ax, x, y, tuple(claimed))
        assert region is not None
        claimed.append(region)
        assert [p["yMin"] for p in series] == [float(v) for v in lower]
        assert [p["yMax"] for p in series] == [float(v) for v in upper]


def test_a_band_drawn_by_the_caller_is_not_marked():
    # A fit drawn by hand with `fill_between` beside a lineplot still reads
    # the band the caller drew for it; only the lineplot's band is marked.
    fig, ax = plt.subplots()
    sns.lineplot(x=X, y=Y, ax=ax)
    own = ax.fill_between([-2, 0, 2], [4, 4, 4], [6, 6, 6])
    _fit("linear fit", y=5)(ax)
    assert not getattr(own, BAND_OWNED, False)
    line, smooth = _layers(fig)
    assert _band_of(ax, smooth["data"][0]) is own
    (series,) = line["data"]
    assert _band_of(ax, series) is not own
    assert _band_of(ax, series) is not None


def test_an_earlier_region_on_another_axes_snapshot_is_not_marked():
    # `ax=` names the axes drawn on; the regions already there are left
    # unmarked whichever axes is current.
    fig, (left, right) = plt.subplots(1, 2)
    earlier = right.fill_between([-2, 0, 2], [0, 0, 0], [1, 1, 1])
    plt.sca(left)
    sns.lineplot(x=X, y=Y, ax=right)
    assert not getattr(earlier, BAND_OWNED, False)
    assert [getattr(c, BAND_OWNED, False) for c in _bands(right)] == [False, True]


def test_error_bars_mark_nothing():
    fig, ax = plt.subplots()
    sns.lineplot(x=X, y=Y, err_style="bars", ax=ax)
    assert not any(getattr(c, BAND_OWNED, False) for c in ax.collections)
