"""
The clusters a heatmap's rows and columns are grouped into, as MAIDR reads them.

A cluster is a run of neighbouring rows or columns with one name. maidr.js
reads one name per column in ``data.xClusters`` and one per row in
``data.yClusters``, ``None`` where a row or column belongs to none. This module
turns what an author hands over (``row_clusters=`` and ``col_clusters=``) into
that list, one entry per row or column of the data as it was passed. Putting
the list in the drawn order is left to the caller, who knows it.

Only a wrong value is reported here, never raised: a chart that draws without
its clusters is better than one that does not draw.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence, Set
from numbers import Integral, Real
from typing import Any

import numpy as np

from maidr.util.caller_warning import warn_at_caller

#: MAIDR's own keywords, which no plotting library knows.
ROW_CLUSTERS = "row_clusters"
COL_CLUSTERS = "col_clusters"

#: What each keyword names one entry of, for a warning.
_NOUNS = {ROW_CLUSTERS: "row", COL_CLUSTERS: "column"}


def is_count(value: Any) -> bool:
    """
    Whether ``value`` asks for a number of clusters rather than naming them.

    Parameters
    ----------
    value : Any
        What the caller passed.

    Returns
    -------
    bool
        True for a Python or NumPy integer that is not a boolean.
    """
    return isinstance(value, Integral) and not isinstance(value, bool)


def is_pandas(value: Any, kind: str) -> bool:
    """
    Whether ``value`` is a pandas object of one kind, without importing pandas.

    pandas is not a dependency of maidr, and a caller who has one of its
    objects has imported it already.

    Parameters
    ----------
    value : Any
        The object.
    kind : str
        The class, ``"Series"`` or ``"DataFrame"``.

    Returns
    -------
    bool
        True when it is one.
    """
    cls = getattr(sys.modules.get("pandas"), kind, None)
    return cls is not None and isinstance(value, cls)


def _is_missing(value: Any) -> bool:
    """
    Whether a name is ``None``, a NaN, a NaT or pandas' ``NA``.

    Parameters
    ----------
    value : Any
        One entry of what the caller passed.

    Returns
    -------
    bool
        True when there is no name.
    """
    if value is None or type(value).__name__ in ("NAType", "NaTType"):
        return True
    return isinstance(value, Real) and value != value


def cluster_name(value: Any) -> str | None:
    """
    One cluster's name as text, or ``None`` for a row or column in no cluster.

    Parameters
    ----------
    value : Any
        The name the caller gave: ``None``, a missing value and an empty
        string mean no cluster.

    Returns
    -------
    str or None
        The name. A whole float is written as an integer, since pandas turns
        a column of integers into floats when one entry is missing.
    """
    if _is_missing(value):
        return None
    if isinstance(value, Real) and not isinstance(value, Integral):
        number = float(value)
        return str(int(number)) if number.is_integer() else str(number)
    return str(value).strip() or None


def warn_ignored(keyword: str, why: str) -> None:
    """
    Say that a clusters keyword was ignored, at the caller's own line.

    Parameters
    ----------
    keyword : str
        :data:`ROW_CLUSTERS` or :data:`COL_CLUSTERS`.
    why : str
        What is wrong with the value.
    """
    warn_at_caller(
        f"maidr: `{keyword}` was ignored: {why}.", through=("seaborn", "matplotlib")
    )


def resolve_clusters(
    value: Any,
    count: int,
    keyword: str,
    labels: Sequence[Any] | None = None,
) -> list[str | None] | None:
    """
    One cluster name per row or column, in the order of the data as passed.

    Parameters
    ----------
    value : Any
        A list, array or index with one name per row or column; a pandas
        Series, aligned by label when its index holds the data's labels and
        read in order otherwise; or a mapping of label to name.
    count : int
        How many rows or columns the data has.
    keyword : str
        The keyword the value was passed as, for the warning.
    labels : sequence, optional
        The data's own row or column labels, which a Series or a mapping is
        looked up by.

    Returns
    -------
    list of (str or None) or None
        ``count`` names, or ``None`` when there is no cluster: nothing was
        passed, no row or column is in one, or the value cannot be read, which
        is warned about.
    """
    if value is None:
        return None
    noun = _NOUNS[keyword]
    if is_count(value):
        warn_ignored(
            keyword,
            "a number of clusters is read only by `seaborn.clustermap`, which "
            f"has a tree to cut; pass one name per {noun}",
        )
        return None

    if is_pandas(value, "Series"):
        value = _aligned(value, labels)
    if isinstance(value, Mapping):
        names = [_looked_up(value, label) for label in labels or ()]
        if len(names) != count or all(name is None for name in names):
            warn_ignored(keyword, f"none of its keys is the label of a {noun}")
            return None
        return names

    if (
        isinstance(value, (str, bytes, Set))
        or is_pandas(value, "DataFrame")
        or not hasattr(value, "__iter__")
        or getattr(value, "ndim", 1) != 1
    ):
        warn_ignored(keyword, f"it is not a list of one name per {noun}")
        return None
    names = [cluster_name(entry) for entry in value]
    if len(names) != count:
        warn_ignored(
            keyword, f"it has {len(names)} entries for {count} {noun}(s) of data"
        )
        return None
    return names if any(name is not None for name in names) else None


def _aligned(series: Any, labels: Sequence[Any] | None) -> Any:
    """
    A Series as a mapping when its index names the data, else as its values.

    Parameters
    ----------
    series : pandas.Series
        The names the caller gave.
    labels : sequence or None
        The data's own labels.

    Returns
    -------
    dict or list
        ``{label: name}`` when the index holds the data's labels, all of them
        or, for an index the caller chose, some. The values in order when it
        holds none, when it repeats a label, when it is the data's own index,
        and when it is only the ``0, 1, 2, ...`` pandas gives a Series by
        default.
    """
    in_order = list(series)
    if labels is None or not series.index.is_unique or list(series.index) == [*labels]:
        return in_order
    held = [label in series.index for label in labels]
    default = list(series.index) == list(range(len(series)))
    if all(held) or (any(held) and not default):
        return dict(zip(series.index, in_order))
    return in_order


def _looked_up(names: Mapping, label: Any) -> str | None:
    """
    The cluster a mapping puts one row or column in.

    Parameters
    ----------
    names : Mapping
        Label to cluster name.
    label : Any
        The row's or column's label, looked up as it is and then as text.

    Returns
    -------
    str or None
        The cluster's name, or ``None`` when the mapping does not name it.
    """
    for key in (label, str(label)):
        if key in names:
            return cluster_name(names[key])
    return None


def cut_linkage(linkage: Any, leaves: Sequence[int], count: int) -> list[str] | None:
    """
    Cut a tree into ``count`` clusters, named in the order they are drawn.

    The clusters are what is joined after the first ``n - count`` merges, as
    R's ``cutree(k=)`` and scipy's ``cut_tree`` make them, so there are exactly
    ``count`` of them even where merges tie on their distance; scipy's
    ``fcluster`` gives fewer there. Each is a subtree, so its leaves are always
    neighbours in the drawn order.

    Parameters
    ----------
    linkage : array-like
        The ``(n - 1, 4)`` linkage matrix.
    leaves : sequence of int
        The original index of each leaf, in drawn order.
    count : int
        How many clusters to cut into.

    Returns
    -------
    list of str or None
        ``"Cluster 1"``, ``"Cluster 2"``, ... for each original index, or
        ``None`` when there are not between 1 and ``n`` clusters to make.
    """
    total = len(leaves)
    if not 1 <= count <= total:
        return None
    members = {leaf: [leaf] for leaf in range(total)}
    merges = np.asarray(linkage, dtype=float)[: total - count]
    for row, (left, right, *_rest) in enumerate(merges):
        members[total + row] = members.pop(int(left)) + members.pop(int(right))
    cluster_of = {leaf: node for node, held in members.items() for leaf in held}
    order = dict.fromkeys(cluster_of[int(leaf)] for leaf in leaves)
    number = {node: at for at, node in enumerate(order, start=1)}
    return [f"Cluster {number[cluster_of[leaf]]}" for leaf in range(total)]
