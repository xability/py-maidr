"""Write a chart's SVG with attributes on its root, as lxml writes it.

``Maidr._get_svg`` gives the root ``<svg>`` matplotlib wrote its ``id`` and
``maidr`` attributes. Through lxml, that is the whole document parsed and
written out again with ``etree.tostring(root, pretty_print=True,
encoding="unicode")``: a tenth of a large chart's render, for two attributes
on one element (#834). For a chart nothing else is done to,
:func:`with_root_attributes` writes the same string, byte for byte, by
editing the text.

lxml's round trip is not an identity, so the attributes are not simply
spliced in. lxml

- drops the XML declaration and the DOCTYPE, and writes the root element
  alone, followed by a newline;
- writes the root's namespace declarations ahead of its other attributes;
- turns a newline inside an attribute value into a space, as XML's
  attribute-value normalization requires: every path's ``d`` holds them,
  and so does an image's base64 ``xlink:href``;
- writes an attribute value holding a ``"``, which matplotlib single-quotes,
  double-quoted, and ``&apos;`` as ``'``;
- turns ``\\r`` into ``\\n``, and a tab in an attribute value into a space;
- writes a character reference or a ``CDATA`` section as the text it stands
  for, ``<a></a>`` as ``<a/>``, and indents an element whose children are
  elements and nothing else;
- raises on a character XML does not allow, such as a control character in a
  label, on a value or text of ten million bytes or more, and on elements
  nested more than 256 deep.

The text is edited for the first three, which every chart has. A document
holding any of the rest, or anything :func:`is_plain_svg` cannot vouch for,
is left to lxml, so what it wrote, or raised, stays as it was.
``tests/util/test_svg_root.py`` holds the two to the same bytes.

The checks take the document's markup to be what matplotlib's writer makes:
tags that match, names that are well formed. They check all that a chart's
own text, ids and links can put in it.
"""

from __future__ import annotations

import re

import numpy as np

#: What matplotlib writes ahead of the root element.
_PROLOG = (
    '<?xml version="1.0" encoding="utf-8" standalone="no"?>\n'
    '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN"\n'
    '  "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'
)

#: The root's start tag, with values lxml writes as they are.
_ROOT_START = re.compile(r'<svg((?: [A-Za-z_][\w:.-]*="[^"<>&\n]*")*)>\n')

_ROOT_ATTRIBUTE = re.compile(r' ([^=]+)="([^"]*)"')

_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)

#: Straight after a ``>``: an element ended or followed with no text between,
#: which lxml writes as ``<a/>`` or indents; text with a newline anywhere but
#: first, which :data:`_NEWLINE_IN_TAG` would take for one in a tag; or a
#: ``CDATA`` section, a DOCTYPE or a processing instruction.
_UNSAFE_AFTER_TAG = re.compile(r">(?:<|[^<>]+\n|[^<>]*<(?:\?|!(?!--)))")

#: A newline not straight after a ``>``: in a document that passed
#: :func:`is_plain_svg`, one inside an attribute value.
_NEWLINE_IN_TAG = re.compile(r"\n(?<!>\n)")

#: matplotlib indents an element by its depth, at most 64 spaces. A document
#: this deep is left to lxml, which refuses one past 256.
_DEEP = "\n" + " " * 64

#: lxml refuses a value or a text of ten million bytes. A document with a
#: stretch this long without a ``<`` is left to it.
_LONGEST_RUN = 9_000_000


def is_plain_svg(svg: str) -> bool:
    """Whether :func:`with_root_attributes` can write ``svg`` as lxml does.

    Parameters
    ----------
    svg : str
        A document matplotlib's SVG backend wrote.

    Returns
    -------
    bool
        True when lxml would parse ``svg`` and change nothing in it but what
        :func:`with_root_attributes` changes too.
    """
    if not svg.startswith(_PROLOG):
        return False
    root = _ROOT_START.match(svg, len(_PROLOG))
    if root is None:
        return False
    # From the root's ``>``, so its first text is checked as all others are.
    start = root.end() - 2
    if not svg.endswith("\n</svg>\n") or svg.find(_DEEP, start) != -1:
        return False
    if not _has_only_xml_characters(svg, newlines=True):
        return False
    if svg.find("'", start) != -1 and svg.find("='", start) != -1:
        return False
    if svg.find("&", start) != -1 and svg.count("&", start) != sum(
        svg.count(entity, start) for entity in ("&amp;", "&lt;", "&gt;")
    ):
        return False
    for comment in _COMMENT.findall(svg, start):
        if any(c in comment for c in "<>\n") or "--" in comment:
            return False
        if comment.endswith("-"):
            return False
    # Every ``<`` and ``>`` is then markup: none in a value or a text.
    if svg.count("<", start) + 1 != svg.count(">", start):
        return False
    if _UNSAFE_AFTER_TAG.search(svg, start):
        return False
    return _runs_are_short(svg, start)


def with_root_attributes(svg: str, attributes: dict[str, str]) -> str | None:
    """Write ``svg`` with ``attributes`` on its root, as lxml writes it.

    Parameters
    ----------
    svg : str
        A document that passed :func:`is_plain_svg`.
    attributes : dict of str to str
        The attributes to set, in order. One the root has already keeps its
        place.

    Returns
    -------
    str or None
        What ``etree.tostring(root, pretty_print=True, encoding="unicode")``
        writes for the parsed document with the attributes set. None when a
        value holds a character lxml would escape as a reference, or refuse.
    """
    root = _ROOT_START.match(svg, len(_PROLOG))
    if root is None:
        raise ValueError("not a document is_plain_svg passes")
    namespaces = {}
    written = {}
    for name, value in _ROOT_ATTRIBUTE.findall(root.group(1)):
        if name == "xmlns" or name.startswith("xmlns:"):
            namespaces[name] = value
        else:
            written[name] = value
    for name, value in attributes.items():
        if not _has_only_xml_characters(value, newlines=False):
            return None
        written[name] = (
            value.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )
    start_tag = "".join(
        f' {name}="{value}"' for name, value in {**namespaces, **written}.items()
    )
    # From the root's ``>``, which the first newline is checked against.
    rest = _NEWLINE_IN_TAG.sub(" ", svg[root.end() - 2 :])
    return f"<svg{start_tag}{rest}"


def _has_only_xml_characters(text: str, newlines: bool) -> bool:
    """Whether ``text`` holds no control character, nor anything XML refuses.

    A tab and a carriage return count as control characters, since lxml
    changes both. A newline does only when ``newlines`` is False.
    """
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        # A lone surrogate, which lxml cannot be given either.
        return False
    if not text.isascii() and ("\ufffe" in text or "\uffff" in text):
        return False
    codes = np.frombuffer(data, dtype=np.uint8)
    allowed = np.count_nonzero(codes == ord("\n")) if newlines else 0
    return bool(np.count_nonzero(codes < 0x20) == allowed)


def _runs_are_short(svg: str, start: int) -> bool:
    """Whether no stretch of ``svg`` after ``start`` without a ``<`` is long.

    A value, a text or a comment lxml would refuse as too long lies in one.
    """
    # In characters, which outside ASCII are as many as four bytes each.
    limit = _LONGEST_RUN if svg.isascii() else _LONGEST_RUN // 4
    while len(svg) - start > limit:
        start = svg.rfind("<", start + 1, start + limit + 1)
        if start == -1:
            return False
    return True
