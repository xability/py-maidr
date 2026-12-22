"""A networkx drawing reads as the graph.

networkx draws every node as one point of an ``ax.scatter`` collection, so
left alone a drawn graph registers a *point* layer of its nodes' layout
coordinates and nothing of its edges. A directed graph is a ``directed_graph``
layer, one node per drawn node, each naming what feeds it; an undirected one
is a ``network`` layer, one link per drawn edge. The tests are about what the
reading carries (nodes, edges, labels, weights and attributes), what it
follows (``nodelist``, ``edgelist``, a graph drawn in several calls,
``networkx.display``), and that each node and line is addressed on its own.
"""

from __future__ import annotations

import matplotlib.pyplot as plt
import pytest

from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager

nx = pytest.importorskip("networkx")


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def pipeline():
    graph = nx.DiGraph()
    graph.add_edges_from(
        [
            ("load", "clean"),
            ("clean", "features"),
            ("clean", "labels"),
            ("features", "train"),
            ("labels", "train"),
            ("train", "evaluate"),
        ]
    )
    return graph


def layers(fig):
    return FigureManager.get_maidr(fig).plots


def schema(fig):
    (layer,) = layers(fig)
    return layer.schema


def test_a_directed_graph_is_read_as_one_rather_than_as_points():
    fig, ax = plt.subplots()
    nx.draw_networkx(pipeline(), ax=ax)

    assert [plot.type for plot in layers(fig)] == [PlotType.DIRECTED_GRAPH]


def test_each_node_names_what_feeds_it():
    fig, ax = plt.subplots()
    nx.draw_networkx(pipeline(), ax=ax)

    nodes = {node["id"]: node for node in schema(fig)["data"]}

    assert list(nodes) == ["load", "clean", "features", "labels", "train", "evaluate"]
    assert nodes["load"]["inputs"] == []
    assert nodes["clean"]["inputs"] == ["load"]
    assert nodes["train"]["inputs"] == ["features", "labels"]
    assert schema(fig)["axes"]["x"]["label"] == "Node"


def test_nx_draw_and_its_layout_variants_are_read_too():
    for draw in (nx.draw, nx.draw_circular, nx.draw_spring):
        fig, ax = plt.subplots()
        draw(pipeline(), ax=ax)

        assert [plot.type for plot in layers(fig)] == [PlotType.DIRECTED_GRAPH]


def test_one_call_registers_one_layer():
    fig, ax = plt.subplots()
    nx.draw(pipeline(), ax=ax, with_labels=True)

    assert len(layers(fig)) == 1


def test_labels_name_the_nodes_and_scalar_data_are_attributes():
    graph = pipeline()
    graph.nodes["train"]["epochs"] = 10
    graph.nodes["train"]["optimizer"] = "adam"
    graph.nodes["train"]["weights"] = [1, 2]
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, ax=ax, labels={"train": "Train model"})

    train = next(node for node in schema(fig)["data"] if node["id"] == "train")

    assert train["label"] == "Train model"
    assert train["attributes"] == {"epochs": 10, "optimizer": "adam"}


def test_only_the_nodes_and_edges_drawn_are_read():
    fig, ax = plt.subplots()
    nx.draw_networkx(
        pipeline(),
        ax=ax,
        nodelist=["clean", "features", "train"],
        edgelist=[("clean", "features"), ("features", "train")],
    )

    nodes = {node["id"]: node["inputs"] for node in schema(fig)["data"]}

    assert nodes == {"clean": [], "features": ["clean"], "train": ["features"]}


def test_an_undirected_graph_is_a_network_of_its_links():
    fig, ax = plt.subplots()
    nx.draw(nx.Graph(pipeline()), ax=ax)

    assert [plot.type for plot in layers(fig)] == [PlotType.NETWORK]
    assert schema(fig)["data"][:2] == [
        {"source": "load", "target": "clean"},
        {"source": "clean", "target": "features"},
    ]
    assert schema(fig)["axes"]["x"]["label"] == "Node"


def test_nodes_that_print_alike_are_told_apart():
    for kind in (nx.DiGraph, nx.Graph):
        fig, ax = plt.subplots()
        nx.draw(kind([(1, "1"), ("1", 2)]), ax=ax)
        data = schema(fig)["data"]

        if kind is nx.DiGraph:
            assert [(n["id"], n["inputs"]) for n in data] == [
                ("1 (1)", []),
                ("1 ('1')", ["1 (1)"]),
                ("2", ["1 ('1')"]),
            ]
        else:
            assert data == [
                {"source": "1 (1)", "target": "1 ('1')"},
                {"source": "1 ('1')", "target": "2"},
            ]


def test_each_node_has_a_selector_naming_its_own_point():
    fig, ax = plt.subplots()
    nx.draw_networkx(pipeline(), ax=ax)

    selectors = schema(fig)["selectors"]
    (collection,) = [c for c in ax.collections if c.get_gid()]

    assert len(selectors) == 6
    assert all(f"g[id='{collection.get_gid()}']" in s for s in selectors)
    assert ":nth-of-type(3)" in selectors[2]


def test_a_multigraph_names_each_input_once():
    graph = nx.MultiDiGraph([("a", "b"), ("a", "b"), ("b", "c")])
    fig, ax = plt.subplots()
    nx.draw(graph, ax=ax)

    nodes = {node["id"]: node["inputs"] for node in schema(fig)["data"]}

    assert nodes == {"a": [], "b": ["a"], "c": ["b"]}


def test_a_graph_on_the_current_axes_is_read():
    plt.figure()
    nx.draw_networkx(pipeline())

    assert [plot.type for plot in layers(plt.gcf())] == [PlotType.DIRECTED_GRAPH]


def test_generators_for_nodelist_and_edgelist_still_reach_networkx():
    fig, ax = plt.subplots()
    nx.draw_networkx(
        pipeline(),
        ax=ax,
        nodelist=(n for n in ["load", "clean", "features"]),
        edgelist=(e for e in [("load", "clean"), ("clean", "features")]),
    )

    nodes = {node["id"]: node["inputs"] for node in schema(fig)["data"]}

    assert nodes == {"load": [], "clean": ["load"], "features": ["clean"]}
    (collection,) = ax.collections
    assert len(collection.get_offsets()) == 3


def test_a_graph_drawn_without_axes_on_a_figure_of_several_is_found():
    fig, (left, right) = plt.subplots(1, 2)
    left.scatter([1, 2], [3, 4])
    plt.sca(right)
    nx.draw_networkx(pipeline())

    assert [plot.type for plot in layers(fig)] == [
        PlotType.SCATTER,
        PlotType.DIRECTED_GRAPH,
    ]
    assert layers(fig)[1].ax is right


def test_the_selector_names_each_form_matplotlib_writes_a_collection_in():
    from maidr.patch.network_graph import _node_selector

    assert _node_selector("g1", 2) == (
        "g[id='g1'] > g:only-of-type > use:nth-of-type(3), "
        "g[id='g1'] > g:nth-of-type(3) > use:only-child, "
        "g[id='g1'] > path:nth-of-type(3)"
    )


def network():
    graph = nx.Graph()
    graph.add_edge("a", "b", weight=0.6)
    graph.add_edge("a", "c", weight=0.2)
    graph.add_edge("c", "d", weight=0.9)
    return graph


def svg_of(fig):
    """The figure as matplotlib writes it, for selectors to be resolved in."""
    from io import BytesIO

    from lxml import etree

    buffer = BytesIO()
    fig.savefig(buffer, format="svg")
    return etree.fromstring(buffer.getvalue())


def lines_selected(fig):
    """How many elements each of the layer's ``> path`` selectors names."""
    import re

    svg = svg_of(fig)
    counts = []
    for selector in schema(fig)["selectors"]:
        gid, nth = re.fullmatch(
            r"g\[id='(.+)'\] > path:nth-of-type\((\d+)\)", selector
        ).groups()
        counts.append(len(svg.xpath(f"//*[@id='{gid}']/*[local-name()='path'][{nth}]")))
    return counts


@pytest.mark.parametrize("arrows", [None, True])
def test_each_link_has_a_selector_naming_its_own_line(arrows):
    fig, ax = plt.subplots()
    nx.draw_networkx(network(), ax=ax, arrows=arrows)

    assert len(set(schema(fig)["selectors"])) == 3
    assert lines_selected(fig) == [1, 1, 1]


def test_the_weights_of_a_network_are_read_and_equal_ones_left_out():
    fig, ax = plt.subplots()
    nx.draw(network(), ax=ax)
    assert [link["weight"] for link in schema(fig)["data"]] == [0.6, 0.2, 0.9]

    graph = network()
    nx.set_edge_attributes(graph, 1, "weight")
    fig, ax = plt.subplots()
    nx.draw(graph, ax=ax)
    assert all("weight" not in link for link in schema(fig)["data"])


def test_a_graph_drawn_in_several_calls_is_one_layer():
    graph = network()
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx_nodes(graph, pos, nodelist=["a", "b"], node_color="r")
    nx.draw_networkx_nodes(graph, pos, nodelist=["c", "d"], node_color="b")
    nx.draw_networkx_edges(graph, pos, edgelist=[("c", "d")], width=6)
    nx.draw_networkx_edges(graph, pos, edgelist=[("a", "b")], style="dashed")
    nx.draw_networkx_labels(graph, pos, {"a": "Ada"})

    assert [plot.type for plot in layers(fig)] == [PlotType.NETWORK]
    assert schema(fig)["data"] == [
        {"source": "c", "target": "d", "weight": 0.9},
        {"source": "Ada", "target": "b", "weight": 0.6},
    ]
    assert lines_selected(fig) == [1, 1]


def test_an_edge_drawn_again_over_the_graph_is_read_once():
    graph = network()
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    # Highlighted from a graph of its own, and the other way round.
    nx.draw_networkx_edges(nx.Graph([("b", "a")]), pos, ax=ax, edge_color="r")

    assert len(layers(fig)) == 1
    assert len(schema(fig)["data"]) == 3


def test_a_layer_read_before_the_drawing_is_finished_is_read_again():
    graph = network()
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx_nodes(graph, pos)
    assert schema(fig)["type"] == PlotType.DIRECTED_GRAPH

    nx.draw_networkx_edges(graph, pos)
    assert schema(fig)["type"] == PlotType.NETWORK


def test_the_same_nodes_somewhere_else_are_another_graph():
    graph = network()
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    nx.draw_networkx(graph, {n: (x + 5, y) for n, (x, y) in pos.items()}, ax=ax)

    assert [plot.type for plot in layers(fig)] == [PlotType.NETWORK] * 2


def test_a_cleared_axes_starts_a_new_graph():
    graph = network()
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    ax.clear()
    nx.draw_networkx(graph, pos, ax=ax, edgelist=[("a", "b")], nodelist=["a", "b"])

    assert len(layers(fig)) == 1
    assert len(schema(fig)["data"]) == 1


def test_a_node_with_no_link_is_still_in_the_network():
    graph = network()
    graph.add_node("lone")
    fig, ax = plt.subplots()
    nx.draw(graph, ax=ax)

    assert len(schema(fig)["data"]) == len(schema(fig)["selectors"]) == 3
    assert schema(fig)["nodes"] == [{"name": "lone"}]


def test_the_data_of_a_networks_nodes_is_declared_beside_its_links():
    graph = network()
    graph.nodes["b"].update(age=41, note=None)
    graph.add_node("lone", age=7)
    fig, ax = plt.subplots()
    nx.draw(graph, ax=ax)

    assert schema(fig)["nodes"] == [
        {"name": "b", "attributes": {"age": 41}},
        {"name": "lone", "attributes": {"age": 7}},
    ]


def test_a_network_its_links_describe_declares_no_nodes():
    fig, ax = plt.subplots()
    nx.draw(network(), ax=ax)

    assert "nodes" not in schema(fig)


def test_edges_to_nodes_that_are_not_drawn_leave_lone_nodes():
    graph = network()
    graph.add_node("lone")
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx_edges(graph, pos, ax=ax, edgelist=[("a", "b")])
    nx.draw_networkx_nodes(graph, pos, ax=ax, nodelist=["c", "lone"])

    assert schema(fig)["type"] == PlotType.DIRECTED_GRAPH
    assert [node["id"] for node in schema(fig)["data"]] == ["c", "lone"]


def test_a_graph_with_no_edges_is_lone_nodes():
    fig, ax = plt.subplots()
    nx.draw(nx.empty_graph(3), ax=ax)

    assert schema(fig)["type"] == PlotType.DIRECTED_GRAPH
    assert [node["inputs"] for node in schema(fig)["data"]] == [[], [], []]


def test_nodes_labelled_alike_stay_two_nodes_of_a_network():
    fig, ax = plt.subplots()
    nx.draw(network(), ax=ax, labels={"a": "Kim", "b": "Kim"})

    assert schema(fig)["data"][0] == {
        "source": "Kim ('a')",
        "target": "Kim ('b')",
        "weight": 0.6,
    }


def test_a_second_text_on_a_node_is_said_after_its_name():
    graph = nx.DiGraph([("a", "b")])
    pos = {"a": (0, 0), "b": (1, 0)}
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    above = {node: (x, y + 0.1) for node, (x, y) in pos.items()}
    nx.draw_networkx_labels(graph, above, labels={"a": 0.4})

    assert [node["label"] for node in schema(fig)["data"]] == ["a (0.4)", "b"]


def test_labels_drawn_first_name_the_nodes_and_are_no_layer_alone():
    graph = nx.DiGraph([("a", "b")])
    pos = {"a": (0, 0), "b": (1, 0)}
    fig, ax = plt.subplots()
    nx.draw_networkx_labels(graph, pos, labels={"a": "Start"})
    with pytest.raises(KeyError):
        FigureManager.get_maidr(fig)

    nx.draw_networkx_nodes(graph, pos)
    assert [node["label"] for node in schema(fig)["data"]] == ["Start", "b"]


def test_edge_labels_name_the_edges_of_a_directed_graph():
    graph = nx.DiGraph()
    graph.add_edge("idle", "run", on="start")
    graph.add_edge("run", "idle", on="stop")
    graph.add_edge("run", "run", on="tick")
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    nx.draw_networkx_edge_labels(graph, pos, nx.get_edge_attributes(graph, "on"))

    idle, run = schema(fig)["data"]
    assert (idle["inputs"], idle["inputLabels"]) == (["run"], ["stop"])
    assert (run["inputs"], run["inputLabels"]) == (["idle"], ["start"])
    assert run["attributes"] == {"Self-loop": "tick"}


def test_the_weights_of_a_directed_graph_label_its_edges():
    graph = nx.DiGraph()
    graph.add_weighted_edges_from([("a", "b", 3), ("a", "c", 0.5)])
    fig, ax = plt.subplots()
    nx.draw(graph, ax=ax)

    assert [n.get("inputLabels") for n in schema(fig)["data"]] == [
        None,
        ["weight 3"],
        ["weight 0.5"],
    ]


def test_parallel_edges_keep_a_label_each():
    graph = nx.MultiDiGraph()
    graph.add_edge("a", "b", via="rail")
    graph.add_edge("a", "b", via="road")
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    labels = nx.get_edge_attributes(graph, "via")
    nx.draw_networkx_edge_labels(graph, pos, labels)

    target = schema(fig)["data"][1]
    assert target["inputs"] == ["a", "a"]
    assert target["inputLabels"] == ["rail", "road"]


def test_numbers_drawn_on_the_edges_of_a_network_are_its_weights():
    graph = nx.Graph([("a", "b", {"km": 12}), ("b", "c", {"km": 7.5})])
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    nx.draw_networkx_edge_labels(graph, pos, {("b", "a"): 12, ("b", "c"): 7.5})

    assert [link["weight"] for link in schema(fig)["data"]] == [12, 7.5]


def test_words_on_the_edges_of_a_network_label_its_links():
    graph = nx.Graph([("a", "b"), ("b", "c"), ("c", "c")])
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx(graph, pos, ax=ax)
    nx.draw_networkx_edge_labels(
        graph, pos, {("b", "a"): "married", ("c", "c"): "self-taught"}
    )

    assert schema(fig)["data"] == [
        {"source": "a", "target": "b", "label": "married"},
        {"source": "b", "target": "c"},
        {"source": "c", "target": "c"},
    ]
    # maidr.js does not read the label of a loop, so its node carries it.
    assert schema(fig)["nodes"] == [
        {"name": "c", "attributes": {"Self-loop": "self-taught"}}
    ]


def test_a_legend_entry_is_the_group_of_its_nodes():
    graph = nx.DiGraph([("a", "b")])
    pos = nx.circular_layout(graph)
    fig, ax = plt.subplots()
    nx.draw_networkx_nodes(graph, pos, nodelist=["a"], label="Staff")

    assert schema(fig)["data"][0]["attributes"] == {"Group": "Staff"}


def test_undirected_lines_among_arrows_run_both_ways_as_one_line():
    pos = {"a": (0, 0), "b": (1, 0), "c": (2, 0)}
    fig, ax = plt.subplots()
    nx.draw_networkx(nx.DiGraph([("a", "b")]), pos, ax=ax)
    nx.draw_networkx(nx.Graph([("b", "c")]), pos, ax=ax)

    nodes = {node["id"]: node for node in schema(fig)["data"]}
    assert nodes["b"]["inputs"] == ["a", "c"]
    assert nodes["b"]["inputEdges"] == [None, *nodes["c"]["inputEdges"]]


def test_edges_drawn_without_nodes_are_read_without_a_highlight():
    graph = nx.DiGraph([("a", "b")])
    fig, ax = plt.subplots()
    nx.draw_networkx_edges(graph, nx.circular_layout(graph))

    assert [node["id"] for node in schema(fig)["data"]] == ["a", "b"]
    assert "selectors" not in schema(fig)


def test_a_bad_call_fails_as_networkx_fails_it():
    with pytest.raises(TypeError, match="pos"):
        nx.draw_networkx_nodes(nx.path_graph(2))


@pytest.mark.skipif(not hasattr(nx, "display"), reason="networkx.display is newer")
class TestDisplay:
    @pytest.mark.parametrize("kind", [nx.Graph, nx.DiGraph])
    @pytest.mark.parametrize("node_pos", [None, "pos", nx.circular_layout])
    def test_the_graph_is_read_wherever_it_is_laid_out(self, kind, node_pos):
        graph = kind([(1, 2), (2, 3), (3, 3)])
        graph.nodes[1].update(shape="s", label="one", role="root", color="red")
        kwargs = {}
        if node_pos == "pos":
            nx.set_node_attributes(graph, nx.circular_layout(graph), "pos")
        elif node_pos is not None:
            kwargs["node_pos"] = node_pos
        fig, ax = plt.subplots()
        nx.display(graph, canvas=ax, **kwargs)

        data = schema(fig)["data"]
        if kind is nx.Graph:
            assert [(link["source"], link["target"]) for link in data] == [
                ("one", "2"),
                ("2", "3"),
                ("3", "3"),
            ]
            assert lines_selected(fig) == [1, 1, 1]
        else:
            assert [node["label"] for node in data] == ["one", "2", "3"]
            assert data[0]["attributes"] == {"role": "root"}
            assert data[1]["inputs"] == ["1"]
        assert len(set(schema(fig)["selectors"])) == 3

    def test_what_is_hidden_is_not_read(self):
        graph = nx.DiGraph([("a", "b", {"label": "yes"}), ("b", "c"), ("a", "c")])
        nx.set_node_attributes(graph, nx.circular_layout(graph), "pos")
        graph.nodes["c"]["visible"] = False
        fig, ax = plt.subplots()
        nx.display(graph, canvas=ax)

        a, b = schema(fig)["data"]
        assert (a["id"], b["id"]) == ("a", "b")
        assert (b["inputs"], b["inputLabels"]) == (["a"], ["yes"])

    def test_one_call_is_one_layer_and_the_graph_is_left_as_it_was(self):
        graph = nx.path_graph(3)
        fig, ax = plt.subplots()
        assert nx.display(graph, canvas=ax) is graph

        assert len(layers(fig)) == 1
        assert dict(graph.nodes(data=True)) == {0: {}, 1: {}, 2: {}}
