"""The layer of a graph networkx draws, whichever of its functions draw it.

A networkx drawing is often several calls on one axes: the nodes of one
colour, then of another, the strong edges and then the weak ones, the labels
and the labels of the edges. The layer is built up as they are drawn and read
when the figure is rendered, so it says what the finished drawing shows.
"""

from __future__ import annotations

import uuid
from collections.abc import Hashable, Iterable, Mapping
from typing import Any

from matplotlib.artist import Artist
from matplotlib.axes import Axes

from maidr.core.enum import MaidrKey, PlotType
from maidr.core.plot.maidr_plot import MaidrPlot
from maidr.util.caller_warning import warn_at_caller
from maidr.util.node_link import (
    NODE_LABEL,
    WEIGHT,
    GraphEdge,
    GraphNode,
    directed_nodes,
    label_numbers,
    network_links,
    number,
    plain_attributes,
)

#: One edge of a graph: its ends -- a pair for a directed edge, a set for an
#: undirected one, which is the same edge either way round -- and its key in
#: a multigraph.
EdgeId = tuple[Hashable, Hashable]


class NetworkxPlot(MaidrPlot):
    """
    A graph, as the networkx calls on one axes have drawn it so far.

    It is a ``directed_graph`` when an edge drawn has a direction, and a
    ``network`` when none does. A drawing with no edges at all is a
    ``directed_graph`` of lone nodes, as maidr.js reads one, since a network
    is a list of links.

    Parameters
    ----------
    ax : Axes
        The axes the graph is drawn on.
    graph : networkx.Graph
        The graph the first call drew.
    """

    def __init__(self, ax: Axes, graph: Any) -> None:
        super().__init__(ax, PlotType.DIRECTED_GRAPH)
        self._graph = graph
        self._pos: dict[Hashable, tuple[float, float]] = {}
        self._nodes: dict[Hashable, GraphNode] = {}
        self._node_selectors: dict[Hashable, str] = {}
        self._edges: dict[EdgeId, GraphEdge] = {}
        self._edge_selectors: dict[EdgeId, str] = {}
        self._labels: dict[Hashable, list[str]] = {}
        self._edge_labels: dict[EdgeId, str] = {}

    @property
    def drawn(self) -> bool:
        """Whether there is anything to read yet: labels alone are nothing."""
        return bool(self._nodes or self._edges)

    def continues(self, graph: Any, pos: Mapping[Hashable, tuple]) -> bool:
        """
        Whether a call that draws ``graph`` at ``pos`` adds to this drawing.

        It does when every node the two share is in the same place, whatever
        graph object it was given -- a path is often drawn over a graph as a
        graph of its own. With no node in common, the graph has to be the same.
        """
        shared = [node for node in pos if node in self._pos]
        if not shared:
            return graph is self._graph
        return all(pos[node] == self._pos[node] for node in shared)

    def names_any_of(self, nodes: Iterable[Hashable]) -> bool:
        """Whether any of ``nodes`` is in this drawing."""
        return any(node in self._pos for node in nodes)

    def add_nodes(
        self,
        graph: Any,
        pos: Mapping[Hashable, tuple],
        selectors: Mapping[Hashable, str | None],
        *,
        group: str | None = None,
        ignored: frozenset = frozenset(),
    ) -> None:
        """
        Add drawn nodes; one already drawn is left as it was.

        Parameters
        ----------
        graph : networkx.Graph
            The graph the nodes are of.
        pos : mapping
            Where each node of the graph is drawn.
        selectors : mapping
            Each node drawn, in order, and what selects its marker.
        group : str, optional
            The legend entry the nodes were drawn under.
        ignored : frozenset
            Node attributes that only say how the node is drawn.
        """
        self._changed(pos)
        for node, selector in selectors.items():
            if node in self._nodes:
                continue
            data = graph.nodes[node] if node in graph else {}
            attributes = plain_attributes(
                {key: value for key, value in data.items() if key not in ignored}
            )
            if group:
                attributes.setdefault("Group", group)
            self._nodes[node] = GraphNode(node, attributes=attributes)
            if selector is not None:
                self._node_selectors[node] = selector

    def add_edges(
        self,
        graph: Any,
        pos: Mapping[Hashable, tuple],
        selectors: Mapping[EdgeId, tuple[Hashable, Hashable, Mapping, str | None]],
    ) -> None:
        """
        Add drawn edges; one already drawn is left as it was.

        Parameters
        ----------
        graph : networkx.Graph
            The graph the edges are of.
        pos : mapping
            Where each node of the graph is drawn.
        selectors : mapping
            Each edge drawn, in order: its ends, its data and what selects
            its line.
        """
        self._changed(pos)
        for edge, (source, target, data, selector) in selectors.items():
            if edge in self._edges:
                continue
            self._edges[edge] = GraphEdge(
                source,
                target,
                directed=graph.is_directed(),
                weight=number(data.get(WEIGHT)),
            )
            if selector is not None:
                self._edge_selectors[edge] = selector
        directed = any(edge.directed for edge in self._edges.values())
        if self._edges and not directed:
            self.type = PlotType.NETWORK
        else:
            self.type = PlotType.DIRECTED_GRAPH

    def add_labels(self, labels: Mapping[Hashable, Any]) -> None:
        """
        Add the text drawn on nodes.

        A second text on a node, such as its score drawn beside its name, is
        said after the first.
        """
        self._changed({})
        for node, label in labels.items():
            text = str(label).strip()
            said = self._labels.setdefault(node, [])
            if text and text not in said:
                said.append(text)

    def add_edge_labels(self, labels: Mapping[EdgeId, str]) -> None:
        """Add the text drawn on edges."""
        self._changed({})
        self._edge_labels.update(
            {edge: text.strip() for edge, text in labels.items() if text.strip()}
        )

    def _changed(self, pos: Mapping[Hashable, tuple]) -> None:
        """Take in where a call drew the nodes, and drop the schema read so far."""
        for node, place in pos.items():
            self._pos.setdefault(node, place)
        self._schema = {}

    def _read(self) -> tuple[list[GraphNode], list[GraphEdge]]:
        """
        The nodes and edges with their labels.

        A drawing of edges alone has no markers, and its nodes are the ends of
        its edges.
        """
        nodes = self._nodes or {
            node: GraphNode(node, attributes=plain_attributes(self._data_of(node)))
            for edge in self._edges.values()
            for node in (edge.source, edge.target)
        }
        for key, node in nodes.items():
            name, *more = self._labels.get(key) or [""]
            node.label = f"{name} ({', '.join(more)})" if more else name
        for edge_id, edge in self._edges.items():
            edge.label = self._edge_labels.get(edge_id)
        return list(nodes.values()), list(self._edges.values())

    def _data_of(self, node: Hashable) -> Mapping:
        return self._graph.nodes[node] if node in self._graph else {}

    def _extract_axes_data(self) -> dict:
        """What a node is called; maidr.js names a degree and a weight itself."""
        return {MaidrKey.X: self._axis_config(label=NODE_LABEL)}

    def _extract_plot_data(self) -> list[dict]:
        """The nodes or the links; see :mod:`maidr.util.node_link`."""
        nodes, edges = self._read()
        if self.type is PlotType.DIRECTED_GRAPH:
            selectors = [self._node_selectors.get(node.key) for node in nodes]
            data = directed_nodes(nodes, edges)
        else:
            if (
                any(edge.label is not None for edge in edges)
                and label_numbers(edges) is None
            ):
                warn_at_caller(
                    "maidr does not read the text drawn on the edges of an "
                    "undirected graph; the edges are read without it."
                )
            data, drawn_by = network_links(nodes, edges)
            edge_ids = list(self._edges)
            selectors = [
                self._edge_selectors.get(edge_ids[at])
                if kind == "edge"
                else self._node_selectors.get(nodes[at].key)
                for kind, at in drawn_by
            ]
        # One element per entry or none at all: maidr.js pairs them by place.
        self._support_highlighting = None not in selectors
        self._selectors = selectors
        return data

    def _get_selector(self) -> list[str]:  # type: ignore[override]
        """One selector per node or link, in the order the data lists them."""
        return list(self._selectors)


def named(artist: Artist) -> str:
    """The id an artist is written into the SVG with, given one if it has none."""
    if artist.get_gid() is None:
        artist.set_gid(f"maidr-{uuid.uuid4()}")
    return str(artist.get_gid())
