"""The observations drawn inside a seaborn violin are read.

``sns.violinplot(inner="point")`` draws one dot per observation on each
violin's centre line and ``inner="stick"`` one segment per observation across
it. Both are drawn inside ``_CategoricalPlotter.plot_violins``, under the
internal context the violin patch sets, so the ``Axes.scatter`` patch declined
the dots and nothing read the segments. Measured before this change, on three
categories::

    sns.violinplot(df, x="g", y="y", inner="point")   violin_kde
    sns.violinplot(df, x="g", y="y", inner="stick")   violin_kde
    sns.stripplot(df, x="g", y="y", jitter=False)     point, point, point

Every observation drawn, none read. Now each violin's marks are a ``point``
layer after the density layer: one value per observation, at the violin's
position, named after the violin, with a selector that resolves to the drawn
marks one for one and in the same order.

Sticks are read as points and not as a ``rug``. ``read_rug`` accepts the
segments, but a rug layer puts every tick at 0 across the ticks and names that
axis "Rug", and for a stick that axis is the violin's category.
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
from matplotlib.collections import LineCollection  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.core.plot.rugplot import read_rug  # noqa: E402
from maidr.core.plot.violin_sticks import read_sticks  # noqa: E402

KINDS = ["point", "stick"]


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    """Three categories of twelve values over two hue levels, with ties."""
    rng = np.random.default_rng(7)
    return pd.DataFrame(
        {
            "g": np.repeat(["a", "b", "c"], 12),
            "y": np.round(rng.normal(10, 3, 36), 1),
            "h": np.tile(["u", "v"], 18),
        }
    )


def _plain(value):
    """A schema with enum keys and values turned into plain strings."""
    if isinstance(value, dict):
        return {str(getattr(k, "value", k)): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return getattr(value, "value", value)


def layers_of(figure) -> list[dict]:
    """Every layer registered on a figure, in registration order."""
    return [_plain(plot.schema) for plot in FigureManager.get_maidr(figure)._plots]


def point_layers(figure) -> list[dict]:
    return [layer for layer in layers_of(figure) if layer["type"] == "point"]


def types_of(figure) -> list[str]:
    return [layer["type"] for layer in layers_of(figure)]


def values_of(layer: dict, axis: str = "y") -> list[float]:
    return [point[axis] for point in layer["data"]]


def rendered(figure):
    """The point layers of a rendered figure and its SVG, namespaces removed."""
    html = maidr.render(figure)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return point_layers(figure), root


def drawn_at(element) -> tuple[tuple[float, float], tuple[float, float]]:
    """The x and y extent of one matched mark, in SVG units."""
    if element.tag == "use":
        x, y = float(element.get("x")), float(element.get("y"))
        return (x, x), (y, y)
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", element.get("d"))]
    xs, ys = numbers[0::2], numbers[1::2]
    return (min(xs), max(xs)), (min(ys), max(ys))


# ----------------------------------------------------------------------
# What is read
# ----------------------------------------------------------------------
@pytest.mark.parametrize("inner", KINDS)
def test_each_violin_gets_a_point_layer_after_the_density(inner):
    # Fails on origin/main, where both spellings emit `violin_kde` alone.
    data = frame()
    ax = sns.violinplot(data, x="g", y="y", inner=inner)

    assert types_of(ax.figure) == ["violin_kde", "point", "point", "point"]
    layers = point_layers(ax.figure)
    assert [layer.get("name") for layer in layers] == ["a", "b", "c"]
    for slot, layer in enumerate(layers):
        own = data.loc[data.g == layer["name"], "y"].tolist()
        # One entry per observation, in the frame's order, at the violin.
        assert values_of(layer) == own
        assert {point["x"] for point in layer["data"]} == {float(slot)}
        assert {point["xLabel"] for point in layer["data"]} == {layer["name"]}


@pytest.mark.parametrize("inner", KINDS)
@pytest.mark.parametrize("orient", ["vertical", "horizontal"])
def test_the_reading_is_the_strip_plot_of_the_same_data(inner, orient):
    # `stripplot(jitter=False)` draws the same observations at the same
    # positions; the layers agree point for point and name for name.
    keys = {"x": "g", "y": "y"} if orient == "vertical" else {"x": "y", "y": "g"}
    violin = sns.violinplot(frame(), inner=inner, **keys)
    plt.figure()
    strip = sns.stripplot(frame(), jitter=False, **keys)

    read = point_layers(violin.figure)
    want = point_layers(strip.figure)
    assert [layer["data"] for layer in read] == [layer["data"] for layer in want]
    assert [layer.get("name") for layer in read] == ["a", "b", "c"]
    assert [layer.get("name") for layer in want] == ["a", "b", "c"]
    assert [layer["axes"][k]["label"] for layer in read for k in "xy"] == [
        layer["axes"][k]["label"] for layer in want for k in "xy"
    ]


@pytest.mark.parametrize("inner", KINDS)
def test_a_horizontal_violin_names_its_category_on_y(inner):
    data = frame()
    ax = sns.violinplot(data, y="g", x="y", inner=inner)

    assert types_of(ax.figure) == ["violin_kde", "point", "point", "point"]
    for slot, layer in enumerate(point_layers(ax.figure)):
        assert values_of(layer, "x") == data.loc[data.g == layer["name"], "y"].tolist()
        assert {point["y"] for point in layer["data"]} == {float(slot)}
        assert {point["yLabel"] for point in layer["data"]} == {layer["name"]}
        assert all("xLabel" not in point for point in layer["data"])


@pytest.mark.parametrize("inner", KINDS)
@pytest.mark.parametrize("split", [False, True])
def test_a_hue_gives_a_layer_per_violin_named_for_category_and_level(inner, split):
    data = frame()
    ax = sns.violinplot(data, x="g", y="y", hue="h", split=split, inner=inner)

    layers = point_layers(ax.figure)
    assert types_of(ax.figure) == ["violin_kde"] + ["point"] * 6
    assert [layer["name"] for layer in layers] == [
        "a_u",
        "a_v",
        "b_u",
        "b_v",
        "c_u",
        "c_v",
    ]
    for layer in layers:
        category, level = layer["name"].split("_")
        own = data.loc[(data.g == category) & (data.h == level), "y"].tolist()
        assert values_of(layer) == own
        # A dodged violin, and each half of a split one, is stated at its
        # category's slot, as `stripplot(dodge=True)` states a dodged dot.
        assert {point["x"] for point in layer["data"]} == {float("abc".index(category))}
        assert {point["xLabel"] for point in layer["data"]} == {category}


@pytest.mark.parametrize("inner", KINDS)
def test_a_hue_differs_from_the_strip_plot_only_in_how_layers_are_cut(inner):
    # `stripplot(hue=..., dodge=True)` emits one layer across the
    # categories, each point naming its hue level; a violin's marks are one
    # collection per violin and are read as drawn. The points are the same.
    violin = sns.violinplot(frame(), x="g", y="y", hue="h", inner=inner)
    plt.figure()
    strip = sns.stripplot(frame(), x="g", y="y", hue="h", dodge=True, jitter=False)

    (want,) = point_layers(strip.figure)
    assert want["scatterGroups"]["levels"] == ["u", "v"]
    for level in ("u", "v"):
        mine = [
            point
            for layer in point_layers(violin.figure)
            if layer["name"].endswith("_" + level)
            for point in layer["data"]
        ]
        theirs = [
            {key: value for key, value in point.items() if key != "zGroup"}
            for point in want["data"]
            if point["zGroup"] == level
        ]
        assert mine == theirs


@pytest.mark.parametrize("inner", KINDS)
def test_a_univariate_violin_is_one_unnamed_layer(inner):
    data = frame()
    ax = sns.violinplot(data, x="y", inner=inner)
    plt.figure()
    strip = sns.stripplot(data, x="y", jitter=False)

    assert types_of(ax.figure) == ["violin_kde", "point"]
    (layer,) = point_layers(ax.figure)
    (want,) = point_layers(strip.figure)
    assert "name" not in layer and "name" not in want
    assert layer["data"] == want["data"]
    assert values_of(layer, "x") == data["y"].tolist()


@pytest.mark.parametrize("inner", KINDS)
def test_a_hue_without_a_category_names_each_violin_by_its_level(inner):
    data = frame()
    ax = sns.violinplot(data, y="y", hue="h", inner=inner)

    layers = point_layers(ax.figure)
    assert [layer["name"] for layer in layers] == ["u", "v"]
    for layer in layers:
        assert values_of(layer) == data.loc[data.h == layer["name"], "y"].tolist()


@pytest.mark.parametrize("inner", KINDS)
def test_a_hue_that_repeats_the_category_is_named_by_the_category(inner):
    # `hue="g"` beside `x="g"`, and wide-form data, where seaborn makes both
    # variables the column names. `stripplot` names these "a" and "x" too.
    ax = sns.violinplot(frame(), x="g", y="y", hue="g", inner=inner)
    assert [layer["name"] for layer in point_layers(ax.figure)] == ["a", "b", "c"]

    plt.figure()
    wide = pd.DataFrame({"x": [1.0, 2.0, 4.0, 7.0], "y": [3.0, 5.0, 6.0, 9.0]})
    ax = sns.violinplot(wide, inner=inner)
    layers = point_layers(ax.figure)
    assert [layer["name"] for layer in layers] == ["x", "y"]
    assert [values_of(layer) for layer in layers] == [
        wide["x"].tolist(),
        wide["y"].tolist(),
    ]


@pytest.mark.parametrize("inner", KINDS)
def test_two_observations_of_one_value_are_two_entries(inner):
    data = pd.DataFrame(
        {"g": list("aaaabbb"), "y": [1.0, 2.0, 2.0, 3.0, 4.0, 5.0, 6.0]}
    )
    ax = sns.violinplot(data, x="g", y="y", inner=inner)

    layers, root = rendered(ax.figure)
    assert [values_of(layer) for layer in layers] == [
        [1.0, 2.0, 2.0, 3.0],
        [4.0, 5.0, 6.0],
    ]
    # And two marks: the selector finds four elements for four entries.
    assert [len(CSSSelector(layer["selectors"])(root)) for layer in layers] == [4, 3]


@pytest.mark.parametrize("inner", KINDS + ["points", "sticks"])
def test_the_spellings_seaborn_accepts_by_prefix_read_the_same(inner):
    ax = sns.violinplot(frame(), x="g", y="y", inner=inner)
    assert types_of(ax.figure) == ["violin_kde", "point", "point", "point"]


@pytest.mark.parametrize("inner", KINDS)
def test_a_logarithmic_value_axis_states_the_observations(inner):
    data = frame().assign(p=lambda d: np.exp(d.y / 5))
    ax = sns.violinplot(data, x="g", y="p", log_scale=True, inner=inner)

    for layer in point_layers(ax.figure):
        own = data.loc[data.g == layer["name"], "p"].tolist()
        assert values_of(layer) == pytest.approx(own, rel=1e-12)


# ----------------------------------------------------------------------
# Numeric category axis (native_scale)
# ----------------------------------------------------------------------
def numbered() -> pd.DataFrame:
    return frame().assign(k=lambda d: d.g.map({"a": 1, "b": 5, "c": 10}))


@pytest.mark.parametrize("inner", KINDS)
def test_a_numeric_category_axis_states_the_violins_own_position(inner):
    ax = sns.violinplot(numbered(), x="k", y="y", native_scale=True, inner=inner)

    layers = point_layers(ax.figure)
    # Named after the category. `stripplot` leaves these layers unnamed; the
    # violin's own frame says which category each collection holds.
    assert [layer["name"] for layer in layers] == ["1", "5", "10"]
    for layer, position in zip(layers, [1.0, 5.0, 10.0]):
        # Exactly: thirty sticks at 5 are one column, not thirty columns a
        # rounding error apart.
        assert {point["x"] for point in layer["data"]} == {position}
        assert all("xLabel" not in point for point in layer["data"])


@pytest.mark.parametrize("split", [False, True])
def test_sticks_and_points_agree_on_a_numeric_category_axis(split):
    # The stick position is read off the segments: their shared midpoint, or
    # for a half violin the flat edge every stick starts from. Either is
    # where `inner="point"` draws the same observations.
    def read(inner):
        plt.figure()
        ax = sns.violinplot(
            numbered(),
            x="k",
            y="y",
            hue="h",
            split=split,
            native_scale=True,
            inner=inner,
        )
        return point_layers(ax.figure)

    sticks, dots = read("stick"), read("point")
    assert [layer["name"] for layer in sticks] == [layer["name"] for layer in dots]
    for stick, dot in zip(sticks, dots):
        assert values_of(stick) == values_of(dot)
        assert values_of(stick, "x") == pytest.approx(values_of(dot, "x"), abs=1e-9)
    if split:
        assert [layer["data"][0]["x"] for layer in sticks] == [1, 1, 5, 5, 10, 10]


def test_sticks_on_a_logarithmic_category_axis_are_centred_in_its_scale():
    # A stick is symmetric about the violin in log units, not in data units.
    ax = sns.violinplot(
        numbered(),
        x="k",
        y="y",
        native_scale=True,
        log_scale=(True, False),
        inner="stick",
    )
    layers = point_layers(ax.figure)
    assert [layer["data"][0]["x"] for layer in layers] == [1.0, 5.0, 10.0]


# ----------------------------------------------------------------------
# catplot
# ----------------------------------------------------------------------
@pytest.mark.parametrize("inner", KINDS)
def test_catplot_reads_the_same_layers_as_violinplot(inner):
    grid = sns.catplot(frame(), kind="violin", x="g", y="y", inner=inner)
    plt.figure()
    ax = sns.violinplot(frame(), x="g", y="y", inner=inner)

    assert types_of(grid.figure) == ["violin_kde", "point", "point", "point"]
    read, want = point_layers(grid.figure), point_layers(ax.figure)
    assert [layer["data"] for layer in read] == [layer["data"] for layer in want]
    assert [layer["name"] for layer in read] == [layer["name"] for layer in want]


@pytest.mark.parametrize("inner", KINDS)
def test_catplot_reads_every_panel_of_a_grid(inner):
    data = frame()
    grid = sns.catplot(data, kind="violin", x="g", y="y", col="h", hue="h", inner=inner)

    layers = layers_of(grid.figure)
    assert [layer["type"] for layer in layers] == ["violin_kde"] + ["point"] * 3 + [
        "violin_kde"
    ] + ["point"] * 3
    for layer in layers:
        if layer["type"] != "point":
            continue
        level = layer["title"].split(" = ")[1]
        category = layer["name"].split("_")[0]
        own = data.loc[(data.g == category) & (data.h == level), "y"].tolist()
        assert values_of(layer) == own


@pytest.mark.parametrize("inner", KINDS)
def test_catplot_reads_a_horizontal_split_violin(inner):
    data = frame()
    grid = sns.catplot(
        data, kind="violin", y="g", x="y", hue="h", split=True, inner=inner
    )

    layers = point_layers(grid.figure)
    assert len(layers) == 6
    for layer in layers:
        category, level = layer["name"].split("_")
        own = data.loc[(data.g == category) & (data.h == level), "y"].tolist()
        assert values_of(layer, "x") == own
        assert {point["yLabel"] for point in layer["data"]} == {category}


# ----------------------------------------------------------------------
# Selectors
# ----------------------------------------------------------------------
CHARTS = {
    "vertical": lambda inner: sns.violinplot(frame(), x="g", y="y", inner=inner),
    "horizontal": lambda inner: sns.violinplot(frame(), y="g", x="y", inner=inner),
    "hue": lambda inner: sns.violinplot(frame(), x="g", y="y", hue="h", inner=inner),
    "hue split": lambda inner: sns.violinplot(
        frame(), x="g", y="y", hue="h", split=True, inner=inner
    ),
    "hue split horizontal": lambda inner: sns.violinplot(
        frame(), y="g", x="y", hue="h", split=True, inner=inner
    ),
    "hue split gap": lambda inner: sns.violinplot(
        frame(), x="g", y="y", hue="h", split=True, gap=0.2, inner=inner
    ),
    "univariate": lambda inner: sns.violinplot(frame(), x="y", inner=inner),
    "native scale": lambda inner: sns.violinplot(
        numbered(), x="k", y="y", native_scale=True, inner=inner
    ),
    "catplot": lambda inner: sns.catplot(
        frame(), kind="violin", x="g", y="y", inner=inner
    ),
    "catplot grid": lambda inner: sns.catplot(
        frame(), kind="violin", x="g", y="y", col="h", inner=inner
    ),
    "over a scatter": lambda inner: (
        plt.scatter([0, 1, 2], [10, 10, 10]),
        sns.violinplot(frame(), x="g", y="y", inner=inner),
    ),
}


@pytest.mark.parametrize("inner", KINDS)
@pytest.mark.parametrize("chart", list(CHARTS))
def test_every_selector_resolves_to_its_own_marks_in_order(chart, inner):
    CHARTS[chart](inner)
    figure = plt.gcf()
    layers, root = rendered(figure)
    assert layers

    scale = 72 / figure.dpi
    height = figure.get_figheight() * 72
    plots = [
        plot
        for plot in FigureManager.get_maidr(figure)._plots
        if _plain(plot.schema)["type"] == "point"
    ]

    claimed: list = []
    for layer, plot in zip(layers, plots):
        # One string: the frontend's point trace reads nothing else.
        assert isinstance(layer["selectors"], str)
        found = CSSSelector(layer["selectors"])(root)
        assert len(found) == len(layer["data"])
        claimed.extend(found)

        def on_page(points):
            page = plot.ax.transData.transform(points) * scale
            page[:, 1] = height - page[:, 1]
            return page

        # The frontend pairs match k with entry k when the counts agree, so
        # mark k must be drawn where entry k says: at its value exactly, and
        # on the category axis within half a slot of the stated position,
        # since a dodged violin is stated at its category's slot.
        want = on_page([(point["x"], point["y"]) for point in layer["data"]])
        along_y = "yLabel" not in layer["data"][0] and chart != "univariate"
        slot = np.abs(on_page([(1, 1)]) - on_page([(0, 0)]))[0]
        for element, (x, y) in zip(found, want):
            (x0, x1), (y0, y1) = drawn_at(element)
            if along_y:
                assert y0 - 0.01 <= y <= y1 + 0.01
                assert x0 - slot[0] / 2 <= x <= x1 + slot[0] / 2
            else:
                assert x0 - 0.01 <= x <= x1 + 0.01
                assert y0 - slot[1] / 2 <= y <= y1 + slot[1] / 2

    # No mark is claimed by two layers.
    assert len({id(element) for element in claimed}) == len(claimed)


@pytest.mark.parametrize("inner", KINDS)
def test_the_axes_payload_is_canonical(inner):
    ax = sns.violinplot(frame(), x="g", y="y", inner=inner)
    for layer in point_layers(ax.figure):
        assert set(layer["axes"]) <= {"x", "y", "z"}
        assert layer["axes"]["x"]["label"] == "g"
        assert layer["axes"]["y"]["label"] == "y"
        for config in layer["axes"].values():
            assert set(config) <= {"label", "min", "max", "tickStep", "format"}


# ----------------------------------------------------------------------
# Only this call's marks, once
# ----------------------------------------------------------------------
@pytest.mark.parametrize("inner", KINDS)
@pytest.mark.parametrize("scatter_first", [True, False])
def test_a_scatter_on_the_same_axes_is_not_claimed(inner, scatter_first):
    data = frame()
    _, ax = plt.subplots()
    if scatter_first:
        ax.scatter([0, 1, 2], [10.0, 11.0, 12.0])
    sns.violinplot(data, x="g", y="y", inner=inner, ax=ax)
    if not scatter_first:
        ax.scatter([0, 1, 2], [10.0, 11.0, 12.0])

    layers = point_layers(ax.figure)
    assert len(layers) == 4
    scatter = layers[0] if scatter_first else layers[-1]
    assert values_of(scatter) == [10.0, 11.0, 12.0]
    assert "name" not in scatter
    violins = layers[1:] if scatter_first else layers[:-1]
    assert [len(layer["data"]) for layer in violins] == [12, 12, 12]
    assert sum(len(layer["data"]) for layer in layers) == len(data) + 3


@pytest.mark.parametrize("inner", KINDS)
def test_nothing_is_registered_twice(inner):
    data = frame()
    ax = sns.violinplot(data, x="g", y="y", hue="h", inner=inner)

    kinds = types_of(ax.figure)
    assert kinds.count("violin_kde") == 1
    assert kinds.count("point") == 6
    assert sum(len(layer["data"]) for layer in point_layers(ax.figure)) == len(data)


def test_two_violin_calls_on_one_axes_each_read_their_own_marks():
    data = frame().assign(z=lambda d: d.y + 20)
    _, ax = plt.subplots()
    sns.violinplot(data, x="g", y="y", inner="point", ax=ax)
    sns.violinplot(data, x="g", y="z", inner="stick", ax=ax)

    assert (
        types_of(ax.figure)
        == ["violin_kde"] + ["point"] * 3 + ["violin_kde"] + ["point"] * 3
    )
    layers = point_layers(ax.figure)
    assert values_of(layers[0]) == data.loc[data.g == "a", "y"].tolist()
    assert values_of(layers[3]) == data.loc[data.g == "a", "z"].tolist()


# ----------------------------------------------------------------------
# What stays as it was
# ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("inner", "expected"),
    [
        # The inner box, and the quartile lines read in its place: a box
        # layer and the density, and no point layer.
        ("box", ["violin_box", "violin_kde"]),
        ("quart", ["violin_box", "violin_kde"]),
        # Nothing drawn inside the violin.
        (None, ["violin_kde"]),
        # The observations: a point layer per violin, and no box layer.
        ("point", ["violin_kde", "point", "point", "point"]),
        ("stick", ["violin_kde", "point", "point", "point"]),
    ],
)
def test_each_inner_value_reads_its_own_layers(inner, expected):
    # Side by side on one frame, so the readings cannot drift into each
    # other: only "box" and "quart" give a box layer, only "point" and
    # "stick" give point layers.
    ax = sns.violinplot(frame(), x="g", y="y", inner=inner)
    assert types_of(ax.figure) == expected


def test_matplotlib_violinplot_reads_as_before():
    _, ax = plt.subplots()
    ax.violinplot([[1.0, 2.0, 4.0], [3.0, 5.0, 6.0]])
    assert types_of(ax.figure) == ["violin_box", "violin_kde"]


# ----------------------------------------------------------------------
# What is declined
# ----------------------------------------------------------------------
@pytest.mark.parametrize("inner", KINDS)
def test_a_violin_with_no_variance_has_no_marks_to_read(inner):
    # seaborn draws such a group as a flat line and no inner marks. The
    # other violin is still read.
    data = pd.DataFrame({"g": list("aaabbb"), "y": [1.0, 2.0, 3.0, 5.0, 5.0, 5.0]})
    ax = sns.violinplot(data, x="g", y="y", inner=inner)

    (layer,) = point_layers(ax.figure)
    assert layer["name"] == "a"
    assert values_of(layer) == [1.0, 2.0, 3.0]


def test_half_violin_sticks_of_one_width_are_declined():
    # Two observations give two sticks of the same width, so both ends are
    # shared and the segments do not say which end is the violin's flat
    # edge. The panel keeps its density layer only. The dots of the same
    # chart carry their position themselves and are read.
    data = pd.DataFrame(
        {"g": list("aaaa"), "h": list("uuvv"), "y": [1.0, 2.0, 4.0, 6.0]}
    )
    ax = sns.violinplot(data, x="g", y="y", hue="h", split=True, inner="stick")
    assert types_of(ax.figure) == ["violin_kde"]

    plt.figure()
    ax = sns.violinplot(data, x="g", y="y", hue="h", split=True, inner="point")
    assert [layer["name"] for layer in point_layers(ax.figure)] == ["a_u", "a_v"]


@pytest.mark.parametrize("inner", KINDS)
def test_values_that_are_not_stored_as_numbers_are_declined(inner):
    # The drawn coordinates are matplotlib date numbers and the frame holds
    # timestamps, so a collection cannot be matched to its violin.
    data = pd.DataFrame(
        {
            "g": list("aaabbb"),
            "d": pd.to_datetime(
                [
                    "2020-01-01",
                    "2020-01-05",
                    "2020-01-09",
                    "2020-02-01",
                    "2020-02-03",
                    "2020-02-20",
                ]
            ),
        }
    )
    ax = sns.violinplot(data, x="g", y="d", inner=inner)
    assert types_of(ax.figure) == ["violin_kde"]


def test_marks_drawn_on_another_categorys_tick_are_declined():
    # `split=True, dodge=False, width=1` puts each half's dots half a slot
    # from its category, where the nearest tick is not reliably its own.
    # The tick the marks sit at and the violin the values belong to must
    # agree, or the panel is left as it was.
    ax = sns.violinplot(
        frame(),
        x="g",
        y="y",
        hue="h",
        split=True,
        dodge=False,
        width=1.0,
        inner="point",
    )
    assert types_of(ax.figure) == ["violin_kde"]


# ----------------------------------------------------------------------
# The stick reader
# ----------------------------------------------------------------------
def _sticks(segments) -> LineCollection:
    _, ax = plt.subplots()
    collection = LineCollection(segments)
    ax.add_collection(collection)
    return collection


def test_read_sticks_takes_the_shared_midpoint_of_a_whole_violin():
    collection = _sticks([[(1.8, 3.0), (2.2, 3.0)], [(1.5, 4.0), (2.5, 4.0)]])
    assert read_sticks(collection, True, False) == (2.0, [3.0, 4.0])


def test_read_sticks_takes_the_flat_edge_of_a_half_violin():
    left = _sticks([[(1.8, 3.0), (2.0, 3.0)], [(1.5, 4.0), (2.0, 4.0)]])
    assert read_sticks(left, True, True) == (2.0, [3.0, 4.0])
    right = _sticks([[(3.0, 2.0), (3.0, 2.2)], [(4.0, 2.0), (4.0, 2.5)]])
    assert read_sticks(right, False, True) == (2.0, [3.0, 4.0])


@pytest.mark.parametrize(
    ("segments", "split"),
    [
        # A sloped segment is not a stick.
        ([[(1.8, 3.0), (2.2, 3.1)], [(1.5, 4.0), (2.5, 4.0)]], False),
        # Sticks about two different centres are not one violin's.
        ([[(1.8, 3.0), (2.2, 3.0)], [(2.5, 4.0), (3.5, 4.0)]], False),
        # A half violin whose sticks share neither end.
        ([[(1.8, 3.0), (2.2, 3.0)], [(1.5, 4.0), (2.5, 4.0)]], True),
        # A half violin whose sticks share both ends.
        ([[(1.8, 3.0), (2.0, 3.0)], [(1.8, 4.0), (2.0, 4.0)]], True),
        # A segment with a missing end.
        ([[(1.8, np.nan), (2.2, 3.0)], [(1.5, 4.0), (2.5, 4.0)]], False),
    ],
)
def test_read_sticks_declines_what_is_not_one_violins_sticks(segments, split):
    assert read_sticks(_sticks(segments), True, split) is None


def test_sticks_are_points_although_the_rug_reader_accepts_them():
    ax = sns.violinplot(frame(), x="g", y="y", inner="stick")
    sticks = [c for c in ax.collections if isinstance(c, LineCollection)]
    assert len(sticks) == 3

    # `read_rug` reads the same values, along y...
    positions, along_x = read_rug(sticks[0])
    assert along_x is False
    assert positions == frame().loc[lambda d: d.g == "a", "y"].tolist()

    # ...but a rug layer would name the category axis "Rug" and put every
    # tick at 0 on it. The point layer keeps the category.
    assert "rug" not in types_of(ax.figure)
    first = point_layers(ax.figure)[0]
    assert first["axes"]["x"]["label"] == "g"
    assert first["data"][0]["xLabel"] == "a"
