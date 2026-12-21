"""``sns.lineplot(err_style="bars")`` reads as its lines, each with its bars.

With ``err_style="bars"`` seaborn draws each estimate line with ``ax.plot``
and then its intervals with ``ax.errorbar(x, y, yerr=..., linestyle="")``.
The errorbar call adds a data line with the estimate's coordinates and no
stroke, and with ``err_kws={"capsize": ...}`` two cap lines. All are
``Line2D``, and each was read as a series. Measured on seaborn 0.13.2 before
this change, on a frame with three observations per x:

    sns.lineplot(df, x="t", y="y", err_style="bars")
        one line layer, data = [the series, the same series again],
        no yMin/yMax, two selectors
    ... err_kws={"capsize": 3}
        the same series four times
    ... hue="h"
        four series for two lines, none of them named

The default ``err_style="band"`` already gave each point the shaded
interval as ``yMin``/``yMax`` (#562). The bars are now read the same way:
one series per estimate line, each point carrying the ends of the bar drawn
at its x. maidr.js reads ``yMin``/``yMax`` on a line point by point (it
announces "interval {min} through {max}" and reports the narrowest and
widest interval), so a point with no bar carries no interval while its
neighbours keep theirs.
"""

from __future__ import annotations

import json
import re

import numpy as np
import pytest

sns = pytest.importorskip("seaborn")
pytest.importorskip("lxml")

import matplotlib  # noqa: E402

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from lxml import etree  # noqa: E402
from lxml.cssselect import CSSSelector  # noqa: E402

import maidr  # noqa: E402
from maidr.core.figure_manager import FigureManager  # noqa: E402
from maidr.util.line_error_bars import (  # noqa: E402
    ERROR_BARS,
    error_bars_of,
    intervals_of,
    series_lines,
)

#: Ten positions, three observations at each.
POSITIONS = 10


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


def frame() -> pd.DataFrame:
    """Three observations at each of ten x positions."""
    rng = np.random.default_rng(0)
    return pd.DataFrame(
        {
            "t": np.tile(np.arange(POSITIONS), 3),
            "y": rng.normal(size=3 * POSITIONS),
        }
    )


def hue_frame() -> pd.DataFrame:
    """Two groups, each with three observations at each of eight positions."""
    rng = np.random.default_rng(1)
    return pd.DataFrame(
        {
            "t": np.tile(np.arange(8), 6),
            "h": np.repeat(["u", "v"], 24),
            "y": rng.normal(size=48) + np.repeat([0.0, 3.0], 24),
        }
    )


def layers(fig) -> list[dict]:
    """Every layer's schema, in registration order."""
    return [plot.schema for plot in FigureManager.get_maidr(fig).plots]


def only_layer(fig) -> dict:
    """The schema of a figure's one layer."""
    (layer,) = layers(fig)
    return layer


def kinds(fig) -> list[str]:
    """Every layer's type."""
    return [layer["type"].value for layer in layers(fig)]


def interval(point: dict) -> tuple | None:
    """A point's interval, or None where it carries none."""
    if "yMin" not in point and "yMax" not in point:
        return None
    return point["yMin"], point["yMax"]


def drawn_bars(ax, index: int = 0) -> dict:
    """The ends of each bar of one container, keyed by the bar's x."""
    (bars,) = ax.containers[index].lines[2]
    return {
        float(segment[0][0]): (
            float(min(segment[:, 1])),
            float(max(segment[:, 1])),
        )
        for segment in bars.get_segments()
        if len(segment)
    }


def draw(**kwargs):
    """A fresh figure with one ``lineplot`` of :func:`frame` on it."""
    fig, ax = plt.subplots()
    kwargs.setdefault("data", frame())
    kwargs.setdefault("x", "t")
    kwargs.setdefault("y", "y")
    sns.lineplot(ax=ax, **kwargs)
    return fig, ax


# --- One series per drawn line ------------------------------------------------


def test_the_line_is_one_series():
    fig, _ = draw(err_style="bars", errorbar="sd")

    layer = only_layer(fig)
    assert layer["type"].value == "line"
    assert [len(series) for series in layer["data"]] == [POSITIONS]
    assert len(layer["selectors"]) == 1


def test_nothing_else_is_registered():
    """The bars are part of the line layer, not an ``error_bar`` layer too."""
    fig, _ = draw(err_style="bars", errorbar="sd")

    assert kinds(fig) == ["line"]


def test_cap_lines_are_not_series_either():
    # `capsize` adds two more `Line2D`s to the container: the caps.
    fig, ax = draw(err_style="bars", errorbar="sd", err_kws={"capsize": 3})
    assert len(ax.containers[0].lines[1]) == 2

    layer = only_layer(fig)
    assert [len(series) for series in layer["data"]] == [POSITIONS]
    assert len(layer["selectors"]) == 1


# --- Each point carries the bar drawn at it -----------------------------------


def test_each_point_carries_the_ends_of_its_drawn_bar():
    fig, ax = draw(err_style="bars", errorbar="sd")

    bars = drawn_bars(ax)
    assert len(bars) == POSITIONS
    (series,) = only_layer(fig)["data"]
    assert [interval(point) for point in series] == [
        bars[point["x"]] for point in series
    ]


@pytest.mark.parametrize("errorbar", ["sd", "se", ("pi", 50), ("ci", 90)])
def test_the_interval_is_the_one_the_band_reading_gives(errorbar):
    # The same statistic drawn both ways. The band is read from the shaded
    # polygon, the bars from their segments. seaborn draws a bar from
    # `y - (y - low)`, which is `low` to within rounding.
    shared = {"errorbar": errorbar, "seed": 3, "n_boot": 200}
    band_fig, _ = draw(**shared)
    bars_fig, _ = draw(err_style="bars", **shared)

    (band,) = only_layer(band_fig)["data"]
    (bars,) = only_layer(bars_fig)["data"]
    assert all(interval(point) is not None for point in band)
    assert len(bars) == len(band)
    for drawn, shaded in zip(bars, band):
        assert drawn["x"] == shaded["x"]
        assert drawn["y"] == shaded["y"]
        assert interval(drawn) == pytest.approx(interval(shaded), rel=1e-9, abs=1e-12)


def test_the_interval_is_the_standard_deviation_asked_for():
    # Against the frame itself rather than against another reading.
    data = frame()
    fig, _ = draw(data=data, err_style="bars", errorbar="sd")

    grouped = data.groupby("t")["y"]
    mean, spread = grouped.mean(), grouped.std()
    (series,) = only_layer(fig)["data"]
    for point in series:
        at = point["x"]
        assert point["y"] == pytest.approx(mean[at])
        assert interval(point) == pytest.approx(
            (mean[at] - spread[at], mean[at] + spread[at])
        )


def test_the_point_keeps_the_keys_the_band_reading_emits():
    fig, _ = draw(err_style="bars", errorbar="sd")

    (series,) = only_layer(fig)["data"]
    assert all(list(point) == ["x", "y", "yMin", "yMax"] for point in series)


def test_bars_on_every_second_point_reach_only_those_points():
    # Paired by x, not by index: `errorevery=2` draws five bars for ten
    # points, and each belongs to the point at its own x.
    fig, ax = draw(err_style="bars", errorbar="sd", err_kws={"errorevery": 2})

    bars = drawn_bars(ax)
    assert sorted(bars) == [0.0, 2.0, 4.0, 6.0, 8.0]
    (series,) = only_layer(fig)["data"]
    assert [interval(point) for point in series] == [
        bars.get(point["x"]) for point in series
    ]


# --- The selector names the estimate line -------------------------------------


def _svg_of(fig):
    html = maidr.render(fig)._repr_html_()
    svg = re.search(r"<svg.*?</svg>", html, re.S)
    assert svg is not None
    root = etree.fromstring(svg.group(0).encode(), etree.XMLParser(recover=True))
    for element in root.iter():
        if isinstance(element.tag, str) and "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]
    return root


def _vertices(path) -> np.ndarray:
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path.get("d"))]
    return np.array(list(zip(numbers[0::2], numbers[1::2])))


def _to_svg(fig, ax, points) -> np.ndarray:
    """Data coordinates to the SVG's points, y running down from the top."""
    at = ax.transData.transform(np.asarray(points, dtype=float)) * 72 / fig.dpi
    at[:, 1] = fig.get_figheight() * 72 - at[:, 1]
    return at


@pytest.mark.parametrize(
    "extra",
    [{}, {"err_kws": {"capsize": 3}}, {"hue": "h"}],
    ids=["plain", "capsize", "hue"],
)
def test_each_selector_resolves_to_its_estimate_lines_path(extra):
    fig, ax = draw(data=hue_frame(), err_style="bars", errorbar="sd", **extra)
    root = _svg_of(fig)

    layer = only_layer(fig)
    assert len(layer["selectors"]) == len(layer["data"])
    for selector, series in zip(layer["selectors"], layer["data"]):
        (path,) = CSSSelector(selector)(root)
        expected = _to_svg(fig, ax, [(point["x"], point["y"]) for point in series])
        assert np.allclose(_vertices(path), expected, atol=0.01)


# --- hue, style and the figure-level spelling ---------------------------------


@pytest.mark.parametrize("split", ["hue", "style"])
def test_each_line_of_a_split_is_one_named_series_with_its_own_bars(split):
    data = hue_frame()
    fig, ax = plt.subplots()
    sns.lineplot(
        data=data, x="t", y="y", err_style="bars", errorbar="sd", ax=ax, **{split: "h"}
    )

    layer = only_layer(fig)
    assert [[point["z"] for point in series][0] for series in layer["data"]] == [
        "u",
        "v",
    ]
    assert [len(series) for series in layer["data"]] == [8, 8]
    assert len(layer["selectors"]) == 2
    assert len(ax.containers) == 2
    for index, series in enumerate(layer["data"]):
        bars = drawn_bars(ax, index)
        assert [interval(point) for point in series] == [
            bars[point["x"]] for point in series
        ]


def test_a_hue_split_agrees_with_its_band_reading_line_by_line():
    data = hue_frame()
    readings = []
    for style in ("band", "bars"):
        fig, ax = plt.subplots()
        sns.lineplot(
            data=data, x="t", y="y", hue="h", err_style=style, errorbar="sd", ax=ax
        )
        readings.append(only_layer(fig)["data"])

    band, bars = readings
    assert len(band) == len(bars) == 2
    for shaded_series, drawn_series in zip(band, bars):
        for shaded, drawn in zip(shaded_series, drawn_series):
            assert (drawn["x"], drawn["y"], drawn["z"]) == (
                shaded["x"],
                shaded["y"],
                shaded["z"],
            )
            assert interval(shaded) is not None
            assert interval(drawn) == pytest.approx(interval(shaded), rel=1e-9)


def test_relplot_reads_one_series_with_bars_in_each_panel():
    grid = sns.relplot(
        data=hue_frame(),
        x="t",
        y="y",
        col="h",
        kind="line",
        err_style="bars",
        errorbar="sd",
    )

    plots = FigureManager.get_maidr(grid.figure).plots
    assert [plot.type.value for plot in plots] == ["line", "line"]
    assert [plot.ax for plot in plots] == list(grid.axes.flat)
    for plot in plots:
        (series,) = plot.schema["data"]
        assert len(plot.schema["selectors"]) == 1
        bars = drawn_bars(plot.ax)
        assert len(bars) == 8
        assert [interval(point) for point in series] == [
            bars[point["x"]] for point in series
        ]


def test_relplot_with_hue_names_each_line():
    grid = sns.relplot(
        data=hue_frame(),
        x="t",
        y="y",
        hue="h",
        kind="line",
        err_style="bars",
        errorbar="sd",
    )

    layer = only_layer(grid.figure)
    assert [series[0]["z"] for series in layer["data"]] == ["u", "v"]
    assert all(interval(point) for series in layer["data"] for point in series)


# --- What is read as a plain line ---------------------------------------------


def test_bars_along_x_are_not_read_as_an_interval_on_y():
    # `orient="y"` aggregates along y and draws its bars with `xerr`. A line
    # point has `yMin`/`yMax` and nothing for x, and the band drawn for the
    # same chart (`fill_betweenx`) is declined for that reason (#601). Both
    # read as the line alone.
    readings = []
    for style in ("band", "bars"):
        fig, ax = plt.subplots()
        sns.lineplot(
            data=frame(),
            x="y",
            y="t",
            orient="y",
            err_style=style,
            errorbar="sd",
            ax=ax,
        )
        readings.append(only_layer(fig))
        if style == "bars":
            assert ax.containers[0].has_xerr and not ax.containers[0].has_yerr

    band, bars = readings
    assert bars["data"] == band["data"]
    assert len(bars["selectors"]) == 1
    assert all(interval(point) is None for point in bars["data"][0])


def test_no_error_bar_asked_for_is_a_plain_line():
    fig, ax = draw(err_style="bars", errorbar=None)
    band_fig, _ = draw(errorbar=None)

    assert ax.containers == []
    assert kinds(fig) == ["line"]
    assert only_layer(fig)["data"] == only_layer(band_fig)["data"]
    assert all(interval(point) is None for point in only_layer(fig)["data"][0])


def test_one_observation_per_x_draws_no_bars_and_reads_none():
    # Nothing to aggregate, so seaborn passes NaN errors and matplotlib
    # keeps an empty segment for each.
    fig, ax = draw(data=frame().iloc[:POSITIONS], err_style="bars", errorbar="sd")
    assert drawn_bars(ax) == {}

    (series,) = only_layer(fig)["data"]
    assert len(series) == POSITIONS
    assert all(interval(point) is None for point in series)


def test_a_point_with_no_interval_keeps_its_value_and_its_neighbours_theirs():
    # One observation at x = 40 under `errorbar="sd"`: its deviation is NaN
    # and no bar is drawn there. The band reading of this frame declines the
    # whole band, because the polygon has no vertex at that x; a bar is
    # per point.
    data = pd.concat(
        [frame(), pd.DataFrame({"t": [40], "y": [1.5]})], ignore_index=True
    )
    fig, _ = draw(data=data, err_style="bars", errorbar="sd")

    (series,) = only_layer(fig)["data"]
    assert len(series) == POSITIONS + 1
    assert series[-1] == {"x": 40.0, "y": 1.5}
    assert all(interval(point) is not None for point in series[:-1])
    # No NaN reaches the payload, which maidr.js parses with `JSON.parse`.
    json.dumps(series, allow_nan=False)


def test_bars_removed_from_the_axes_are_no_longer_read():
    fig, ax = draw(err_style="bars", errorbar="sd")
    ax.containers[0].lines[2][0].remove()

    (series,) = only_layer(fig)["data"]
    assert all(interval(point) is None for point in series)


# --- Other axes and layer types -----------------------------------------------


def test_a_category_axis_keeps_its_names_and_gets_the_bars():
    # A band on a category axis is not read: it is interpolated at numeric
    # positions and the points here are named. A bar is looked up at the
    # position the point was drawn at.
    data = frame().assign(g=lambda d: d["t"].map(lambda t: "abc"[t % 3]))
    fig, ax = draw(data=data, x="g", err_style="bars", errorbar="sd")

    bars = drawn_bars(ax)
    (series,) = only_layer(fig)["data"]
    assert sorted(point["x"] for point in series) == ["a", "b", "c"]
    names = [label.get_text() for label in ax.get_xticklabels()]
    assert [interval(point) for point in series] == [
        bars[float(names.index(point["x"]))] for point in series
    ]


def _dated(data: pd.DataFrame) -> pd.DataFrame:
    """The frame with its x as timestamps 37 hours apart."""
    start = pd.Timestamp("2024-01-01 09:30")
    return data.assign(t=start + pd.to_timedelta(data["t"] * 37, unit="h"))


def _spread_over_decades(data: pd.DataFrame) -> pd.DataFrame:
    """The frame with its x spread over three decades, none a round number."""
    return data.assign(t=1.37 * 10.0 ** (data["t"] / 3.0 - 1.0))


def _log_before(ax) -> None:
    ax.set_xscale("log")


def _log_after(ax) -> None:
    plt.xscale("log")


#: An x axis seaborn or matplotlib converts: the frame, and what is done to
#: the axes before and after the call.
CONVERTED_AXES = {
    "datetime": (_dated, None, None),
    "log scale set before": (_spread_over_decades, _log_before, None),
    "log scale set after": (_spread_over_decades, None, _log_after),
}


@pytest.mark.parametrize("axis", list(CONVERTED_AXES))
def test_every_bar_is_paired_on_a_converted_x_axis(axis):
    # A bar is looked up at its point's x by exact equality. seaborn hands
    # `ax.plot` and `ax.errorbar` the same column, so both go through the
    # same conversion: a date becomes the same day number, and on an axes
    # already log-scaled seaborn's round trip through log10 gives both the
    # same float (0.13699999999999998 for 0.137, measured).
    prepare, before, after = CONVERTED_AXES[axis]
    data = prepare(frame())
    readings = {}
    for style in ("band", "bars"):
        fig, ax = plt.subplots()
        if before is not None:
            before(ax)
        sns.lineplot(data=data, x="t", y="y", err_style=style, errorbar="sd", ax=ax)
        if after is not None:
            after(ax)
        (readings[style],) = only_layer(fig)["data"]
        if style == "bars":
            bars = drawn_bars(ax)

    assert len(bars) == POSITIONS
    assert [interval(point) for point in readings["bars"]] == [
        bars[point["x"]] for point in readings["bars"]
    ]
    assert len(readings["bars"]) == len(readings["band"]) == POSITIONS
    for drawn, shaded in zip(readings["bars"], readings["band"]):
        assert (drawn["x"], drawn["y"]) == (shaded["x"], shaded["y"])
        assert interval(shaded) is not None
        assert interval(drawn) == pytest.approx(interval(shaded), rel=1e-9)


# --- Bars that are not the interval -------------------------------------------


@pytest.mark.parametrize("limit", ["lolims", "uplims"])
def test_a_limit_bar_is_not_read_as_an_interval(limit):
    # `lolims` draws the half of each bar above the estimate, ending in a
    # caret: the estimate is a lower limit. Its segment runs from y to
    # y + err, so read as an interval it would start at the point's own
    # value, where the deviation seaborn computed reaches below it.
    fig, ax = draw(err_style="bars", errorbar="sd", err_kws={limit: True})
    (series,) = only_layer(fig)["data"]
    ends = drawn_bars(ax)
    assert all(point["y"] in ends[point["x"]] for point in series)

    assert kinds(fig) == ["line"]
    assert len(series) == POSITIONS
    assert all(interval(point) is None for point in series)
    assert len(only_layer(fig)["selectors"]) == 1


def test_only_the_points_drawn_as_limits_lose_their_interval():
    limited = [index % 3 == 0 for index in range(POSITIONS)]
    fig, ax = draw(
        err_style="bars", errorbar="sd", err_kws={"lolims": limited, "capsize": 3}
    )

    bars = drawn_bars(ax)
    (series,) = only_layer(fig)["data"]
    assert [interval(point) for point in series] == [
        None if is_limit else bars[point["x"]]
        for point, is_limit in zip(series, limited)
    ]


def test_bars_drawn_with_no_data_line_are_not_paired():
    # `fmt="none"` leaves the container without its data line, which is
    # what a container is checked against before a line is given its bars.
    fig, ax = draw(err_style="bars", errorbar="sd", err_kws={"fmt": "none"})
    assert ax.containers[0].lines[0] is None
    assert len(drawn_bars(ax)) == POSITIONS

    layer = only_layer(fig)
    assert kinds(fig) == ["line"]
    assert [len(series) for series in layer["data"]] == [POSITIONS]
    assert len(layer["selectors"]) == 1
    assert all(interval(point) is None for point in layer["data"][0])


def test_a_step_line_with_bars_is_a_step_layer_as_with_a_band():
    # The errorbar's data line is not a step line, so while it counted as a
    # series the layer was not piecewise-constant and registered as `line`.
    band_fig, _ = draw(errorbar="sd", drawstyle="steps-mid")
    bars_fig, _ = draw(err_style="bars", errorbar="sd", drawstyle="steps-mid")

    band, bars = only_layer(band_fig), only_layer(bars_fig)
    assert band["type"].value == bars["type"].value == "step"
    assert bars["stepDirection"] == band["stepDirection"]
    for drawn, shaded in zip(bars["data"][0], band["data"][0]):
        assert interval(shaded) is not None
        assert interval(drawn) == pytest.approx(interval(shaded), rel=1e-9)


def test_a_median_with_percentile_bars_stays_a_line():
    # The band spelling of this call is a `percentile_band`, whose selectors
    # name the shaded polygon. Bars draw no polygon, so the call keeps the
    # line reading, with the percentiles as each point's interval.
    shared = {"estimator": "median", "errorbar": ("pi", 80)}
    band_fig, _ = draw(**shared)
    bars_fig, _ = draw(err_style="bars", **shared)

    assert kinds(band_fig) == ["percentile_band"]
    assert kinds(bars_fig) == ["line"]
    (series,) = only_layer(bars_fig)["data"]
    for point, banded in zip(series, only_layer(band_fig)["data"]):
        low, _, high = (quantile["value"] for quantile in banded["quantiles"])
        assert interval(point) == pytest.approx((low, high), rel=1e-9)


def test_two_calls_on_one_axes_are_one_layer_of_two_series():
    data = hue_frame()
    fig, ax = plt.subplots()
    for name in ("u", "v"):
        sns.lineplot(
            data=data[data["h"] == name],
            x="t",
            y="y",
            err_style="bars",
            errorbar="sd",
            ax=ax,
        )

    layer = only_layer(fig)
    assert [len(series) for series in layer["data"]] == [8, 8]
    for index, series in enumerate(layer["data"]):
        bars = drawn_bars(ax, index)
        assert [interval(point) for point in series] == [
            bars[point["x"]] for point in series
        ]


def test_the_figure_renders():
    fig, _ = draw(err_style="bars", errorbar="sd")

    assert len(maidr.render(fig)._repr_html_()) > 0


# --- Pairing a container with its line ----------------------------------------

X = np.arange(5.0)
FIRST = np.array([1.0, 2.0, 3.0, 2.0, 1.0])
SECOND = FIRST + 10.0


def test_a_container_is_paired_with_the_line_it_was_drawn_for():
    # Handed over in the reverse of the order drawn: the pairing follows the
    # drawing order of the lines and their coordinates, not the list's.
    fig, ax = plt.subplots()
    (first,) = ax.plot(X, FIRST)
    first_bars = ax.errorbar(X, FIRST, yerr=0.1, linestyle="")
    (second,) = ax.plot(X, SECOND)
    second_bars = ax.errorbar(X, SECOND, yerr=0.2, linestyle="", capsize=2)

    series = series_lines(list(ax.get_lines()), [second_bars, first_bars])

    assert series == [first, second]
    assert error_bars_of(first) is first_bars.lines[2][0]
    assert error_bars_of(second) is second_bars.lines[2][0]
    assert intervals_of(first) == [(y - 0.1, y + 0.1) for y in FIRST]
    assert intervals_of(second) == [(y - 0.2, y + 0.2) for y in SECOND]


def test_a_container_drawn_at_other_coordinates_gives_the_line_no_bars():
    # Not how seaborn calls `errorbar`. The data line still is not a series,
    # and the bars are no line's interval.
    fig, ax = plt.subplots()
    (estimate,) = ax.plot(X, FIRST)
    bars = ax.errorbar(X, SECOND, yerr=0.1, linestyle="")

    assert series_lines(list(ax.get_lines()), [bars]) == [estimate]
    assert not hasattr(estimate, ERROR_BARS)
    assert intervals_of(estimate) is None


def test_a_bar_that_does_not_contain_the_sample_is_not_its_interval():
    fig, ax = plt.subplots()
    (estimate,) = ax.plot(X, FIRST)
    bars = ax.errorbar(X, FIRST, yerr=0.1, linestyle="")
    series_lines(list(ax.get_lines()), [bars])
    moved = FIRST.copy()
    moved[2] += 5.0
    estimate.set_ydata(moved)

    intervals = intervals_of(estimate)
    assert intervals[2] is None
    assert intervals[0] == (FIRST[0] - 0.1, FIRST[0] + 0.1)


# --- The neighbouring spellings read as before --------------------------------


def test_the_band_spelling_reads_as_before():
    data = frame()
    fig, _ = draw(data=data, errorbar="sd")

    grouped = data.groupby("t")["y"]
    mean, spread = grouped.mean(), grouped.std()
    layer = only_layer(fig)
    assert layer["type"].value == "line"
    (series,) = layer["data"]
    assert [list(point) for point in series] == [["x", "y", "yMin", "yMax"]] * 10
    for point in series:
        at = point["x"]
        assert interval(point) == pytest.approx(
            (mean[at] - spread[at], mean[at] + spread[at])
        )


def test_a_bare_errorbar_call_is_an_error_bar_layer_as_before():
    fig, ax = plt.subplots()
    ax.errorbar([1, 2, 3], [1.0, 2.0, 3.0], yerr=[0.1, 0.2, 0.3])

    layer = only_layer(fig)
    assert layer["type"].value == "error_bar"
    assert layer["orientation"] == "vert"
    assert layer["data"] == [
        {"x": 1.0, "y": 1.0, "yMin": 0.9, "yMax": 1.1},
        {"x": 2.0, "y": 2.0, "yMin": 1.8, "yMax": 2.2},
        {"x": 3.0, "y": 3.0, "yMin": 2.7, "yMax": 3.3},
    ]
    assert isinstance(layer["selectors"], str)


def test_a_hand_drawn_line_under_error_bars_is_two_layers_as_before():
    # `ax.plot` then `ax.errorbar` is the caller's own pairing. The errorbar
    # registers its layer, and the line is not given the bars.
    fig, ax = plt.subplots()
    ax.plot(X, FIRST)
    ax.errorbar(X, FIRST, yerr=0.1, linestyle="")

    assert kinds(fig) == ["line", "error_bar"]
    (series,) = layers(fig)[0]["data"]
    assert len(series) == len(X)
    assert all(interval(point) is None for point in series)


def test_a_pointplot_is_an_error_bar_layer_as_before():
    data = frame().assign(g=lambda d: d["t"].map(lambda t: "abc"[t % 3]))
    fig, ax = plt.subplots()
    sns.pointplot(data=data, x="g", y="y", errorbar="sd", ax=ax)

    grouped = data.groupby("g")["y"]
    mean, spread = grouped.mean(), grouped.std()
    layer = only_layer(fig)
    assert layer["type"].value == "error_bar"
    assert [point["x"] for point in layer["data"]] == ["a", "b", "c"]
    for point in layer["data"]:
        name = point["x"]
        assert point["y"] == pytest.approx(mean[name])
        assert interval(point) == pytest.approx(
            (mean[name] - spread[name], mean[name] + spread[name])
        )
