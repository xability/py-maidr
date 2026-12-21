"""A typo in ``set_cdn_version()`` must not do nothing, quietly.

``maidr.set_cdn_version("3.74")`` -- a missing patch component -- used to log
a line and was otherwise ignored: the next URL resolved exactly as if no pin
had been set. The caller got no return value, no exception, and a *log* line
they may never see, because logging is not configured by default (#294).
#367 made it warn with a ``FutureWarning``; it now raises ``ValueError``.

The leniency is right for ``MAIDR_CDN_VERSION``. Ambient configuration may be
set by something outside the caller's control -- a CI image, a container
base, a colleague's shell profile -- and crashing on it would be hostile. It
is wrong for an explicit call with a bad argument.

These pin the asymmetry as much as the raise, because the asymmetry is the
part someone reading only one half will think is a bug.
"""

from __future__ import annotations

import logging
import warnings

import pytest

import maidr
from maidr.util import cdn
from maidr.util import warn as warn_module


@pytest.fixture(autouse=True)
def clean():
    """No pin, no cached lookup, and a fresh log-dedup set."""
    cdn.set_cdn_version(None)
    cdn.reset_cdn_version_cache()
    warn_module._warned_keys.clear()
    yield
    cdn.set_cdn_version(None)
    cdn.reset_cdn_version_cache()


#: Values that are neither a semver nor a recognized tag. The last four are
#: the hostile ones from `test_cdn_version.py`; a caller typing those has a
#: bigger problem than a typo, and should still be told.
UNUSABLE = [
    "3.74",
    "not-a-version",
    "v",
    "../../../evil",
    "3.74.0 && rm -rf /",
    "https://evil.example.com/x.js",
    "latest?cb=1",
]

USABLE = ["3.74.0", "v3.74.0", "  3.74.0  ", "bundled", "latest", "LATEST"]


@pytest.mark.parametrize("value", UNUSABLE)
def test_an_unusable_pin_raises_at_the_call(value) -> None:
    """The error names the call, the value and the form that was expected.

    Raised from `set_cdn_version` itself, so the traceback ends on the line
    the caller wrote rather than inside a later render.
    """
    with pytest.raises(ValueError, match=r"set_cdn_version") as excinfo:
        maidr.set_cdn_version(value)

    message = str(excinfo.value)
    assert repr(value) in message
    assert "'3.74.0'" in message
    assert repr(cdn.BUNDLED_TAG) in message
    assert repr(cdn.LATEST_TAG) in message


@pytest.mark.parametrize("value", UNUSABLE)
def test_an_unusable_pin_leaves_the_previous_pin(value, monkeypatch) -> None:
    """A rejected value changes nothing, whether a pin was set or not."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)

    with pytest.raises(ValueError):
        maidr.set_cdn_version(value)
    assert cdn._version_pin() is None

    maidr.set_cdn_version("3.76.0")
    with pytest.raises(ValueError):
        maidr.set_cdn_version(value)
    assert cdn._version_pin() == "3.76.0"


@pytest.mark.parametrize("value", USABLE)
def test_a_usable_pin_is_silent(value) -> None:
    """The overwhelmingly common case says nothing and raises nothing.

    Including the tags and the shapes a caller reasonably writes -- a
    ``v`` prefix, because that is how releases are spelled, and
    surrounding space, because that is what a copy-paste brings with it.
    """
    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        maidr.set_cdn_version(value)

    assert [r for r in records if issubclass(r.category, FutureWarning)] == []


@pytest.mark.parametrize("value", USABLE + UNUSABLE)
def test_the_check_agrees_with_the_normalizer(value) -> None:
    """`set_cdn_version` rejects exactly what a URL build would ignore.

    The call checks with `_is_usable_pin`, which has no side effects, while
    URL builds go through `_normalize_version_pin`. If the two drifted, a
    pin could be accepted here and then silently ignored on every render --
    the very failure the raise exists to prevent -- or refused here though
    it would have worked.
    """
    assert cdn._is_usable_pin(value) is (cdn._normalize_version_pin(value) is not None)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_clearing_the_pin_is_silent(value, monkeypatch) -> None:
    """Clearing is not a mistake.

    A blank string is treated as ``None`` rather than as a malformed pin,
    which is a decision that predates the raise and would look like an
    oversight if it started refusing them.

    The environment variable is removed for the duration: the suite's
    autouse fixture sets it, and with it in place a cleared override
    correctly falls through to it -- so asserting on the *pin* rather
    than on the override would be measuring the fixture.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    maidr.set_cdn_version("3.76.0")

    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        maidr.set_cdn_version(value)

    assert [r for r in records if issubclass(r.category, FutureWarning)] == []
    assert cdn._version_pin() is None


@pytest.mark.parametrize("value", UNUSABLE)
def test_the_environment_variable_stays_lenient(value, monkeypatch, caplog) -> None:
    """The asymmetry, asserted rather than only documented.

    ``MAIDR_CDN_VERSION`` is ambient configuration. Someone whose CI image
    sets it wrongly should get a chart and a log line, not a warning they
    cannot act on from inside their own code, and not an exception.
    """
    cdn.set_cdn_version(None)
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, value)

    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
            resolved = cdn._version_pin()

    assert resolved is None
    assert [r for r in records if issubclass(r.category, FutureWarning)] == []
    assert [r for r in caplog.records if "invalid CDN version pin" in r.message]


def test_a_rejected_pin_is_not_also_logged_as_ignored(caplog) -> None:
    """The raise is the whole message; nothing claims the pin was ignored.

    The URL-build path logs "ignoring invalid CDN version pin", which would
    be false here: the value is refused, not ignored, and the previous pin
    stays. Nor is it a warning first and an error second.
    """
    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter("always")
        with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
            with pytest.raises(ValueError):
                maidr.set_cdn_version("3.74")

    assert records == []
    assert not [r for r in caplog.records if "invalid CDN version pin" in r.message]
