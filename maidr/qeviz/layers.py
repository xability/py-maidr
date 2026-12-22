"""Read a qeviz plot into MAIDR layers.

A qeviz plot is two things: a *model* -- the codes and where they sit, each
unit's connection weights and position, the group means -- and a
``<qe-graph>`` element that says which of them are drawn. qeviz's own
JavaScript puts the two together in the browser; :class:`QevizReader` does the
same here, by the renderer's rules, so what is read is what is drawn:

* each ``<qe-edges>`` is a network: a group's mean weights, one unit's, the
  difference of two groups', or weights the caller gave. An undirected one is
  a ``network`` layer; an ordered one (ONA), whose connections run each way
  with a weight of their own, a ``directed_graph``;
* ``<qe-nodes>`` is where the codes sit, a scatter;
* ``<qe-means>`` is the group means with their intervals, a scatter;
* ``<qe-points>`` is the units, or a set of them, a scatter;
* ``<qe-trajectories>`` is a line per unit, through its states in order.

The layers, their order and their names are those ``maidr::maidr_ena()`` gives
the same plots in R. Every number is the model's own: qeviz stretches the
units and means to the extent of the codes when it draws them, which is how
they look and not where they are.

Beside each layer goes what the page needs to highlight it: for each of the
layer's items, the marks to hand qeviz's ``setHighlight``.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from lxml import html as lxml_html

from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.enum.plot_type import PlotType

#: qeviz draws no connection lighter than this.
_NO_WEIGHT = 1e-6

#: The columns qeviz takes a trajectory's time from, first match first.
_TIME_COLUMNS = ("time", "ActivityNumber", "RowID")

_WEIGHT = "Connection weight"


@dataclass
class QevizLayer:
    """
    One layer of the plot.

    Attributes
    ----------
    schema : dict
        The MAIDR layer, without its id.
    highlight : list
        What to highlight for each item of the layer's data, in order:
        ``{"edges": [[source, target]], "nodes": [mark id]}`` for a network
        or a scatter. For trajectories, the unit each line is drawn for.
    """

    schema: dict
    highlight: list


@dataclass
class _Network:
    """One drawn network: its signed weights, and what they are of."""

    name: str
    label: str
    #: ``(source, target, weight)``, strongest first.
    links: list[tuple[str, str, float]]


class QevizReader:
    """
    Read the layers of one plot.

    Parameters
    ----------
    model : dict
        The plot's ``ModelData``.
    markup : str
        The plot's ``<qe-graph>`` element.
    """

    def __init__(self, model: dict, markup: str) -> None:
        self._model = model
        self._graph = lxml_html.fragment_fromstring(markup)
        nodes = self._rows("nodes")
        self._node_id = model.get("node_id_col") or _text_column(nodes) or "id"
        self._codes = [str(row[self._node_id]) for row in nodes]
        self._known = set(self._codes)
        self._nodes = dict(zip(self._codes, nodes))
        self._names = self._code_names()
        points = self._rows("points")
        self._unit_id = model.get("id_col") or _text_column(points) or "id"
        self._group = model.get("group_col") or _text_column(points, self._unit_id)
        self._directed = bool(model.get("directed"))
        self._dims = self._dimensions(nodes)
        self._networks = self._read_networks()

    @property
    def title(self) -> str | None:
        """The title drawn above the plot, or None."""
        return self._graph.get("plot-title") or None

    @property
    def fills_width(self) -> bool:
        """Whether the plot is a share of its container's width."""
        return "%" in (self._graph.get("width") or "")

    @property
    def height(self) -> str | None:
        """The plot's height in CSS units, or None for a share of another's."""
        height = self._graph.get("height") or ""
        return height if height and "%" not in height else None

    def layers(self) -> list[QevizLayer]:
        """
        Every layer of the plot.

        Returns
        -------
        list of QevizLayer
            The networks, then the codes, the means, the units and the
            trajectories, each only when it is drawn.
        """
        layers = [
            self._ordered_network(network) if self._directed else self._network(network)
            for network in self._networks
        ]
        for layer in (
            self._code_layer(),
            self._mean_layer(),
            self._unit_layer(),
            self._trajectory_layer(),
        ):
            if layer is not None:
                layers.append(layer)
        return layers

    # ------------------------------------------------------------------ #
    #  The model                                                           #
    # ------------------------------------------------------------------ #

    def _rows(self, frame: str) -> list[dict]:
        """The rows of one of the model's frames; none when it has no such."""
        return list((self._model.get(frame) or {}).get("data") or [])

    def _dimensions(self, nodes: list[dict]) -> list[str]:
        """
        The columns holding positions: x, y and, in a 2.5D plot, depth.

        A third dimension the plot does not draw is left out, as it is a
        number no one looking at the plot can see.
        """
        model = self._model
        dims = [model.get("x_col"), model.get("y_col")]
        if not all(dims) and nodes:
            numeric = [k for k, v in nodes[0].items() if _number(v) is not None]
            dims = [
                given or found for given, found in zip(dims, [*numeric, None, None])
            ]
        if self._graph.get("projection") == "2.5d" and model.get("z_col"):
            dims.append(model["z_col"])
        return [str(dim) for dim in dims if dim]

    def _shown(self, tag: str) -> list[Any]:
        """The graph's child elements of one kind."""
        return list(self._graph.iterfind(tag))

    def _code_names(self) -> dict[str, str]:
        """
        What the plot calls each code: its label, or else its id.

        A network joins its codes by these names, so a label two codes share
        would make one code of them; those keep their ids.
        """
        names = {
            code: str(row["label"])
            if row.get("label") not in (None, "", "NA")
            else code
            for code, row in self._nodes.items()
        }
        shared = Counter(names.values())
        return {
            code: name if shared[name] == 1 else code for code, name in names.items()
        }

    def _position(self, row: dict) -> dict | None:
        """A row's place as a scatter point, or None when it has none."""
        values = [_number(row.get(dim)) for dim in self._dims]
        if len(values) < 2 or values[0] is None or values[1] is None:
            return None
        point = {MaidrKey.X.value: _tidy(values[0]), MaidrKey.Y.value: _tidy(values[1])}
        if len(values) > 2 and values[2] is not None:
            point[MaidrKey.Z.value] = _tidy(values[2])
        return point

    def _axes(self, z: str | None = None) -> dict:
        """
        The axes of a layer whose points have a place in the space.

        Parameters
        ----------
        z : str, optional
            What the layer's third value is, when it is not depth.

        Returns
        -------
        dict
            The canonical ``axes`` payload.
        """
        shown = self._shown("qe-axes")
        labels = [
            (shown[0].get(key) if shown else None) or dim
            for key, dim in zip("xyz", self._dims)
        ]
        axes = {
            key.value: {MaidrKey.LABEL.value: label}
            for key, label in zip((MaidrKey.X, MaidrKey.Y, MaidrKey.Z), labels)
        }
        if z is not None:
            axes[MaidrKey.Z.value] = {MaidrKey.LABEL.value: z}
        return axes

    # ------------------------------------------------------------------ #
    #  Networks                                                            #
    # ------------------------------------------------------------------ #

    def _pair(self, column: str) -> tuple[str, str] | None:
        """
        The two codes an edge column joins, or None for any other column.

        The names are joined with a dot, and a code may hold dots itself, so
        the column is matched against the codes rather than split.
        """
        for code in self._codes:
            if column == f"{code}.{code}":
                return code, code
        for code in self._codes:
            other = column[len(code) + 1 :]
            if column.startswith(f"{code}.") and other in self._known:
                return code, other
        return None

    def _weights(self, rows: list[dict]) -> dict[str, float]:
        """The mean of each edge column over some rows of the edges frame."""
        if not rows:
            return {}
        columns = [key for key in rows[0] if self._pair(str(key))]
        return {
            column: sum(_number(row.get(column)) or 0.0 for row in rows) / len(rows)
            for column in columns
        }

    def _weights_of(self, name: str, unit: bool) -> dict[str, float]:
        """The weights of a group's mean network, or of one unit's."""
        rows = self._rows("edges")
        if unit:
            return self._weights([r for r in rows if str(r.get(self._unit_id)) == name])
        group_of = {
            str(row.get(self._unit_id)): str(row.get(self._group))
            for row in self._rows("points")
        }
        return self._weights(
            [
                row
                for row in rows
                if (
                    str(row[self._group])
                    if self._group in row
                    else group_of.get(str(row.get(self._unit_id)))
                )
                == name
            ]
        )

    def _read_networks(self) -> list[_Network]:
        """Every network the plot draws, in order."""
        elements = self._shown("qe-edges")
        networks = []
        for element in elements:
            explicit = element.get("network")
            primary = element.get("unit") or element.get("group")
            other = element.get("compare") or element.get("also")
            label = _WEIGHT
            if explicit is not None:
                rows = [r for r in self._rows("networks") if r.get("name") == explicit]
                weights = self._weights(rows[:1])
                name = element.get("name") or explicit
            elif primary:
                weights = self._weights_of(primary, unit=bool(element.get("unit")))
                name = primary
                if other:
                    minus = self._weights_of(other, unit=False)
                    weights = {
                        column: weights.get(column, 0.0) - minus.get(column, 0.0)
                        for column in {**weights, **minus}
                    }
                    name = f"{primary} minus {other}"
                    label = f"{_WEIGHT}, {name}"
                name = element.get("name") or name
            else:
                continue
            links = self._drawn(weights, element.get("threshold"))
            if links:
                networks.append(_Network(name, label, links))
        return networks

    def _drawn(
        self, weights: dict[str, float], threshold: str | None
    ) -> list[tuple[str, str, float]]:
        """
        The connections qeviz draws for some weights, strongest first.

        Parameters
        ----------
        weights : dict
            Weight per edge column.
        threshold : str, optional
            ``"min"`` or ``"min,max"``: a connection lighter than the first is
            not drawn. One heavier than the second is drawn at it, to keep it
            from crowding out the rest; it is read at its own weight.

        Returns
        -------
        list of tuple of (str, str, float)
            Source, target and signed weight.
        """
        bounds = [float(bound) for bound in (threshold or "").split(",") if bound]
        low = bounds[0] if bounds else 0.0
        links = []
        for column, weight in weights.items():
            pair = self._pair(column)
            if pair is not None and abs(weight) >= max(low, _NO_WEIGHT):
                links.append((*pair, weight))
        return sorted(links, key=lambda link: -abs(link[2]))

    def _network(self, network: _Network) -> QevizLayer:
        """
        An undirected network as a ``network`` layer.

        maidr.js reads each code with the total weight of its connections,
        and each connection with its own. A code's connection with itself
        joins no two codes, so the code's own point carries its weight; see
        :meth:`_code_layer`.
        """
        data = [
            {
                "source": self._names[source],
                "target": self._names[target],
                "weight": _tidy(weight),
            }
            for source, target, weight in network.links
        ]
        axes = {
            MaidrKey.X.value: {MaidrKey.LABEL.value: "Code"},
            MaidrKey.Z.value: {MaidrKey.LABEL.value: network.label},
        }
        return QevizLayer(
            _schema(PlotType.NETWORK, self._network_name(network), axes, data),
            [
                {"edges": [[source, target]], "nodes": []}
                for source, target, _ in network.links
            ],
        )

    def _ordered_network(self, network: _Network) -> QevizLayer:
        """
        An ordered network (ONA) as a ``directed_graph`` layer.

        Its connections run each way with a weight of their own, which is
        what the plot is drawn to show and what a ``network`` layer, whose
        links have no direction, would lose. Each weight is the label of the
        edge it is the weight of.
        """
        links = network.links
        nodes, highlight = [], []
        for code in self._codes:
            into = [link for link in links if link[1] == code != link[0]]
            out = [link for link in links if link[0] == code != link[1]]
            own = [link for link in links if link[0] == code == link[1]]
            if not (into or out or own):
                continue
            attributes = {
                f"{_WEIGHT} in": _total(into),
                f"{_WEIGHT} out": _total(out),
            }
            if own:
                attributes["Self-connection weight"] = _tidy(own[0][2])
            nodes.append(
                {
                    "id": code,
                    "label": self._names[code],
                    "inputs": [link[0] for link in into],
                    "inputLabels": [_spoken(link[2]) for link in into],
                    "attributes": attributes,
                }
            )
            highlight.append(
                {"edges": [[a, b] for a, b, _ in into + out], "nodes": [code]}
            )
        axes = {MaidrKey.X.value: {MaidrKey.LABEL.value: "Code"}}
        return QevizLayer(
            _schema(PlotType.DIRECTED_GRAPH, self._network_name(network), axes, nodes),
            highlight,
        )

    @staticmethod
    def _network_name(network: _Network) -> str:
        """The layer's name, which says whose network it is."""
        return f"Network: {network.name}"

    # ------------------------------------------------------------------ #
    #  Codes, means and units                                              #
    # ------------------------------------------------------------------ #

    def _code_layer(self) -> QevizLayer | None:
        """
        Where the codes sit, each with the total weight qeviz sizes it by.

        That total is every connection drawn at the code, its connection with
        itself once; in an ordered network, those that run to it. In 2.5D the
        third value is the code's depth instead.
        """
        shown = self._shown("qe-nodes")
        if not shown:
            return None
        totals: dict[str, float] = {}
        own: dict[str, float] = {}
        for network in self._networks:
            for source, target, weight in network.links:
                ends = {target} if self._directed else {source, target}
                for code in ends:
                    totals[code] = totals.get(code, 0.0) + abs(weight)
                if source == target:
                    own[source] = own.get(source, 0.0) + weight
        flat = len(self._dims) < 3
        hides = bool(self._networks) and shown[0].get("unconnected") == "hide"
        data, highlight = [], []
        for code, row in self._nodes.items():
            point = self._position(row)
            if point is None or (hides and code not in totals):
                continue
            label = self._names[code]
            if code in own:
                label += f"; self-connection weight {_spoken(own[code])}"
            if flat and self._networks:
                point[MaidrKey.Z.value] = _tidy(totals.get(code, 0.0))
            data.append({**point, MaidrKey.LABEL.value: label})
            highlight.append({"edges": [], "nodes": [code]})
        if not data:
            return None
        total = f"Total {_WEIGHT.lower()}" if flat and self._networks else None
        schema = _schema(PlotType.SCATTER, "Codes", self._axes(total), data)
        return QevizLayer(schema, highlight)

    def _mean_rows(self, element: Any) -> list[tuple[str, dict]]:
        """The groups whose means are drawn, each with its row."""
        key = self._model.get("group_col")
        rows = self._rows("groups")
        if rows:
            key = key or _text_column(rows) or next(iter(rows[0]))
            named = [(str(row.get(key)), row) for row in rows]
        else:
            # A model given no means has qeviz take them of its units.
            members: dict[str, list[dict]] = {}
            for row in self._rows("points"):
                if self._group and row.get(self._group) is not None:
                    members.setdefault(str(row[self._group]), []).append(row)
            named = [(name, self._mean_of(of)) for name, of in members.items()]
        asked = {name.strip() for name in (element.get("groups") or "").split(",")}
        # A name the model does not hold is passed over, and with none left
        # every mean is drawn.
        asked &= {name for name, _ in named}
        return [(name, row) for name, row in named if not asked or name in asked]

    def _mean_of(self, rows: list[dict]) -> dict:
        """The mean position of some units."""
        mean = {}
        for dim in self._dims:
            values = [v for row in rows if (v := _number(row.get(dim))) is not None]
            mean[dim] = sum(values) / len(values) if values else None
        return mean

    def _mean_layer(self) -> QevizLayer | None:
        """The group means, each with the intervals drawn round it."""
        shown = self._shown("qe-means")
        # qeviz draws the means with the units' frame, and none without it.
        if not shown or not self._rows("points"):
            return None
        element = shown[0]
        default = element.get("intervals") or (
            "box" if element.get("confidence") is not None else "none"
        )
        data, highlight = [], []
        for name, row in self._mean_rows(element):
            point = self._position(row)
            if point is None:
                continue
            parts = [name]
            if (row.get("intervals") or default) != "none":
                parts.append(self._interval(row, "confidence interval", ""))
            outlier = row.get("outlier")
            if element.get("outlier") is not None if outlier is None else outlier:
                parts.append(self._interval(row, "outlier interval", "o"))
            data.append({**point, MaidrKey.LABEL.value: "; ".join(filter(None, parts))})
            highlight.append({"edges": [], "nodes": [f"mean-{name}"]})
        if not data:
            return None
        schema = _schema(PlotType.SCATTER, "Means", self._axes(), data)
        return QevizLayer(schema, highlight)

    def _interval(self, row: dict, kind: str, prefix: str) -> str:
        """
        One interval in words: ``confidence interval: x 0.1 to 0.3, ...``.

        Parameters
        ----------
        row : dict
            The mean's row.
        kind : str
            What the interval is.
        prefix : str
            What its columns' names start with after the dimension's.

        Returns
        -------
        str
            The words, or ``""`` when the row has no such interval, as the
            mean of a single unit has none.
        """
        spans = []
        for dim, axis in zip(self._dims, self._axes().values()):
            low = _number(row.get(f"{dim}.{prefix}low"))
            high = _number(row.get(f"{dim}.{prefix}high"))
            if low is None or high is None:
                return ""
            name = axis[MaidrKey.LABEL.value]
            spans.append(f"{name} {_spoken(low)} to {_spoken(high)}")
        return f"{kind}: {', '.join(spans)}"

    def _unit_layer(self) -> QevizLayer | None:
        """
        The units, each named, with its group or the set it was drawn in.

        A set is drawn beside the units rather than in place of them, so a
        unit in one is read once for each time it is drawn.
        """
        label_key, group_key = MaidrKey.LABEL.value, MaidrKey.Z_GROUP.value
        data, highlight = [], []
        elements = self._shown("qe-points")
        sets = [name for e in elements if (name := e.get("set")) is not None]
        for name in sets:
            for row in self._rows("pointsets"):
                point = self._position(row)
                if str(row.get("set")) != name or point is None:
                    continue
                unit = str(row.get("id"))
                label = row.get("label")
                group = row.get("group") if len(sets) == 1 else None
                point[label_key] = str(label) if label not in (None, "NA") else unit
                point[group_key] = str(group if group is not None else name)
                data.append(point)
                highlight.append({"edges": [], "nodes": [f"{name}::{unit}"]})
        if len(sets) < len(elements):
            for row in self._rows("points"):
                point = self._position(row)
                if point is None:
                    continue
                unit = str(row.get(self._unit_id))
                point[label_key] = unit
                if self._group and row.get(self._group) is not None:
                    point[group_key] = str(row[self._group])
                data.append(point)
                highlight.append({"edges": [], "nodes": [unit]})
        if not data:
            return None
        schema = _schema(PlotType.SCATTER, "Units", self._axes(), data)
        levels = list(dict.fromkeys(p[group_key] for p in data if group_key in p))
        if len(levels) > 1:
            title = str(self._group) if self._group and len(sets) < 2 else "Group"
            schema[MaidrKey.SCATTER_GROUPS.value] = {
                MaidrKey.LABEL.value: title,
                MaidrKey.LEVELS.value: levels,
            }
            if len(self._dims) < 3:
                schema[MaidrKey.AXES.value][MaidrKey.Z.value] = {label_key: title}
        else:
            for point in data:
                point.pop(group_key, None)
        return QevizLayer(schema, highlight)

    # ------------------------------------------------------------------ #
    #  Trajectories                                                        #
    # ------------------------------------------------------------------ #

    def _trajectory_layer(self) -> QevizLayer | None:
        """
        Each unit's states in order, as a line of its own.

        A smoothed trajectory is a curve fitted to those states, which are
        what the model holds and what the dots along it mark, so they are
        what is read. A state the playhead has not reached is not drawn. A
        2.5D plot does not project its trajectories, so they have no depth.
        """
        shown = self._shown("qe-trajectories")
        rows = self._rows("trajectories") or self._rows("points")
        if not shown or not rows or len(self._dims) < 2:
            return None
        element = shown[0]
        asked = element.get("units")
        units = None if asked is None else {name.strip() for name in asked.split(",")}
        key = next((k for k in (self._unit_id, "unit", "ENA_UNIT") if k in rows[0]), "")
        clock = element.get("time-col") or next(
            (column for column in _TIME_COLUMNS if column in rows[0]), None
        )
        playhead = _number(_float(element.get("playhead")))
        x, y = self._dims[:2]
        lines: dict[str, list[dict]] = {}
        counts: dict[str, int] = {}
        for row in rows:
            unit = str(row.get(key, "unit-1"))
            if units is not None and unit not in units:
                continue
            counts[unit] = counts.get(unit, 0) + 1
            time = _number(row.get(clock)) if clock else counts[unit]
            line = lines.setdefault(unit, [])
            if playhead is not None and (time or 0) > playhead:
                continue
            at_x, at_y = _number(row.get(x)), _number(row.get(y))
            if at_x is not None and at_y is not None:
                line.append(
                    {
                        MaidrKey.X.value: _tidy(at_x),
                        MaidrKey.Y.value: _tidy(at_y),
                        MaidrKey.Z.value: unit,
                    }
                )
        drawn = {unit: line for unit, line in lines.items() if line}
        if not drawn:
            return None
        schema = _schema(
            PlotType.LINE,
            "Trajectories",
            self._axes("Trajectory"),
            list(drawn.values()),
        )
        return QevizLayer(schema, list(drawn))


def _schema(plot_type: PlotType, name: str, axes: dict, data: list) -> dict:
    """A MAIDR layer, without its id."""
    return {
        MaidrKey.TYPE.value: plot_type.value,
        MaidrKey.NAME.value: name,
        MaidrKey.AXES.value: axes,
        MaidrKey.DATA.value: data,
    }


def _text_column(rows: list[dict], *but: str) -> str | None:
    """The first column holding text, which qeviz takes for an id."""
    first = rows[0] if rows else {}
    return next(
        (k for k, v in first.items() if isinstance(v, str) and k not in but), None
    )


def _float(text: str | None) -> float | None:
    """An attribute as a number, or None when it is not one."""
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    """A finite number as JSON carries it, or None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _tidy(value: float) -> float:
    """A number to six significant digits, as it is announced in full."""
    return float(f"{value:.6g}")


def _spoken(value: float) -> str:
    """A number inside a sentence, to three significant digits."""
    return f"{value:.3g}"


def _total(links: Iterable[tuple[str, str, float]]) -> float:
    """The weights of some connections added up by their size."""
    return _tidy(sum(abs(weight) for _, _, weight in links))
