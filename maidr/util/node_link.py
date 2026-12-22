"""The nodes and edges of a drawn graph, as the two graph traces read them.

A graph whose edges have a direction is a ``directed_graph``: one entry per
node, each naming the nodes feeding it. One whose edges have none is a
``network``: one entry per link, each naming its two ends. networkx graphs
drawn on matplotlib (:mod:`maidr.patch.network_graph`) and in Bokeh
(:mod:`maidr.bokeh.graph`) are both read through here, so a graph is said the
same way whichever library drew it.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from numbers import Integral, Real
from typing import Any

#: What a node of a graph is called in announcements.
NODE_LABEL = "Node"

#: The edge attribute networkx's own algorithms and layouts read as a weight.
WEIGHT = "weight"

#: The attribute that says what is written on a node's edge to itself.
SELF_LOOP = "Self-loop"


@dataclass
class GraphNode:
    """
    One drawn node.

    Parameters
    ----------
    key : Hashable
        The node itself, as the graph holds it.
    label : str
        What it is called; the node's own text by default.
    attributes : dict
        The data it carries that can be announced.
    """

    key: Hashable
    label: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass
class GraphEdge:
    """
    One drawn edge.

    Parameters
    ----------
    source, target : Hashable
        The nodes it joins. For an undirected edge, either way round.
    directed : bool
        Whether it runs from ``source`` to ``target``.
    label : str, optional
        The text drawn on it.
    weight : int or float, optional
        The weight the graph gives it.
    """

    source: Hashable
    target: Hashable
    directed: bool = False
    label: str | None = None
    weight: float | None = None


def number(value: Any) -> int | float | None:
    """A finite plain number, or None for anything else, a flag included."""
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    if isinstance(value, Integral):
        return int(value)
    return float(value) if math.isfinite(float(value)) else None


def plain_attributes(data: Any) -> dict[str, Any]:
    """
    The entries of a node's data that can be announced.

    Parameters
    ----------
    data : Any
        The node's attribute mapping.

    Returns
    -------
    dict
        Its strings, finite numbers and flags, as JSON carries them.
    """
    if not isinstance(data, Mapping):
        return {}
    plain: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, (bool, str)):
            plain[str(key)] = value
        elif (as_number := number(value)) is not None:
            plain[str(key)] = as_number
    return plain


def unique_names(keys: Sequence[Hashable], names: Sequence[str]) -> list[str]:
    """
    A name for each node that no other node has.

    ``network`` knows a node only by its name, and ``directed_graph`` by an id
    that is text, so two nodes with one name -- two labelled alike, or ``1``
    and ``"1"`` -- would be read as one.

    Parameters
    ----------
    keys : sequence of Hashable
        The nodes.
    names : sequence of str
        What each is called, in the same order.

    Returns
    -------
    list of str
        The names; one that several nodes share is followed by the node
        itself in parentheses, as Python writes it, and numbered if that is
        shared too.
    """
    counts = Counter(names)
    taken = {name for name, count in counts.items() if count == 1}
    unique = []
    for key, name in zip(keys, names):
        if counts[name] > 1:
            stem = name = f"{name} ({key!r})"
            nth = 2
            while name in taken:
                name = f"{stem} {nth}"
                nth += 1
            taken.add(name)
        unique.append(name)
    return unique


def varying_weights(edges: Sequence[GraphEdge]) -> bool:
    """
    Whether the graph's weights tell its edges apart.

    ``networkx.from_numpy_array`` and others weigh every edge of an unweighted
    graph ``1``, and a weight all edges share says nothing about any of them.
    """
    return len({edge.weight for edge in edges}) > 1


def directed_nodes(
    nodes: Sequence[GraphNode], edges: Sequence[GraphEdge]
) -> list[dict]:
    """
    The ``directed_graph`` layer's data: one entry per node, in given order.

    Parameters
    ----------
    nodes : sequence of GraphNode
        The drawn nodes.
    edges : sequence of GraphEdge
        The drawn edges; one with an end that is not among ``nodes`` is left
        out. An undirected edge drawn among directed ones is declared from
        both its ends and marked as one line.

    Returns
    -------
    list of dict
        ``{"id", "label", "inputs"}`` per node, with ``"inputLabels"``,
        ``"inputEdges"`` and ``"attributes"`` where there are any. A node's
        edge to itself, which the trace does not follow, is an attribute.
    """
    keys = [node.key for node in nodes]
    ids = dict(zip(keys, unique_names(keys, [str(key) for key in keys])))
    weighted = varying_weights(edges)
    # Per node, each edge arriving there once: (source, label, line).
    arriving: dict[Hashable, dict[tuple, None]] = {key: {} for key in keys}
    loops: dict[Hashable, list[str]] = {}
    for at, edge in enumerate(edges):
        if edge.source not in ids or edge.target not in ids:
            continue
        label = edge.label
        if label is None and weighted and edge.weight is not None:
            label = f"{WEIGHT} {_spelled(edge.weight)}"
        if edge.source == edge.target:
            loops.setdefault(edge.source, []).append(label or "")
            continue
        line = None if edge.directed else f"line-{at}"
        arriving[edge.target][ids[edge.source], label, line] = None
        if not edge.directed:
            arriving[edge.source][ids[edge.target], label, line] = None

    declared = []
    for node in nodes:
        inputs = list(arriving[node.key])
        entry: dict = {
            "id": ids[node.key],
            "label": node.label or ids[node.key],
            "inputs": [source for source, _, _ in inputs],
        }
        if any(label is not None for _, label, _ in inputs):
            entry["inputLabels"] = [label for _, label, _ in inputs]
        if any(line is not None for _, _, line in inputs):
            entry["inputEdges"] = [line for _, _, line in inputs]
        attributes = dict(node.attributes)
        if node.key in loops:
            said = "; ".join(dict.fromkeys(filter(None, loops[node.key])))
            attributes[SELF_LOOP] = said or True
        if attributes:
            entry["attributes"] = attributes
        declared.append(entry)
    return declared


def has_link(nodes: Sequence[GraphNode], edges: Sequence[GraphEdge]) -> bool:
    """
    Whether any edge has both its ends among ``nodes``.

    A ``network`` is a list of links, so a drawing without one is read as a
    ``directed_graph`` of lone nodes.
    """
    keys = {node.key for node in nodes}
    return any(edge.source in keys and edge.target in keys for edge in edges)


def network_links(
    nodes: Sequence[GraphNode], edges: Sequence[GraphEdge]
) -> tuple[list[dict], list[dict], list[int]]:
    """
    The ``network`` layer's data, its nodes, and which edge draws each link.

    Parameters
    ----------
    nodes : sequence of GraphNode
        The drawn nodes.
    edges : sequence of GraphEdge
        The drawn edges; one with an end that is not among ``nodes`` is left
        out.

    Returns
    -------
    links : list of dict
        ``{"source", "target"}`` per link, by the names of the nodes, with
        ``"weight"`` where the edges are weighed: by the numbers drawn on
        them when every label is one, or else by the graph's own weights. A
        label that is not a number is the link's ``"label"``.
    declared : list of dict
        What the links do not say: ``{"name"}`` per node with no link, and
        per node with data of its own, its ``"attributes"``. The label of a
        node's edge to itself, which the trace does not read, is one of them.
    drawn_by : list of int
        Per link, its place in ``edges``.
    """
    keys = [node.key for node in nodes]
    names = dict(zip(keys, unique_names(keys, [n.label or str(n.key) for n in nodes])))
    weights = label_numbers(edges)
    labelled = weights is None
    if weights is None:
        weighted = varying_weights(edges)
        weights = [edge.weight if weighted else None for edge in edges]

    links: list[dict] = []
    drawn_by: list[int] = []
    linked = set()
    loops: dict[Hashable, list[str]] = {}
    for at, (edge, weight) in enumerate(zip(edges, weights)):
        if edge.source not in names or edge.target not in names:
            continue
        link: dict = {"source": names[edge.source], "target": names[edge.target]}
        if weight is not None:
            link["weight"] = weight
        if edge.label is not None and edge.source == edge.target:
            loops.setdefault(edge.source, []).append(edge.label)
        elif edge.label is not None and labelled:
            link["label"] = edge.label
        links.append(link)
        drawn_by.append(at)
        linked.update((edge.source, edge.target))

    declared = []
    for node in nodes:
        attributes = dict(node.attributes)
        if node.key in loops:
            attributes[SELF_LOOP] = "; ".join(dict.fromkeys(loops[node.key]))
        if attributes:
            declared.append({"name": names[node.key], "attributes": attributes})
        elif node.key not in linked:
            declared.append({"name": names[node.key]})
    return links, declared, drawn_by


def label_numbers(edges: Sequence[GraphEdge]) -> list[float | None] | None:
    """
    The numbers drawn on the edges, when numbers are all that is.

    Returns
    -------
    list of float or None
        A number per edge, None for an edge with no label; or None when no
        edge has a label or some label is not a number.
    """
    if all(edge.label is None for edge in edges):
        return None
    numbers: list[float | None] = []
    for edge in edges:
        if edge.label is None:
            numbers.append(None)
            continue
        try:
            value = number(float(edge.label))
        except ValueError:
            return None
        if value is None:
            return None
        numbers.append(int(value) if float(value).is_integer() else value)
    return numbers


def _spelled(value: float) -> str:
    """A number as it is said in an edge's label."""
    return str(value) if isinstance(value, int) else f"{value:.6g}"
