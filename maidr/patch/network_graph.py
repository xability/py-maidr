"""A networkx drawing reads as the graph, not as its node positions.

networkx draws a graph on matplotlib: every node as a point of an
``ax.scatter`` collection, every edge as a line of a collection or an arrow
patch, every label as text. Left alone, the ``Axes.scatter`` patch registers a
*point* layer of the nodes' layout coordinates -- numbers the layout algorithm
chose, which say nothing about the graph -- and the edges, the whole content
of a graph, are not read at all.

Every networkx call that draws on matplotlib comes down to five functions,
which are what is wrapped here: ``draw_networkx_nodes``,
``draw_networkx_edges``, ``draw_networkx_labels`` and
``draw_networkx_edge_labels``, which ``draw``, ``draw_networkx`` and the
layout variants (``draw_circular``, ``draw_spring``, ...) call and which are
as often called one by one, and ``display``, which draws for itself. What they
draw on one axes is gathered in a :class:`NetworkxPlot`: a ``directed_graph``
for a graph whose edges have a direction, a ``network`` for one whose edges
have none.
"""

from __future__ import annotations

import inspect
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Hashable, Iterable, Mapping
from typing import Any

import numpy as np
import wrapt
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection, PathCollection
from matplotlib.patches import FancyArrowPatch

from maidr.core.context_manager import ContextManager
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.networkx_graph import EdgeId, NetworkxPlot, named
from maidr.patch.common import _draw_quietly

#: Where an axes keeps the graphs drawn on it. Clearing the axes drops it, in
#: :func:`maidr.patch.lineplot.forget_axes_state`.
DRAWINGS = "_maidr_networkx_drawings"

#: The node attributes ``networkx.display`` reads for how a node looks.
_DISPLAY_ATTRIBUTES = frozenset(
    {
        "pos",
        "visible",
        "color",
        "size",
        "label",
        "shape",
        "alpha",
        "border_width",
        "border_color",
    }
)

Place = tuple[float, ...]


def draw_nodes(wrapped, instance, args, kwargs) -> Any:
    """Draw ``draw_networkx_nodes`` and add its nodes to the graph drawn."""
    call = _bound(wrapped, args, kwargs)
    if call is None:
        return wrapped(*args, **kwargs)
    ax, before = _axes_of(call.get("ax"))
    result = _drawn_internally(wrapped, call)

    graph, pos = call["G"], _places(call["pos"])
    nodes = call.get("nodelist")
    nodes = list(graph) if nodes is None else list(nodes)
    if nodes:
        label = call.get("label")
        drawing = _drawing_for(ax, graph, pos)
        drawing.add_nodes(
            graph,
            pos,
            _node_selectors(ax, before, nodes, pos),
            group=label if isinstance(label, str) else None,
        )
        _register(drawing)
    return result


def draw_edges(wrapped, instance, args, kwargs) -> Any:
    """Draw ``draw_networkx_edges`` and add its edges to the graph drawn."""
    call = _bound(wrapped, args, kwargs)
    if call is None:
        return wrapped(*args, **kwargs)
    ax, before = _axes_of(call.get("ax"))
    result = _drawn_internally(wrapped, call)

    graph, pos = call["G"], _places(call["pos"])
    edges = call.get("edgelist")
    edges = list(graph.edges) if edges is None else [tuple(edge) for edge in edges]
    if edges:
        drawing = _drawing_for(ax, graph, pos)
        drawing.add_edges(graph, pos, _edge_selectors(ax, before, graph, edges, pos))
        _register(drawing)
    return result


def draw_labels(wrapped, instance, args, kwargs) -> Any:
    """Draw ``draw_networkx_labels`` and name the graph's nodes by them."""
    call = _bound(wrapped, args, kwargs)
    if call is None:
        return wrapped(*args, **kwargs)
    ax, _ = _axes_of(call.get("ax"))
    result = _drawn_internally(wrapped, call)

    labels = call.get("labels")
    if labels is None:
        labels = {node: node for node in call["G"]}
    # Labels are often drawn beside the nodes, at positions of their own, so
    # they go by the nodes they name rather than by where they are.
    _named_drawing(ax, call["G"], labels).add_labels(labels)
    return result


def draw_edge_labels(wrapped, instance, args, kwargs) -> Any:
    """Draw ``draw_networkx_edge_labels`` and label the graph's edges by them."""
    call = _bound(wrapped, args, kwargs)
    if call is None:
        return wrapped(*args, **kwargs)
    ax, _ = _axes_of(call.get("ax"))
    result = _drawn_internally(wrapped, call)

    graph, labels = call["G"], call.get("edge_labels")
    if labels is None:
        keys = {"keys": True} if graph.is_multigraph() else {}
        labels = {tuple(e): data for *e, data in graph.edges(data=True, **keys)}
    if labels:
        ends = [node for edge in labels for node in edge[:2]]
        texts = {
            edge: _text_of(label)
            for (edge, *_), label in zip(
                _identified(graph, list(labels)), labels.values()
            )
        }
        _named_drawing(ax, graph, ends).add_edge_labels(texts)
    return result


def display(wrapped, instance, args, kwargs) -> Any:
    """Draw ``networkx.display`` and read the graph it drew."""
    graph = args[0] if args else kwargs.get("G")
    if ContextManager.is_internal_context() or not _is_graph(graph):
        return wrapped(*args, **kwargs)
    canvas = args[1] if len(args) > 1 else kwargs.get("canvas")
    ax, before = _axes_of(canvas)

    # `display` lays the graph out itself when it is given a function, or
    # nothing, and keeps no trace of where: the layout is watched instead.
    nodes = _visible(graph.nodes(data=True), kwargs.get("node_visible", "visible"))
    where = kwargs.get("node_pos", "pos")
    seen: dict = {}
    data = {node: graph.nodes[node] for node in nodes}
    if callable(where) or not any(where in graph.nodes[node] for node in graph):
        kwargs = {**kwargs, "node_pos": _watched(where, seen)}
    # Read before the call, which writes its defaults into labels that are dicts.
    labels = _display_labels(data.items(), kwargs.get("node_label", "label"))

    with ContextManager.set_internal_context():
        result = _draw_quietly(wrapped, args, kwargs)

    # Every node's, as an edge is drawn to a node that is itself hidden.
    pos = _places(seen or dict(graph.nodes(data=where)))
    drawing = _drawing_for(ax, graph, pos)
    looks = {
        value
        for key, value in kwargs.items()
        if key.startswith("node_") and isinstance(value, str)
    }
    if nodes:
        drawing.add_nodes(
            graph,
            pos,
            _node_selectors(ax, before, nodes, pos),
            ignored=_DISPLAY_ATTRIBUTES | looks,
        )
        drawing.add_labels(labels)

    keyed = {"keys": True} if graph.is_multigraph() else {}
    edges = {tuple(edge): data for *edge, data in graph.edges(data=True, **keyed)}
    shown = _visible(edges.items(), kwargs.get("edge_visible", "visible"))
    if shown:
        # In the order `display` draws them, which is that of the subgraph.
        subgraph = graph.edge_subgraph(shown)
        shown = list(subgraph.edges(**keyed))
        drawing.add_edges(graph, pos, _edge_selectors(ax, before, graph, shown, pos))
        texts = _display_labels(
            ((edge, subgraph.edges[edge]) for edge in shown),
            kwargs.get("edge_label", "label"),
            edges=True,
        )
        identified = _identified(graph, list(texts))
        drawing.add_edge_labels(
            {edge: text for (edge, *_), text in zip(identified, texts.values())}
        )
    if drawing.drawn:
        _register(drawing)
    return result


def _is_graph(graph: Any) -> bool:
    """Whether ``graph`` is a networkx graph, or answers as one."""
    return callable(getattr(graph, "is_directed", None)) and hasattr(graph, "nodes")


def _bound(wrapped: Callable, args: tuple, kwargs: dict) -> dict | None:
    """
    A primitive's arguments by name, or None when the call is not to be read.

    A list given as a generator is read once and handed on as a list: spent
    here, it would reach networkx empty.
    """
    if ContextManager.is_internal_context():
        return None
    try:
        call = dict(inspect.signature(wrapped).bind(*args, **kwargs).arguments)
    except TypeError:
        # A call networkx refuses; it says why better than this would.
        return None
    if not _is_graph(call["G"]):
        return None
    for name in ("nodelist", "edgelist"):
        if call.get(name) is not None and not hasattr(call[name], "__len__"):
            call[name] = list(call[name])
    return call


def _drawn_internally(wrapped: Callable, call: dict) -> Any:
    """Draw a primitive, its scatter not registered as a chart of its own."""
    with ContextManager.set_internal_context():
        return _draw_quietly(wrapped, (), call)


def _axes_of(ax: Any) -> tuple[Axes, set[int]]:
    """The axes a call draws on, and the ids of what is on it already."""
    if ax is None:
        import matplotlib.pyplot as plt

        ax = plt.gca()
    return ax, {id(artist) for artist in (*ax.collections, *ax.patches)}


def _places(pos: Mapping) -> dict[Hashable, Place]:
    """
    Where each node is, as plain numbers that compare equal when drawn alike.

    A node with no place is left out: networkx asks one only of what it draws.
    """
    places = {}
    for node, place in pos.items():
        try:
            places[node] = tuple(float(value) for value in place)
        except (TypeError, ValueError):
            continue
    return places


def _drawings_on(ax: Axes) -> list[NetworkxPlot]:
    """The graphs drawn on an axes so far, latest last."""
    if not hasattr(ax, DRAWINGS):
        setattr(ax, DRAWINGS, [])
    return getattr(ax, DRAWINGS)


def _drawing_for(ax: Axes, graph: Any, pos: Mapping[Hashable, Place]) -> NetworkxPlot:
    """The drawing a call at ``pos`` adds to, or a new one."""
    drawings = _drawings_on(ax)
    for drawing in reversed(drawings):
        if drawing.continues(graph, pos):
            return drawing
    drawings.append(NetworkxPlot(ax, graph))
    return drawings[-1]


def _named_drawing(ax: Axes, graph: Any, nodes: Iterable[Hashable]) -> NetworkxPlot:
    """The drawing whose nodes a call labels, or a new one for labels drawn first."""
    nodes = list(nodes)
    for drawing in reversed(_drawings_on(ax)):
        if drawing.names_any_of(nodes):
            return drawing
    return _drawing_for(ax, graph, {})


def _register(drawing: NetworkxPlot) -> None:
    """Make a drawing a layer of its figure, unless it is one."""
    figure = drawing.ax.get_figure()
    maidr = FigureManager.figs.get(figure)
    if maidr is None or not any(plot is drawing for plot in maidr.plots):
        FigureManager.add_plot(drawing)


def _node_selectors(
    ax: Axes, before: set[int], nodes: list, pos: Mapping[Hashable, Place]
) -> dict[Hashable, str | None]:
    """
    What selects the marker of each node a call drew.

    A call draws one collection per marker shape, each holding the nodes of
    that shape, so a marker is matched to its node by where it is.
    """
    selectors: dict[Hashable, str | None] = dict.fromkeys(nodes)
    waiting: dict[Place, deque] = defaultdict(deque)
    for node in selectors:
        waiting[pos[node]].append(node)
    for collection in ax.collections:
        if id(collection) in before or not isinstance(collection, PathCollection):
            continue
        for index, place in enumerate(np.asarray(collection.get_offsets())):
            here = waiting.get(tuple(float(value) for value in place))
            if here:
                selectors[here.popleft()] = _node_selector(named(collection), index)
    return selectors


def _edge_selectors(
    ax: Axes,
    before: set[int],
    graph: Any,
    edges: list[tuple],
    pos: Mapping[Hashable, Place],
) -> dict[EdgeId, tuple[Hashable, Hashable, Mapping, str | None]]:
    """
    Each edge a call drew: its ends, its data and what selects its line.

    An edge is a line of one collection, or an arrow of its own. The lines are
    matched by where they run; the edges no line is left for were drawn as
    arrows, in the order they were given.
    """
    selectors: list[str | None] = [None] * len(edges)
    waiting: dict[tuple[Place, Place], deque] = defaultdict(deque)
    for at, edge in enumerate(edges):
        waiting[pos[edge[0]], pos[edge[1]]].append(at)
    arrows = [
        patch
        for patch in ax.patches
        if id(patch) not in before and isinstance(patch, FancyArrowPatch)
    ]
    for collection in ax.collections:
        if id(collection) in before or not isinstance(collection, LineCollection):
            continue
        for index, segment in enumerate(collection.get_segments()):
            start, *_, end = (tuple(float(v) for v in point) for point in segment)
            here = waiting.get((start, end))
            if here:
                selectors[here.popleft()] = _line_selector(named(collection), index)
    bare = [at for at, selector in enumerate(selectors) if selector is None]
    if len(bare) == len(arrows):
        for at, arrow in zip(bare, arrows):
            # An arrow is its shaft and then its head.
            selectors[at] = f"g[id='{named(arrow)}'] > path:nth-of-type(1)"

    found: dict = {}
    for identified, selector in zip(_identified(graph, edges), selectors):
        found.setdefault(identified[0], (*identified[1:], selector))
    return found


def _identified(
    graph: Any, edges: list[tuple]
) -> list[tuple[EdgeId, Hashable, Hashable, Mapping]]:
    """
    Each edge as :data:`EdgeId`, with its ends and its data.

    An edge of a multigraph named without its key is the first of the edges
    between its ends that no earlier entry was.
    """
    directed, multigraph = graph.is_directed(), graph.is_multigraph()
    unkeyed: Counter = Counter()
    identified = []
    for edge in edges:
        source, target = edge[:2]
        ends = (source, target) if directed else frozenset((source, target))
        data = graph.get_edge_data(source, target) or {}
        key = None
        if multigraph:
            if len(edge) > 2 and isinstance(edge[2], Hashable) and edge[2] in data:
                key = edge[2]
            else:
                nth = unkeyed[ends]
                unkeyed[ends] += 1
                key = list(data)[nth] if nth < len(data) else ("unkeyed", nth)
            data = data.get(key, {})
        identified.append(((ends, key), source, target, data))
    return identified


def _text_of(label: Any) -> str:
    """
    An edge's label as it is said.

    Given no labels, networkx writes each edge's whole data on it as Python
    prints a dictionary; the braces and quotes are not said.
    """
    if isinstance(label, Mapping):
        return ", ".join(f"{key} {value}" for key, value in label.items())
    return str(label)


def _visible(items: Iterable[tuple], visible: Any) -> list:
    """The nodes or edges ``display`` draws, by its ``*_visible`` argument."""
    if isinstance(visible, bool):
        return [item for item, _ in items] if visible else []
    return [item for item, data in items if data.get(visible, True)]


def _watched(layout: Any, seen: dict) -> Callable:
    """A layout for ``display`` that leaves where it put each node in ``seen``."""
    if not callable(layout):
        import networkx

        layout = networkx.spring_layout

    def lay_out(graph: Any) -> Any:
        pos = layout(graph)
        seen.update(pos)
        return pos

    return lay_out


def _display_labels(
    items: Iterable[tuple], attribute: Any, *, edges: bool = False
) -> dict:
    """
    The text ``display`` writes on each node, or on each edge that has any.

    ``attribute`` names the attribute holding the label, which may itself be a
    dictionary with the text under ``"label"``; a dictionary in its place is
    how every label looks, and None or False is no labels.
    """
    if attribute is None or attribute is False:
        return {}
    if isinstance(attribute, dict):
        # A node is then written as itself; an edge still as its label.
        attribute = "label" if edges else None
    texts = {}
    for item, data in items:
        label = data.get(attribute)
        if isinstance(label, dict):
            label = label.get("label")
        if label is None and not edges:
            label = item
        if label is not None and label is not False:
            texts[item] = str(label)
    return texts


def _node_selector(gid: str, index: int) -> str:
    """
    The selector of one node, whichever form matplotlib wrote the collection in.

    A collection of identical markers is one ``<g>`` holding a ``<use>`` per
    point; one colored point by point (``node_color`` a list) is a ``<g>``
    per point holding one ``<use>``; one whose marker varies per point is an
    inline ``<path>`` per point. ``nth-of-type`` counts only elements of the
    same kind, so the marker written into a ``<defs>`` sibling shifts none of
    them -- the reasoning ``ScatterPlot._get_selector`` gives. The three are
    joined, since only one occurs in a given drawing.
    """
    n = index + 1
    root = f"g[id='{gid}']"
    return (
        f"{root} > g:only-of-type > use:nth-of-type({n}), "
        f"{root} > g:nth-of-type({n}) > use:only-child, "
        f"{root} > path:nth-of-type({n})"
    )


def _line_selector(gid: str, index: int) -> str:
    """The selector of one line of a collection, which writes a path for each."""
    return f"g[id='{gid}'] > path:nth-of-type({index + 1})"


#: The networkx functions wrapped, and what reads each.
_WRAPPERS = {
    "draw_networkx_nodes": draw_nodes,
    "draw_networkx_edges": draw_edges,
    "draw_networkx_labels": draw_labels,
    "draw_networkx_edge_labels": draw_edge_labels,
    "display": display,
}


@wrapt.when_imported("networkx")
def _patch_networkx(module: Any) -> None:
    """
    Wrap networkx's drawing functions once networkx is imported.

    In the drawing module itself, where ``networkx.draw`` and the others look
    them up, and in the two packages that re-export them, which a caller
    reaches. Each call passes through exactly one.
    """
    drawing = getattr(module, "drawing", None)
    for owner in (getattr(drawing, "nx_pylab", None), drawing, module):
        for name, wrapper in _WRAPPERS.items():
            # `display` came with networkx 3.5.
            if owner is not None and hasattr(owner, name):
                wrapt.wrap_function_wrapper(owner, name, wrapper)
