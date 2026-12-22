"""A heatmap says which cluster each of its rows and columns is in.

``row_clusters=`` and ``col_clusters=`` are MAIDR's own keywords, on
``sns.clustermap``, ``sns.heatmap`` and matplotlib's grid calls. They name the
rows and columns of the data *as passed*; the schema carries them as
``yClusters`` and ``xClusters``, in the order the cells are emitted, so every
test here compares them against the emitted row and column names rather than
against a fixed order.
"""

from __future__ import annotations

import warnings

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
import seaborn as sns
from scipy.cluster.hierarchy import cut_tree, linkage

import maidr
from maidr.core.figure_manager import FigureManager
from maidr.util.heat_clusters import cluster_name, cut_linkage

ROWS = {"a": "low", "b": "high", "c": "low", "d": "high", "e": None}
COLUMNS = {"W": "north", "X": "south", "Y": "north", "Z": "south"}


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


@pytest.fixture
def frame() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        rng.normal(size=(5, 4)), index=list("abcde"), columns=list("WXYZ")
    )


def heat(ax) -> dict:
    """The data of the one heat layer on ``ax``, keyed by plain strings."""
    maidr_ = FigureManager.get_maidr(ax.get_figure())
    (layer,) = [p for p in maidr_.plots if p.ax is ax and p.type == "heat"]
    return {key.value: value for key, value in layer.schema["data"].items()}


def assert_clustered(data: dict) -> None:
    assert data["yClusters"] == [ROWS[name] for name in data["y"]]
    assert data["xClusters"] == [COLUMNS[name] for name in data["x"]]


# --- seaborn.clustermap -----------------------------------------------------


@pytest.mark.parametrize(
    "spell",
    [
        list,
        np.array,
        lambda names: pd.Series(names),
        lambda names: pd.Categorical(names),
    ],
    ids=["list", "array", "default-index series", "categorical"],
)
def test_a_clustermap_reorders_the_names_with_its_rows(frame, spell):
    grid = sns.clustermap(
        frame,
        row_clusters=spell(list(ROWS.values())),
        col_clusters=spell(list(COLUMNS.values())),
    )

    data = heat(grid.ax_heatmap)
    assert data["y"] != list(frame.index)  # The clustering did reorder them.
    assert_clustered(data)


def test_names_are_looked_up_by_label(frame):
    grid = sns.clustermap(
        frame,
        row_clusters=ROWS,
        # A labelled Series in another order is aligned, as pandas aligns.
        col_clusters=pd.Series(COLUMNS).iloc[::-1],
    )

    assert_clustered(heat(grid.ax_heatmap))


def test_a_number_cuts_the_tree_into_that_many_clusters():
    rng = np.random.default_rng(4)
    frame = pd.DataFrame(rng.normal(size=(12, 6)), index=[f"g{i}" for i in range(12)])
    grid = sns.clustermap(frame, row_clusters=4, col_clusters=np.int64(2))

    data = heat(grid.ax_heatmap)
    # Named in drawn order, each one run.
    runs = [
        name
        for i, name in enumerate(data["yClusters"])
        if name != data["yClusters"][i - 1]
    ]
    assert runs == [f"Cluster {i}" for i in range(1, 5)]
    assert list(dict.fromkeys(data["xClusters"])) == ["Cluster 1", "Cluster 2"]
    # The very partition scipy's `cut_tree` makes.
    cut = cut_tree(grid.dendrogram_row.linkage, 4)[:, 0]
    pairs = {
        (cut[leaf], name)
        for leaf, name in zip(grid.dendrogram_row.reordered_ind, data["yClusters"])
    }
    assert len(pairs) == 4


@pytest.mark.parametrize("k", range(1, 9))
def test_ties_are_cut_into_exactly_as_many_clusters(k):
    """Eight evenly spaced points: every merge ties with another."""
    tree = linkage(np.arange(8.0)[:, None], "single")

    names = cut_linkage(tree, range(8), k)

    cut = cut_tree(tree, k)[:, 0]
    assert len(set(names)) == k
    assert len(set(zip(cut, names))) == k


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"row_clusters": ["one", "two"]}, "2 entries for 5 row"),
        ({"row_clusters": 0}, "cannot be cut into 0"),
        ({"row_clusters": 6}, "cannot be cut into 6"),
        ({"row_clusters": 2, "row_cluster": False}, "not clustered"),
        ({"row_clusters": {"q": "x"}}, "none of its keys"),
        ({"row_clusters": "abcde"}, "not a list"),
        ({"row_clusters": set("abcde")}, "not a list"),
        ({"row_clusters": True}, "not a list"),
        ({"row_clusters": np.zeros((5, 2))}, "not a list"),
    ],
)
def test_a_value_that_does_not_fit_is_reported_and_ignored(frame, options, message):
    with pytest.warns(UserWarning, match=message) as caught:
        grid = sns.clustermap(frame, **options)

    assert "yClusters" not in heat(grid.ax_heatmap)
    (ours,) = [w for w in caught if "row_clusters" in str(w.message)]
    assert ours.filename == __file__


def test_a_side_left_unclustered_keeps_the_names_in_order(frame):
    grid = sns.clustermap(frame, row_cluster=False, row_clusters=ROWS)

    assert heat(grid.ax_heatmap)["yClusters"] == list(ROWS.values())


def test_the_strips_are_not_handed_the_clusters(frame):
    grid = sns.clustermap(
        frame, row_colors=list("rgbrg"), row_clusters=ROWS, col_clusters=COLUMNS
    )

    assert_clustered(heat(grid.ax_heatmap))


def test_a_flipped_clustermap_turns_its_clusters_over(frame):
    grid = sns.clustermap(frame, row_clusters=ROWS, col_clusters=COLUMNS)
    drawn = list(grid.data2d.index)
    grid.ax_heatmap.invert_yaxis()
    grid.ax_heatmap.invert_xaxis()

    data = heat(grid.ax_heatmap)
    assert data["y"] == drawn[::-1]
    assert_clustered(data)


# --- seaborn.heatmap and matplotlib ----------------------------------------


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("spell", [dict, pd.Series, lambda names: list(names.values())])
def test_a_seaborn_heatmap(frame, spell, flip):
    ax = sns.heatmap(frame, row_clusters=spell(ROWS), col_clusters=spell(COLUMNS))
    if flip:
        ax.invert_yaxis()
        ax.invert_xaxis()

    data = heat(ax)
    assert data["y"][0] == ("e" if flip else "a")
    assert_clustered(data)


def test_the_labels_of_an_annotation_frame_are_not_the_datas(frame):
    annotation = frame.iloc[::-1, ::-1]
    ax = sns.heatmap(
        data=frame, annot=annotation, row_clusters=ROWS, col_clusters=COLUMNS
    )
    assert_clustered(heat(ax))


def test_a_frame_passed_to_imshow_by_keyword_is_looked_up_by_label(frame):
    _, ax = plt.subplots()
    ax.imshow(X=frame, row_clusters=ROWS, col_clusters=COLUMNS)
    data = heat(ax)
    assert data["yClusters"] == list(ROWS.values())
    assert data["xClusters"] == list(COLUMNS.values())


@pytest.mark.parametrize("call", ["imshow", "pcolormesh", "pcolor", "pcolorfast"])
@pytest.mark.parametrize("flip", [False, True])
def test_each_matplotlib_grid(call, flip):
    _, ax = plt.subplots()
    values = np.arange(6.0).reshape(3, 2)
    getattr(ax, call)(values, row_clusters=["p", "p", "q"], col_clusters=["s", "t"])
    if flip:
        ax.invert_yaxis()
        ax.invert_xaxis()

    data = heat(ax)
    # Each row's cluster stays with its values.
    row_of = {0.0: "p", 2.0: "p", 4.0: "q"}
    assert data["yClusters"] == [row_of[min(row)] for row in data["points"]]
    assert data["xClusters"] == [
        {0: "s", 1: "t"}[value % 2] for value in data["points"][0]
    ]


def test_uneven_falling_edges_keep_each_cluster_with_its_cells():
    """``pcolorfast`` holds such a grid turned round from what was passed."""
    _, ax = plt.subplots()
    values = np.arange(6.0).reshape(2, 3)
    ax.pcolorfast(
        [7, 3, 1, 0],
        [5, 1, 0],
        values,
        row_clusters=["p", "q"],
        col_clusters=["r", "s", "t"],
    )

    data = heat(ax)
    assert data["yClusters"] == [
        {0: "p", 1: "q"}[row[0] // 3] for row in data["points"]
    ]
    assert data["xClusters"] == ["rst"[int(v % 3)] for v in data["points"][0]]


def test_a_mapping_over_plain_values_names_the_ticks():
    _, ax = plt.subplots()
    ax.imshow(np.eye(2), row_clusters={"cat": "pet", "cow": "farm"})
    ax.set_yticks([0, 1], ["cat", "cow"])

    assert heat(ax)["yClusters"] == ["pet", "farm"]


def test_a_labelled_frame_through_matplotlib_is_looked_up_by_label(frame):
    _, ax = plt.subplots()
    ax.imshow(frame, row_clusters=ROWS)

    assert heat(ax)["yClusters"] == list(ROWS.values())


@pytest.mark.parametrize("value", [["one"], 2, {"nobody": "x"}])
def test_a_wrong_value_never_stops_the_heatmap(frame, value):
    with pytest.warns(UserWarning, match="`col_clusters` was ignored"):
        ax = sns.heatmap(frame, col_clusters=value)

    assert set(heat(ax)) == {"points", "x", "y"}


# --- No clusters ------------------------------------------------------------


@pytest.mark.parametrize("nothing", [{}, {"row_clusters": None}, "all missing"])
def test_without_clusters_the_payload_is_as_it_was(frame, nothing):
    if nothing == "all missing":
        nothing = {"row_clusters": [None, np.nan, "", pd.NA, pd.NaT]}
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        grid = sns.clustermap(frame, **nothing)
        ax = sns.heatmap(frame, ax=plt.figure().add_subplot(), **nothing)

    assert set(heat(grid.ax_heatmap)) == {"points", "x", "y"}
    assert set(heat(ax)) == {"points", "x", "y"}


def test_names_become_text():
    names = [1, 2.0, 1.5, np.float64("nan"), " x ", np.str_("y"), np.float32(3)]
    assert [cluster_name(name) for name in names] == [
        "1", "2", "1.5", None, "x", "y", "3",
    ]  # fmt: skip


def test_the_rendered_page_carries_the_clusters(frame):
    html = str(maidr.render(sns.clustermap(frame, row_clusters=2)))

    assert "yClusters" in html and "Cluster 2" in html
    assert "xClusters" not in html
