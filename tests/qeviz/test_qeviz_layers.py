"""What each kind of qeviz plot is read as.

The weights are ones :mod:`make_fixtures` sets by a rule, so the expected
numbers are worked out from that rule rather than copied from the output:
unit ``i``'s weight for pair ``j`` (from 0) is ``(i * (j + 1) mod 7) / 10``.
"""

from __future__ import annotations

from itertools import product

import pytest

from maidr.qeviz.layers import QevizLayer, QevizReader

from .recorded import PLOTS

CODES = ["Data", "Data.Use", "Use", "Talk"]
PAIRS = [(a, b) for i, a in enumerate(CODES) for b in CODES[i:]]
ORDERED = list(product(CODES, CODES))


def _read(name: str) -> dict[str, QevizLayer]:
    """The layers of a recorded plot, by name."""
    layers = QevizReader(PLOTS[name]["model"], PLOTS[name]["graph"]).layers()
    return {layer.schema["name"]: layer for layer in layers}


def _mean(units: range, pairs: list) -> dict:
    """The mean weight of each pair over some units."""
    return {
        pair: sum((i * (j + 1) % 7) / 10 for i in units) / len(units)
        for j, pair in enumerate(pairs)
    }


A, B = range(1, 4), range(4, 7)


def _links(layer: QevizLayer) -> dict:
    """A network layer's weight for each pair."""
    return {(x["source"], x["target"]): x["weight"] for x in layer.schema["data"]}


def _drawn(weights: dict) -> dict:
    """The weights a plot draws: those that are not nothing."""
    return pytest.approx(
        {pair: w for pair, w in weights.items() if abs(w) > 1e-6}, rel=1e-5
    )


@pytest.mark.parametrize(
    ("name", "layers"),
    [
        ("bare", ["Means"]),
        ("group", ["Network: A", "Codes", "Means", "Units"]),
        ("titled", ["Network: A", "Codes", "Means"]),
        ("minus", ["Network: A minus B", "Codes", "Means", "Units"]),
        ("threshold", ["Network: A minus B", "Codes", "Means"]),
        ("unit", ["Network: u2", "Codes", "Means"]),
        ("weights", ["Network: mine", "Codes", "Means"]),
        ("no_nodes", ["Network: A"]),
        ("point_set", ["Means", "Units"]),
        ("depth", ["Network: A", "Codes", "Means", "Units"]),
        ("trajectories", ["Trajectories"]),
        ("smoothed", ["Trajectories"]),
        ("ordered", ["Network: A", "Codes", "Means", "Units"]),
        ("ordered_minus", ["Network: A minus B", "Codes", "Means"]),
    ],
)
def test_the_layers_are_those_drawn_in_order(name: str, layers: list[str]) -> None:
    assert list(_read(name)) == layers


@pytest.mark.parametrize("name", list(PLOTS))
def test_every_layer_has_canonical_axes_and_a_highlight_per_item(name: str) -> None:
    for layer in _read(name).values():
        axes = layer.schema["axes"]
        assert set(axes) <= {"x", "y", "z"}
        assert all(set(axis) == {"label"} for axis in axes.values())
        assert len(layer.highlight) == len(layer.schema["data"])


def test_a_groups_network_is_its_units_mean() -> None:
    layer = _read("group")["Network: A"]
    assert layer.schema["type"] == "network"
    assert _links(layer) == _drawn(_mean(A, PAIRS))
    sizes = [abs(link["weight"]) for link in layer.schema["data"]]
    assert sizes == sorted(sizes, reverse=True)


def test_a_code_holding_the_dot_is_told_from_the_pair_it_reads_like() -> None:
    """``Data.Use.Use`` is Data.Use with Use; ``Data.Use`` is Data with Use."""
    links = _links(_read("group")["Network: A"])
    assert links[("Data.Use", "Use")] != links[("Data", "Use")]


def test_a_units_network_is_its_own_row() -> None:
    assert _links(_read("unit")["Network: u2"]) == _drawn(_mean(range(2, 3), PAIRS))


def test_a_subtraction_keeps_its_sign_and_says_whose_it_is() -> None:
    layer = _read("minus")["Network: A minus B"]
    a, b = _mean(A, PAIRS), _mean(B, PAIRS)
    assert _links(layer) == _drawn({pair: a[pair] - b[pair] for pair in PAIRS})
    assert layer.schema["axes"]["z"]["label"] == "Connection weight, A minus B"


def test_a_threshold_leaves_out_the_light_and_reads_the_heavy_in_full() -> None:
    links = _links(_read("threshold")["Network: A minus B"])
    whole = _links(_read("minus")["Network: A minus B"])
    assert links == {pair: w for pair, w in whole.items() if abs(w) >= 0.15}
    # Drawn at 0.2, but no reader is told so.
    assert max(map(abs, links.values())) > 0.2


def test_weights_the_caller_gave_are_read_as_given() -> None:
    layer = _read("weights")["Network: mine"]
    assert _links(layer) == {("Data", "Talk"): 0.4, ("Use", "Talk"): -0.2}
    assert layer.highlight[0] == {"edges": [["Data", "Talk"]], "nodes": []}


def test_a_code_carries_its_total_and_its_self_connection() -> None:
    codes = _read("group")["Codes"].schema
    weights = _mean(A, PAIRS)
    assert codes["axes"]["z"]["label"] == "Total connection weight"
    for code, point in zip(CODES, codes["data"]):
        total = sum(w for pair, w in weights.items() if code in pair)
        assert point["z"] == pytest.approx(total, rel=1e-5)
        own = weights[(code, code)]
        assert point["label"] == f"{code}; self-connection weight {own:.3g}"


def test_a_code_left_unconnected_can_be_hidden() -> None:
    codes = _read("unconnected")["Codes"].schema["data"]
    assert [point["label"] for point in codes] == ["Data", "Talk"]


def test_a_codes_label_names_it_in_every_layer() -> None:
    layers = _read("relabelled")
    names = {n for pair in _links(layers["Network: A"]) for n in pair}
    assert names == {"Data", "Using data", "Use", "Talk"}
    codes = layers["Codes"]
    assert codes.schema["data"][1]["label"].startswith("Using data;")
    # The mark is still found by the code's own id.
    assert codes.highlight[1]["nodes"] == ["Data.Use"]


def test_two_codes_of_one_label_stay_two_codes() -> None:
    plot = PLOTS["relabelled"]
    rows = [{**row, "label": "Same"} for row in plot["model"]["nodes"]["data"]]
    model = {**plot["model"], "nodes": {**plot["model"]["nodes"], "data": rows}}
    network = QevizReader(model, plot["graph"]).layers()[0].schema["data"]
    assert {link["source"] for link in network} == set(CODES)


def test_means_are_read_with_the_intervals_drawn_round_them() -> None:
    means = _read("group")["Means"]
    first = means.schema["data"][0]
    assert (first["x"], first["y"]) == (-0.3, 0.2)
    # t(0.975, 2) * 0.1 / sqrt(3) = 0.248.
    assert first["label"] == (
        "A; confidence interval: MR1 -0.548 to -0.0516, SVD2 -0.0484 to 0.448"
    )
    assert means.highlight[0]["nodes"] == ["mean-A"]


def test_the_means_asked_for_carry_an_outlier_interval_too() -> None:
    (mean,) = _read("outlier")["Means"].schema["data"]
    assert mean["label"].startswith("B; confidence interval: First (30%) ")
    assert "; outlier interval: First (30%) " in mean["label"]


def test_units_are_named_and_grouped() -> None:
    units = _read("group")["Units"]
    first = {"x": -0.4, "y": 0.3, "label": "u1", "zGroup": "A"}
    assert units.schema["data"][0] == first
    assert units.schema["scatterGroups"] == {
        "label": "Condition",
        "levels": ["A", "B"],
    }
    assert [mark["nodes"] for mark in units.highlight] == [
        [f"u{i}"] for i in range(1, 7)
    ]


def test_a_set_of_units_is_read_as_the_set() -> None:
    units = _read("point_set")["Units"]
    assert [point["label"] for point in units.schema["data"]] == ["u1", "u5"]
    assert units.highlight[1]["nodes"] == ["Two::u5"]


def test_depth_is_read_only_where_it_is_drawn() -> None:
    layers = _read("depth")
    for name in ("Codes", "Means", "Units"):
        assert layers[name].schema["axes"]["z"]["label"] == "SVD3"
        assert all("z" in point for point in layers[name].schema["data"])
    assert layers["Units"].schema["data"][0]["z"] == 0.1

    plot = PLOTS["depth"]
    flat = plot["graph"].replace('projection="2.5d"', "")
    units = QevizReader(plot["model"], flat).layers()[-1].schema
    assert "z" not in units["data"][0]


def test_a_trajectory_is_a_line_through_its_states() -> None:
    layer = _read("trajectories")["Trajectories"]
    first, second = layer.schema["data"]
    assert [(s["x"], s["y"]) for s in first] == [(-0.4, 0.3), (-0.1, 0.4), (0.2, 0.1)]
    assert {s["z"] for s in second} == {"u4"}
    assert layer.highlight == ["u1", "u4"]


def test_the_playhead_and_the_units_asked_for_are_kept_to() -> None:
    (line,) = _read("smoothed")["Trajectories"].schema["data"]
    assert [(s["x"], s["y"], s["z"]) for s in line] == [
        (-0.4, 0.3, "u1"),
        (-0.1, 0.4, "u1"),
    ]


def test_an_ordered_network_keeps_the_weight_of_each_direction() -> None:
    layer = _read("ordered")["Network: A"]
    weights = _mean(A, ORDERED)
    assert layer.schema["type"] == "directed_graph"
    for node in layer.schema["data"]:
        into = dict(zip(node["inputs"], node["inputLabels"]))
        assert into == {
            source: f"{w:.3g}"
            for (source, target), w in weights.items()
            if target == node["id"] != source and w > 1e-6
        }
        out = sum(w for (s, t), w in weights.items() if s == node["id"] != t)
        attributes = node["attributes"]
        assert attributes["Connection weight out"] == pytest.approx(out, rel=1e-5)
        assert attributes["Self-connection weight"] == pytest.approx(
            weights[(node["id"], node["id"])], rel=1e-5
        )


def test_an_ordered_codes_total_is_what_runs_to_it() -> None:
    weights = _mean(A, ORDERED)
    for code, point in zip(CODES, _read("ordered")["Codes"].schema["data"]):
        total = sum(w for (_, target), w in weights.items() if target == code)
        assert point["z"] == pytest.approx(total, rel=1e-5)


def test_an_ordered_subtraction_keeps_its_sign() -> None:
    nodes = _read("ordered_minus")["Network: A minus B"].schema["data"]
    assert any(label.startswith("-") for n in nodes for label in n["inputLabels"])
