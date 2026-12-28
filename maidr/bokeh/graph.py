"""Read a Bokeh graph drawn from a networkx graph as the graph it is.

``bokeh.plotting.from_networkx`` turns a networkx graph into a
``GraphRenderer``: a node renderer whose source lists each node (``index``)
and its attributes, and an edge renderer whose source lists each edge as
``start`` and ``end``. The renderer keeps no trace of whether the graph was
directed -- an undirected edge is listed one way round like any other -- so
the patch below records which graph each renderer ``from_networkx`` made was
made from, and only those are read: one built by hand could be either, and
read as directed would announce a direction no edge may have.

A directed graph is the ``directed_graph`` layer a networkx drawing on
matplotlib is, one node per row of the node renderer's source, in source
order, and an undirected one the ``network`` layer, one link per row of the
edge renderer's. Bokeh draws to a canvas, so the highlight answers maidr.js's
``onNavigate``, which reports what is being read as indices into the layer's
``data`` (``pointIndices``). For a directed graph that is the node, and the
page rings it where the graph's layout draws it -- or, when the layout does
not say where every node is, selects its row. For a network it is the links of
the node, whose rows are selected.
"""

from __future__ import annotations

import math
import weakref
from typing import Any

import wrapt

from maidr.util.node_link import (
    WEIGHT,
    GraphEdge,
    GraphNode,
    directed_nodes,
    has_link,
    network_links,
    number,
    plain_attributes,
)

#: Whether the graph each ``GraphRenderer`` of ``from_networkx`` was made from
#: is directed. Weak, so a renderer the caller drops is not kept alive by maidr.
_DIRECTED: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def is_directed(renderer: Any) -> bool | None:
    """
    Whether the networkx graph ``renderer`` was made from is directed.

    None for a renderer ``from_networkx`` did not make.
    """
    try:
        return _DIRECTED.get(renderer)
    except TypeError:
        return None


def read_graph(renderer: Any) -> tuple[list[dict], list[dict], list[list]] | None:
    """
    The data of a graph renderer's layer and what draws each entry of it.

    Parameters
    ----------
    renderer : bokeh.models.GraphRenderer
        A renderer :func:`is_directed` knows.

    Returns
    -------
    tuple of (list of dict, list of dict, list of list) or None
        The nodes of a directed graph in source order, or the links of an
        undirected one, as :mod:`maidr.util.node_link` states them; what the
        links of an undirected one do not say of its nodes; and per entry of
        the data the ``[renderer id, source row]`` to select. None when the
        sources cannot be read as a graph.
    """
    nodes_source = getattr(renderer.node_renderer, "data_source", None)
    edges_source = getattr(renderer.edge_renderer, "data_source", None)
    if nodes_source is None or edges_source is None:
        return None
    index = list(nodes_source.data.get("index", []))
    if not index:
        return None
    directed = bool(is_directed(renderer))
    nodes = [
        GraphNode(key, attributes=plain_attributes(data))
        for key, data in zip(index, _rows(nodes_source.data, len(index), {"index"}))
    ]
    starts = list(edges_source.data.get("start", []))
    ends = list(edges_source.data.get("end", []))
    edges = [
        GraphEdge(start, end, directed=directed, weight=number(data.get(WEIGHT)))
        for start, end, data in zip(
            starts, ends, _rows(edges_source.data, len(starts), {"start", "end"})
        )
    ]
    # As on matplotlib, a graph with no edge is lone nodes, not a list of links.
    if directed or not has_link(nodes, edges):
        rows = [[renderer.node_renderer.id, row] for row in range(len(nodes))]
        return directed_nodes(nodes, edges), [], rows
    links, declared, drawn_by = network_links(nodes, edges)
    return links, declared, [[renderer.edge_renderer.id, row] for row in drawn_by]


def _rows(columns: Any, count: int, structure: set[str]) -> list[dict]:
    """The attributes of each row of a source, apart from the graph's structure."""
    attributes = {
        key: list(values)
        for key, values in columns.items()
        if key not in structure and len(values) == count
    }
    return [
        {key: values[row] for key, values in attributes.items()} for row in range(count)
    ]


def node_anchors(renderer: Any) -> list[list[float]] | None:
    """
    Where each node of a graph renderer is drawn, in source order.

    ``from_networkx`` places the nodes with a ``StaticLayoutProvider``, whose
    ``graph_layout`` maps each node of the ``index`` column to its ``(x, y)``
    in data units; BokehJS draws the node markers there.

    Parameters
    ----------
    renderer : bokeh.models.GraphRenderer
        A renderer :func:`read_graph` reads.

    Returns
    -------
    list of list of float or None
        ``[x, y]`` per row of the node renderer's source, or None when the
        layout is not a static one or leaves a node without a finite place.
    """
    layout = getattr(getattr(renderer, "layout_provider", None), "graph_layout", None)
    source = getattr(renderer.node_renderer, "data_source", None)
    if layout is None or source is None:
        return None
    anchors = []
    for node in source.data.get("index", []):
        place = layout.get(node)
        if place is None or len(place) != 2:
            return None
        try:
            x, y = float(place[0]), float(place[1])
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(x) and math.isfinite(y)):
            return None
        anchors.append([x, y])
    return anchors


def _record_directed(wrapped, instance, args, kwargs) -> Any:
    """Make the renderer, and remember whether its graph was directed."""
    renderer = wrapped(*args, **kwargs)
    graph = args[0] if args else kwargs.get("graph")
    graph_is_directed = getattr(graph, "is_directed", None)
    if callable(graph_is_directed):
        try:
            _DIRECTED[renderer] = bool(graph_is_directed())
        except TypeError:
            pass
    return renderer


@wrapt.when_imported("bokeh.plotting")
def _patch_from_networkx(module: Any) -> None:
    """
    Wrap ``from_networkx`` where Bokeh defines it and where it re-exports it.

    The two bindings are one function reached two ways; each call passes
    through exactly one of them.
    """
    graph_module = getattr(module, "graph", None)
    for owner in (graph_module, module):
        if owner is not None and hasattr(owner, "from_networkx"):
            wrapt.wrap_function_wrapper(owner, "from_networkx", _record_directed)
