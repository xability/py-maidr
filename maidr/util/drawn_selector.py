"""Number a group's children among the ones matplotlib drew, not maidr.js's copies.

maidr.js outlines an element through a copy of it: when a chart takes focus,
each layer's selectors are resolved and every element found gets a hidden
copy, marked ``data-maidr-owned``, inserted straight after it in the same
parent. Layers are resolved one after another, so a selector that counts
siblings -- ``path:nth-of-type(n)``, ``:nth-child(n)`` -- resolved in a
parent where an earlier layer (or an earlier selector of the same list, for
a trace that resolves a list one selector at a time) has already put copies
counts those copies too, and names a copy or the wrong drawn element.

``:nth-child(n of S)`` counts only the children matching ``S``, so with ``S``
excluding the copies it names, at any time, the ``n``-th element matplotlib
drew. In the exported SVG, which holds no copies, it names the same element
as ``S:nth-of-type(n)`` does when every ``S`` is a sibling of the same type.

The ``of S`` form needs Chrome 111, Firefox 113 or Safari 9; the core box
plot's outlier selectors and the rug's already use it.
"""

from __future__ import annotations

#: The attribute maidr.js puts on every copy it makes (``Svg.OWNED_ATTRIBUTE``
#: in maidr.js 4.18.1).
OWNED = "data-maidr-owned"


def nth_drawn(group: str, n: int, tag: str = "path") -> str:
    """
    The ``n``-th drawn ``tag`` child of ``group``, whatever copies sit beside it.

    Parameters
    ----------
    group : str
        A selector for the parent, such as ``g[id='maidr-...']``.
    n : int
        The 1-based position among the drawn ``tag`` children.
    tag : str, default "path"
        The element type the children are written as.

    Returns
    -------
    str
        ``{group} > :nth-child({n} of {tag}:not([data-maidr-owned]))``.
    """
    return f"{group} > :nth-child({n} of {tag}:not([{OWNED}]))"
