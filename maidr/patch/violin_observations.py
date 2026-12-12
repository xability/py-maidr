"""Read the observations ``seaborn.violinplot`` draws inside each violin.

``inner="point"`` draws one dot per observation on the violin's centre line
and ``inner="stick"`` one segment per observation across the violin. Both
are drawn inside ``_CategoricalPlotter.plot_violins``, under the internal
context the violin patch sets, so the ``Axes.scatter`` patch declines the
dots and nothing reads the segments. ``maidr/patch/violinplot.py`` calls
:func:`register_inner_observations` once per panel to read them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Collection, List, NamedTuple, Optional

import numpy as np
import numpy.ma as ma
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection, PathCollection

from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.maidr_plot import GROUP_NAME
from maidr.core.plot.scatterplot import DRAWN_POINTS
from maidr.core.plot.violin_sticks import ViolinStickPlot, read_sticks
from maidr.util.mixin import LineExtractorMixin

if TYPE_CHECKING:
    import pandas as pd

#: How closely a drawn value must agree with the observation it marks.
#: Relative only: seaborn draws the observations it read, exactly on a linear
#: axis and through ``10 ** log10(value)`` on a logarithmic one.
_SAME_VALUE = 1e-9


class _Violin(NamedTuple):
    """One violin seaborn drew: who it is and the observations it holds."""

    category: Optional[str]
    name: Optional[str]
    values: np.ndarray


class _Marks(NamedTuple):
    """One collection of inner marks: where it sits and what it marks."""

    collection: Any
    position: float
    values: List[float]


def inner_marks(inner: Any) -> str | None:
    """
    Which per-observation marks an ``inner=`` value draws, if any.

    Tested by prefix because seaborn does: ``plot_violins`` validates
    ``inner`` with ``prefix=True`` and branches on ``inner.startswith``, so
    ``"points"`` and ``"sticks"`` draw what ``"point"`` and ``"stick"`` do.

    Parameters
    ----------
    inner : Any
        The ``inner`` argument of ``plot_violins``.

    Returns
    -------
    str or None
        ``"point"``, ``"stick"``, or ``None`` for every other value
        (``"box"``, ``"quart"``, ``None``), which this module does not read.
    """
    if not isinstance(inner, str):
        return None
    for kind in ("point", "stick"):
        if inner.startswith(kind):
            return kind
    return None


def _violins(panel: pd.DataFrame, plotter: Any) -> list[_Violin]:
    """
    The violins one panel holds, in the order seaborn drew them.

    Read from ``plotter.plot_data`` the way ``violinplot._panel_groups``
    reads it (seaborn 0.13.2; see :func:`_pair` for what happens when a
    later seaborn no longer matches), with two differences. The category and the hue level are kept
    apart, because each drawn collection is matched to one of them. And a
    violin drawn with a hue but no category
    (``sns.violinplot(df, y="v", hue="h")``) is one violin per hue level
    here, where ``_panel_groups`` reports a single group.

    A layer is named after its violin the way the ``violin_box`` layer names
    a box: the category, or ``f"{category}_{hue}"`` when a hue splits it, or
    the hue level when there is no category. A single ungrouped violin has
    no name, which is how ``stripplot`` leaves the same chart.

    Parameters
    ----------
    panel : pandas.DataFrame
        One panel's rows of ``plot_data``.
    plotter : Any
        The ``_CategoricalPlotter``, for its orientation and levels.

    Returns
    -------
    list of _Violin
        One entry per combination that holds a finite observation. Empty
        when the panel has no numeric measurement.
    """
    # Imported here: `maidr.patch.violinplot` imports this module.
    from maidr.patch.violinplot import _levels

    orient = getattr(plotter, "orient", "x")
    category_column = "y" if orient == "y" else "x"
    value_column = "x" if orient == "y" else "y"

    columns = set(panel.columns)
    if value_column not in columns:
        return []

    levels = getattr(plotter, "var_levels", None) or {}
    variables = getattr(plotter, "variables", None) or {}

    categories: list = [None]
    if category_column in columns:
        declared = _levels(levels.get(category_column), panel[category_column])
        # `scale_categorical` invents the category axis of a violin drawn
        # without one and fills it with the empty string; see
        # `violinplot._panel_groups`.
        invented = variables.get(category_column) is None and declared == [""]
        if not invented:
            categories = declared

    hues: list = [None]
    hue_is_category = False
    if "hue" in columns:
        hues = _levels(levels.get("hue"), panel["hue"])
        hue_is_category = categories != [None] and _restates(
            panel["hue"], panel[category_column]
        )

    violins: list[_Violin] = []
    for category in categories:
        for hue in hues:
            rows = panel[value_column].notna()
            if category is not None:
                rows &= panel[category_column] == category
            if hue is not None:
                rows &= panel["hue"] == hue
            try:
                values = panel.loc[rows, value_column].to_numpy(dtype=float)
            except (TypeError, ValueError):
                # Not numbers as stored (dates, for one), so the drawn
                # coordinates cannot be compared with them.
                return []
            # seaborn drops an infinite observation with the missing ones.
            values = np.sort(values[np.isfinite(values)])
            if not len(values):
                continue

            if category is None:
                name = None if hue is None else str(hue)
            elif hue is None or hue_is_category:
                name = str(category)
            else:
                name = f"{category}_{hue}"
            violins.append(
                _Violin(None if category is None else str(category), name, values)
            )
    return violins


def _restates(hue: pd.Series, category: pd.Series) -> bool:
    """
    Whether the hue of every row is that row's category.

    seaborn's idiom for coloring each violin, ``hue="g"`` beside ``x="g"``,
    and what it does itself with wide-form data, where both variables are
    the column names. The violins are then the categories, and a name that
    joined the two would read "a_a".

    Compared row by row rather than by the variables' names, which are both
    ``None`` for wide-form data. As strings, because seaborn has already
    turned the category column into strings and left the hue as it was.

    Parameters
    ----------
    hue, category : pandas.Series
        The two columns of one panel of ``plot_data``.

    Returns
    -------
    bool
        True when no row that has both gives them different values.
    """
    both = hue.notna() & category.notna()
    return bool((hue[both].astype(str) == category[both].astype(str)).all())


def _read_points(collection: PathCollection, along_y: bool) -> _Marks | None:
    """
    The position and observations of one violin's dots.

    Measured on seaborn 0.13.2: ``inner="point"`` hands ``Axes.scatter`` one
    category position repeated for every observation, so the dots of one
    violin share that coordinate exactly.

    Parameters
    ----------
    collection : PathCollection
        The dots of one violin.
    along_y : bool
        True when the observations lie along y (a vertical violin).

    Returns
    -------
    _Marks or None
        ``None`` when a dot has a non-finite coordinate or the dots do not
        share one position, which is not what a violin draws.
    """
    offsets = np.asarray(ma.getdata(collection.get_offsets()), dtype=float)
    offsets = offsets.reshape(-1, 2)
    if not len(offsets) or not np.all(np.isfinite(offsets)):
        return None

    value_column = 1 if along_y else 0
    across = offsets[:, 1 - value_column]
    if np.ptp(across) != 0:
        return None
    return _Marks(collection, float(across[0]), offsets[:, value_column].tolist())


def _read_sticks(
    collection: LineCollection, along_y: bool, split: bool
) -> _Marks | None:
    """
    The position and observations of one violin's sticks.

    Parameters
    ----------
    collection : LineCollection
        The sticks of one violin.
    along_y : bool
        True when the observations lie along y (a vertical violin).
    split : bool
        Whether the call drew half violins.

    Returns
    -------
    _Marks or None
        ``None`` when :func:`~maidr.core.plot.violin_sticks.read_sticks`
        declines the collection.
    """
    read = read_sticks(collection, along_y, split)
    if read is None:
        return None
    return _Marks(collection, read[0], read[1])


def _pair(
    marks: list[_Marks], violins: list[_Violin], ax: Axes, along_y: bool
) -> list[_Violin] | None:
    """
    The violin each collection of marks belongs to.

    Paired by what the marks state rather than by draw order: a collection
    is the violin's whose observations it marks, value for value, and where
    the category axis names its ticks, whose category is the tick the marks
    sit at. Draw order decides only between violins that hold the same
    observations in the same category, where either answer reads the same
    values.

    A violin may have no collection. seaborn draws a group with no variance
    as a flat line and no inner marks, measured on ``[5, 5, 5]``.

    Measured on seaborn 0.13.2, and dependent on two things a later release
    could change: the frame :func:`_violins` reads (``plot_data``,
    ``var_levels``, ``variables``, ``orient``, which
    ``tests/core/test_seaborn_floor.py`` lists as runtime internals) and one
    collection of marks per violin. Neither is assumed. If a collection's
    values match no violin of that frame, this returns ``None`` and the
    caller leaves the panel with its density layer; nothing raises.

    Parameters
    ----------
    marks : list of _Marks
        The collections read, in draw order.
    violins : list of _Violin
        The violins of the panel, in seaborn's order.
    ax : Axes
        The panel, for its category tick names.
    along_y : bool
        True when the observations lie along y (a vertical violin).

    Returns
    -------
    list of _Violin or None
        One violin per collection, or ``None`` when a collection matches no
        violin that is still unpaired.
    """
    ticks = LineExtractorMixin._category_tick_labels(ax, "x" if along_y else "y")
    taken: set[int] = set()
    paired: list[_Violin] = []
    for read in marks:
        drawn = np.sort(np.asarray(read.values, dtype=float))
        at = LineExtractorMixin._named_coordinate(read.position, ticks)
        found = None
        for index, violin in enumerate(violins):
            if index in taken or len(violin.values) != len(drawn):
                continue
            if not np.allclose(violin.values, drawn, rtol=_SAME_VALUE, atol=0.0):
                continue
            # The tick the marks sit at must be the violin's own category.
            # A numeric axis names no tick, and there the observations alone
            # decide.
            if isinstance(at, str) and violin.category not in (None, at):
                continue
            found = index
            break
        if found is None:
            return None
        taken.add(found)
        paired.append(violins[found])
    return paired


def register_inner_observations(
    ax: Axes,
    panel: pd.DataFrame,
    plotter: Any,
    inner: Any,
    drawn: Collection[Any],
    split: bool,
) -> None:
    """
    Register the observations drawn inside one panel's violins.

    One ``point`` layer per violin, in draw order, stating one value per
    observation at the violin's position on the category axis:

    - ``inner="point"`` is read by the scatter layer from the dots
      themselves, as ``stripplot`` reads a category's dots, and named after
      the violin;
    - ``inner="stick"`` is read by
      :class:`~maidr.core.plot.violin_sticks.ViolinStickPlot`, which states
      the same points for the sticks and leaves their width, the density, to
      the ``violin_kde`` layer.

    Only collections this call added are read, so a scatter already on the
    axes is not claimed. All of a panel's inner marks are read or none are:
    when one collection cannot be read or paired with its violin, the panel
    keeps only the density layer, as before, rather than stating the
    observations of some violins and not others.

    Parameters
    ----------
    ax : Axes
        The panel the violins were drawn on.
    panel : pandas.DataFrame
        The panel's rows of ``plotter.plot_data``.
    plotter : Any
        The ``_CategoricalPlotter`` that drew them.
    inner : Any
        The ``inner`` argument of ``plot_violins``.
    drawn : Collection
        The collections this call added to ``ax``, by identity.
    split : bool
        The ``split`` argument of ``plot_violins``.
    """
    kind = inner_marks(inner)
    if kind is None:
        return

    along_y = getattr(plotter, "orient", "x") != "y"
    wanted = PathCollection if kind == "point" else LineCollection
    own = {id(collection) for collection in drawn}
    # Filtered out of the axes' own list so the layers follow draw order.
    collections = [
        collection
        for collection in ax.collections
        if id(collection) in own and isinstance(collection, wanted)
    ]
    if not collections:
        return

    marks: list[_Marks] = []
    for collection in collections:
        read = (
            _read_points(collection, along_y)
            if kind == "point"
            else _read_sticks(collection, along_y, split)
        )
        if read is None:
            return
        marks.append(read)

    paired = _pair(marks, _violins(panel, plotter), ax, along_y)
    if paired is None:
        return

    for read, violin in zip(marks, paired):
        named = {GROUP_NAME: violin.name} if violin.name else {}
        if kind == "point":
            FigureManager.create_maidr(
                ax, PlotType.SCATTER, **{DRAWN_POINTS: read.collection, **named}
            )
        else:
            FigureManager.add_plot(
                ViolinStickPlot(
                    ax, read.collection, read.position, read.values, along_y, **named
                )
            )
