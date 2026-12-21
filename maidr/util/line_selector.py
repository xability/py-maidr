"""The selector that names what a ``Line2D`` drew, and nothing else.

matplotlib's SVG backend writes a line into a group carrying its gid: the
stroke as a ``<path>`` child of the group, and, when the line has markers,
the marker's shape once as a ``<path>`` inside a ``<defs>`` in the same
group, then one ``<use>`` per marker inside a ``<g>`` child::

    <g id="maidr-...">
      <path d="M ... L ..."/>          the stroke, unless linestyle is none
      <defs><path id="m..."/></defs>   the marker template, draws nothing
      <g><use href="#m..."/>...</g>    one per marker
    </g>

The descendant selector ``g[id=...] path`` the line layers used matched the
stroke and the template both. maidr.js's line trace takes a selector's
matches as the series' own marks when there are as many as the series has
points, so a marked line of two points had its first point outlined as the
whole stroke and its second as the template, which draws nothing; and a line
drawn with markers only matched the template alone, whose vertices sit round
the SVG origin, so no point's outline was visible (measured in Chromium
with the bundled maidr.js 4.18.1).
"""

from __future__ import annotations

from typing import Optional

from matplotlib.lines import Line2D

#: How matplotlib normalises every spelling of "no line" and "no marker".
_NOTHING = ("None", "none", "", " ")


def line_selector(gid: str, line: Optional[Line2D] = None) -> str:
    """
    The selector for the marks a line drew in the group ``gid`` names.

    The stroke, as the ``<path>`` child of the group. A line that draws no
    stroke but does draw markers is named by its markers instead, the
    ``<use>`` elements in the group's ``<g>`` child, one per marker: maidr.js
    outlines a series' point on its own mark when the selector matches as
    many marks as the series has points. When it matches fewer (a marker
    skipped for a missing value, or ``markevery``) maidr.js outlines none,
    as it does when nothing matches.

    Parameters
    ----------
    gid : str
        The gid the line was drawn with.
    line : Line2D, optional
        The line itself, to tell a line drawn with markers only from one
        drawn with a stroke. Without it the stroke is named.

    Returns
    -------
    str
        A selector that never matches the marker template in ``<defs>``.
    """
    group = f"g[id='{gid}']"
    if line is not None and _markers_only(line):
        return f"{group} > g > use"
    return f"{group} > path"


def _markers_only(line: Line2D) -> bool:
    """
    Whether a line draws its markers and no stroke.

    Parameters
    ----------
    line : Line2D
        The line.

    Returns
    -------
    bool
        True when the linestyle draws nothing and a marker of some size is
        set, the two tests ``Line2D.draw`` makes.
    """
    no_stroke = line.get_linestyle() in _NOTHING
    marker = line.get_marker()
    has_marker = marker is not None and marker not in _NOTHING
    return no_stroke and has_marker and line.get_markersize() > 0
