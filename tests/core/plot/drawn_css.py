"""Read the ``:nth-child(n of S)`` selectors in the exported SVG.

Selectors that count a group's children count only the ones matplotlib drew,
as ``:nth-child(n of path:not([data-maidr-owned]))`` (see
:mod:`maidr.util.drawn_selector`), so that the copies maidr.js puts beside
an element to outline it are never counted. ``lxml.cssselect`` does not
parse ``:nth-child(n of S)``. The exported SVG holds no copy, and there the
form names the same element as ``path:nth-of-type(n)``; the page itself is
checked by the browser tests.
"""

from __future__ import annotations

import re

_DRAWN = re.compile(r":nth-child\((\d+) of (\w+):not\(\[data-maidr-owned\]\)\)")
_NUMBER = re.compile(r"(?:nth-of-type\(|:nth-child\()(\d+)")


def for_cssselect(selector: str) -> str:
    """
    The selector with each ``:nth-child(n of TAG:not([...]))`` as ``TAG:nth-of-type(n)``.

    Parameters
    ----------
    selector : str
        A selector a layer emitted.

    Returns
    -------
    str
        A selector ``lxml.cssselect`` parses, naming the same element in the
        exported SVG.
    """
    return _DRAWN.sub(r"\2:nth-of-type(\1)", selector)


def drawn_number(selector: str) -> int:
    """
    The position a positional selector names, in either form.

    Parameters
    ----------
    selector : str
        A selector ending in ``path:nth-of-type(n)`` or
        ``:nth-child(n of path:not([...]))``.

    Returns
    -------
    int
        ``n``.
    """
    found = _NUMBER.findall(selector)
    assert found, selector
    return int(found[-1])
