"""
Every iframed render delegates Web Bluetooth, Web Serial and WebHID to the chart
frame.

maidr.js can draw a chart onto a tactile graphics display so a blind reader
feels the plot rather than only hearing it. It reaches a Dot Pad over Bluetooth
or over USB, and a Monarch, in its Braille Terminal, over WebHID; all three APIs
are Permissions-Policy gated.
A frame denied a feature is not told so at the call: the browser may keep the
API object and refuse every request, or drop the object altogether -- Chromium
does one to ``navigator.serial`` and the other to ``navigator.bluetooth`` --
which is why maidr asks Permissions Policy rather than testing for the object.
Either way the reader is told "this browser cannot reach a DotPad", with no way
to tell a policy problem from an unsupported browser.

The feature default is ``self``, so on a served page a same-origin frame
already has them and the attribute changes nothing there. It is the
cross-origin embeddings that need it -- Colab, and any host serving notebook
output from a separate origin. Since both wrappers produce frames that end up
in both kinds of page, both carry the attribute.

A page opened from disk is the case where the attribute can take a feature
away. Its origin is opaque, and a feature named with no allowlist goes to
``'src'`` alone, which matches nothing there (#910). So every feature names
``'self'`` as well as ``'src'``, and that is asserted too.

Every feature is asserted, not just one. They are gated independently, so
granting only Bluetooth would leave a reader on a cable unable to connect for
a reason nothing on the page explains -- and USB is the faster path by a wide
margin, so it is not the marginal case -- and leaving out WebHID would leave a
reader with a Monarch no way in at all.

Asserted on the rendered HTML rather than on a constant, because the constant
holding the right string is not the claim -- the claim is that the attribute
reaches the tag, on both wrappers, for the whole range of titles a chart
arrives with.

Read back through an HTML parser rather than by substring, because the frame
carries the whole chart document in its ``srcdoc``.  Searching the rendered
string would be searching that payload too: ``maidr.js`` contains ``hid`` 150
times (``aria-hidden``, ``hidden`` -- unsurprising in an accessibility bundle)
and ``usb`` once, so a "no other feature is granted" assertion written as a
substring check passes only for as long as the fixture stays a stub, and then
fails for a reason unrelated to any policy regression.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest
from htmltools import tags

from maidr.util.iframe_utils import (
    iframe_title,
    wrap_in_iframe_matplotlib,
    wrap_in_iframe_plotly,
)

WRAPPERS = (wrap_in_iframe_matplotlib, wrap_in_iframe_plotly)


def _html(tag) -> str:
    return str(tag.get_html_string())


class _FirstIframe(HTMLParser):
    """Captures the attributes of the first ``iframe`` start tag."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.attrs: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "iframe" and self.attrs is None:
            self.attrs = {name: value or "" for name, value in attrs}


def _iframe_attrs(rendered: str) -> dict[str, str]:
    """
    Reads the chart frame's own attributes out of the rendered HTML.

    Scoped to the tag rather than the document: the frame carries the entire
    chart -- bundle included -- inside ``srcdoc``, so a substring search over
    the rendered string is a search of that payload as well.

    Parameters
    ----------
    rendered
        The wrapper's rendered HTML.

    Returns
    -------
    dict[str, str]
        The ``iframe`` start tag's attributes.
    """
    parser = _FirstIframe()
    parser.feed(rendered)
    assert parser.attrs is not None, "the wrapper rendered no iframe"
    return parser.attrs


def _allowed_features(rendered: str) -> set[str]:
    """
    Splits the frame's ``allow`` attribute into the features it delegates.

    Parameters
    ----------
    rendered
        The wrapper's rendered HTML.

    Returns
    -------
    set[str]
        One entry per delegated feature, without any allowlist that follows it.
    """
    allow = _iframe_attrs(rendered).get("allow", "")
    return {
        re.split(r"\s+", item.strip())[0] for item in allow.split(";") if item.strip()
    }


class TestTheFrameMayReachATactileDisplay:
    """The attribute reaches the tag, by both wrappers."""

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_the_chart_frame_is_allowed_bluetooth_serial_and_hid(self, wrap) -> None:
        rendered = _html(wrap(tags.div("chart"), "Body mass by species"))

        features = _allowed_features(rendered)

        # These three, and nothing else. They are independently gated, so
        # dropping one leaves that path dead for a reason nothing on the page
        # explains; and delegating a feature cannot exceed what the embedding
        # page holds, but the list should still be the shortest that works --
        # maidr reaches a Dot Pad over Bluetooth or serial and a Monarch over
        # HID only, so `usb`, `camera` and the rest have no business here.
        # Compared as parsed features rather than as the exact string, so
        # reformatting the list cannot quietly lose one.
        assert features == {"bluetooth", "serial", "hid"}

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_an_untitled_chart_is_allowed_them_too(self, wrap) -> None:
        # The delegation has nothing to do with the chart's title, and a
        # reader with a tactile display should not lose it for want of one.
        features = _allowed_features(_html(wrap(tags.div("chart"))))

        assert features == {"bluetooth", "serial", "hid"}

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_the_frame_is_not_sandboxed_into_an_opaque_origin(self, wrap) -> None:
        attrs = _iframe_attrs(_html(wrap(tags.div("chart"), "Body mass by species")))

        # A `sandbox` without `allow-same-origin` gives the frame an opaque
        # origin, and a policy-controlled feature is never delegated to one --
        # the `allow` attribute above would be inert. Nothing sandboxes these
        # frames today; this fails if that changes without the pairing being
        # thought through.
        assert "sandbox" not in attrs

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_the_frame_still_carries_its_own_document(self, wrap) -> None:
        attrs = _iframe_attrs(_html(wrap(tags.div("chart"), "Body mass by species")))

        # `srcdoc` is what keeps the frame same-origin with its host. Serving
        # the same document from a `data:` URL instead would hand it an opaque
        # origin, and no `allow` attribute can grant a feature to one.
        assert "srcdoc" in attrs
        assert "src" not in attrs


def _allowlists(rendered: str) -> dict[str, set[str]]:
    """
    Reads each delegated feature with the origins it is delegated to.

    Parameters
    ----------
    rendered
        The wrapper's rendered HTML.

    Returns
    -------
    dict[str, set[str]]
        Each feature in the frame's ``allow`` attribute, mapped to its
        allowlist.
    """
    allow = _iframe_attrs(rendered).get("allow", "")
    lists = {}
    for item in allow.split(";"):
        feature, *origins = item.split()
        lists[feature] = set(origins)
    return lists


class TestThePageMayBeOpenedFromDisk:
    """No feature is left to ``'src'`` alone (#910)."""

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_every_feature_names_self_as_well_as_src(self, wrap) -> None:
        # A bare feature name means `'src'`, the frame's own origin. On a
        # page opened from disk -- a notebook exported to HTML, say -- that
        # origin is opaque and `'src'` matches nothing, so the frame lost the
        # features the attribute named and maidr greyed out both of its
        # connect buttons. `'self'` is what holds there. `'src'` stays for a
        # page served from another origin.
        lists = _allowlists(_html(wrap(tags.div("chart"), "Body mass by species")))

        assert set(lists) == {"bluetooth", "serial", "hid"}
        for feature, origins in lists.items():
            assert origins == {"'self'", "'src'"}, feature


class TestNothingElseIsDelegated:
    """What the chart says cannot pass for what the frame was granted."""

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_chart_content_cannot_look_like_a_granted_feature(self, wrap) -> None:
        # The frame carries the whole chart document, bundle included, inside
        # `srcdoc`. `maidr.js` alone contains `hid` 150 times (`aria-hidden`,
        # `hidden`) and `usb` once, so reading the delegated features by
        # substring over the rendered string would report features nobody
        # granted -- and would do it only once the fixture grew realistic,
        # long after the test was written. Content that says these words is
        # the case that pins the difference -- for `usb` and the rest now that
        # `hid` is granted in its own right.
        loaded = tags.div(
            "chart",
            tags.span("aria-hidden usb camera microphone geolocation"),
        )

        features = _allowed_features(_html(wrap(loaded, "Body mass by species")))

        assert features == {"bluetooth", "serial", "hid"}


class TestWhatTheGrantCannotBeTurnedAgainst:
    """The strings a caller supplies land in the frame as text, not markup."""

    @pytest.mark.parametrize("wrap", WRAPPERS)
    def test_a_hostile_title_arrives_as_text(self, wrap) -> None:
        # Delegating a device to the frame raises what an injection into it
        # could reach, from the frame's own document to a paired display. The
        # other assumptions the delegation rests on are pinned above; this is
        # the one that turns a markup escape into a device escape. The title
        # is the caller's string that reaches the tag, so it is the one tried.
        hostile = "</iframe><script>alert(1)</script>"

        rendered = _html(wrap(tags.div("chart"), hostile))

        # Never as markup: the closing tag and the script must not surface in
        # the rendered document as themselves, anywhere in it.
        assert "</iframe><script>" not in rendered
        # And as text, whole, where it was meant to go: read back through the
        # parser, the frame's accessible name is the string the caller gave.
        assert _iframe_attrs(rendered)["title"] == iframe_title(hostile)
