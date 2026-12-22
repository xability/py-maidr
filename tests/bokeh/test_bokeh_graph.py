"""A Bokeh graph made by ``from_networkx`` is read as the graph it was made from.

``from_networkx`` turns a networkx graph into a ``GraphRenderer``, which
``PlotReader`` skipped with a warning. One made from a directed graph is now
a ``directed_graph`` layer: one node per row of the node source, each naming
the nodes whose edges arrive at it, highlighted by a ring where the layout
draws it. The renderer keeps no trace of direction, so the patch on
``from_networkx`` records which graphs were directed. An undirected one is a
``network`` layer, one link per row of the edge source, highlighted by
selecting the edges of a node.
"""

from __future__ import annotations

import pytest

pytest.importorskip("bokeh")
nx = pytest.importorskip("networkx")

from bokeh.plotting import figure, from_networkx  # noqa: E402

from maidr.bokeh.layers import PlotReader  # noqa: E402


def pipeline():
    graph = nx.DiGraph()
    graph.add_edges_from(
        [("load", "clean"), ("clean", "features"), ("clean", "labels")]
    )
    graph.add_edge("features", "train")
    graph.add_edge("labels", "train")
    graph.nodes["train"]["epochs"] = 10
    graph.nodes["train"]["weights"] = None
    return graph


def read(graph):
    p = figure(title="Pipeline")
    renderer = from_networkx(graph, nx.circular_layout)
    p.renderers.append(renderer)
    return renderer, PlotReader(p).layers()


def test_a_directed_graph_is_one_directed_graph_layer():
    _, layers = read(pipeline())

    assert [layer.schema["type"] for layer in layers] == ["directed_graph"]
    assert layers[0].schema["title"] == "Pipeline"
    assert layers[0].schema["axes"] == {"x": {"label": "Node"}}


def test_each_node_names_what_feeds_it_and_its_scalar_data():
    _, (layer,) = read(pipeline())
    nodes = {node["id"]: node for node in layer.schema["data"]}

    assert list(nodes) == ["load", "clean", "features", "labels", "train"]
    assert nodes["load"]["inputs"] == []
    assert nodes["train"]["inputs"] == ["features", "labels"]
    assert nodes["train"]["attributes"] == {"epochs": 10}
    assert "attributes" not in nodes["load"]


def test_each_node_is_ringed_where_the_layout_draws_it():
    renderer, (layer,) = read(pipeline())
    layout = renderer.layout_provider.graph_layout
    nodes = renderer.node_renderer.data_source.data["index"]

    # Selecting a node's row only faded the other small markers a little;
    # the cursor a line's point gets is drawn round the node instead.
    assert layer.highlight == {
        "kind": "cursor",
        "points": [[float(layout[node][0]), float(layout[node][1])] for node in nodes],
    }
    assert layer.renderers == [renderer.node_renderer]


def test_a_node_the_layout_does_not_place_is_selected_instead():
    graph = pipeline()
    p = figure()
    with pytest.warns(UserWarning, match="Node keys"):
        renderer = from_networkx(graph, {"load": (0, 0), "clean": (1, 0)})
    p.renderers.append(renderer)
    (layer,) = PlotReader(p).layers()

    assert layer.highlight == {
        "kind": "points",
        "points": [[renderer.node_renderer.id, row] for row in range(5)],
    }


def test_an_undirected_graph_is_a_network_whose_edges_are_selected():
    graph = nx.Graph()
    graph.add_edge("a", "b", weight=2)
    graph.add_edge("b", "c", weight=5)
    graph.add_node("lone")
    renderer, (layer,) = read(graph)

    assert layer.schema["type"] == "network"
    assert layer.schema["data"] == [
        {"source": "a", "target": "b", "weight": 2},
        {"source": "b", "target": "c", "weight": 5},
        {"source": "lone", "target": "lone"},
    ]
    edges, nodes = renderer.edge_renderer.id, renderer.node_renderer.id
    assert layer.highlight == {
        "kind": "points",
        "points": [[edges, 0], [edges, 1], [nodes, 3]],
    }


def test_an_undirected_graph_with_no_edges_is_lone_nodes():
    _, (layer,) = read(nx.empty_graph(2))

    assert layer.schema["type"] == "directed_graph"
    assert [node["id"] for node in layer.schema["data"]] == ["0", "1"]


def test_a_graph_renderer_built_by_hand_is_still_skipped():
    from bokeh.models import GraphRenderer

    p = figure()
    p.renderers.append(GraphRenderer())
    with pytest.warns(UserWarning, match="GraphRenderer"):
        assert PlotReader(p).layers() == []


def test_nodes_that_print_alike_are_told_apart():
    _, (layer,) = read(nx.DiGraph([(1, "1")]))

    assert [node["id"] for node in layer.schema["data"]] == ["1 (1)", "1 ('1')"]
