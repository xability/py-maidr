"""``sns.displot(..., rug=True)`` drew a rug that nothing read.

``displot`` does not call ``seaborn.rugplot``. It calls
``_DistributionPlotter.plot_rug`` on its own plotter, so the ``rugplot`` patch
never ran: the ticks were on every panel and no layer read them. Measured on
seaborn 0.13.2 before the fix, the rug's ``LineCollection`` present each time::

    sns.kdeplot(df, x="x"); sns.rugplot(df, x="x")    smooth, rug
    sns.displot(df, x="x", rug=True)                   hist
    sns.displot(df, x="x", kind="kde", rug=True)       smooth
    sns.displot(df, x="x", kind="ecdf", rug=True)      step
    sns.displot(df, x="x", y="y", rug=True)            heat

The plotter method is patched, as it is for the histogram and the density
curve (``tests/core/test_displot_distribution.py``). ``rugplot`` sets the
internal context around its own call, so the plotter-level patch declines for
it and a rug drawn through ``rugplot`` still registers once.

What these pin: the rug follows the distribution in each panel's layers, marks
the observations ``rugplot`` marks on the same data under the same name, is
read on every panel of a grid, splits by a categorical hue as ``rugplot``
does, and its selectors resolve to the ticks drawn at the values it announces.
"""

from __future__ import annotations

import contextvars
import re
import warnings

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
from maidr.core.context_manager import ContextManager  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.exception import UnsupportedPlotError  # noqa: E402
from maidr.patch.rugplot import _HUE_MAP_TYPE  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


@pytest.fixture(autouse=True)
def _quiet_seaborn():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


def frame() -> pd.DataFrame:
    """Sixty observations, three levels of ``g`` and two of ``h``."""
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "x": rng.normal(size=60),
            "y": rng.normal(size=60),
            "g": list("abc") * 20,
            "h": ["u"] * 30 + ["v"] * 30,
        }
    )


def _plain(value):
    """A schema with its ``MaidrKey`` keys turned into plain strings."""
    if isinstance(value, dict):
        return {getattr(key, "value", key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _plots(fig) -> list:
    try:
        return list(FigureManager.get_maidr(fig).plots)
    except UnsupportedPlotError:
        return []


def _types(fig) -> list:
    return [plot.type.value for plot in _plots(fig)]


def _by_panel(grid) -> list:
    """The layer types of each panel of a ``FacetGrid``, in grid order."""
    panels = list(grid.axes.flat)
    types: list = [[] for _ in panels]
    for plot in _plots(grid.figure):
        types[panels.index(plot.ax)].append(plot.type.value)
    return types


def _rugs(fig) -> list:
    """Every rug layer's schema, rendered, in the order they were registered."""
    maidr.render(fig)._repr_html_()
    return [_plain(plot.schema) for plot in _plots(fig) if plot.type.value == "rug"]


def _positions(schema: dict) -> list:
    along = "y" if schema["orientation"] == "horz" else "x"
    return [point[along] for point in schema["data"]]


def _summary(schemas: list) -> list:
    """What a reader is told about each rug, without ids or selectors."""
    return [
        (
            schema.get("name"),
            schema["orientation"],
            sorted(_positions(schema)),
            {key: value.get("label") for key, value in schema["axes"].items()},
        )
        for schema in schemas
    ]


#: What each ``kind`` registers for the distribution itself, before the rug.
KINDS = {
    "hist": (dict(x="x"), ["hist"]),
    "kde": (dict(x="x", kind="kde"), ["smooth"]),
    "ecdf": (dict(x="x", kind="ecdf"), ["step"]),
    "bivariate hist": (dict(x="x", y="y"), ["heat"]),
    "bivariate kde": (dict(x="x", y="y", kind="kde"), ["contour"]),
}


class TestTheRugIsRead:
    @pytest.mark.parametrize("kind", list(KINDS))
    def test_the_rug_follows_the_distribution(self, kind):
        # `displot` draws the rug after the distribution, and the layers come
        # out in that order: the distribution first, then one rug per margin.
        keywords, distribution = KINDS[kind]
        margins = ["rug", "rug"] if "y" in keywords else ["rug"]

        grid = sns.displot(frame(), rug=True, **keywords)

        assert _types(grid.figure) == distribution + margins

    @pytest.mark.parametrize("kind", list(KINDS))
    def test_without_a_rug_nothing_changes(self, kind):
        keywords, distribution = KINDS[kind]

        grid = sns.displot(frame(), **keywords)

        assert _types(grid.figure) == distribution

    @pytest.mark.parametrize("kind", ["hist", "kde", "ecdf"])
    def test_it_marks_what_rugplot_marks(self, kind):
        # Same data, same reading: the positions, the name the layer is
        # announced under, the orientation and the axis labels.
        keywords, _ = KINDS[kind]
        grid = sns.displot(frame(), rug=True, **keywords)
        figure_level = _summary(_rugs(grid.figure))

        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", ax=ax)
        axes_level = _summary(_rugs(fig))

        assert figure_level == axes_level
        ((name, orientation, positions, labels),) = figure_level
        assert name == "x"
        assert orientation == "vert"
        assert positions == sorted(frame()["x"].tolist())
        assert labels == {"x": "x", "y": "Rug"}

    @pytest.mark.parametrize("kind", ["bivariate hist", "bivariate kde"])
    def test_a_bivariate_chart_reads_one_rug_per_margin(self, kind):
        keywords, _ = KINDS[kind]
        grid = sns.displot(frame(), rug=True, **keywords)
        figure_level = _summary(_rugs(grid.figure))

        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", y="y", ax=ax)

        assert figure_level == _summary(_rugs(fig))
        assert [(name, orientation) for name, orientation, _, _ in figure_level] == [
            ("x", "vert"),
            ("y", "horz"),
        ]

    def test_a_rug_up_the_y_axis(self):
        grid = sns.displot(frame(), y="y", rug=True)

        assert _types(grid.figure) == ["hist", "rug"]
        ((name, orientation, positions, labels),) = _summary(_rugs(grid.figure))
        assert (name, orientation) == ("y", "horz")
        assert positions == sorted(frame()["y"].tolist())
        assert labels == {"x": "Rug", "y": "y"}

    def test_bare_arrays_get_the_fallback_name(self):
        # No column name reaches the axis label, as with `rugplot(x=array)`.
        grid = sns.displot(x=frame()["x"].to_numpy(), rug=True)

        (schema,) = _rugs(grid.figure)
        assert schema["name"] == "Rug"

    def test_rug_kws_reach_the_ticks_that_are_read(self):
        grid = sns.displot(frame(), x="x", rug=True, rug_kws=dict(height=0.1))

        (plot,) = [plot for plot in _plots(grid.figure) if plot.type.value == "rug"]
        segments = np.asarray(plot._collection.get_segments())
        assert np.allclose(segments[:, 1, 1] - segments[:, 0, 1], 0.1)
        (schema,) = _rugs(grid.figure)
        assert sorted(_positions(schema)) == sorted(frame()["x"].tolist())

    def test_the_axes_payload_is_canonical(self):
        grid = sns.displot(frame(), x="x", y="y", hue="h", rug=True)

        for schema in _rugs(grid.figure):
            assert set(schema["axes"]) <= {"x", "y", "z"}
            for config in schema["axes"].values():
                assert isinstance(config, dict)
                assert set(config) <= {"label", "min", "max", "tickStep", "format"}


class TestEveryPanelIsRead:
    def test_a_col_grid_reads_each_panel_s_own_observations(self):
        data = frame()
        grid = sns.displot(data, x="x", col="g", rug=True)

        assert _by_panel(grid) == [["hist", "rug"]] * 3
        assert [sorted(_positions(schema)) for schema in _rugs(grid.figure)] == [
            sorted(data.loc[data["g"] == level, "x"].tolist()) for level in "abc"
        ]

    def test_a_row_grid_names_every_panel_s_rug(self):
        # `FacetGrid.set_axis_labels` blanks the x label of every row but the
        # last after the rug was drawn. The name is taken when the rug is
        # registered, so the upper panel keeps it.
        grid = sns.displot(frame(), x="x", row="h", kind="kde", rug=True)

        assert _by_panel(grid) == [["smooth", "rug"]] * 2
        assert grid.axes.flat[0].get_xlabel() == ""
        assert [schema["name"] for schema in _rugs(grid.figure)] == ["x", "x"]

    def test_a_panel_the_data_does_not_fill_gets_no_rug(self):
        # A row/col grid allocates a panel for every combination, and seaborn
        # draws nothing into the ones the data does not hold.
        data = frame()
        data = data[~((data["g"] == "c") & (data["h"] == "v"))]
        grid = sns.displot(data, x="x", col="g", row="h", rug=True)

        types = _by_panel(grid)
        assert types[:5] == [["hist", "rug"]] * 5
        assert "rug" not in types[5]


class TestHue:
    #: `(name, ticks)` per layer for `rugplot(frame(), x="x", hue="g")`.
    SPLIT = [("a", 20), ("b", 20), ("c", 20)]

    @pytest.mark.parametrize(
        "keywords",
        [
            dict(),
            dict(multiple="stack"),
            dict(element="step"),
            dict(kind="kde"),
            dict(kind="kde", fill=True),
            dict(kind="ecdf"),
        ],
        ids=["hist", "hist stack", "hist step", "kde", "kde fill", "ecdf"],
    )
    def test_it_splits_as_rugplot_does(self, keywords):
        # The legend is the distribution's. A histogram's swatch carries the
        # bars' opacity (0.5 layered, 0.75 stacked, 0.25 stepped or filled)
        # and a tick is opaque, so the levels are matched on hue alone.
        grid = sns.displot(frame(), x="x", hue="g", rug=True, **keywords)
        figure_level = _summary(_rugs(grid.figure))

        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", hue="g", ax=ax)
        axes_level = _summary(_rugs(fig))

        assert figure_level == axes_level
        assert [
            (name, len(positions)) for name, _, positions, _ in figure_level
        ] == self.SPLIT
        assert all(labels["z"] == "g" for _, _, _, labels in figure_level)

    def test_wide_data_splits_by_column_as_rugplot_does(self):
        wide = frame()[["x", "y"]]
        grid = sns.displot(wide, rug=True)
        figure_level = _summary(_rugs(grid.figure))

        fig, ax = plt.subplots()
        sns.rugplot(wide, ax=ax)

        assert figure_level == _summary(_rugs(fig))
        assert [name for name, _, _, _ in figure_level] == ["x", "y"]

    def test_the_distribution_still_comes_first(self):
        grid = sns.displot(frame(), x="x", hue="g", rug=True)

        assert _types(grid.figure) == ["hist"] * 3 + ["rug"] * 3

    def test_a_group_counts_its_ticks_among_the_drawn_paths(self):
        # maidr.js adds a copy of each tick beside it, marked
        # `data-maidr-owned`; a count over every `<path>` shifts once an
        # earlier group's copies are in the `<g>`.
        grid = sns.displot(frame(), x="x", hue="g", rug=True)

        for schema in _rugs(grid.figure):
            assert len(schema["selectors"]) == len(schema["data"])
            assert all(
                re.fullmatch(
                    r"g\[id='maidr-[0-9a-f-]+'\] > "
                    r":nth-child\(\d+ of path:not\(\[data-maidr-owned\]\)\)",
                    selector,
                )
                for selector in schema["selectors"]
            )

    def test_both_margins_split(self):
        grid = sns.displot(frame(), x="x", y="y", hue="h", rug=True)

        assert [
            (schema["name"], schema["orientation"], len(schema["data"]))
            for schema in _rugs(grid.figure)
        ] == [
            ("u", "vert", 30),
            ("v", "vert", 30),
            ("u", "horz", 30),
            ("v", "horz", 30),
        ]

    def test_each_panel_of_a_grid_splits_its_own_ticks(self):
        data = frame()
        grid = sns.displot(data, x="x", hue="g", col="h", kind="kde", rug=True)

        assert _by_panel(grid) == [["smooth"] * 3 + ["rug"] * 3] * 2
        read = [
            (schema["name"], sorted(_positions(schema)))
            for schema in _rugs(grid.figure)
        ]
        assert read == [
            (level, sorted(data.loc[(data["h"] == side) & (data["g"] == level), "x"]))
            for side in "uv"
            for level in "abc"
        ]

    def test_a_panel_holding_one_level_is_named_for_it(self):
        # `col=` and `hue=` on one column: each panel holds one level under
        # one figure legend. The histogram beside the rug is named for the
        # level (#608), and the rug says the same.
        grid = sns.displot(frame(), x="x", hue="g", col="g", rug=True)

        assert _by_panel(grid) == [["hist", "rug"]] * 3
        rugs = _rugs(grid.figure)
        assert [schema["name"] for schema in rugs] == ["a", "b", "c"]
        assert [schema["axes"]["z"]["label"] for schema in rugs] == ["g"] * 3
        histograms = [
            plot.schema.get("name")
            for plot in _plots(grid.figure)
            if plot.type.value == "hist"
        ]
        assert histograms == ["a", "b", "c"]


class TestWhatIsDeclined:
    def test_a_single_panel_holding_one_level_is_not_named_for_it(self):
        # One panel, one level: nothing to tell the rug apart from, which is
        # what `rugplot` answers for the same frame.
        data = frame().assign(only="k")
        grid = sns.displot(data, x="x", hue="only", rug=True)
        figure_level = _summary(_rugs(grid.figure))

        fig, ax = plt.subplots()
        sns.rugplot(data, x="x", hue="only", ax=ax)

        assert figure_level == _summary(_rugs(fig))
        assert [name for name, _, _, _ in figure_level] == ["x"]

    def test_no_legend_no_split(self):
        # Nothing names the colors, as with `rugplot(hue=..., legend=False)`.
        grid = sns.displot(frame(), x="x", hue="g", legend=False, rug=True)

        (schema,) = _rugs(grid.figure)
        assert schema["name"] == "x"
        assert len(schema["data"]) == 60
        assert "z" not in schema["axes"]

    def test_a_numeric_hue_is_a_scale_and_is_not_split(self):
        data = frame().assign(t=np.arange(60) % 4)
        grid = sns.displot(data, x="x", hue="t", kind="kde", rug=True)

        (schema,) = _rugs(grid.figure)
        assert schema["name"] == "x"
        assert len(schema["data"]) == 60

    def test_an_unfilled_histogram_s_legend_names_no_tick(self):
        # Its swatches have a transparent face and no hue to match, which
        # leaves the bars unnamed too.
        grid = sns.displot(frame(), x="x", hue="g", fill=False, rug=True)

        (schema,) = _rugs(grid.figure)
        assert schema["name"] == "x"
        assert len(schema["data"]) == 60

    def test_ticks_of_no_length_are_declined(self):
        # As `rugplot(height=0)` is: nothing is drawn that could be seen.
        grid = sns.displot(frame(), x="x", rug=True, rug_kws=dict(height=0))

        assert _types(grid.figure) == ["hist"]


class TestNothingRegistersTwice:
    def test_rugplot(self):
        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", ax=ax)

        assert _types(fig) == ["rug"]

    def test_rugplot_on_both_margins(self):
        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", y="y", ax=ax)

        assert _types(fig) == ["rug", "rug"]

    def test_rugplot_with_hue(self):
        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", hue="g", ax=ax)

        assert _types(fig) == ["rug"] * 3

    def test_a_rug_beside_a_density(self):
        fig, ax = plt.subplots()
        sns.kdeplot(frame(), x="x", ax=ax)
        sns.rugplot(frame(), x="x", ax=ax)

        assert _types(fig) == ["smooth", "rug"]

    def test_joint_grid_marginals(self):
        grid = sns.JointGrid(frame(), x="x", y="y")
        grid.plot_marginals(sns.rugplot)

        assert _types(grid.figure) == ["rug", "rug"]

    def test_facet_grid_map(self):
        grid = sns.FacetGrid(frame(), col="g")
        grid.map(sns.rugplot, "x")

        assert _by_panel(grid) == [["rug"]] * 3

    def test_facet_grid_map_dataframe(self):
        grid = sns.FacetGrid(frame(), col="g")
        grid.map_dataframe(sns.rugplot, x="x")

        assert _by_panel(grid) == [["rug"]] * 3

    def test_rugplot_s_translucent_split_is_unchanged(self):
        # The hue-only match is for `displot`'s legend. A `rugplot` whose
        # ticks are drawn translucent against its own opaque swatches read as
        # one layer before this change and still does.
        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", hue="g", alpha=0.5, ax=ax)

        assert _types(fig) == ["rug"]

    def test_another_patch_driving_the_plotter_is_left_to_register(self):
        # The internal context is how a patch says it owns the registration.
        with ContextManager.set_internal_context():
            grid = sns.displot(frame(), x="x", rug=True)

        assert _types(grid.figure) == []


class TestOnlyThisCallsTicksAreRead:
    def test_ticks_already_on_the_panel_are_not_claimed(self):
        # `displot` builds its own grid, so its panels arrive empty. The
        # plotter is driven here on an axes that already holds a set of
        # vertical segments, which read as a rug if the snapshot is skipped.
        from seaborn.distributions import _DistributionPlotter

        fig, ax = plt.subplots()
        earlier = LineCollection([[(7.0, 0.0), (7.0, 0.5)], [(8.0, 0.0), (8.0, 0.5)]])
        ax.add_collection(earlier)

        plotter = _DistributionPlotter(data=frame(), variables=dict(x="x"))
        plotter._attach(ax)
        plotter.plot_rug(height=0.025, expand_margins=True, legend=False)

        rugs = [plot for plot in _plots(fig) if plot.type.value == "rug"]
        assert len(rugs) == 1
        assert rugs[0]._collection is not earlier
        (schema,) = _rugs(fig)
        assert sorted(_positions(schema)) == sorted(frame()["x"].tolist())


class TestTheHueMappingIsReset:
    def test_after_a_displot_rug(self):
        # Before the fix the plotter-level wrapper recorded the mapping and
        # nothing put it back: measured `'categorical'` after this call.
        sns.displot(frame(), x="x", hue="g", rug=True)

        assert _HUE_MAP_TYPE.get() is None

    def test_after_a_rugplot(self):
        fig, ax = plt.subplots()
        sns.rugplot(frame(), x="x", hue="g", ax=ax)

        assert _HUE_MAP_TYPE.get() is None

    def test_after_a_draw_that_raises(self, monkeypatch):
        from seaborn.distributions import _DistributionPlotter

        def refuse(self, *args, **kwargs):
            raise RuntimeError("no rug")

        monkeypatch.setattr(_DistributionPlotter, "_plot_single_rug", refuse)

        with pytest.raises(RuntimeError, match="no rug"):
            sns.displot(frame(), x="x", hue="g", rug=True)

        assert _HUE_MAP_TYPE.get() is None
        assert not ContextManager.is_internal_context()

    def test_under_another_patch_s_context_nothing_is_recorded(self):
        # No reader is waiting for the record there, so none is made.
        # Measured before: `'categorical'` left set after this call. Run in
        # an empty context, so the answer does not depend on what an earlier
        # test left in this one.
        def draw():
            with ContextManager.set_internal_context():
                sns.displot(frame(), x="x", hue="g", rug=True)
            return _HUE_MAP_TYPE.get(), _HUE_MAP_TYPE in contextvars.copy_context()

        assert contextvars.Context().run(draw) == (None, False)

    def test_rugplot_is_still_handed_the_record(self):
        # `rugplot` is a reader: it clears the record, the plotter-level
        # wrapper fills it in under `rugplot`'s internal context, and the
        # split that depends on it is made. Nothing is left set afterwards.
        def draw():
            fig, ax = plt.subplots()
            sns.rugplot(frame(), x="x", hue="g", ax=ax)
            names = [schema["name"] for schema in _rugs(fig)]
            return names, _HUE_MAP_TYPE in contextvars.copy_context()

        assert contextvars.Context().run(draw) == (["a", "b", "c"], False)

    def test_one_rug_is_not_read_against_another_s_mapping(self):
        # A categorical hue, then none: the second rug has one color and is
        # one layer whatever the first recorded.
        sns.displot(frame(), x="x", hue="g", rug=True)
        grid = sns.displot(frame(), x="x", rug=True)

        (schema,) = _rugs(grid.figure)
        assert schema["name"] == "x"
        assert len(schema["data"]) == 60


#: Charts whose rug selectors are resolved against the exported SVG.
SELECTOR_CHARTS = {
    "hist": dict(x="x"),
    "hist, taller ticks": dict(x="x", rug_kws=dict(height=0.1)),
    "kde": dict(x="x", kind="kde"),
    "ecdf": dict(x="x", kind="ecdf"),
    "bivariate": dict(x="x", y="y"),
    "hue": dict(x="x", hue="g"),
    "bivariate hue": dict(x="x", y="y", hue="h"),
    "col": dict(x="x", col="g"),
    "row": dict(x="x", row="h"),
    "col and hue": dict(x="x", col="h", hue="g", kind="kde"),
    "col is hue": dict(x="x", col="g", hue="g"),
}


def _svg_of(fig):
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _matched(root, schema: dict) -> list:
    selectors = schema["selectors"]
    if isinstance(selectors, str):
        selectors = [selectors]
    # A grouped rug counts its ticks among the paths matplotlib drew, leaving
    # out the copies maidr.js adds in the page. `cssselect` does not parse
    # `:nth-child(n of S)`, and the exported SVG holds no copy, where
    # `path:nth-of-type(n)` names the same element. The page itself is
    # checked by `tests/browser/test_displot_rug_highlight.py`.
    selectors = [
        re.sub(
            r":nth-child\((\d+) of path:not\(\[data-maidr-owned\]\)\)",
            r"path:nth-of-type(\1)",
            selector,
        )
        for selector in selectors
    ]
    return [
        element for selector in selectors for element in CSSSelector(selector)(root)
    ]


def _tick_pixel(element, horizontal: bool) -> float:
    """Where a drawn tick sits on the axis it marks, in SVG units."""
    numbers = [
        float(n) for n in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", element.get("d"))
    ]
    # `M x y L x y`: a tick along x repeats its x, one up y repeats its y.
    start, end = numbers[0:2], numbers[2:4]
    index = 1 if horizontal else 0
    assert start[index] == end[index]
    return start[index]


@pytest.mark.parametrize("chart", list(SELECTOR_CHARTS))
def test_every_selector_resolves_to_the_tick_it_announces(chart):
    grid = sns.displot(frame(), rug=True, **SELECTOR_CHARTS[chart])
    root = _svg_of(grid.figure)
    rugs = [plot for plot in _plots(grid.figure) if plot.type.value == "rug"]
    assert rugs, "the chart emitted no rug layer"

    claimed: list = []
    by_strip: dict = {}
    for plot in rugs:
        schema = _plain(plot.schema)
        found = _matched(root, schema)
        # One drawn tick per observation announced.
        assert len(found) == len(schema["data"])
        claimed.extend(found)

        horizontal = schema["orientation"] == "horz"
        pixels = [_tick_pixel(element, horizontal) for element in found]
        strip = by_strip.setdefault((id(plot.ax), horizontal), ([], []))
        strip[0].extend(_positions(schema))
        strip[1].extend(pixels)

    # No tick is claimed twice, by one layer or by two.
    assert len({id(element) for element in claimed}) == len(claimed)

    # And each is the tick drawn at the value announced: on a linear axis the
    # drawn position is one straight-line function of the value, shared by
    # every layer on the same margin of the same panel. A group addressing
    # another group's ticks breaks it.
    for values, pixels in by_strip.values():
        slope, intercept = np.polyfit(values, pixels, 1)
        assert slope != 0
        assert np.allclose(np.polyval([slope, intercept], values), pixels, atol=1e-4)
