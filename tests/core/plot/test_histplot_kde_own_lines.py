"""``histplot(kde=True)`` reads as density curves only the lines it drew.

``sns_hist`` registered every ``Line2D`` on the axes as a ``smooth`` layer
when ``kde=True`` drew bars. On an axes that started empty that was the
call's own curves and nothing else; on one that already held lines it was
not. Measured on seaborn 0.13.2, matplotlib 3.11.2, before this change
(registered layers)::

    ax.plot(...); histplot(kde=True)     line, hist, smooth, smooth
    ax.axvline(0); histplot(kde=True)    hist, smooth, smooth
    regplot; histplot(kde=True)          point, smooth, hist, smooth, smooth
    histplot(kde=True) twice             hist, smooth, hist, smooth, smooth
    kdeplot; histplot(kde=True)          smooth, hist, smooth, smooth

The extra ``smooth`` was the caller's line announced as a density, the
``axvline`` read as a curve from 0 to 1, or another call's fit or density
registered a second time. The call now takes the lines it added against the
snapshot it already takes before the draw (``_drew_density_lines``, the
reading ``displot`` uses). Over bars seaborn reaches ``Axes.plot`` only for
the densities, so those are exactly the curves.

The ``element="step"``/``"poly"`` paths and ``displot`` already read against
a snapshot (#983) and are pinned here unchanged, as is ``kdeplot``, which
has taken its own lines since #711.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd
import pytest

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402

import maidr  # noqa: F401,E402  # activates patches
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "x": rng.normal(size=90),
            "y": rng.normal(size=90),
            "h": rng.choice(["u", "v"], 90),
        }
    )


def _other() -> pd.DataFrame:
    """A second sample, centred elsewhere so its curve differs."""
    return pd.DataFrame({"x": np.random.default_rng(1).normal(3, 1, size=90)})


def _plots(fig) -> list:
    return list(FigureManager.get_maidr(fig).plots)


def _registered(fig) -> list[str]:
    return [plot.type.value for plot in _plots(fig)]


def _emitted(fig) -> list[list[str]]:
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    return [
        [layer["type"].value for layer in cell.get("layers", [])]
        for row in grid
        for cell in row
    ]


def _curves(fig) -> list:
    """The line each smooth layer reads, in registration order."""
    return [
        plot._regression_line for plot in _plots(fig) if plot.type == PlotType.SMOOTH
    ]


def _added_by(draw, ax) -> list:
    """Run ``draw`` and return the lines it added to ``ax``."""
    before = list(ax.lines)
    draw()
    return [line for line in ax.lines if not any(line is seen for seen in before)]


def _readings(fig) -> list[tuple[str, object]]:
    """Each emitted layer as its type and data, ids and selectors left out."""
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    return [
        (layer["type"].value, layer["data"])
        for row in grid
        for cell in row
        for layer in cell.get("layers", [])
    ]


def _without(readings: list, kinds: tuple) -> list:
    return [reading for reading in readings if reading[0] not in kinds]


# --------------------------------------------------------------------------
# What was already on the axes
# --------------------------------------------------------------------------


@pytest.mark.parametrize("hue", [None, "h"])
def test_a_line_drawn_first_is_not_read_as_a_density(hue):
    # Fails before this change: the caller's line was a second smooth layer.
    fig, ax = plt.subplots()
    (mine,) = ax.plot([0, 0], [0, 10], label="mean")
    drawn = _added_by(
        lambda: sns.histplot(_frame(), x="x", hue=hue, kde=True, ax=ax), ax
    )

    assert mine not in _curves(fig)
    assert _curves(fig) == drawn
    hists = ["hist"] * (2 if hue else 1)
    smooths = ["smooth"] * (2 if hue else 1)
    assert _registered(fig) == ["line", *hists, *smooths]
    # The line is kept beside the fit (#988), and read as the caller's.
    assert _emitted(fig) == [["line", *hists, *smooths]]


def test_a_line_drawn_through_pyplot_without_ax_is_not_read_as_a_density():
    # No `ax=`: the snapshot is taken on `plt.gca()`, the axes seaborn draws
    # on (`prospective_axes`).
    plt.figure()
    (mine,) = plt.plot([0, 0], [0, 10], label="mean")
    sns.histplot(_frame(), x="x", kde=True)

    fig = plt.gcf()
    assert mine not in _curves(fig)
    assert _registered(fig) == ["line", "hist", "smooth"]


def test_an_axvline_is_not_read_as_a_density():
    # `axvline` adds a `Line2D` through `add_line`, so no line patch sees it,
    # but it is among `ax.lines` -- and was read as a curve whose x runs 0 to
    # 1 in axes space.
    fig, ax = plt.subplots()
    rule = ax.axvline(0)
    sns.histplot(_frame(), x="x", kde=True, ax=ax)

    assert rule not in _curves(fig)
    assert _registered(fig) == ["hist", "smooth"]


def test_a_regplot_fit_is_not_registered_again():
    fig, ax = plt.subplots()
    sns.regplot(_frame(), x="x", y="y", ax=ax)
    (fit,) = _curves(fig)
    sns.histplot(_frame(), x="x", kde=True, ax=ax)

    assert _registered(fig) == ["point", "smooth", "hist", "smooth"]
    assert _curves(fig)[0] is fit
    assert _curves(fig).count(fit) == 1


@pytest.mark.parametrize("hue", [None, "h"])
def test_two_histplots_each_read_their_own_curves(hue):
    # The first call's curves were registered a second time by the second.
    fig, ax = plt.subplots()
    first = _added_by(
        lambda: sns.histplot(_frame(), x="x", hue=hue, kde=True, ax=ax), ax
    )
    second = _added_by(lambda: sns.histplot(_other(), x="x", kde=True, ax=ax), ax)

    assert _curves(fig) == first + second
    groups = 2 if hue else 1
    assert _registered(fig) == (
        ["hist"] * groups + ["smooth"] * groups + ["hist", "smooth"]
    )


def test_a_kdeplot_curve_is_not_registered_again():
    fig, ax = plt.subplots()
    sns.kdeplot(_other(), x="x", ax=ax)
    (density,) = _curves(fig)
    drawn = _added_by(
        lambda: sns.histplot(_frame(), x="x", kde=True, stat="density", ax=ax), ax
    )

    assert _curves(fig) == [density, *drawn]
    assert _registered(fig) == ["smooth", "hist", "smooth"]


@pytest.mark.parametrize("hue", [None, "h"])
def test_what_the_call_reads_does_not_depend_on_what_was_there(hue):
    # The histogram and its curves read the same over a line drawn first as
    # on a clean axes: the same bars, the same density values.
    _, clean = plt.subplots()
    sns.histplot(_frame(), x="x", hue=hue, kde=True, ax=clean)
    expected = _readings(clean.figure)

    _, ax = plt.subplots()
    ax.plot([0, 0], [0, 10], label="mean")
    sns.histplot(_frame(), x="x", hue=hue, kde=True, ax=ax)

    assert _without(_readings(ax.figure), ("line",)) == expected


# --------------------------------------------------------------------------
# On an empty axes, every spelling reads as before
# --------------------------------------------------------------------------

#: Measured before this change, on an axes or grid that started empty.
EMPTY = {
    "histplot(kde=True)": (
        lambda: sns.histplot(_frame(), x="x", kde=True),
        [["hist", "smooth"]],
    ),
    "histplot(hue=, kde=True)": (
        lambda: sns.histplot(_frame(), x="x", hue="h", kde=True),
        [["hist", "hist", "smooth", "smooth"]],
    ),
    "histplot(element='step', kde=True)": (
        lambda: sns.histplot(_frame(), x="x", element="step", kde=True),
        [["hist", "smooth"]],
    ),
    "histplot(element='poly', kde=True)": (
        lambda: sns.histplot(_frame(), x="x", element="poly", kde=True),
        [["hist", "smooth"]],
    ),
    "histplot(element='step', fill=False, kde=True)": (
        lambda: sns.histplot(_frame(), x="x", element="step", fill=False, kde=True),
        [["hist", "smooth"]],
    ),
    "histplot(element='poly', fill=False, kde=True)": (
        lambda: sns.histplot(_frame(), x="x", element="poly", fill=False, kde=True),
        [["hist", "smooth"]],
    ),
    "displot(kde=True)": (
        lambda: sns.displot(_frame(), x="x", kde=True),
        [["hist", "smooth"]],
    ),
    "displot(hue=, kde=True)": (
        lambda: sns.displot(_frame(), x="x", hue="h", kde=True),
        [["hist", "hist", "smooth", "smooth"]],
    ),
    "displot(element='step', kde=True)": (
        lambda: sns.displot(_frame(), x="x", element="step", kde=True),
        [["hist", "smooth"]],
    ),
    "displot(col=, kde=True)": (
        lambda: sns.displot(_frame(), x="x", col="h", kde=True),
        [["hist", "smooth"], ["hist", "smooth"]],
    ),
}


@pytest.mark.parametrize("spelling", list(EMPTY))
def test_an_empty_axes_reads_as_before(spelling):
    draw, emitted = EMPTY[spelling]
    draw()
    fig = plt.gcf()

    assert _emitted(fig) == emitted
    # Each curve is a line on the figure, read once.
    curves = _curves(fig)
    assert len({id(curve) for curve in curves}) == len(curves)
    assert all(any(curve in ax.lines for ax in fig.axes) for curve in curves)


@pytest.mark.parametrize("hue", [None, "h"])
def test_on_an_empty_axes_every_line_drawn_is_a_curve(hue):
    # Over bars the plotter adds a line for each density and nothing else, so
    # the curves read are every line on the axes, as the sweep found them.
    _, ax = plt.subplots()
    sns.histplot(_frame(), x="x", hue=hue, kde=True, ax=ax)

    assert _curves(ax.figure) == list(ax.lines)


# --------------------------------------------------------------------------
# kdeplot already reads only its own lines (#711)
# --------------------------------------------------------------------------


def test_kdeplot_reads_only_its_own_lines():
    fig, ax = plt.subplots()
    (mine,) = ax.plot([0, 0], [0, 0.4], label="mean")
    rule = ax.axvline(1)
    first = _added_by(lambda: sns.kdeplot(_frame(), x="x", ax=ax), ax)
    second = _added_by(lambda: sns.kdeplot(_other(), x="x", ax=ax), ax)

    assert _curves(fig) == first + second
    assert mine not in _curves(fig) and rule not in _curves(fig)
    assert _registered(fig) == ["line", "smooth", "smooth"]
