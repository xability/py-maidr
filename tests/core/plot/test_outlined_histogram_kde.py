"""A density drawn over an outlined histogram is read, in both spellings.

`element="step"` and `element="poly"` draw a histogram as an outline rather
than as bars. With `kde=True` seaborn draws the density over it, and neither
`histplot` nor `displot` registered a layer for that curve: the overlay was
registered only on the path a bar chart takes. Measured on seaborn 0.13.2,
on the frame below, the same through `histplot` and `displot`:

                                              before    now
    element="step", kde=True                  hist      hist, smooth
    element="poly", kde=True                  hist      hist, smooth
    element="step", fill=False, kde=True      hist      hist, smooth
    element="poly", fill=False, kde=True      nothing   hist, smooth

How the density is told from the outline:

* **Filled.** The outline is a `PolyCollection`, and seaborn reaches
  `Axes.plot` only for the density, so every `Line2D` the call added is one.
* **Unfilled.** The outline is a `Line2D` too, and nothing on the drawn lines
  separates the two for certain: the drawstyle and the vertex count are both
  the caller's to move (`line_kws=`, `kde_kws={"gridsize": ...}`), and the
  draw order pairs them only when every group has a density. What is certain
  is where seaborn evaluated each density, which is where it plots it. So a
  line is a density when its positions along the data axis equal a support
  seaborn computed during the call (`_densities_by_support` in
  `maidr/patch/histogram.py`).

Most tests here hold a chart to two readings made independently of that
rule: its histogram layers must equal those of the same call without
`kde=True`, and its curves must equal those `histplot(kde=True)` reads over
bars, where the density is the only line. A swapped outline and density
would fail both.

Declined, and pinned below: a curve beside a histogram that cannot be read,
an outline that lies exactly on a density's support, and any call whose
densities are not all accounted for.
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
from maidr.core.plot.outlined_histogram import reads as outline_reads  # noqa: E402
from maidr.exception import UnsupportedPlotError  # noqa: E402
from maidr.patch import histogram as patch  # noqa: E402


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
            "w": rng.uniform(1, 3, n),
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


#: The four ways seaborn draws a histogram as an outline.
OUTLINES = {
    "step": dict(element="step"),
    "poly": dict(element="poly"),
    "step unfilled": dict(element="step", fill=False),
    "poly unfilled": dict(element="poly", fill=False),
}


def registered(fig) -> list[str]:
    """The types registered for a figure, before any layer is dropped."""
    try:
        return [plot.type.value for plot in FigureManager.get_maidr(fig)._plots]
    except UnsupportedPlotError:
        return []


def read(fig) -> list[list[dict]]:
    """What each panel emits, row-major: one dict per layer, in order.

    Read off the emitted schema, so a layer the schema drops is absent here.
    A curve is reduced to its ``(x, y)`` pairs: its ``svg_x``/``svg_y``
    depend on the figure's size.
    """
    try:
        schema = FigureManager.get_maidr(fig)._flatten_maidr()
    except UnsupportedPlotError:
        return [[]]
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


def of_type(panel: list[dict], kind: str) -> list[dict]:
    return [layer for layer in panel if layer["type"] == kind]


def histplot(data: pd.DataFrame, **kwargs) -> list[dict]:
    fig, ax = plt.subplots()
    sns.histplot(data, ax=ax, **kwargs)
    return read(fig)[0]


def displot(data: pd.DataFrame, **kwargs) -> list[list[dict]]:
    return read(sns.displot(data, **kwargs).figure)


# ---------------------------------------------------------------------------
# The reading.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize("spelling", ["histplot", "displot"])
def test_the_curve_over_an_outline_is_read(outline, spelling):
    """The table in the module docstring, after the change."""
    kwargs = dict(OUTLINES[outline], x="x", kde=True)
    if spelling == "histplot":
        fig, ax = plt.subplots()
        sns.histplot(frame(), ax=ax, **kwargs)
    else:
        fig = sns.displot(frame(), **kwargs).figure

    assert registered(fig) == ["hist", "smooth"]
    (panel,) = read(fig)
    hist, smooth = panel
    assert len(hist["data"]) == 8
    assert [len(curve) for curve in smooth["data"]] == [30]


#: Spellings checked against the two independent readings.
SPELLINGS = {
    "plain": dict(x="x"),
    "hue": dict(x="x", hue="g"),
    "y": dict(y="x"),
    "y hue": dict(y="x", hue="g"),
    "stat=density": dict(x="x", stat="density"),
    "multiple=stack": dict(x="x", hue="g", multiple="stack"),
    "bins": dict(x="x", bins=5, binrange=(-3, 3)),
    "cumulative": dict(x="x", cumulative=True),
    "weights": dict(x="x", weights="w"),
    "common_bins=False": dict(x="x", hue="g", common_bins=False),
    "hue legend=False": dict(x="x", hue="g", legend=False),
    # The density given as many vertices as the outline has bins.
    "gridsize = bins": dict(x="x", kde_kws={"gridsize": 8}),
    "cut": dict(x="x", kde_kws={"cut": 2}),
    # The density drawn stepped, as an unfilled `step` outline is.
    "stepped density": dict(x="x", line_kws={"drawstyle": "steps-post"}),
}


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize("spelling", list(SPELLINGS))
def test_the_histogram_and_the_curves_are_each_what_they_are_elsewhere(
    outline, spelling
):
    """Two readings that do not depend on telling the lines apart.

    The histogram layers are those of the same call without ``kde=True``,
    where no density is drawn. The curves are those of the same call drawn
    as bars, where the density is the only line. If the outline and the
    density were swapped, or either were read twice, one of the two fails.
    """
    data = frame()
    kwargs = dict(OUTLINES[outline], **SPELLINGS[spelling])
    bars = dict(SPELLINGS[spelling])

    panel = histplot(data, kde=True, **kwargs)

    assert of_type(panel, "hist") == of_type(histplot(data, **kwargs), "hist")
    assert of_type(panel, "smooth") == of_type(
        histplot(data, kde=True, **bars), "smooth"
    )
    assert of_type(panel, "hist") and of_type(panel, "smooth")
    # The bars and then the curves, and nothing else.
    assert panel == of_type(panel, "hist") + of_type(panel, "smooth")


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize(
    "spelling",
    [
        "plain",
        "hue",
        "y",
        "y hue",
        "multiple=stack",
        "hue legend=False",
        "gridsize = bins",
        "stepped density",
    ],
)
def test_displot_reads_as_histplot_does(outline, spelling):
    """Type, order, names, orientation, axes, bins and curve points."""
    data = frame()
    kwargs = dict(OUTLINES[outline], kde=True, **SPELLINGS[spelling])

    (figure_level,) = displot(data, **kwargs)

    assert of_type(figure_level, "smooth")
    assert figure_level == histplot(data, **kwargs)


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_a_hue_gives_the_histograms_and_then_the_curves_each_named(outline):
    """Named as the curves over bars are: by the legend swatch of the color."""
    kwargs = dict(OUTLINES[outline], x="x", hue="g", kde=True)
    expected = [
        ("hist", "b"),
        ("hist", "c"),
        ("hist", "a"),
        ("smooth", "b"),
        ("smooth", "c"),
        ("smooth", "a"),
    ]

    assert named(histplot(frame(), **kwargs)) == expected
    assert [named(panel) for panel in displot(frame(), **kwargs)] == [expected]


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_the_schema_keeps_the_histogram_beside_its_curve(outline):
    """A `smooth` supersedes a `line` on its axes, and only a `line`.

    The outlined histogram is a `hist` layer, so the rule that drops the
    duplicate line of a fitted curve leaves it alone. Asked of the emitted
    schema, which is where a superseded layer goes missing.
    """
    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", kde=True, ax=ax, **OUTLINES[outline])
    schema = FigureManager.get_maidr(fig)._flatten_maidr()

    assert [layer["type"].value for layer in schema["subplots"][0][0]["layers"]] == [
        "hist",
        "smooth",
    ]


# ---------------------------------------------------------------------------
# Why the unfilled outline needs seaborn's own supports.
# ---------------------------------------------------------------------------


def test_nothing_on_the_lines_separates_an_unfilled_poly_from_its_density():
    """The measurement the rule rests on, kept as a canary.

    Same drawstyle, same color, and with ``gridsize`` equal to the bin count
    the same number of vertices; and the outline reader accepts the density
    as an evenly spaced outline. What differs is where each line's vertices
    sit: the outline's on the bin centers, the density's on the support,
    which starts at the smallest observation.
    """
    data = frame()
    fig, ax = plt.subplots()
    sns.histplot(
        data,
        x="x",
        element="poly",
        fill=False,
        kde=True,
        kde_kws={"gridsize": 8},
        ax=ax,
    )
    outline, density = ax.lines

    assert outline.get_drawstyle() == density.get_drawstyle() == "default"
    assert to_rgb(outline.get_color()) == to_rgb(density.get_color())
    assert len(outline.get_xdata()) == len(density.get_xdata()) == 8
    assert outline_reads(outline, False) and outline_reads(density, False)
    # seaborn's default support: the data's range, evenly spaced.
    assert np.array_equal(
        density.get_xdata(), np.linspace(data["x"].min(), data["x"].max(), 8)
    )
    assert outline.get_xdata()[0] > data["x"].min()


def test_the_supports_seaborn_computes_are_the_positions_it_plots():
    """The wrap is live, and a support is the plotted line's own positions.

    Asked through ``kdeplot``, which reaches the same plotter method. No
    collector is active there in ordinary use, so the chart is unchanged.
    """
    fig, ax = plt.subplots()
    with patch._collecting_supports() as collected:
        sns.kdeplot(frame(), x="x", ax=ax)
    (line,) = ax.lines

    assert len(collected) == 1
    (support,) = collected[0]
    assert np.array_equal(support, line.get_xdata())
    assert patch._DENSITY_SUPPORTS.get() is None
    assert registered(fig) == ["smooth"]


def _lines_at(ax, positions, values):
    (line,) = ax.plot(positions, values)
    return line


def test_densities_are_found_by_support_and_only_when_all_are_accounted_for():
    """`_densities_by_support`, on lines placed by hand.

    The two refusals on the count cannot be reached through a chart that is
    otherwise readable, so they are asked of the helper.
    """
    _, ax = plt.subplots()
    support = np.linspace(0.0, 1.0, 5)
    earlier = _lines_at(ax, support, [0, 1, 2, 1, 0])
    before = {id(ax): [earlier]}
    outline = _lines_at(ax, [0.1, 0.3, 0.5, 0.7, 0.9], [1, 2, 3, 2, 1])
    density = _lines_at(ax, support, [0.5, 1.5, 2.5, 1.5, 0.5])

    def found(collected, horizontal=False):
        return patch._densities_by_support([ax], before, collected, horizontal)

    # One computation, one support, one line on it: the density. The line
    # that was on the axes beforehand lies on the support too, and is not
    # this call's; the outline is this call's, and lies elsewhere.
    assert found([[support]]) == {id(ax): [density]}
    assert not patch._lies_on_a_support(outline, [support], False)
    # No density computed: none drawn, and that is certain too.
    assert found([[]]) == {id(ax): []}
    # The computation was not seen, was seen twice, or was unreadable.
    assert found([]) is None
    assert found([[support], [support]]) is None
    assert found([None]) is None
    # Fewer lines than densities: one was plotted on some other grid.
    assert found([[support, np.linspace(0.0, 2.0, 5)]]) is None
    # More lines than densities: an outline lies exactly on the support.
    twin = _lines_at(ax, support, [1, 1, 1, 1, 1])
    assert found([[support]]) is None
    twin.remove()
    # Along the wrong axis nothing matches, so nothing is certain.
    assert found([[support]], horizontal=True) is None


@pytest.mark.parametrize(
    ("outline", "expected"),
    [
        ("step", ["hist", "smooth"]),
        ("poly", ["hist", "smooth"]),
        ("step unfilled", ["hist"]),
        ("poly unfilled", []),
    ],
)
def test_without_certain_densities_an_unfilled_outline_reads_as_it_did(
    monkeypatch, outline, expected
):
    """What an unfilled panel falls back to, which is what it read before.

    A stepped outline is read by its drawstyle and the curve is left; a
    `poly` is left with it, since either line could be the density. The
    filled outlines do not depend on the supports and read their curve.
    """
    monkeypatch.setattr(patch, "_densities_by_support", lambda *args: None)
    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", kde=True, ax=ax, **OUTLINES[outline])

    assert registered(fig) == expected


# ---------------------------------------------------------------------------
# The cases a rule read off the drawing would get wrong.
# ---------------------------------------------------------------------------


def test_a_stepped_density_is_not_read_as_a_second_histogram():
    """`line_kws={"drawstyle": "steps-post"}` steps the density too.

    Before, the drawstyle was what told an unfilled `step` outline from the
    density, so this chart registered two `hist` layers: the outline, and
    the density as a histogram of 199 bins.
    """
    fig, ax = plt.subplots()
    sns.histplot(
        frame(),
        x="x",
        element="step",
        fill=False,
        kde=True,
        line_kws={"drawstyle": "steps-post"},
        ax=ax,
    )
    assert [str(line.get_drawstyle()) for line in ax.lines] == ["steps-post"] * 2

    assert registered(fig) == ["hist", "smooth"]
    hist, smooth = read(fig)[0]
    assert len(hist["data"]) == 8
    assert len(smooth["data"][0]) == 30


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_a_group_with_no_density_gets_no_curve(outline):
    """A hue level of one observation has a histogram and no density.

    Three outlines and two curves, so the lines of an unfilled chart do not
    alternate: outline, outline, density, outline, density.
    """
    data = pd.DataFrame(
        {
            "v": list(np.linspace(0, 1, 20)) + [0.5],
            "g": ["a"] * 10 + ["b"] * 10 + ["c"],
        }
    )
    kwargs = dict(OUTLINES[outline], x="v", hue="g", bins=4)
    panel = histplot(data, kde=True, **kwargs)

    assert named(panel) == [
        ("hist", "c"),
        ("hist", "b"),
        ("hist", "a"),
        ("smooth", "b"),
        ("smooth", "a"),
    ]
    assert of_type(panel, "hist") == histplot(data, **kwargs)
    assert displot(data, kde=True, **kwargs) == [panel]


def test_two_groups_in_one_color_with_no_densities_are_two_histograms():
    """What pairing the lines by color and order would misread.

    Two groups, each of one repeated value, drawn in the same color: two
    outlines and no density. Read as "an outline, then the line after it in
    its color" the second outline would be announced as a density.
    """
    data = pd.DataFrame({"v": [1.0, 1.0, 1.0, 2.0, 2.0, 2.0], "g": list("aaabbb")})
    fig, ax = plt.subplots()
    sns.histplot(
        data,
        x="v",
        hue="g",
        bins=3,
        palette=["red", "red"],
        element="poly",
        fill=False,
        kde=True,
        ax=ax,
    )

    assert [to_rgb(line.get_color()) for line in ax.lines] == [(1.0, 0.0, 0.0)] * 2
    assert registered(fig) == ["hist", "hist"]


def test_an_outline_lying_on_the_density_support_is_declined():
    """Bin centers that are exactly the support leave nothing to tell by.

    Five bins centered on 0..4 and a density evaluated at 0..4: both lines
    sit on the support, so the count does not come out and the chart is left
    as it was before, unread.
    """
    data = pd.DataFrame({"v": [0.0, 1.0, 2.0, 2.0, 3.0, 4.0, 4.0, 4.0]})
    fig, ax = plt.subplots()
    sns.histplot(
        data,
        x="v",
        bins=5,
        binrange=(-0.5, 4.5),
        element="poly",
        fill=False,
        kde=True,
        kde_kws={"gridsize": 5},
        ax=ax,
    )
    outline, density = ax.lines

    assert np.array_equal(outline.get_xdata(), density.get_xdata())
    assert registered(fig) == []


@pytest.mark.parametrize("outline", ["poly", "poly unfilled"])
def test_a_curve_beside_an_unreadable_histogram_is_not_registered(outline):
    """A `poly` over uneven bins carries only centers, and is declined.

    Its density could be told apart, but a curve is registered only beside
    the histogram it is drawn over.
    """
    data = pd.DataFrame({"v": [0.5, 0.6, 2.0, 3.0, 4.0, 7.0, 8.0, 9.0]})
    fig, ax = plt.subplots()
    sns.histplot(data, x="v", bins=[0, 1, 5, 10], kde=True, ax=ax, **OUTLINES[outline])

    assert registered(fig) == []


# ---------------------------------------------------------------------------
# Grids, through `displot`.
# ---------------------------------------------------------------------------


def _on_the_line(curve: list[tuple], line) -> bool:
    """Whether every emitted point lies on the drawn line, ends included."""
    drawn = np.asarray(line.get_xydata())
    points = np.asarray(curve)
    expected = np.interp(points[:, 0], drawn[:, 0], drawn[:, 1])
    return bool(
        np.allclose(points[:, 1], expected, rtol=1e-6, atol=1e-9)
        and np.allclose(points[0], drawn[0])
        and np.allclose(points[-1], drawn[-1])
    )


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_each_panel_of_a_grid_reads_its_own_curve(outline):
    data = frame()
    kwargs = dict(OUTLINES[outline], x="x", col="h")
    grid = sns.displot(data, kde=True, **kwargs)
    panels = read(grid.figure)

    assert [named(panel) for panel in panels] == [
        [("hist", None), ("smooth", None)],
        [("hist", None), ("smooth", None)],
    ]
    # The histograms are the grid's own without the density.
    assert [of_type(panel, "hist") for panel in panels] == displot(data, **kwargs)
    curves = []
    for panel, ax in zip(panels, grid.axes.flat):
        # The density is the last line drawn on a panel holding one group.
        (curve,) = panel[1]["data"]
        assert _on_the_line(curve, ax.lines[-1])
        curves.append(curve)
    assert curves[0] != curves[1]


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_a_hue_in_a_grid_names_each_panels_curves_from_that_panel(outline):
    """Each panel is asked for its own names, and a lone group is named.

    The panels hold different groups, so a panel resolved against another
    would come out with the wrong names (#591, #608).
    """
    grid = sns.displot(
        split_frame(), x="v", hue="g", col="c", bins=3, kde=True, **OUTLINES[outline]
    )

    assert [named(panel) for panel in read(grid.figure)] == [
        [("hist", "b"), ("hist", "a"), ("smooth", "b"), ("smooth", "a")],
        [("hist", "c"), ("smooth", "c")],
    ]


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_a_grid_of_hues_reads_as_the_grid_without_kde_plus_its_curves(outline):
    """The two independent readings, panel by panel."""
    data = frame()
    kwargs = dict(OUTLINES[outline], x="x", hue="g", col="h")
    panels = displot(data, kde=True, **kwargs)
    over_bars = displot(data, x="x", hue="g", col="h", kde=True)

    assert len(panels) == 2
    assert [of_type(panel, "hist") for panel in panels] == displot(data, **kwargs)
    assert [of_type(panel, "smooth") for panel in panels] == [
        of_type(panel, "smooth") for panel in over_bars
    ]
    for panel in panels:
        assert named(of_type(panel, "smooth")) == [
            ("smooth", "b"),
            ("smooth", "c"),
            ("smooth", "a"),
        ]


# ---------------------------------------------------------------------------
# Nothing registers twice, and what was not asked for is unchanged.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        (dict(), ["hist", "smooth"]),
        (dict(hue="g"), ["hist"] * 3 + ["smooth"] * 3),
        (dict(col="h"), ["hist", "smooth"] * 2),
        (dict(hue="g", col="h"), (["hist"] * 3 + ["smooth"] * 3) * 2),
    ],
    ids=["plain", "hue", "col", "hue col"],
)
def test_each_curve_registers_exactly_once(outline, kwargs, expected):
    """One `smooth` per density, one `hist` per outline, and no `line`.

    Read off ``_plots``, before the schema drops a `line` that shares an
    axes with a `smooth`, which would hide a curve registered as both.
    """
    grid = sns.displot(frame(), x="x", kde=True, **OUTLINES[outline], **kwargs)

    assert registered(grid.figure) == expected
    tagged = [
        line.get_gid()
        for ax in grid.axes.flat
        for line in ax.lines
        if line.get_gid() is not None
    ]
    assert len(tagged) == len(set(tagged)) == expected.count("smooth")


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_two_calls_on_one_axes_each_read_their_own(outline):
    data = frame()
    fig, ax = plt.subplots()
    sns.histplot(data, x="x", kde=True, ax=ax, **OUTLINES[outline])
    sns.histplot(data, x="y", kde=True, ax=ax, **OUTLINES[outline])

    assert registered(fig) == ["hist", "smooth", "hist", "smooth"]
    panel = read(fig)[0]
    first = histplot(data, x="x", kde=True, **OUTLINES[outline])
    second = histplot(data, x="y", kde=True, **OUTLINES[outline])
    # The second call relabels the shared axes; the data is each call's own.
    assert [layer["data"] for layer in panel] == [
        layer["data"] for layer in first + second
    ]


def test_a_line_already_on_the_axes_is_not_claimed():
    """Neither as the outline nor as the density."""
    fig, ax = plt.subplots()
    (earlier,) = ax.plot([-2, 2], [0, 5])
    sns.histplot(frame(), x="x", element="poly", fill=False, kde=True, ax=ax)

    assert registered(fig) == ["line", "hist", "smooth"]
    assert earlier.get_gid() is None or not earlier.get_gid().startswith("maidr-")
    plots = FigureManager.get_maidr(fig)._plots
    assert (
        plots[1].schema["data"]
        == histplot(frame(), x="x", element="poly", fill=False)[0]["data"]
    )


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize("kwargs", [dict(), dict(kde=False)], ids=["default", "False"])
def test_no_density_asked_for_registers_no_smooth(outline, kwargs):
    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", hue="g", ax=ax, **OUTLINES[outline], **kwargs)
    assert registered(fig) == ["hist"] * 3

    grid = sns.displot(frame(), x="x", hue="g", **OUTLINES[outline], **kwargs)
    assert registered(grid.figure) == ["hist"] * 3


def test_a_density_asked_for_and_not_drawn_leaves_the_outline_read():
    """One repeated value has no density, so `kde=True` draws none.

    The only line is the outline. seaborn computed no density, which is as
    certain as finding one, so the unfilled `poly` is read.
    """
    data = pd.DataFrame({"v": [1.0, 1.0, 1.0]})
    kwargs = dict(x="v", bins=3, binrange=(0, 3), element="poly", fill=False)
    fig, ax = plt.subplots()
    sns.histplot(data, kde=True, ax=ax, **kwargs)

    assert len(ax.lines) == 1
    assert registered(fig) == ["hist"]
    assert read(fig)[0] == histplot(data, **kwargs)


def test_the_bars_path_and_the_density_plots_are_unchanged():
    fig, ax = plt.subplots()
    sns.histplot(frame(), x="x", hue="g", kde=True, ax=ax)
    assert registered(fig) == ["hist"] * 3 + ["smooth"] * 3

    grid = sns.displot(frame(), x="x", hue="g", kde=True)
    assert registered(grid.figure) == ["hist"] * 3 + ["smooth"] * 3

    fig, ax = plt.subplots()
    sns.kdeplot(frame(), x="x", hue="g", ax=ax)
    assert registered(fig) == ["smooth"] * 3

    grid = sns.displot(frame(), x="x", kind="kde", hue="g")
    assert registered(grid.figure) == ["smooth"] * 3


# ---------------------------------------------------------------------------
# The schema and the selectors.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize("variable", ["x", "y"])
def test_the_curve_is_labeled_as_its_histogram_is(outline, variable):
    panel = histplot(frame(), kde=True, **{variable: "x"}, **OUTLINES[outline])
    hist, smooth = panel

    expected = {"x": {"label": "x"}, "y": {"label": "Count"}}
    if variable == "y":
        expected = {"x": {"label": "Count"}, "y": {"label": "x"}}
    assert smooth["axes"] == hist["axes"] == expected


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


def _assert_each_curve_resolves_to_its_own_path(fig, curves: int) -> None:
    root = _svg_of(fig)
    smooths = [
        plot.schema
        for plot in FigureManager.get_maidr(fig)._plots
        if plot.type.value == "smooth"
    ]

    assert len(smooths) == curves
    matched = []
    for schema in smooths:
        (selector,) = schema["selectors"]
        found = CSSSelector(selector)(root)
        assert len(found) == 1, f"{selector!r} matched {len(found)} elements"
        # The path starts where the layer says its first point is drawn, so
        # it is this curve's path: not the outline's, not another group's.
        start = [float(value) for value in found[0].get("d").split()[1:3]]
        first = schema["data"][0][0]
        assert start == pytest.approx([first["svg_x"], first["svg_y"]], abs=1e-3)
        matched.append(found[0])
    assert len({id(element) for element in matched}) == curves


@pytest.mark.parametrize("outline", list(OUTLINES))
@pytest.mark.parametrize(
    ("kwargs", "curves"),
    [(dict(x="x"), 1), (dict(y="x"), 1), (dict(x="x", hue="g"), 3)],
    ids=["x", "y", "hue"],
)
def test_each_curve_selector_resolves_to_the_path_drawn_for_it(outline, kwargs, curves):
    fig, ax = plt.subplots()
    sns.histplot(frame(), kde=True, ax=ax, **OUTLINES[outline], **kwargs)

    _assert_each_curve_resolves_to_its_own_path(fig, curves)


@pytest.mark.parametrize("outline", list(OUTLINES))
def test_each_curve_selector_resolves_in_a_grid(outline):
    grid = sns.displot(frame(), x="x", hue="g", col="h", kde=True, **OUTLINES[outline])

    _assert_each_curve_resolves_to_its_own_path(grid.figure, 6)
