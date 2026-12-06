"""A bivariate ``displot`` labels ``z`` with the statistic, as ``histplot`` does.

``sns.histplot(x=, y=)`` and ``sns.displot(x=, y=)`` draw the same meshes of
the same cells. ``histplot`` labelled ``axes.z`` with its ``stat``;
``displot`` reaches the plotter without ``histplot``, and its layers carried
``HeatPlot``'s default. Measured on seaborn 0.13.2 for each of ``"count"``,
``"frequency"``, ``"probability"``, ``"proportion"``, ``"percent"`` and
``"density"``, with and without ``hue``::

    histplot(x=, y=, stat=s)   axes.z.label == labels.z == s
    displot(x=, y=, stat=s)    axes.z.label == labels.z == "Z"

and nothing else in the two layers differed. ``displot`` now reads the
statistic the plotter is told, so the two spellings emit the same layer.

The two also disagreed about MAIDR's own ``z_label=`` and ``fmt=``:
``displot`` took them and ``histplot(x=, y=)`` raised from inside
matplotlib. Both take them now, and ``z_label=`` wins over the statistic.
"""

from __future__ import annotations

import inspect

import pandas as pd
import pytest

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import seaborn as sns  # noqa: E402
import seaborn.distributions  # noqa: E402

import maidr  # noqa: E402, F401
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.patch.histogram import _stat_of  # noqa: E402

#: Every ``stat`` seaborn 0.13.2's ``Histogram`` accepts.
STATS = ["count", "frequency", "probability", "proportion", "percent", "density"]

#: Seven observations on the corners of the unit square, two hue levels and
#: two facets. With ``bins=2`` every cell is one corner.
CORNERS = pd.DataFrame(
    {
        "x": [0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 1.0],
        "y": [0.0, 0.0, 1.0, 1.0, 0.0, 0.0, 1.0],
        "h": ["u", "u", "u", "v", "v", "v", "v"],
        "c": ["p", "q", "p", "q", "p", "q", "p"],
    }
)


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def _layers(figure) -> list[dict]:
    """Every layer's schema without its ``id``, which is new on each run."""
    layers = []
    for plot in FigureManager.get_maidr(figure).plots:
        layer = dict(plot.schema)
        assert layer.pop("id")
        layers.append(layer)
    return layers


def _z(figure) -> list[tuple]:
    """Each heat layer's two statements of the ``z`` label."""
    return [
        (layer["axes"]["z"], layer["labels"])
        for layer in _layers(figure)
        if layer["type"] == "heat"
    ]


def _said(label: str, count: int = 1) -> list[tuple]:
    return [({"label": label}, {"z": label})] * count


def _histplot_on_a_new_figure(**keywords):
    """``histplot`` draws on the current axes; give each call its own."""
    ax = plt.figure().add_subplot()
    return sns.histplot(CORNERS, x="x", y="y", bins=2, ax=ax, **keywords).figure


# --- the two spellings emit the same layer ----------------------------------


@pytest.mark.parametrize("stat", STATS)
@pytest.mark.parametrize("hue", [None, "h"])
def test_displot_emits_the_layers_histplot_does(stat, hue):
    """
    Whole layers, not the label alone: ``histplot``'s reading is unchanged,
    so this also says the label is all that changed in ``displot``'s.
    Fails on origin/main, where the two differed in ``axes.z`` and ``labels``.
    """
    ax = sns.histplot(CORNERS, x="x", y="y", hue=hue, bins=2, stat=stat)
    through_histplot = _layers(ax.figure)
    grid = sns.displot(CORNERS, x="x", y="y", hue=hue, bins=2, stat=stat)
    through_displot = _layers(grid.figure)

    assert len(through_histplot) == (1 if hue is None else 2)
    assert through_displot == through_histplot
    assert _z(grid.figure) == _said(stat, len(through_displot))


def test_the_default_statistic_is_a_count():
    grid = sns.displot(CORNERS, x="x", y="y", bins=2)

    assert _z(grid.figure) == _said("count")


def test_the_label_is_the_only_change_to_a_displot_layer():
    """
    Every key of the layer. On origin/main this dictionary held "Z" in the
    two places marked and was otherwise the same.
    """
    grid = sns.displot(CORNERS, x="x", y="y", bins=2)

    (layer,) = _layers(grid.figure)

    assert layer == {
        "type": "heat",
        "title": "",
        "axes": {
            "x": {"label": "x"},
            "y": {"label": "y"},
            "z": {"label": "count"},  # was "Z"
        },
        "data": {
            # Top row first as drawn, the row at y = 1 first (#985).
            "points": [[1.0, 2.0], [2.0, 2.0]],
            "x": ["0.25", "0.75"],
            "y": ["0.75", "0.25"],
        },
        # The placeholder the render replaces with the mesh's own group.
        "selectors": "g[maidr='true'] > path",
        "labels": {"z": "count"},  # was "Z"
    }


@pytest.mark.parametrize("hue", [None, "h"])
def test_every_facet_carries_the_statistic(hue):
    grid = sns.displot(CORNERS, x="x", y="y", hue=hue, col="c", bins=2, stat="percent")

    said = _z(grid.figure)

    assert len(said) == (2 if hue is None else 4)
    assert said == _said("percent", len(said))


# --- a colorbar -------------------------------------------------------------


@pytest.mark.parametrize(
    "draw",
    [
        _histplot_on_a_new_figure,
        lambda **kws: sns.displot(CORNERS, x="x", y="y", bins=2, **kws).figure,
    ],
    ids=["histplot", "displot"],
)
def test_a_colorbar_and_its_label_do_not_change_the_reading(draw):
    """
    ``cbar=True`` adds no layer, and the label a caller gives the colorbar
    through ``cbar_kws`` is not read by either spelling: ``z`` is the
    statistic. That is ``histplot``'s reading on origin/main, kept, and
    ``displot`` now equals it.
    """
    plain = _layers(draw(stat="density"))
    barred = _layers(draw(stat="density", cbar=True))
    labelled = _layers(
        draw(stat="density", cbar=True, cbar_kws={"label": "observations"})
    )

    assert plain == barred == labelled
    assert [layer["axes"]["z"] for layer in plain] == [{"label": "density"}]


# --- the caller's own label wins --------------------------------------------


@pytest.mark.parametrize(
    "draw",
    [
        _histplot_on_a_new_figure,
        lambda **kws: sns.displot(CORNERS, x="x", y="y", bins=2, **kws).figure,
    ],
    ids=["histplot", "displot"],
)
@pytest.mark.parametrize("hue", [None, "h"])
def test_an_explicit_z_label_wins_over_the_statistic(draw, hue):
    """
    Through ``displot`` this already held. Through ``histplot`` the call
    raised ``AttributeError: QuadMesh.set() got an unexpected keyword
    argument 'z_label'`` on origin/main, so that half fails there.
    """
    figure = draw(hue=hue, stat="density", z_label="observations")

    said = _z(figure)

    assert len(said) == (1 if hue is None else 2)
    assert said == _said("observations", len(said))


def test_histplot_takes_fmt_as_displot_does():
    """``fmt`` formats the cell values: a density of 2/7 reads as 0.3."""
    ax = sns.histplot(CORNERS, x="x", y="y", bins=2, stat="probability", fmt=".1f")
    through_histplot = _layers(ax.figure)
    grid = sns.displot(CORNERS, x="x", y="y", bins=2, stat="probability", fmt=".1f")

    assert through_histplot == _layers(grid.figure)
    # Top row first as drawn (#985).
    assert through_histplot[0]["data"]["points"] == [[0.1, 0.3], [0.3, 0.3]]


def test_the_keywords_do_not_reach_the_mesh():
    """They are MAIDR's; the mesh seaborn draws is the one it drew without."""
    ax = sns.histplot(CORNERS, x="x", y="y", bins=2, z_label="n", fmt=".1f")

    (mesh,) = ax.collections
    assert not hasattr(mesh, "z_label")
    assert mesh.get_array().count() == 4


@pytest.mark.parametrize(
    "draw",
    [
        lambda: sns.histplot(CORNERS, x="x", bins=2, z_label="n"),
        lambda: sns.displot(CORNERS, x="x", bins=2, z_label="n"),
    ],
    ids=["histplot", "displot"],
)
def test_a_univariate_histogram_still_refuses_z_label(draw):
    """
    Unchanged, and the same through both spellings: a univariate histogram
    has no ``z``, the keyword is left where it was, and matplotlib refuses
    it on the bars.
    """
    with pytest.raises(AttributeError, match="z_label"):
        draw()


# --- the spellings that go through histplot ---------------------------------


def test_jointplot_and_pairplot_say_what_they_said():
    joint = sns.jointplot(CORNERS, x="x", y="y", kind="hist", bins=2)
    dense = sns.jointplot(
        CORNERS, x="x", y="y", kind="hist", joint_kws={"stat": "density"}
    )
    pair = sns.pairplot(CORNERS[["x", "y"]], kind="hist")

    assert _z(joint.figure) == _said("count")
    assert _z(dense.figure) == _said("density")
    assert _z(pair.figure) == _said("count", 2)


# --- where the statistic is read from ---------------------------------------


def test_the_plotter_is_still_told_the_statistic_by_keyword():
    """
    ``_stat_of`` reads ``estimate_kws`` from the plotter call's keywords. If
    seaborn renames the parameter the label falls back to ``HeatPlot``'s
    default; this fails first.
    """
    method = seaborn.distributions._DistributionPlotter.plot_bivariate_histogram

    assert "estimate_kws" in inspect.signature(method).parameters


def test_a_call_that_does_not_say_leaves_the_default_label():
    assert _stat_of({}) is None
    assert _stat_of({"estimate_kws": None}) is None
    assert _stat_of({"estimate_kws": {"stat": None}}) is None
    assert _stat_of({"estimate_kws": {"stat": "density"}}) == "density"
