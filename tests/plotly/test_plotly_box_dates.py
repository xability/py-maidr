"""A plotly box over samples that are not numbers is dropped, not a crash.

Both box readers cast a box's samples with ``np.array(..., dtype=float)``,
which raises on the first one that is not a number. A ``datetime`` column
reaches the reader as ISO strings, so ``go.Box(x=dates)`` or
``px.box(df, x="group", y="when")`` raised ``ValueError`` and the whole
figure failed to render, every other layer with it.

Plotly itself drops a sample it cannot place rather than erroring, and the
histogram reader already coerces the same way (``as_numeric``). A box over
dates now forms no layer, as a histogram over dates does: its statistics
are not ported to a date axis yet.
"""

from __future__ import annotations

import pytest

pytest.importorskip("plotly")

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402

from maidr.core.enum.maidr_key import MaidrKey  # noqa: E402
from maidr.core.enum.plot_type import PlotType  # noqa: E402
from maidr.plotly.plotly_maidr import PlotlyMaidr  # noqa: E402

WHEN = pd.to_datetime(
    [
        "2024-01-01 09:00",
        "2024-01-01 12:00",
        "2024-01-01 15:00",
        "2024-01-02 09:00",
        "2024-01-03 10:00",
        "2024-01-05 00:00",
    ]
)
FRAME = pd.DataFrame({"when": WHEN, "group": list("aabbab")})


def _layers(fig) -> list[dict]:
    grid = PlotlyMaidr(fig)._flatten_maidr()["subplots"]
    return [layer for row in grid for cell in row for layer in cell["layers"]]


def _types(fig) -> list[PlotType]:
    return [layer["type"] for layer in _layers(fig)]


@pytest.mark.parametrize(
    "fig",
    [
        go.Figure(go.Box(x=WHEN)),
        go.Figure(go.Box(y=WHEN)),
        px.box(FRAME, x="group", y="when"),
        px.strip(FRAME, x="when", y="group"),
        go.Figure([go.Box(y=WHEN, name="first"), go.Box(y=WHEN, name="second")]),
    ],
    ids=["x", "y", "grouped", "strip", "two traces"],
)
def test_a_box_over_dates_forms_no_layer(fig):
    assert PlotType.BOX not in _types(fig)


def test_the_layers_beside_it_are_still_read():
    fig = go.Figure(
        [
            go.Scatter(x=[1, 2, 3], y=[1, 3, 2], mode="lines"),
            go.Box(y=WHEN),
        ]
    )

    assert _types(fig) == [PlotType.LINE]


def test_the_numeric_box_beside_it_is_still_read():
    fig = go.Figure(
        [go.Box(y=[1, 2, 3, 4, 5], name="counts"), go.Box(y=WHEN, name="when")]
    )
    (layer,) = _layers(fig)

    assert layer["type"] is PlotType.BOX
    assert [box[MaidrKey.Q2.value] for box in layer["data"]] == [3]


def test_a_sample_that_is_not_a_number_is_left_out_of_its_box():
    # Plotly draws this box from the four numbers.
    fig = go.Figure(go.Box(y=[1, 2, "n/a", 4, 5]))
    (layer,) = _layers(fig)

    assert layer["data"][0][MaidrKey.Q2.value] == 3
    assert layer["data"][0][MaidrKey.MIN.value] == 1
    assert layer["data"][0][MaidrKey.MAX.value] == 5
