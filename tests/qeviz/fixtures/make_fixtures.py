"""Record what qeviz writes for each kind of plot it draws.

qe-viz is published on ``https://qe-libs.org/py/simple/`` and not on PyPI, so
it is no dependency of the test suite: the tests read these recordings. Run it
again when qe-viz changes what it writes::

    uv pip install qe-viz --extra-index-url https://qe-libs.org/py/simple/
    uv run --no-sync python tests/qeviz/fixtures/make_fixtures.py

Written with qe-viz 0.8.9.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import qeviz

#: "Data.Use" holds the dot that joins the two codes of an edge column, and
#: "Use" is a code of its own.
CODES = {
    "Data": (-0.6, 0.2, 0.1),
    "Data.Use": (0.5, 0.5, -0.3),
    "Use": (0.1, -0.6, 0.4),
    "Talk": (0.4, -0.1, 0.0),
}

#: Each unit's group and place.
UNITS = {
    "u1": ("A", -0.4, 0.3, 0.1),
    "u2": ("A", -0.2, 0.1, 0.0),
    "u3": ("A", -0.3, 0.2, 0.2),
    "u4": ("B", 0.2, -0.1, -0.1),
    "u5": ("B", 0.4, -0.3, 0.0),
    "u6": ("B", 0.3, -0.2, 0.1),
}


def model(directed: bool = False, depth: bool = False) -> dict:
    """The model every plot here is drawn from."""
    codes = list(CODES)
    pairs = [
        (a, b)
        for i, a in enumerate(codes)
        for j, b in enumerate(codes)
        if directed or i <= j
    ]
    axes = ["MR1", "SVD2", "SVD3"][: 3 if depth else 2]
    nodes = pd.DataFrame(
        [(code, *at[: len(axes)]) for code, at in CODES.items()],
        columns=["code", *axes],
    )
    points = pd.DataFrame(
        [(unit, *at[: len(axes) + 1]) for unit, at in UNITS.items()],
        columns=["QEUNIT", "Condition", *axes],
    )
    # Plain weights: unit i's weight for pair j is (i * (j + 1) mod 7) / 10.
    edges = pd.DataFrame(
        [
            [f"u{i}", group[0]] + [(i * (j + 1) % 7) / 10 for j in range(len(pairs))]
            for i, group in enumerate(UNITS.values(), start=1)
        ],
        columns=["QEUNIT", "Condition", *(f"{a}.{b}" for a, b in pairs)],
    )
    trajectories = pd.DataFrame(
        [
            (unit, time, x, y)
            for unit, states in {
                "u1": [(-0.4, 0.3), (-0.1, 0.4), (0.2, 0.1)],
                "u4": [(0.2, -0.1), (0.3, -0.4)],
            }.items()
            for time, (x, y) in enumerate(states, start=1)
        ],
        columns=["QEUNIT", "time", *axes[:2]],
    )
    return qeviz.model_data(
        nodes,
        edges,
        points,
        trajectories,
        x_col=axes[0],
        y_col=axes[1],
        z_col=axes[2] if depth else None,
        group_col="Condition",
        directed=directed,
    )


def numbered(group_col: str | None = "Condition") -> dict:
    """Units numbered rather than named, their groups in the points alone.

    The edges are then all numbers, so qeviz's model holds unit 1 as ``1.0``
    there and as ``1`` in the points. Unit 1 has two rows of points, one mark.
    With no ``group_col`` qeviz finds the groups and takes the means itself.
    """
    given = model()
    nodes = pd.DataFrame(given["nodes"]["data"])
    points = pd.DataFrame(given["points"]["data"])
    edges = pd.DataFrame(given["edges"]["data"]).drop(columns="Condition")
    for frame in (points, edges):
        frame["QEUNIT"] = frame["QEUNIT"].str[1:].astype(int)
    points = pd.concat([points, points.tail(1).assign(QEUNIT=1, Condition="A")])
    return qeviz.model_data(
        nodes,
        edges,
        points,
        x_col="MR1",
        y_col="SVD2",
        id_col="QEUNIT",
        group_col=group_col,
    )


def gap() -> dict:
    """A trajectory whose second state has no place."""
    given = model()
    given["trajectories"]["data"][1]["MR1"] = None
    return given


def plots() -> dict:
    """One plot for each thing qeviz draws, by name."""
    p = qeviz.plot(model())
    given = model()
    nodes, edges = (pd.DataFrame(given[f]["data"]) for f in ("nodes", "edges"))
    some = pd.DataFrame(given["points"]["data"]).head(3)
    ordered = qeviz.plot(model(directed=True))
    return {
        "bare": p,
        "group": p.edges("A").points().labels(),
        "titled": qeviz.plot(model(), title="Game one").edges("A"),
        "minus": p.edges("A", also="B").points(),
        "threshold": p.edges("A", compare="B", threshold=(0.15, 0.2)),
        "unit": p.edges(unit="u2"),
        "weights": p.edges(weights={"Data.Talk": 0.4, "Use.Talk": -0.2}, name="mine"),
        "unconnected": p.edges(weights={"Data.Talk": 0.4}).nodes(unconnected="hide"),
        "outlier": p.edges("A").group("B", outlier=True).axes(x="First (30%)"),
        "no_nodes": p.edges("A").nodes(show=False).group(show=False),
        "relabelled": p.edges("A").nodes(labels={"Data.Use": "Using data"}),
        "point_set": p.points(units=["u1", "u5"], color="red", name="Two"),
        "depth": qeviz.plot(model(depth=True)).edges("A").points().view_3d(),
        "trajectories": p.group(show=False).trajectories(),
        "smoothed": p.group(show=False).trajectories(
            units=["u1"], smooth="poly", playhead=2
        ),
        "full_width": qeviz.plot(model(), width="100%").edges("A"),
        "shapes": p.group(points=some, label="Some", shape="triangle").points(
            units=["u4", "u5"], shape="diamond", name="Two"
        ),
        "numbered": qeviz.plot(numbered()).edges("A").points(),
        "own_means": qeviz.plot(numbered(None)).edges(unit="2").group().points(),
        "no_units": qeviz.plot(nodes, edges).group(points=some, label="Some"),
        "gap": qeviz.plot(gap()).group(show=False).trajectories(),
        "none_left": p.edges("A", threshold=10).nodes(unconnected="hide"),
        "ordered": ordered.edges("A").points(),
        "ordered_minus": ordered.edges("A", compare="B"),
    }


if __name__ == "__main__":
    recorded = {}
    for name, plot in plots().items():
        page = plot._repr_html_()
        page = page[page.rindex("<qe-graph ") :]
        recorded[name] = {
            "model": json.loads(json.dumps(plot.model, default=str)),
            "graph": page[: page.index("</qe-graph>") + len("</qe-graph>")],
        }
    # A plot a line, so a change to one shows as one.
    lines = ",\n".join(
        f"{json.dumps(name)}: {json.dumps(plot)}" for name, plot in recorded.items()
    )
    Path(__file__).with_name("plots.json").write_text(
        "{\n" + lines + "\n}\n", encoding="utf-8"
    )
