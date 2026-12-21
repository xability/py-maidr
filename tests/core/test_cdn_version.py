"""Tests for CDN version resolution.

Emitting the mutable ``maidr@latest`` dist-tag let browsers replay a
week-old ``maidr.js`` (jsDelivr serves that URL with a 7-day
``max-age``).  These tests pin down the fix: ``latest`` is resolved to a
concrete version in Python and the emitted URL carries it, so the
browser's cache key changes on every release.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import warnings
from pathlib import Path

import matplotlib.pyplot as plt
import pytest

import maidr
from maidr.util import bundle_freshness as freshness
from maidr.util import cdn
from maidr.util import dependencies
from maidr.util import warn as warn_module


# `maidr_css_cdn_url` is deprecated (#333) and warns on every call. These tests
# call it incidentally -- as a second helper sharing the version-resolution
# cache with `maidr_js_cdn_url`, which is the property under test -- so the
# warning is noise here rather than the subject. Matched by message, so any
# other FutureWarning still surfaces.
# The message field is matched with ``re.match``, so it is anchored at the
# start.  The leading ``.*`` skips whatever module path the warning happens to
# spell the function with -- that path has changed once already, which silently
# killed this filter -- while the rest stays specific enough to mute only this
# deprecation.  ``test_the_cdn_version_suite_really_silences_the_deprecation``
# in ``test_offline_bundle.py`` fails if it ever stops matching again.
pytestmark = pytest.mark.filterwarnings(
    r"ignore:.*maidr_css_cdn_url\(\) is deprecated:FutureWarning"
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def bar_plot():
    fig, ax = plt.subplots()
    ax.bar(["A", "B", "C"], [1, 2, 3])
    yield fig
    plt.close(fig)


@pytest.fixture
def resolvable(monkeypatch):
    """Allow resolution and stub the network with a recorded response.

    Returns the list of requested URLs so tests can assert how many
    round trips actually happened.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    calls: list[str] = []

    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        return _json_response({"version": "9.9.9", "latest": "9.9.9"})

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)
    yield calls
    cdn.set_cdn_version(None)


class _FakeResponse(io.BytesIO):
    """Minimal ``urlopen`` stand-in supporting the ``with`` protocol."""

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def _json_response(payload: dict) -> _FakeResponse:
    return _FakeResponse(json.dumps(payload).encode("utf-8"))


# ---------------------------------------------------------------------------
# Explicit pins
# ---------------------------------------------------------------------------


def test_set_cdn_version_pins_concrete_version():
    maidr.set_cdn_version("3.74.0")
    assert cdn.get_cdn_version() == "3.74.0"
    assert (
        cdn.maidr_js_cdn_url()
        == "https://cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr.js"
    )
    assert (
        cdn.maidr_css_cdn_url()
        == "https://cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr.css"
    )
    # No render path emits this one -- maidr.js resolves the maths
    # stylesheet against its own URL -- but a page that inlines the bundle
    # has to name it for `window.maidrMathStylesheetUrl`, and it resolves
    # through the same helper as everything else.
    assert (
        cdn.cdn_url(dependencies.MAIDR_MATH_CSS_FILENAME)
        == "https://cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr-math.css"
    )


def test_set_cdn_version_accepts_v_prefix():
    maidr.set_cdn_version("v3.74.0")
    assert cdn.get_cdn_version() == "3.74.0"


def test_set_cdn_version_accepts_prerelease():
    maidr.set_cdn_version("3.74.0-beta.1")
    assert cdn.get_cdn_version() == "3.74.0-beta.1"


def test_latest_tag_opts_out_of_resolution(forbid_network):
    """``latest`` keeps the legacy URL and makes no network request."""
    maidr.set_cdn_version("latest")

    assert cdn.get_cdn_version() == "latest"
    assert cdn.maidr_js_cdn_url() == cdn.MAIDR_JS_CDN_URL


def test_bundled_tag_uses_shipped_version(forbid_network):
    maidr.set_cdn_version("bundled")

    assert cdn.get_cdn_version() == dependencies.maidr_js_version()


def test_bundled_version_file_is_read_once(monkeypatch):
    """Pinning to ``bundled`` must not re-read VERSION per URL build.

    ``_normalize_version_pin`` runs on every URL build — twice per figure
    — so without the cache this would be a package-resource read per
    call for anyone pinning ``bundled`` (e.g. air-gapped CI).
    """
    dependencies.maidr_js_version.cache_clear()
    reads = {"n": 0}
    real_files = dependencies.files

    def counting_files(*args, **kwargs):
        reads["n"] += 1
        return real_files(*args, **kwargs)

    monkeypatch.setattr(dependencies, "files", counting_files)
    try:
        maidr.set_cdn_version("bundled")
        for _ in range(10):
            cdn.maidr_js_cdn_url()
            cdn.maidr_css_cdn_url()
        assert reads["n"] == 1, f"read VERSION {reads['n']} times, expected 1"
    finally:
        # Drop the value cached through the counting stub.
        dependencies.maidr_js_version.cache_clear()


def test_bundled_tag_with_broken_version_stays_offline(monkeypatch, forbid_network):
    """A corrupt bundle must not turn ``bundled`` into a network lookup.

    Choosing ``bundled`` implies staying local, so a missing ``VERSION``
    degrades to ``latest`` rather than resolving over the network.
    """
    monkeypatch.setattr(
        dependencies, "maidr_js_version", lambda: dependencies._UNKNOWN_VERSION
    )
    maidr.set_cdn_version("bundled")

    assert cdn.get_cdn_version() == cdn.LATEST_TAG
    assert cdn.maidr_js_cdn_url() == cdn.MAIDR_JS_CDN_URL


def test_env_var_pins_version(monkeypatch):
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, "3.70.1")
    cdn.set_cdn_version(None)
    assert cdn.get_cdn_version() == "3.70.1"


def test_set_cdn_version_overrides_env_var(monkeypatch):
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, "3.70.1")
    maidr.set_cdn_version("3.74.0")
    assert cdn.get_cdn_version() == "3.74.0"


@pytest.mark.parametrize(
    "version",
    [
        "3.74.0",
        "3.74.0-rc.1",
        "3.74.0+build.5",
        "3.74.0-rc.1+build.5",
        "10.0.123",
    ],
)
def test_version_regex_accepts_real_semver(version):
    assert dependencies._VERSION_RE.match(version)


@pytest.mark.parametrize(
    "version",
    ["3.74", "3.74.0.post1", "v3.74.0", "3.74.0-", "3.74.0+", "", "3.74.0 "],
)
def test_version_regex_rejects_non_semver(version):
    assert dependencies._VERSION_RE.match(version) is None


@pytest.mark.parametrize(
    "pathological",
    [
        # The shape CodeQL flagged: an earlier ``(?:[-+.][0-9A-Za-z.-]+)*``
        # let ``-`` and ``.`` both open the repeated group and appear
        # inside it, giving this input exponentially many parses.
        "9.9.9+" + "--" * 5_000 + "!",
        # Sub-cap variants. The ones above are longer than
        # ``_MAX_VERSION_LEN``, so ``_is_valid_version`` rejects them on
        # size before the pattern ever runs -- only inputs this short can
        # actually reach the regex in production, which is the length the
        # linearity claim has to hold at.
        # Each ends in "!" so the match must fail -- a bare run of hyphens
        # is a legal build identifier and would simply match.
        "9.9.9+" + "-" * 119 + "!",
        "3.74.0-" + "1" * 118 + "!",
        "3.74.0-" + "a1." * 38 + "!",
        "3.74.0-" + "0" * 100 + "a" * 20 + "!",
        "3.74.0-" + "-a" * 58 + "!",
    ],
)
def test_version_regex_does_not_backtrack_catastrophically(pathological):
    """Guard against the ReDoS shape CodeQL flagged.

    Every repetition in the pattern must consume a literal ``.``, which
    appears in no identifier class, so no input has two parses across
    iterations and a rejection is effectively instant.
    """
    start = time.perf_counter()
    assert dependencies._VERSION_RE.match(pathological) is None
    assert time.perf_counter() - start < 1.0, "regex is backtracking"


@pytest.mark.parametrize(
    "version",
    [
        # Empty prerelease identifier. _prerelease_key ranked these as
        # alphanumeric, i.e. *above* every numeric identifier, so a
        # version that slipped through ordered nonsensically.
        "3.74.0-.",
        "3.74.0-a..b",
        "3.74.0-.a",
        # Leading zeros: int() reads "074" as 74, which would make
        # 3.074.0 compare equal to 3.74.0.
        "3.074.0",
        "01.2.3",
        "3.74.0-01",
        # Empty build identifier.
        "3.74.0+.",
        "3.74.0+a..b",
        # Empty suffix bodies.
        "3.74.0-",
        "3.74.0+",
    ],
)
def test_non_semver_shapes_are_rejected(version):
    """The validator and the comparator must both refuse these.

    npm will not publish any of them, so the risk is low — but a shape
    the comparator cannot order sensibly must not reach it, and a version
    the validator accepts is one this library will splice into a URL.
    """
    assert dependencies._is_valid_version(version) is False
    assert dependencies._version_key(version) is None


@pytest.mark.parametrize(
    "version",
    [
        "3.74.0",
        "0.0.0",
        "10.20.30",
        "3.74.0-0",
        "3.74.0-rc.1",
        "3.74.0-alpha",
        "3.74.0-1.2",
        "3.74.0-x-y",
        # A lone hyphen is a legal alphanumeric identifier.
        "3.74.0--",
        "3.74.0+build.5",
        # Build metadata may carry leading zeros; only prereleases may not.
        "3.74.0-rc.1+b.007",
    ],
)
def test_real_semver_is_still_accepted(version):
    """Tightening the grammar must not reject anything npm can publish."""
    assert dependencies._is_valid_version(version) is True
    assert dependencies._version_key(version) is not None


def test_validator_and_comparator_share_one_grammar():
    """``_VERSION_RE`` and ``_RELEASE_RE`` must agree on every input.

    They are built from the same fragments precisely so they cannot
    drift: a looser comparator would order shapes the validator rejects,
    and a looser validator would hand the comparator input it has no
    sensible ordering for.
    """
    candidates = [
        "3.74.0",
        "3.74.0-rc.1",
        "3.74.0+b.1",
        "3.74.0-rc.1+b.1",
        "3.074.0",
        "3.74.0-01",
        "3.74.0-.",
        "3.74.0-",
        "3.74.0",
        "v3.74.0",
        "latest",
        "3.74",
        "3.74.0.1",
        "٣.٧.٤",
        "3.74.0\n",
    ]
    for candidate in candidates:
        by_validator = dependencies._VERSION_RE.match(candidate) is not None
        by_comparator = dependencies._RELEASE_RE.match(candidate) is not None
        assert by_validator == by_comparator, (
            f"{candidate!r}: validator={by_validator} comparator={by_comparator}"
        )


def test_invalid_pin_logs_once_not_once_per_render(resolvable, monkeypatch, caplog):
    """A typo'd pin must not log two lines for every figure rendered.

    Set through ``MAIDR_CDN_VERSION``, the one way left to hold an invalid
    pin: `set_cdn_version` refuses one outright, which
    `test_invalid_pin_is_refused_before_it_reaches_the_url` covers.
    """
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, "3.74")  # missing patch component

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        for _ in range(5):
            cdn.maidr_js_cdn_url()
            cdn.maidr_css_cdn_url()

    complaints = [r for r in caplog.records if "invalid CDN version pin" in r.message]
    assert len(complaints) == 1, f"logged {len(complaints)} times, expected 1"


def test_a_second_bad_pin_still_warns(resolvable, monkeypatch, caplog):
    """Deduplication is per value, so a new mistake stays audible."""

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, "3.74")
        cdn.maidr_js_cdn_url()
        monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, "nonsense")
        cdn.maidr_js_cdn_url()

    complaints = [r for r in caplog.records if "invalid CDN version pin" in r.message]
    assert len(complaints) == 2


def test_warned_keys_stays_bounded(resolvable, monkeypatch):
    """Many distinct bad pins must not grow the dedup set without bound.

    Set through ``MAIDR_CDN_VERSION``, since `set_cdn_version` raises on
    each of them before anything is logged; the subject here is the *log*
    dedup set, which only the lenient environment path still feeds.
    """
    for i in range(warn_module._MAX_WARNED_KEYS * 3):
        monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, f"bad-{i}")
        cdn.maidr_js_cdn_url()

    assert len(warn_module._warned_keys) <= warn_module._MAX_WARNED_KEYS


#: Values that must never be spliced into a CDN URL, however they arrive.
HOSTILE_PINS = [
    "../../../evil",
    "3.74.0/../../other",
    "latest?cb=1",
    "3.74.0 && rm -rf /",
    "https://evil.example.com/x.js",
    "not-a-version",
]


@pytest.mark.parametrize("hostile", HOSTILE_PINS)
def test_invalid_pin_is_refused_before_it_reaches_the_url(hostile, resolvable):
    """An explicit bad pin raises, and so never reaches the CDN URL.

    It says so at the call, which is what #294 asked for: these are the
    values a caller most needs telling about, and the log line they used
    to get is invisible unless logging is configured.  The URL is checked
    as well, so a raise that still stored the value would fail here.
    """
    with pytest.raises(ValueError, match="set_cdn_version"):
        maidr.set_cdn_version(hostile)
    url = cdn.maidr_js_cdn_url()

    assert hostile not in url
    # Nothing was pinned, so normal resolution runs, which the fixture stubs.
    assert url == "https://cdn.jsdelivr.net/npm/maidr@9.9.9/dist/maidr.js"


@pytest.mark.parametrize("hostile", HOSTILE_PINS)
def test_invalid_env_pin_never_reaches_the_url(hostile, resolvable, monkeypatch):
    """A bad ``MAIDR_CDN_VERSION`` is ignored rather than spliced into the URL.

    The lenient half of the asymmetry: ambient configuration is logged and
    ignored, never raised on, and still never trusted as a path segment.
    """
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, hostile)
    url = cdn.maidr_js_cdn_url()

    assert hostile not in url
    # Falls through to normal resolution, which the fixture stubs.
    assert url == "https://cdn.jsdelivr.net/npm/maidr@9.9.9/dist/maidr.js"


def test_no_render_path_references_the_unresolved_constants():
    """The ``@latest`` constants must not leak back into emitted HTML.

    ``MAIDR_JS_CDN_URL`` / ``MAIDR_CSS_CDN_URL`` are kept for backwards
    compatibility and as the lookup's fallback, but a render path that
    reaches for one silently reintroduces the stale-cache bug this module
    exists to fix. Only ``cdn.py``, which now owns them, and the shim in
    ``dependencies.py`` that forwards them, may name them.

    #293 recorded this exclusion as the thing that would need updating
    once a module other than ``dependencies`` owned the constants; the
    ``cdn.py`` cut is that moment, and this is that update.

    This is a text scan, not an import graph, so a mere *mention* — in a
    docstring or a comment — counts as a reference. That is deliberate
    (it needs no AST walk and cannot be defeated by ``getattr``), but it
    means the failure is sometimes about prose rather than about a real
    call, which the message below says out loud.
    """
    package_root = Path(cdn.__file__).resolve().parent.parent
    # Two files may name them: ``cdn.py``, which owns them, and
    # ``dependencies.py``, whose ``_MOVED_TO_CDN`` set lists them so the
    # back-compat shim can forward the old import path. A forwarding list
    # is not a render path, which is what this guard is about.
    allowed = {Path(cdn.__file__).resolve(), Path(dependencies.__file__).resolve()}
    offenders = [
        path.relative_to(package_root).as_posix()
        for path in package_root.rglob("*.py")
        if path.resolve() not in allowed
        and re.search(r"MAIDR_(?:JS|CSS)_CDN_URL", path.read_text(encoding="utf-8"))
    ]
    assert not offenders, (
        f"{offenders} name the unresolved @latest CDN constants; "
        "call maidr_js_cdn_url()/maidr_css_cdn_url()/cdn_url() instead. "
        "This scan matches raw text, so if the hit is only a docstring or "
        "comment mention, reword it rather than loosening the check"
    )


# ---------------------------------------------------------------------------
# Network resolution
# ---------------------------------------------------------------------------


def test_latest_is_resolved_to_a_concrete_version(resolvable):
    assert cdn.get_cdn_version() == "9.9.9"
    assert (
        cdn.maidr_js_cdn_url()
        == "https://cdn.jsdelivr.net/npm/maidr@9.9.9/dist/maidr.js"
    )
    assert len(resolvable) == 1, "resolution should need a single round trip"


def test_resolution_is_cached_for_the_process(resolvable):
    for _ in range(5):
        cdn.maidr_js_cdn_url()
        cdn.maidr_css_cdn_url()

    assert len(resolvable) == 1, "version lookup must not repeat per render"


def test_reset_cache_forces_a_new_lookup(resolvable):
    cdn.get_cdn_version()
    cdn.reset_cdn_version_cache()
    cdn.get_cdn_version()

    assert len(resolvable) == 2


def test_falls_back_to_npm_registry_when_jsdelivr_fails(monkeypatch):
    # `9.9.9` rather than a plausible-looking version, matching every other
    # resolver fixture in this file: an answer below the version this wheel
    # bundles is refused as a downgrade (#297), so a fixture that drifted
    # under the shipped version would stop exercising this path at all.
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    calls: list[str] = []

    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        if "jsdelivr" in request.full_url:
            raise OSError("jsDelivr unreachable")
        return _json_response({"latest": "9.9.9"})

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert cdn.get_cdn_version() == "9.9.9"
    assert len(calls) == 2


def test_offline_falls_back_to_the_bundled_version(monkeypatch):
    """No network: the URL degrades to the version this wheel ships.

    Not to ``@latest``, which was the historical form. That is the mutable
    dist-tag whose seven-day ``Cache-Control`` is the whole of #290, so
    degrading to it meant the fix stopped applying in precisely the case
    it had to survive -- an offline browser could still replay a week-old
    build (#295). The bundled version is immutable and is the copy this
    wheel would have served anyway.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    calls: list[str] = []

    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        raise OSError("network is unreachable")

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert cdn.maidr_js_cdn_url() == (
        "https://cdn.jsdelivr.net/npm/maidr@"
        f"{dependencies.maidr_js_version()}/dist/maidr.js"
    )
    # Failure is cached too, so an offline session does not stall on a
    # doomed request for every figure it renders.
    cdn.maidr_js_cdn_url()
    cdn.maidr_css_cdn_url()
    assert len(calls) == len(cdn._RESOLVER_ENDPOINTS)


def test_non_object_resolver_response_is_unusable(monkeypatch):
    """A JSON array parses fine and answers nothing; it must not crash.

    ``payload.get(key)`` would raise ``AttributeError`` on a list, and
    that exception is re-raised out of the resolver rather than caught,
    so the guard that keeps this a "no answer" rather than a traceback is
    worth pinning.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    def fake_urlopen(request, timeout=None):
        return _json_response([{"version": "9.9.9"}])

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert cdn.get_cdn_version() == dependencies.maidr_js_version()


def test_malformed_resolver_response_falls_back(monkeypatch):
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    def fake_urlopen(request, timeout=None):
        return _FakeResponse(b"<!DOCTYPE html><html>error</html>")

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)
    assert cdn.get_cdn_version() == dependencies.maidr_js_version()


def test_hostile_resolver_version_is_rejected(monkeypatch):
    """A compromised resolver cannot steer the URL at another path."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    def fake_urlopen(request, timeout=None):
        return _json_response({"version": "../../evil", "latest": "../../evil"})

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert cdn.get_cdn_version() == dependencies.maidr_js_version()
    assert "evil" not in cdn.maidr_js_cdn_url()


def test_timeout_env_var_is_honored(monkeypatch):
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, "0.25")
    cdn.set_cdn_version(None)
    seen: list[float | None] = []

    def fake_urlopen(request, timeout=None):
        seen.append(timeout)
        return _json_response({"version": "9.9.9"})

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)
    cdn.get_cdn_version()

    assert len(seen) == 1
    assert 0 < seen[0] <= 0.25


def test_timeout_is_a_total_budget_across_endpoints(monkeypatch):
    """A fallback endpoint must not double how long a first render blocks."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, "2.0")
    cdn.set_cdn_version(None)
    seen: list[float] = []

    def fake_urlopen(request, timeout=None):
        seen.append(timeout)
        # Burn part of the budget, as a blackholed connection would.
        time.sleep(0.2)
        raise OSError("unreachable")

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert cdn.get_cdn_version() == dependencies.maidr_js_version()

    assert len(seen) == len(cdn._RESOLVER_ENDPOINTS)
    # Each attempt gets only what is left of the budget, so the timeouts
    # shrink. This is the deterministic part of the guarantee; a
    # wall-clock assertion would add nothing but CI flakiness, since the
    # budget bounds the timeouts we hand out, not the scheduler.
    assert seen[1] < seen[0] <= 2.0
    assert sum(seen) < 2.0 * len(seen), "timeouts were not sharing a budget"


def test_budget_exhaustion_skips_remaining_endpoints(monkeypatch):
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, "0.15")
    cdn.set_cdn_version(None)
    calls: list[str] = []

    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        time.sleep(0.2)  # spends the whole budget on the first attempt
        raise OSError("unreachable")

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert cdn.get_cdn_version() == dependencies.maidr_js_version()
    assert len(calls) == 1, "second endpoint should be skipped once spent"


@pytest.mark.parametrize("bad", ["", "abc", "-1", "0", "nan", "inf", "-inf"])
def test_invalid_timeout_falls_back_to_default(bad, monkeypatch):
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, bad)
    assert cdn._cdn_timeout() == cdn._DEFAULT_CDN_TIMEOUT


def test_oversized_timeout_is_clamped(monkeypatch, caplog):
    """A millisecond-looking value must not hang the first render.

    ``MAIDR_CDN_TIMEOUT=3000`` read as seconds would block for fifty
    minutes before a plot appeared.
    """
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, "3000")

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        assert cdn._cdn_timeout() == cdn._MAX_CDN_TIMEOUT

    assert any("clamped" in r.message for r in caplog.records), (
        "clamping must be visible, not silent"
    )


def test_timeout_just_under_the_cap_is_honored(monkeypatch):
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, "29")
    assert cdn._cdn_timeout() == 29.0


# ---------------------------------------------------------------------------
# End-to-end: emitted HTML
# ---------------------------------------------------------------------------


def test_save_html_use_cdn_true_emits_versioned_url(bar_plot, tmp_path):
    maidr.set_cdn_version("3.74.0")
    out = tmp_path / "plot.html"
    maidr.save_html(bar_plot, file=str(out), use_cdn=True)

    contents = out.read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr.js" in contents
    assert "maidr@latest" not in contents, (
        "the mutable @latest dist-tag must not survive into the output"
    )
    # The script tag's own URL is what maidr.js resolves maidr-math.css
    # against, so no stylesheet needs emitting -- and maidr.css has been a
    # placeholder with no rules in it since maidr 3.75.1.
    assert "dist/maidr.css" not in contents, (
        "a stylesheet link survived into the CDN output"
    )


def test_save_html_use_cdn_auto_emits_versioned_url(bar_plot, tmp_path):
    maidr.set_cdn_version("3.74.0")
    out = tmp_path / "plot.html"
    maidr.save_html(bar_plot, file=str(out), use_cdn="auto")

    contents = out.read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr.js" in contents
    assert "maidr@latest" not in contents
    # The offline fallback to the bundled copy must still be wired up.
    assert f"lib/maidr-{dependencies.maidr_js_version()}/maidr.js" in contents


def test_render_use_cdn_false_never_resolves(bar_plot, monkeypatch, forbid_network):
    """Offline rendering must not make a version-lookup request."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    maidr.render(bar_plot, use_cdn=False)


def test_dedup_selector_matches_the_emitted_script_src(bar_plot, tmp_path):
    """The ``querySelector`` guard must use the same URL as the ``src``."""
    maidr.set_cdn_version("3.74.0")
    out = tmp_path / "plot.html"
    maidr.save_html(bar_plot, file=str(out), use_cdn=True)

    contents = out.read_text(encoding="utf-8")
    expected = "https://cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr.js"
    assert f'script[src=\\"{expected}\\"]' in contents or (
        f'script[src="{expected}"]' in contents
    )


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------
#
# The module carries three locks and docstrings that reason explicitly
# about GIL versus free-threaded (PEP 703) behavior, but single-threaded
# tests cannot exercise any of it.  These drive real contention with a
# barrier so every thread arrives together, and assert on counts rather
# than timing, so they are deterministic rather than flaky.
#
# Their strength differs, and it is worth being precise about which is
# which.  Only the resolution test can currently fail without its lock:
# it was verified by removing the lock and watching 32 threads each make
# their own request.  The two warning tests below cannot, because their
# critical sections are a few bytecodes of pure Python that CPython does
# not preempt -- measured at 0 races in 40 trials of 32 threads at the
# minimum switch interval.  They are kept as forward-looking guards:
# under a free-threaded build (PEP 703) there is no GIL holding those
# sequences together, which is the case the locks were added for.


def _run_concurrently(target, threads=32):
    """Run ``target`` on ``threads`` threads released simultaneously."""
    barrier = threading.Barrier(threads)
    errors: list[BaseException] = []

    def runner():
        try:
            barrier.wait()
            target()
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    workers = [threading.Thread(target=runner) for _ in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert not errors, f"worker raised: {errors[:3]}"


def test_concurrent_resolution_makes_one_lookup(monkeypatch):
    """Double-checked locking must not let two threads both resolve.

    This one has teeth: with the lock removed, all 32 threads make their
    own request instead of one.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    calls: list[str] = []
    calls_lock = threading.Lock()

    def fake_urlopen(request, timeout=None):
        with calls_lock:
            calls.append(request.full_url)
        # Hold the "connection" open briefly. A real lookup takes
        # milliseconds, and that is exactly the window in which a second
        # thread can enter an unguarded critical section — an instant
        # stub closes the window and makes the test prove nothing.
        time.sleep(0.05)
        return _json_response({"version": "9.9.9", "latest": "9.9.9"})

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    results: list[str] = []
    results_lock = threading.Lock()

    def resolve():
        value = cdn.get_cdn_version()
        with results_lock:
            results.append(value)

    _run_concurrently(resolve)

    assert len(calls) == 1, f"resolved {len(calls)} times under contention"
    assert set(results) == {"9.9.9"}, "threads disagreed on the version"


def test_concurrent_warn_once_emits_once(monkeypatch):
    """``_warn_once`` emits once under contention.

    Cannot fail on CPython without its lock (see the note above), so read
    this as a free-threading guard and a smoke test, not as evidence that
    the lock is load-bearing today.
    """
    monkeypatch.setattr(warn_module, "_warned_keys", set())
    emitted: list[tuple] = []
    emit_lock = threading.Lock()

    def record(*args, **_kwargs):
        with emit_lock:
            emitted.append(args)

    monkeypatch.setattr(warn_module._logger, "warning", record)

    _run_concurrently(lambda: warn_module.warn_once("same-key", "msg"))

    assert len(emitted) == 1, f"emitted {len(emitted)} times, expected 1"


def test_concurrent_staleness_warning_emits_once(monkeypatch):
    """``warn_if_bundle_is_stale`` emits once under contention.

    Same caveat as ``test_concurrent_warn_once_emits_once``: the guarded
    sequence is too short for CPython to preempt, so this earns its keep
    on free-threaded builds rather than here.
    """
    monkeypatch.setattr(freshness, "_bundle_warned", set())
    monkeypatch.setattr(dependencies, "maidr_js_version", lambda: "3.66.1")
    monkeypatch.setattr(cdn, "_resolved_cdn_version", "3.74.0")
    monkeypatch.setattr(cdn, "_resolution_attempted", True)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _run_concurrently(freshness.warn_if_bundle_is_stale)

    stale = [w for w in caught if "bundled copy of maidr.js" in str(w.message)]
    assert len(stale) == 1, f"warned {len(stale)} times, expected 1"


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_blank_pin_clears_rather_than_falling_through(blank, resolvable):
    """A blank pin means "no pin", not "a pin that happens to be unusable"."""
    maidr.set_cdn_version("3.70.1")
    maidr.set_cdn_version(blank)

    assert cdn._cdn_version_override is None
    assert cdn.get_cdn_version() == "9.9.9"


def test_bundle_status_type_is_exported():
    """The return type must be reachable for type hints and isinstance."""
    assert maidr.BundleStatus is freshness.BundleStatus
    assert "BundleStatus" in maidr.__all__


@pytest.mark.parametrize(
    ("lower", "higher"),
    [
        ("3.74.0-rc.1", "3.74.0-rc.2"),
        ("3.74.0-rc.9", "3.74.0-rc.10"),
        ("3.74.0-alpha", "3.74.0-alpha.1"),
        ("3.74.0-alpha.1", "3.74.0-beta"),
        ("3.74.0-1", "3.74.0-alpha"),
        ("3.74.0-rc.1", "3.74.0"),
    ],
)
def test_prerelease_precedence_follows_semver(lower, higher):
    """Semver §11: numeric identifiers compare numerically and rank below
    alphanumeric ones, and a shorter identifier run sorts lower."""
    assert dependencies._version_key(lower) < dependencies._version_key(higher)


def test_build_metadata_is_ignored_for_precedence():
    """Semver §10: build metadata carries no precedence."""
    assert dependencies._version_key("3.74.0+build.1") == dependencies._version_key(
        "3.74.0+build.9"
    )


@pytest.mark.parametrize("bad", ["abc", "-1", "0", "nan", "inf"])
def test_unusable_timeout_is_reported_not_silently_replaced(bad, monkeypatch, caplog):
    """The clamp warns, so the other rejections should too."""
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, bad)

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        assert cdn._cdn_timeout() == cdn._DEFAULT_CDN_TIMEOUT

    assert caplog.records, f"{bad!r} was replaced with the default in silence"


def test_version_regex_rejects_trailing_newline():
    """``$`` would accept this; ``\\Z`` does not.

    The comment claims parity with the shell guard, so a value Python
    accepts and ``grep`` would treat differently is a real divergence.
    """
    assert dependencies._VERSION_RE.match("3.74.0\n") is None


def test_bundle_status_resolves_even_when_pinned_to_latest(monkeypatch):
    """The documented opt-out does not cover ``bundle_status()``.

    ``MAIDR_CDN_VERSION=latest`` stops URL building from resolving, but
    ``bundle_status()`` ignores pins by design — asking what is published
    has no answer otherwise. Pin the behavior so the docs and the code
    cannot drift apart.
    """
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, cdn.LATEST_TAG)
    cdn.set_cdn_version(None)
    calls: list[str] = []

    def fake_urlopen(request, timeout=None):
        calls.append(request.full_url)
        return _json_response({"version": "9.9.9", "latest": "9.9.9"})

    monkeypatch.setattr(cdn, "urlopen", fake_urlopen)

    assert maidr.bundle_status().published == "9.9.9"
    assert calls, "bundle_status() should resolve despite the pin"

    # ...and resolve=False is the way to keep it quiet.
    cdn.reset_cdn_version_cache()
    calls.clear()
    assert maidr.bundle_status(resolve=False).published is None
    assert not calls


@pytest.mark.parametrize("value", ["0.5", "3", "15", "29.9"])
def test_ordinary_timeout_passes_through_untouched(value, monkeypatch, caplog):
    """Between the floor and the cap, the value is used as given.

    The boundaries are covered elsewhere; this closes the loop by
    asserting the common case is neither clamped nor complained about.
    """
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, value)

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        assert cdn._cdn_timeout() == float(value)

    assert not caplog.records, f"{value!r} should be accepted silently"


@pytest.mark.parametrize(
    "hostile",
    ["3.74.0-" + "9" * 5000, "9" * 5000 + ".1.0", "3.74.0+" + "a" * 5000],
)
def test_absurdly_long_versions_are_rejected_before_parsing(hostile):
    """A valid *shape* is not enough; size has to be bounded too.

    ``int()`` raises above CPython's 4300-digit conversion limit, so an
    unbounded numeric field would validate, reach the URL, and then
    explode out of ``render()`` during the staleness comparison.
    """
    assert not dependencies._is_valid_version(hostile)
    assert dependencies._version_key(hostile) is None


def test_version_key_never_raises_on_a_shape_that_slips_through(monkeypatch):
    """Defence in depth: parsing is advisory and must not break a render."""
    monkeypatch.setattr(dependencies, "_MAX_VERSION_LEN", 10_000)
    assert dependencies._version_key("3.74.0-" + "9" * 5000) is None


def test_resolver_response_read_is_capped(monkeypatch):
    """An oversized body must be truncated, not slurped whole."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    requested: list[int | None] = []

    class _HugeResponse(_FakeResponse):
        def read(self, size=-1):  # noqa: D102 - mirrors io.BytesIO
            requested.append(size)
            return super().read(size)

    payload = b'{"version": "9.9.9", "pad": "' + b"x" * (256 * 1024) + b'"}'
    monkeypatch.setattr(
        cdn, "urlopen", lambda request, timeout=None: _HugeResponse(payload)
    )

    cdn.get_cdn_version()

    assert requested and requested[0] == cdn._MAX_RESOLVER_BYTES, (
        f"read the body with size={requested[0]!r}, expected the cap"
    )


def test_non_oserror_from_urlopen_does_not_escape(bar_plot, monkeypatch):
    """The broad ``except`` exists for exactly this; prove it holds.

    ``pytest-socket`` raises ``SocketBlockedError``, which derives from
    ``Exception`` rather than ``OSError``. A narrower handler would let it
    propagate out of ``render()``.
    """

    class SocketBlockedError(Exception):
        pass

    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    def blocked(*_args, **_kwargs):
        raise SocketBlockedError("network access blocked in this environment")

    monkeypatch.setattr(cdn, "urlopen", blocked)

    # Degrades to the bundled version rather than raising, and caches
    # the failure.
    assert cdn.get_cdn_version() == dependencies.maidr_js_version()
    maidr.render(bar_plot, use_cdn="auto")


@pytest.mark.parametrize("raw", ["1e-9", "0.001", "0.05"])
def test_tiny_timeout_is_clamped_to_the_floor(raw, monkeypatch, caplog):
    """A positive-but-unusable budget must not silently restore @latest.

    A value like ``0.05`` -- fifty milliseconds, from someone wanting the
    lookup to be fast -- is positive, so it clears every other guard, and
    no round trip finishes inside it. Every attempt times out, the failure
    is cached once, and every render for the rest of the process emits the
    mutable dist-tag: the bug this module exists to fix, reached through
    configuration rather than through code.
    """
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, raw)

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        assert cdn._cdn_timeout() == cdn._MIN_CDN_TIMEOUT

    assert [r for r in caplog.records if "floor" in r.message], (
        "the clamp must be visible, like the ceiling's"
    )


def test_the_floor_leaves_a_usable_budget_alone(monkeypatch):
    """Only values below the floor are clamped."""
    monkeypatch.setenv(cdn.CDN_TIMEOUT_ENV_VAR, "0.5")
    assert cdn._cdn_timeout() == 0.5


def test_bundled_cdn_url_needs_no_lookup(monkeypatch, forbid_network):
    """``init_notebook`` depends on this being network-free."""
    # The suite pins ``latest`` by default; drop it so the bundled
    # version is what this exercises rather than the pin.
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)

    url = cdn.bundled_cdn_url(dependencies.MAIDR_JS_FILENAME)

    assert f"maidr@{dependencies.maidr_js_version()}/" in url
    assert "maidr@latest" not in url


def test_bundled_cdn_url_honors_an_explicit_pin(monkeypatch, forbid_network):
    """A pin governs these tags too, or one page loads two maidr.js builds.

    ``init_notebook`` emits its tag through :func:`bundled_cdn_url` while
    the iframes it hosts emit theirs through :func:`maidr_js_cdn_url`.
    When the first ignored the pin, a pinned session loaded the *bundled*
    version in the parent document and the *pinned* one in every plot —
    two different builds of maidr.js in one page, and neither the version
    ``set_cdn_version`` documents.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version("3.74.0")

    assert cdn.bundled_cdn_url(dependencies.MAIDR_JS_FILENAME) == (
        "https://cdn.jsdelivr.net/npm/maidr@3.74.0/dist/maidr.js"
    )
    # The two tag-emitting paths agree, which is the property that matters.
    assert cdn.bundled_cdn_url(
        dependencies.MAIDR_JS_FILENAME
    ) == cdn.maidr_js_cdn_url()


def test_bundled_cdn_url_under_a_latest_pin_emits_latest(monkeypatch, forbid_network):
    """``latest`` is a pin like any other: asked for it, emit it."""
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, cdn.LATEST_TAG)

    assert cdn.bundled_cdn_url(
        dependencies.MAIDR_JS_FILENAME
    ) == cdn.MAIDR_JS_CDN_URL


def test_pin_before_the_stylesheet_split_warns_once(monkeypatch, forbid_network, caplog):
    """Pinning back past 3.75.1 loses KaTeX, so say so rather than let it be found.

    py-maidr links no stylesheet: from 3.75.1 the published ``maidr.css``
    is a placeholder and ``maidr.js`` fetches ``maidr-math.css`` itself.
    An older version has neither, so LaTeX in AI chat responses renders
    unstyled while everything else looks fine.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        cdn.set_cdn_version("3.74.0")
        for _ in range(5):
            cdn.maidr_js_cdn_url()

    complaints = [r for r in caplog.records if "predates maidr" in r.message]
    assert len(complaints) == 1, f"warned {len(complaints)} times, expected 1"
    assert cdn._STYLESHEET_SPLIT_VERSION in complaints[0].getMessage()


@pytest.mark.parametrize("pin", ["3.75.1", "3.76.0", "4.0.0", "3.75.2-rc.1"])
def test_pin_at_or_after_the_split_is_silent(pin, monkeypatch, forbid_network, caplog):
    """The warning is about older versions only; newer ones carry the file."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)

    with caplog.at_level(logging.WARNING, logger=warn_module.__name__):
        cdn.set_cdn_version(pin)
        cdn.maidr_js_cdn_url()

    assert not [r for r in caplog.records if "predates maidr" in r.message]


def test_bundled_cdn_url_degrades_when_version_unknown(monkeypatch, forbid_network):
    """With no usable bundled VERSION there is no better offline answer."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    monkeypatch.setattr(
        dependencies, "maidr_js_version", lambda: dependencies._UNKNOWN_VERSION
    )
    assert cdn.bundled_cdn_url(
        dependencies.MAIDR_JS_FILENAME
    ) == cdn.MAIDR_JS_CDN_URL


def test_keyboard_interrupt_does_not_poison_resolution(monkeypatch):
    """Ctrl-C during the first lookup must not disable it for the process.

    The failure cache exists so an offline notebook does not retry a
    doomed request per figure.  A ``KeyboardInterrupt`` is not that: it
    is the user interrupting, and caching it left every later render in
    the process silently emitting ``@latest`` — the exact bug this module
    fixes — with nothing logged.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    calls: list[int] = []

    def interrupt_then_succeed(request, timeout=None):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt("user pressed Ctrl-C mid-lookup")
        return _json_response({"version": "9.9.9", "latest": "9.9.9"})

    monkeypatch.setattr(cdn, "urlopen", interrupt_then_succeed)

    with pytest.raises(KeyboardInterrupt):
        cdn.get_cdn_version()

    assert cdn.get_cdn_version() == "9.9.9", (
        "resolution stayed poisoned after Ctrl-C"
    )


def test_a_real_failure_is_still_cached(monkeypatch):
    """The counterpart: an ordinary exception must not retry per render."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    calls: list[int] = []

    def boom(budget, generation=None):
        calls.append(1)
        raise RuntimeError("resolver is broken in an unexpected way")

    # Raise from the inner helper so the outer handler is what sees it.
    monkeypatch.setattr(cdn, "_fetch_latest_version", boom)

    with pytest.raises(RuntimeError):
        cdn.get_cdn_version()

    cdn.maidr_js_cdn_url()
    cdn.maidr_js_cdn_url()

    assert len(calls) == 1, f"retried the failed lookup {len(calls)} times"


def test_reset_during_a_lookup_is_not_overwritten(monkeypatch):
    """A reset issued mid-request must win over the in-flight answer.

    ``reset_cdn_version_cache`` cannot simply take the fetch lock — that
    would block it for the whole timeout behind the very lookup it is
    abandoning — so it bumps a generation counter instead and the fetcher
    declines to publish a result from a superseded generation.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)

    in_flight = threading.Event()
    may_finish = threading.Event()
    # Both above the bundled version, so neither is refused as a downgrade
    # (#297) -- what is under test here is the generation counter, not the
    # guard.
    versions = iter(["9.9.1", "9.9.2"])

    def slow_urlopen(request, timeout=None):
        version = next(versions)
        if version == "9.9.1":
            in_flight.set()
            may_finish.wait(timeout=5)
        return _json_response({"version": version, "latest": version})

    monkeypatch.setattr(cdn, "urlopen", slow_urlopen)

    result: list[str] = []
    fetcher = threading.Thread(
        target=lambda: result.append(cdn.get_cdn_version())
    )
    fetcher.start()

    assert in_flight.wait(timeout=5), "the lookup never started"
    cdn.reset_cdn_version_cache()
    may_finish.set()
    fetcher.join(timeout=5)

    # The in-flight caller still gets its own answer...
    assert result == ["9.9.1"]
    # ...but it must not have been cached over the reset.
    assert cdn._cached_resolution() is None, (
        "the pre-reset result was published anyway, undoing the reset"
    )
    assert cdn.get_cdn_version() == "9.9.2", (
        "the reset did not force a re-lookup"
    )


def test_a_resolver_answer_older_than_the_bundle_is_refused(monkeypatch):
    """A downgrade answer pins to the bundled version instead (#297).

    The resolver is asked which version is current; nothing about the
    request obliges the answer to be one. A compromised registry, or a
    hostile caching proxy, could name an older-but-well-formed version and
    have it spliced into every CDN URL the page emits.

    Pinning to the bundled version is what makes refusing it a defence:
    degrading to ``@latest`` would ask the CDN to resolve the version --
    the same answer from the same place -- so the guard would be a log
    line rather than a fix.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    monkeypatch.setattr(cdn._deps, "maidr_js_version", lambda: "4.4.0")

    def older(request, timeout=None):
        return _json_response({"version": "1.0.0", "latest": "1.0.0"})

    monkeypatch.setattr(cdn, "urlopen", older)

    assert cdn.get_cdn_version() == "4.4.0"
    assert cdn.LATEST_TAG not in cdn.get_cdn_version()


def test_a_resolver_answer_newer_than_the_bundle_is_used(monkeypatch):
    """The guard must not refuse the case it exists to allow."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    monkeypatch.setattr(cdn._deps, "maidr_js_version", lambda: "4.4.0")
    monkeypatch.setattr(
        cdn,
        "urlopen",
        lambda request, timeout=None: _json_response(
            {"version": "4.5.0", "latest": "4.5.0"}
        ),
    )

    assert cdn.get_cdn_version() == "4.5.0"


def test_the_same_version_is_not_a_downgrade(monkeypatch):
    """Equal is the ordinary steady state, not something to refuse."""
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    monkeypatch.setattr(cdn._deps, "maidr_js_version", lambda: "4.4.0")
    monkeypatch.setattr(
        cdn,
        "urlopen",
        lambda request, timeout=None: _json_response(
            {"version": "4.4.0", "latest": "4.4.0"}
        ),
    )

    assert cdn.get_cdn_version() == "4.4.0"


def test_an_unreadable_bundled_version_leaves_the_answer_alone(monkeypatch):
    """A broken install is not evidence about the resolver.

    With nothing to compare against, refusing would turn every answer into
    a fallback -- and the fallback is the very version that will not read.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    monkeypatch.setattr(cdn._deps, "maidr_js_version", lambda: cdn._UNKNOWN_VERSION)
    monkeypatch.setattr(
        cdn,
        "urlopen",
        lambda request, timeout=None: _json_response(
            {"version": "1.0.0", "latest": "1.0.0"}
        ),
    )

    assert cdn.get_cdn_version() == "1.0.0"


def test_an_explicit_pin_below_the_bundle_is_honored(monkeypatch):
    """A pin is the caller's own decision about their own process.

    `set_cdn_version` and `MAIDR_CDN_VERSION` name a version by hand, so a
    guard there would refuse a downgrade somebody asked for deliberately --
    testing an older build against a newer wheel, most obviously. The guard
    is scoped to the resolver's answer, which nobody asked for by name.
    """
    monkeypatch.setattr(cdn._deps, "maidr_js_version", lambda: "4.4.0")
    maidr.set_cdn_version("1.0.0")

    assert cdn.get_cdn_version() == "1.0.0"


def test_a_downgrade_does_not_reach_the_freshness_report(monkeypatch):
    """`bundle_status()` reports what is published, guard or no guard.

    It exists to say how the bundle compares to what is out there, so
    filtering the published version through a security check would make
    the report lie about the one thing it reports. The guard therefore
    sits on the path that splices a version into a URL, not on the shared
    fetch both callers use.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    monkeypatch.setattr(cdn._deps, "maidr_js_version", lambda: "4.4.0")
    monkeypatch.setattr(
        cdn,
        "urlopen",
        lambda request, timeout=None: _json_response(
            {"version": "1.0.0", "latest": "1.0.0"}
        ),
    )

    status = freshness.bundle_status()

    assert status.published == "1.0.0"
    assert status.bundled == "4.4.0"
    assert cdn.get_cdn_version() == "4.4.0"


def _shell_guard_path() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / ".github"
        / "scripts"
        / "fetch-maidr-bundle.sh"
    )


def test_shell_guard_matches_the_python_validator():
    """The bash guard and ``_is_valid_version`` must agree on every input.

    ``fetch-maidr-bundle.sh`` decides which version gets *bundled into
    the wheel*; ``_is_valid_version`` decides which version the library
    will *pin*. If the shell side were looser, a release could ship a
    bundle the library then refuses to reference.

    The two patterns are necessarily spelled differently — bash's
    ``[[ =~ ]]`` takes POSIX ERE, which has no ``(?:...)`` — so a text
    comparison cannot check them. This runs the real pattern and the
    real length cap out of the script instead, which is what makes the
    parity claim in that file's comments enforced rather than asserted.
    """
    if shutil.which("bash") is None:  # pragma: no cover - CI always has bash
        pytest.skip("bash is required to exercise the shell guard")

    source = _shell_guard_path().read_text(encoding="utf-8")

    cap = re.search(r'\$\{#VERSION\}" -gt ([0-9]+)', source)
    assert cap, "could not find the length cap in the shell guard"
    assert int(cap.group(1)) == dependencies._MAX_VERSION_LEN, (
        "the shell guard's length cap has drifted from _MAX_VERSION_LEN"
    )

    # Re-run the guard's own definitions rather than a copy of them.
    definitions = re.findall(
        r"^(?:NUM_ID|PRE_ID|VERSION_RE)=.*$", source, re.MULTILINE
    )
    assert len(definitions) == 3, f"expected 3 pattern definitions, got {definitions}"

    corpus = [
        # Valid.
        "3.74.0",
        "0.0.0",
        "10.20.30",
        "3.74.0-0",
        "3.74.0-rc.1",
        "3.74.0-alpha",
        "3.74.0-1.2",
        "3.74.0-x-y",
        "3.74.0--",
        "3.74.0+build.5",
        "3.74.0-rc.1+b.007",
        # Invalid shapes.
        "3.074.0",
        "01.2.3",
        "3.74.0-01",
        "3.74.0-.",
        "3.74.0-a..b",
        "3.74.0+.",
        "3.74.0-",
        "3.74.0+",
        "3.74",
        "3.74.0.1",
        "v3.74.0",
        "latest",
        "",
        # Non-ASCII digits: \d would accept these on the Python side and
        # splice a URL that 404s.
        "٣.٧.٤",
        # Embedded and trailing newlines -- the grep-vs-[[ =~ ]] bug.
        "3.74.0\nevil",
        "3.74.0\n",
        # Path and query injection attempts.
        "../../../evil",
        "latest?cb=1",
        "3.74.0/../x",
        "3.74.0 ; rm -rf /",
    ]

    script = "\n".join(
        [
            "set -u",
            *definitions,
            'if [ "${#VERSION}" -gt %d ] || ! [[ "$VERSION" =~ $VERSION_RE ]]; then'
            % dependencies._MAX_VERSION_LEN,
            "  echo invalid",
            "else",
            "  echo valid",
            "fi",
        ]
    )

    mismatches = []
    for candidate in corpus:
        completed = subprocess.run(
            ["bash", "-c", script],
            env={"VERSION": candidate, "PATH": os.environ.get("PATH", "")},
            capture_output=True,
            text=True,
            check=True,
        )
        by_shell = completed.stdout.strip() == "valid"
        by_python = dependencies._is_valid_version(candidate)
        if by_shell != by_python:
            mismatches.append((candidate, by_shell, by_python))

    assert not mismatches, (
        "shell guard and Python validator disagree on "
        f"{[(c, f'shell={s}', f'python={p}') for c, s, p in mismatches]}"
    )


def test_freshness_workflow_imports_resolve():
    """Guard the inline Python in check-bundle-freshness.yml.

    The names are read out of the workflow file rather than hardcoded
    here, so this cannot drift into guarding a different import path than
    the job actually runs -- an earlier version of this test imported
    ``STALE_MINOR_GAP`` from ``maidr.util.dependencies`` while the
    workflow imported it from ``maidr``, leaving the re-export unguarded.

    Nothing else exercises that job until it fires on a schedule, so a
    rename would surface as a red cron run days later.
    """
    workflow = (
        Path(__file__).resolve().parents[2]
        / ".github"
        / "workflows"
        / "check-bundle-freshness.yml"
    )
    source = workflow.read_text(encoding="utf-8")

    imports = re.findall(r"^\s*from maidr import (.+)$", source, re.MULTILINE)
    assert imports, "expected the workflow to import from maidr"

    names = [name.strip() for line in imports for name in line.split(",")]
    for name in names:
        assert hasattr(maidr, name), f"workflow imports maidr.{name}, which is gone"

    assert isinstance(maidr.STALE_MINOR_GAP, int)

    # The attributes the job reads off the status object.
    status = maidr.bundle_status(resolve=False)
    for attribute in ("bundled", "published", "is_stale", "is_behind"):
        assert hasattr(status, attribute)


def test_a_failed_lookup_never_emits_the_mutable_tag(monkeypatch):
    """The point of #295, asserted on the URL rather than on the version.

    ``@latest`` carries a seven-day ``Cache-Control``, which is the whole
    of #290. Degrading to it when the lookup failed meant the fix stopped
    applying in exactly the case it was written to survive: an offline
    browser could still be handed a week-old build.

    Every path is checked, not just the one that regressed, because the
    version is spliced in three places and a fallback that fixed one of
    them would look fixed.
    """
    monkeypatch.delenv(cdn.CDN_VERSION_ENV_VAR, raising=False)
    cdn.set_cdn_version(None)
    monkeypatch.setattr(
        cdn, "urlopen", lambda *_a, **_k: (_ for _ in ()).throw(OSError())
    )

    bundled = dependencies.maidr_js_version()
    urls = [
        cdn.maidr_js_cdn_url(),
        cdn.cdn_url(dependencies.MAIDR_MATH_CSS_FILENAME),
        cdn.bundled_cdn_url(dependencies.MAIDR_JS_FILENAME),
    ]

    for url in urls:
        assert f"maidr@{cdn.LATEST_TAG}/" not in url, url
        assert f"maidr@{bundled}/" in url, url


def test_an_explicit_latest_pin_still_gets_the_mutable_tag(monkeypatch):
    """Asking for ``latest`` is not a failure, and still means ``latest``.

    The fallback moved; the pin did not. Someone who writes
    ``MAIDR_CDN_VERSION=latest`` is deliberately opting out of resolution
    and asking for the mutable tag, and #295 must not take that away --
    it is the documented way to keep the CDN without the lookup.
    """
    monkeypatch.setenv(cdn.CDN_VERSION_ENV_VAR, "latest")
    cdn.set_cdn_version(None)

    assert cdn.get_cdn_version() == cdn.LATEST_TAG
    assert cdn.maidr_js_cdn_url() == cdn.MAIDR_JS_CDN_URL


def test_the_shim_forwards_reads_but_cannot_forward_a_patch():
    """The one thing the back-compat shim does not cover, pinned.

    ``dependencies.__getattr__`` resolves the moved names, so an old
    ``dependencies.get_cdn_version`` still works and is the *same object*.
    It cannot intercept an assignment: ``setattr`` writes straight to the
    module dict, so ``monkeypatch.setattr(dependencies, "urlopen", ...)``
    would set an attribute nothing in ``cdn`` reads -- a patch that
    silently does nothing rather than one that fails.

    That asymmetry is why the moved *state* is deliberately absent from
    ``_MOVED_TO_CDN`` and why the suite patches ``cdn`` directly. Asserted
    rather than described, so a future change that quietly starts
    forwarding writes has to come and edit this.
    """
    assert dependencies.get_cdn_version is cdn.get_cdn_version, "reads forward"
    assert "LATEST_TAG" in dir(dependencies), "and are advertised"

    sentinel = object()
    try:
        dependencies.urlopen = sentinel
        assert cdn.urlopen is not sentinel, (
            "writing to `dependencies` reached `cdn`; if the shim has gained "
            "write-forwarding, the private state can rejoin `_MOVED_TO_CDN` "
            "and this test should say so instead"
        )
    finally:
        del dependencies.urlopen

    assert "urlopen" not in dependencies._MOVED_TO_CDN
