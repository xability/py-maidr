"""A hue-grouped scatter is one layer whose points name their groups (#544).

``seaborn`` draws a hue-grouped scatter as **one** ``PathCollection`` with a
color per point, not one collection per group, so the grouping survives in
the drawn artist only as those colors and in the legend that names them.
Read without it, every point is announced and nothing says which group it
belongs to. A sighted reader sees three colors and a legend; a blind reader
gets one undifferentiated cloud, and the grouping *is* the chart.

The groups used to be a layer each, because the grammar had no series
dimension for a scatter. maidr.js 5.2 gave it one (xability/maidr#1938): a
point names its group on ``zGroup``, the layer carries the legend under
``scatterGroups``, and the reader gets the whole cloud with an instrument
per group, then a view per group, from that one layer. So the layer is one
again, and what is asserted is what maidr.js builds those views from:

- **Every point survives, and names the group it was drawn in.**
- **The legend's order and the variable's name travel with the layer.**
- **The selector resolves to every marker, in the order of the points**,
  which is what puts a view's outline on its own group's markers. Read off
  the rendered SVG rather than trusted, because the highlight is the one
  channel nothing that listens to announcements can check
  (xability/maidr#814).
"""

from __future__ import annotations

import re

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import seaborn as sns  # noqa: E402
from matplotlib.collections import PathCollection  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402

import maidr  # noqa: E402
from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402

#: Three groups of four, so a layer holding a third of the points is
#: distinguishable from one holding all of them and from one holding none.
_RNG = np.random.default_rng(544)
FRAME = pd.DataFrame(
    {
        "x": _RNG.normal(0.0, 1.0, 12),
        "y": _RNG.normal(3.0, 2.0, 12),
        "g": ["a", "b", "c"] * 4,
        #: A second grouping, on a different cut of the rows, for the
        #: `style=` cases -- seaborn merges the legend when `hue` and
        #: `style` name the same column.
        "s": ["p", "q"] * 6,
    }
)


@pytest.fixture(autouse=True)
def _close_figures():
    """Close every figure a test opened, so state cannot leak between them."""
    yield
    plt.close("all")


def _layers(fig) -> list[dict]:
    """
    The layers a figure registered, in registration order.

    Parameters
    ----------
    fig : matplotlib.figure.Figure
        The figure to read.

    Returns
    -------
    list of dict
        Every layer of every subplot, or an empty list when none registered.
    """
    try:
        grid = FigureManager.get_maidr(fig)._flatten_maidr()["subplots"]
    except KeyError:
        return []
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _points(fig) -> list[dict]:
    """
    The scatter layers a figure registered.

    Parameters
    ----------
    fig : matplotlib.figure.Figure
        The figure to read.

    Returns
    -------
    list of dict
        The layers typed ``point``, in registration order.
    """
    return [layer for layer in _layers(fig) if layer[MaidrKey.TYPE] == PlotType.SCATTER]


def _selector_list(selectors):
    """
    The selectors a point layer names, one per entry.

    The payload carries a point layer's selectors as ONE string -- the
    per-point selectors joined with ``", "``, since the frontend's scatter
    model reads a string and nothing else (#316 in r-maidr, the same bundle
    contract) -- so the list is recovered from it for the assertions below.

    Each point's own selector is itself a two-entry list -- its ``<use>`` in
    matplotlib's optimized output, its inline ``<path>`` otherwise -- so the
    string is split only where the next point's ``<use>`` alternative begins.
    """
    if isinstance(selectors, str):
        return re.split(r", (?=g\[[^\]]*\] > g:nth-of-type)", selectors)
    return list(selectors)


def _marker_fills(html: str, gid: str) -> list[str]:
    """
    The fill of each drawn marker, in document order.

    Read out of the rendered SVG rather than off the artist, because the
    question these tests ask is what a selector would *land on*.

    Parameters
    ----------
    html : str
        The rendered chart.
    gid : str
        The id matplotlib wrote the collection's group under.

    Returns
    -------
    list of str
        One hex color per ``<g>`` holding a marker, in document order.
    """
    svg = html[html.index("<svg") : html.index("</svg>") + 6]
    opening = svg.rfind("<g", 0, svg.index(f'id="{gid}"'))

    depth, cursor = 0, opening
    while True:
        found = re.compile(r"<g\b|</g>").search(svg, cursor)
        if found.group() == "<g":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                closing = found.end()
                break
        cursor = found.end()

    block = svg[opening:closing]
    markers = re.findall(r"<g\b[^>]*>\s*(<use[^>]*/>)\s*</g>", block)
    return [re.search(r"fill: (#[0-9a-f]{6})", marker).group(1) for marker in markers]


def _legend_fills(ax) -> dict[str, str]:
    """
    The color the legend gives each group.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        The axes drawn on.

    Returns
    -------
    dict of str to str
        Group name to hex color.
    """
    legend = ax.get_legend()
    return {
        text.get_text(): to_hex(handle.get_markerfacecolor())
        for handle, text in zip(legend.legend_handles, legend.get_texts())
    }


def _collection(ax) -> PathCollection:
    """
    The one collection a scatter drew.

    Parameters
    ----------
    ax : matplotlib.axes.Axes
        The axes drawn on.

    Returns
    -------
    PathCollection
        The points.
    """
    drawn = [artist for artist in ax.collections if isinstance(artist, PathCollection)]
    assert len(drawn) == 1, "seaborn draws a hue-grouped scatter as one collection"
    return drawn[0]


def _groups(layer: dict) -> dict:
    """
    The points of a layer by the group each names.

    Parameters
    ----------
    layer : dict
        A ``point`` layer.

    Returns
    -------
    dict of str to list of dict
        Group name to its points, in the layer's order.
    """
    found: dict = {}
    for point in layer[MaidrKey.DATA]:
        found.setdefault(point.get(MaidrKey.Z_GROUP), []).append(point)
    return found


def test_a_hue_grouped_scatter_is_one_layer_carrying_its_legend():
    """Three groups, one layer, the legend's levels in the legend's order."""
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g")

    layers = _points(ax.figure)

    assert len(layers) == 1
    assert layers[0][MaidrKey.SCATTER_GROUPS] == {
        MaidrKey.LABEL: "g",
        MaidrKey.LEVELS: ["a", "b", "c"],
    }
    # The layer is the whole cloud, so it is no one group's to be named for.
    assert MaidrKey.NAME not in layers[0]


def test_each_point_names_its_own_group_and_every_point_is_read():
    """
    A point names the group it was drawn in, and nothing is lost.

    Both halves matter and they fail differently: a point naming the wrong
    group describes a chart the reader does not have, while a dropped row
    loses an observation with nothing to say so.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g")

    (layer,) = _points(ax.figure)
    announced = {
        name: sorted(round(float(point[MaidrKey.X]), 9) for point in points)
        for name, points in _groups(layer).items()
    }
    expected = {
        name: sorted(round(float(value), 9) for value in rows["x"])
        for name, rows in FRAME.groupby("g")
    }

    assert announced == expected
    assert len(layer[MaidrKey.DATA]) == len(FRAME)


def test_the_grouping_variable_is_named_on_the_z_axis():
    """
    ``z`` says what the groups are levels *of*; ``zGroup`` says which one.

    The variable's name appears nowhere else in the payload -- seaborn puts
    it on the legend title and nothing else -- so without this a reader is
    told they are in group "a" of something unnamed.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g")

    for layer in _points(ax.figure):
        assert layer[MaidrKey.AXES][MaidrKey.Z][MaidrKey.LABEL] == "g"


def test_the_nth_marker_drawn_is_the_nth_point_s_own_group():
    """
    The highlight follows the groups, asserted against the rendered SVG.

    This is the half no announcement can check. maidr.js pairs the marks the
    layer's selector matches with its points by position, and a view of one
    group borrows its marks from that pairing -- so a layer whose n-th point
    was not the n-th marker drawn would read correctly through audio, braille
    and text while outlining another group's dots, which is the failure
    xability/maidr#814 describes. So the assertion is made against the
    document: the marker at each point's position is painted its group's
    color.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g")
    collection = _collection(ax)
    collection.set_gid("points-under-test")
    html = str(maidr.render(ax.figure).get_html_string())

    fills = _marker_fills(html, "points-under-test")
    wanted = _legend_fills(ax)
    (layer,) = _points(ax.figure)

    assert len(fills) == len(FRAME), "one marker per point is drawn"
    assert len(layer[MaidrKey.DATA]) == len(fills), (
        "the frontend withdraws highlighting unless the resolved element "
        "count matches the point count"
    )
    # One selector for the whole collection, matching in document order.
    assert "nth-of-type" not in layer[MaidrKey.SELECTOR]
    assert [wanted[point[MaidrKey.Z_GROUP]] for point in layer[MaidrKey.DATA]] == fills


def test_an_ungrouped_scatter_is_untouched():
    """
    One color, one layer, and the selector it has always had.

    matplotlib writes a uniformly styled collection as one ``<g>`` holding
    every ``<use>``, so the group-wide selector is both correct and in
    document order there. Nothing about the split may reach this chart.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y")

    layers = _points(ax.figure)

    assert len(layers) == 1
    assert MaidrKey.NAME not in layers[0]
    assert len(layers[0][MaidrKey.DATA]) == len(FRAME)

    # One selector for the whole collection, not a list of positions, and
    # carried as the one string the frontend's scatter model reads. The
    # `maidr` attribute is rewritten to this render's own id on the way out,
    # so the shape is what is asserted rather than the literal string.
    selectors = layers[0][MaidrKey.SELECTOR]
    assert isinstance(selectors, str)
    # The `<use>` form matplotlib writes for a shared marker, or the inline
    # `<path>` form it writes when each point has a marker of its own.
    use, path = selectors.split(", ")
    assert use.endswith("] > g > use")
    assert path.endswith("] > path")
    assert "nth-of-type" not in selectors


def test_a_scatter_with_no_legend_is_read_as_one_layer():
    """
    Colors with no names are not a grouping worth splitting on.

    ``legend=False`` leaves the per-point colors in place and takes away the
    only thing that says what they mean. Layers called "1" and "2" are not an
    improvement on one cloud, so the chart is read as it always was.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g", legend=False)

    layers = _points(ax.figure)

    assert len(layers) == 1
    assert len(layers[0][MaidrKey.DATA]) == len(FRAME)


def test_a_continuous_hue_is_not_read_as_groups():
    """
    A color *scale* is not a grouping.

    Measured: ``hue=`` on a numeric column gives one distinct color per
    point against a legend of round-numbered levels that mostly match no
    point at all. Read as groups it would give one per observation, which is
    nonsense -- so a point that no swatch claims declines the whole reading.
    What the scale *is* is read instead; see
    ``tests/core/plot/test_scatter_depth.py``.
    """
    frame = FRAME.assign(v=_RNG.normal(0.0, 1.0, len(FRAME)))
    ax = sns.scatterplot(data=frame, x="x", y="y", hue="v")

    layers = _points(ax.figure)

    assert len(layers) == 1
    assert len(layers[0][MaidrKey.DATA]) == len(FRAME)
    assert MaidrKey.SCATTER_GROUPS not in layers[0]
    assert all(MaidrKey.Z_GROUP not in point for point in layers[0][MaidrKey.DATA])


def test_a_style_only_scatter_is_not_split():
    """
    ``style=`` groups by marker shape, which is not a color and not read.

    Every point is drawn in one color, and the three legend swatches are
    that same color -- so a color there means three things at once and
    cannot say which group a point is in. Declined rather than guessed at.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", style="g")

    layers = _points(ax.figure)

    assert len(layers) == 1
    assert len(layers[0][MaidrKey.DATA]) == len(FRAME)


def test_a_hue_and_style_scatter_still_groups_by_the_hue():
    """
    The extra legend entries do not confuse the split.

    Measured, that legend carries seven entries: two section headers drawn
    ``'w'`` with no marker, three hue swatches in the palette colors, and
    two style markers drawn in the neutral ``'.2'``. Only the hue swatches
    are colors the points were actually painted in.

    The two headers are why that condition is load-bearing rather than
    tidiness: both are white, so a reading that let them in would see one
    color claimed by two names, refuse the ambiguity, and read a perfectly
    ordinary grouped scatter as one cloud.

    Styled by a *different* column than the hue on purpose. Given the same
    column seaborn merges the two into a single legend section with no
    headers at all, and the case this test exists for never arises.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g", style="s")

    (layer,) = _points(ax.figure)

    assert layer[MaidrKey.SCATTER_GROUPS][MaidrKey.LEVELS] == ["a", "b", "c"]
    # The legend has no title here -- seaborn writes each variable's name as
    # an entry instead -- so the variable is named from the call.
    assert layer[MaidrKey.SCATTER_GROUPS][MaidrKey.LABEL] == "g"
    assert [point[MaidrKey.Z_GROUP] for point in layer[MaidrKey.DATA]] == list(
        FRAME["g"]
    )


def test_a_joint_panel_and_its_marginals_agree_about_the_groups():
    """
    The inconsistency that made this worth fixing, pinned.

    ``jointplot(hue=)``'s marginals already emitted one ``smooth`` per hue
    level while the joint panel emitted one ``point`` layer that named none
    of them, so within a single chart the summaries were navigable by group
    and the observations they summarize were not. The joint panel's one
    layer now carries the same levels, in the same order, for maidr.js to
    offer a view of each.
    """
    grid = sns.jointplot(data=FRAME, x="x", y="y", hue="g")

    layers = _layers(grid.figure)
    scatters = [layer for layer in layers if layer[MaidrKey.TYPE] == PlotType.SCATTER]
    smooths = [layer for layer in layers if layer[MaidrKey.TYPE] == PlotType.SMOOTH]

    (scatter,) = scatters
    assert scatter[MaidrKey.SCATTER_GROUPS][MaidrKey.LEVELS] == ["a", "b", "c"]
    # Two marginals, three levels each.
    assert len(smooths) == 6
    assert {layer[MaidrKey.NAME] for layer in smooths} == {"a", "b", "c"}


def test_a_pair_grid_groups_every_off_diagonal_panel():
    """
    The grouping reaches a grid, where the scatter is drawn once per cell.

    ``pairplot`` draws each off-diagonal panel with its own ``scatterplot``
    call, so this is the same reading repeated -- which is exactly why it is
    asserted: a fix that reached only the axes-level call would leave the
    chart most likely to be read this way behind.
    """
    grid = sns.pairplot(FRAME[["x", "y", "g"]], hue="g")

    scatters = [
        layer
        for layer in _layers(grid.figure)
        if layer[MaidrKey.TYPE] == PlotType.SCATTER
    ]

    # Two off-diagonal panels, each one layer of three groups.
    assert len(scatters) == 2
    for layer in scatters:
        assert layer[MaidrKey.SCATTER_GROUPS][MaidrKey.LEVELS] == ["a", "b", "c"]
        assert set(_groups(layer)) == {"a", "b", "c"}


def test_a_hue_order_that_names_only_some_levels_is_not_split():
    """
    A point no swatch claims declines the split, rather than vanishing.

    ``hue_order=["a", "b"]`` on a three-level column is a real chart and an
    awkward one: measured, seaborn draws all twelve points in three colors
    and puts two of them in the legend. The four points of the unnamed level
    are on the chart with nothing saying what they are.

    Split on the two named colors, those four would belong to no layer --
    announced nowhere, with nothing to say they had been dropped, which is
    the worst of the three possible outcomes. Declining reads all twelve as
    one cloud, which is what the chart did before any of this and loses
    nothing.
    """
    ax = sns.scatterplot(data=FRAME, x="x", y="y", hue="g", hue_order=["a", "b"])

    layers = _points(ax.figure)

    assert len(layers) == 1
    assert len(layers[0][MaidrKey.DATA]) == len(FRAME)


def test_seaborn_drops_a_non_finite_row_before_drawing():
    """
    The fact that keeps two indices in step, pinned rather than assumed.

    A group's membership is written in *collection* offsets while the SVG is
    numbered by *drawn* markers, and the reader tracks both because a marker
    matplotlib declines to draw would put every later highlight on its
    neighbour. Today the two never diverge on a chart that splits: only
    seaborn produces the per-point colors and the legend a split needs, and
    seaborn drops the non-finite row upstream of the artist.

    So this is the assumption made checkable. If a seaborn release stops
    dropping, this fails -- and that is the release where the reader's
    two-index arithmetic starts earning its keep rather than merely being
    correct.
    """
    frame = FRAME.copy()
    frame.loc[frame.index[4], "x"] = np.nan

    ax = sns.scatterplot(data=frame, x="x", y="y", hue="g")

    offsets = _collection(ax).get_offsets()
    assert len(offsets) == len(frame) - 1
    assert np.isfinite(np.asarray(offsets)).all()


def test_the_levels_come_out_in_the_legend_s_order_not_the_drawing_s():
    """#502's convention, asserted on a chart where the two disagree.

    The frame's first two rows are level "b" and `hue_order` puts "a" first,
    so the legend reads ``a, b`` while the first point drawn belongs to "b".
    A reading that grouped by first appearance would come out ``b, a``.

    Pinned here as well as on the rug split, because the ordering now lives in
    `grouped_by_name` and a shared rule that only one of its callers exercises
    is a rule the other has stopped testing. Measured: dropping the sort from
    the helper leaves this file green without it (#599).
    """
    frame = pd.DataFrame(
        {"x": [1.0, 2.0, 3.0, 4.0], "y": [1.0, 2.0, 3.0, 4.0], "g": list("bbaa")}
    )
    ax = sns.scatterplot(data=frame, x="x", y="y", hue="g", hue_order=["a", "b"])

    assert [text.get_text() for text in ax.get_legend().get_texts()] == ["a", "b"]
    (layer,) = _points(ax.figure)
    assert layer[MaidrKey.SCATTER_GROUPS][MaidrKey.LEVELS] == ["a", "b"]
    assert [point[MaidrKey.Z_GROUP] for point in layer[MaidrKey.DATA]] == list("bbaa")


def test_a_hue_on_one_level_is_read_as_one_layer():
    """One group is not a grouping, and the scatter declines it before the
    shared helper is reached.

    Its own ``len(named) < 2`` catches it: measured, a one-level ``hue=``
    gives two face-color rows in one color and one legend swatch. So
    `grouped_by_name`'s own fewer-than-two decline is **not** reachable from
    this caller, and no test here can exercise it -- which is why the rug
    split, where it is reachable, carries that half.
    """
    frame = pd.DataFrame({"x": [1.0, 2.0], "y": [1.0, 2.0], "g": ["a", "a"]})
    ax = sns.scatterplot(data=frame, x="x", y="y", hue="g")

    layers = _points(ax.figure)
    assert len(layers) == 1
    assert layers[0].get("name") is None
