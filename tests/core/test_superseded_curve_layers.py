"""A regression line in one panel was deleting a line chart in another.

``regplot`` draws its fit through ``ax.plot``, so one curve registers both a
``LINE`` and a ``SMOOTH``. ``smooth`` is what it is and the ``line`` is the
duplicate — that much was right. What was wrong is that the question was asked
of the whole figure:

    has_smooth = any(plot.type == PlotType.SMOOTH for plot in plots)
    if has_smooth:
        return [plot for plot in plots if plot.type != PlotType.LINE]

*Any* smooth anywhere, then drop *every* line anywhere. The same shape of
defect as #376, one function call below the code that fixed it.

Two things followed, and neither errored:

    a regplot in panel 0      panel 1's line chart deleted, and the grid
                              collapsed from 1x2 to 1x1, since no surviving
                              layer carried the second column index
    a line drawn first        every kept layer inherited its predecessor's
                              selector id, so the highlight landed one layer
                              off

The second is the quieter one and only bites when the dropped layer is not
last, which is why it survived: `selector_ids` was never filtered alongside
`_plots`, and the two are paired by index in both directions (#378).

Since then the rule compares artists rather than types: a ``line`` layer is
dropped only when every series it reads is a line a ``smooth`` on the same
axes reads, and otherwise loses just those series. ``regplot`` no longer
registers its fit as a ``line`` at all, so the duplicate these tests need is
made with a line labelled as a fit, which the ``Axes.plot`` patches register
twice. See ``tests/core/plot/test_line_beside_fit.py``.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402
import seaborn as sns  # noqa: E402

import maidr  # noqa: F401,E402  # activates patches
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    """Close every figure a test opened, so state cannot leak between them."""
    yield
    plt.close("all")


def _frame() -> pd.DataFrame:
    """Two numeric columns, enough for a regression fit."""
    rng = np.random.default_rng(20260814)
    return pd.DataFrame({"a": rng.normal(size=40), "b": rng.normal(size=40)})


def _emitted(fig) -> list[list[list[str]]]:
    """The layer types of every subplot cell, as a row-major grid."""
    grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    return [
        [[layer["type"].value for layer in cell.get("layers", [])] for cell in row]
        for row in grid
    ]


def test_a_panel_with_no_fit_keeps_its_line() -> None:
    """The headline: a fit in one panel deleted a line chart in another.

    Panel 1 is written identically in both halves. Adding a ``regplot`` to
    panel 0 used to delete panel 1's line — and with it panel 1, since the
    grid's column count comes from the surviving layers' indices and nothing
    left carried column 1.
    """
    fig, axes = plt.subplots(1, 2)
    axes[0].scatter([1, 2, 3], [1, 2, 3])
    axes[1].plot([1, 2, 3], [3, 2, 1])

    assert _emitted(fig) == [[["point"], ["line"]]]
    plt.close(fig)

    fig, axes = plt.subplots(1, 2)
    sns.regplot(data=_frame(), x="a", y="b", ax=axes[0])
    axes[1].plot([1, 2, 3], [3, 2, 1])

    assert _emitted(fig) == [[["point", "smooth"], ["line"]]]


def test_a_fit_still_supersedes_the_line_it_drew() -> None:
    """The behavior that was right, and has to stay right.

    ``regplot`` used to draw its fit through the patched ``ax.plot``, so the
    curve arrived twice. It now draws in the internal context and registers
    only the ``smooth`` (``maidr/patch/regplot.py``), so there is no ``line``
    to drop; this pins that the fit is still announced once, as a fit, and
    not again as though it were data. The duplicate that does still arrive
    twice -- a line labelled as a fit -- is in
    ``tests/core/plot/test_line_beside_fit.py``.
    """
    fig, ax = plt.subplots()
    sns.regplot(data=_frame(), x="a", y="b", ax=ax)

    types = [plot.type for plot in FigureManager.get_maidr(fig).plots]
    assert PlotType.LINE not in types

    assert _emitted(fig) == [[["point", "smooth"]]]


def test_two_axes_each_drop_only_their_own_duplicate() -> None:
    """The title of the change, asserted directly.

    Two independent fits, each with its own genuine ``LINE``/``SMOOTH`` pair.
    Per-group evaluation makes this safe by construction, but "safe by
    construction" is what the figure-wide version was assumed to be — so the
    shape the fix is named for gets its own test rather than being inferred
    from the single-panel cases.
    """
    fig, axes = plt.subplots(1, 2)
    sns.regplot(data=_frame(), x="a", y="b", ax=axes[0])
    sns.regplot(data=_frame(), x="b", y="a", ax=axes[1])

    assert _emitted(fig) == [[["point", "smooth"], ["point", "smooth"]]]


def test_dropping_twice_changes_nothing() -> None:
    """Idempotence for the curve rules, not only the bar one.

    A single render calls the pass twice — once in ``_create_html_tag``
    before the elements are collected, once in ``_flatten_maidr`` — so every
    rule folded into it has to survive being asked again, not just the bar
    rule that arrived with the pass.

    The axes holds both shapes the line rule takes: a ``line`` layer whose
    one series is a labelled fit (dropped) on the left, and one holding a
    labelled fit beside a series of the caller's (narrowed to that series)
    on the right. Narrowing changes the layer rather than the list, so the
    series it describes are compared as well.
    """
    fig, (left, right) = plt.subplots(1, 2)
    left.plot([1, 2, 3], [1, 2, 3], label="linear fit")
    sns.regplot(data=_frame(), x="a", y="b", ax=left)
    right.plot([1, 2, 3], [3, 2, 1], label="revenue")
    right.plot([1, 2, 3], [1, 2, 3], label="linear fit")

    figure_maidr = FigureManager.get_maidr(fig)
    figure_maidr._drop_superseded_layers()
    after_once = (list(figure_maidr.plots), list(figure_maidr.selector_ids))
    series_once = [
        list(plot._series())
        for plot in figure_maidr.plots
        if plot.type == PlotType.LINE
    ]
    figure_maidr._drop_superseded_layers()

    assert (figure_maidr.plots, figure_maidr.selector_ids) == after_once
    assert [
        list(plot._series())
        for plot in figure_maidr.plots
        if plot.type == PlotType.LINE
    ] == series_once
    assert [len(lines) for lines in series_once] == [1]
    assert _emitted(fig) == [[["smooth", "point", "smooth"], ["line", "smooth"]]]


def test_a_deliberate_line_over_a_fit_is_kept() -> None:
    """A reference line on the same axes as a fit is not the fit's duplicate.

    This pinned the opposite until the rule compared artists: any ``smooth``
    on an axes dropped every ``line`` layer there, so the caller's line was
    emitted nowhere. The rule existed because ``regplot`` drew its fit
    through the patched ``ax.plot``, which registered one curve as both a
    ``line`` and a ``smooth``. It no longer does -- it draws in the internal
    context -- so the only ``line`` on this axes is the caller's, which reads
    a ``Line2D`` the ``smooth`` does not. It is kept, after the two layers
    ``regplot`` registered, in registration order.
    """
    fig, ax = plt.subplots()
    sns.regplot(data=_frame(), x="a", y="b", ax=ax)
    ax.plot([-2, 2], [0, 0], label="zero")

    assert _emitted(fig) == [[["point", "smooth", "line"]]]


def test_one_curve_registered_twice_keeps_one_layer_and_one_id() -> None:
    """The gid rule, which this change moved but did not alter.

    A ``_smooth_gid`` names one fitted curve, and a curve registered twice
    under the same gid is one chart described twice. That rule is unchanged —
    still asked of the whole figure rather than per axes, since whether one
    gid can span two axes was not measured here — but its *bookkeeping* moved
    into the shared filter, so it now drops the selector id alongside the
    layer where before it dropped neither or only the layer.

    The gid is stamped rather than drawn. Two ``regplot`` calls on one axes
    leave ``_smooth_gid`` as ``None`` on every layer, so no real drawing this
    reached makes the rule fire — and what is under test is the filtering, not
    how a collision arises. How many fits those calls register is likewise not
    the point, so it is read rather than asserted.
    """
    fig, ax = plt.subplots()
    sns.regplot(data=_frame(), x="a", y="b", ax=ax)
    sns.regplot(data=_frame(), x="b", y="a", ax=ax)

    figure_maidr = FigureManager.get_maidr(fig)
    smooths = [plot for plot in figure_maidr.plots if plot.type == PlotType.SMOOTH]
    assert len(smooths) > 1, "need at least two fits for one to be a duplicate"
    for smooth in smooths:
        smooth._smooth_gid = "one-and-the-same-curve"

    figure_maidr._flatten_maidr()

    kept = [plot for plot in figure_maidr.plots if plot.type == PlotType.SMOOTH]
    assert len(kept) == 1
    # The half that was not filtered before: an id goes with each layer.
    assert len(figure_maidr.selector_ids) == len(figure_maidr.plots)


def test_every_kept_layer_keeps_its_own_selector_id() -> None:
    """The quiet half, and the one that needs the dropped layer not to be last.

    ``_plots`` and ``selector_ids`` are paired by index in both directions:
    the artists are tagged with ``selector_ids[i]`` and the schema stamps the
    same index into the layer's selector string. The old dedup filtered one
    list and not the other, so every layer after the dropped one inherited its
    predecessor's id and the highlight landed one layer off, with nothing
    raised.

    The line is drawn *first* here so it is not the last registration —
    filtering only ``_plots`` is invisible when the drop is at the end. It is
    labelled as a fit, so the ``Axes.plot`` patches register it as both a
    ``line`` and a ``smooth`` and the ``line`` is the duplicate dropped; an
    unlabelled line beside a ``regplot`` is kept since the rule compares
    artists (``test_a_deliberate_line_over_a_fit_is_kept``).
    """
    fig, ax = plt.subplots()
    ax.plot([1, 2, 3], [3, 2, 1], label="linear fit")
    sns.regplot(data=_frame(), x="a", y="b", ax=ax)

    figure_maidr = FigureManager.get_maidr(fig)
    issued = list(figure_maidr.selector_ids)
    dropped = [plot.type for plot in figure_maidr.plots].index(PlotType.LINE)
    assert dropped == 0, "the line must not be the last registration"

    figure_maidr._flatten_maidr()

    assert len(figure_maidr.selector_ids) == len(figure_maidr.plots)
    assert figure_maidr.selector_ids == issued[1:]
