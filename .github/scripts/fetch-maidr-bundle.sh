#!/usr/bin/env bash
#
# Resolve, download, and verify the bundled ``maidr.js`` and
# ``maidr-math.css`` assets, plus the ``dotpad-sdk.json`` manifest when the
# release ships one.  The tarball's ``maidr.css`` is left behind on purpose:
# since maidr 3.75.1 it is a placeholder with no rules in it, and py-maidr
# stopped shipping it when ``bundled_css_path()`` was removed (#333).
#
# Shared by the release workflow (``release.yml``, release-time refresh) and
# the manual refresh workflow (``update-maidr-js.yml``) so the
# download + integrity-check logic lives in exactly one place and cannot
# drift between the two.
#
# The assets are extracted from the official npm tarball, whose contents are
# verified against the ``dist.integrity`` (SRI) / ``dist.shasum`` hash
# published in the npm registry metadata.  This gives a real supply-chain
# guarantee: a tampered CDN/registry response fails the hash check instead of
# being written into the bundle (and, at release time, shipped to PyPI).
#
# Usage:
#   fetch-maidr-bundle.sh [VERSION] [DEST_DIR]
#
#   VERSION   maidr npm version to fetch.  Resolves the latest published
#             version on npm when empty or omitted.
#   DEST_DIR  directory to write the assets, ``VERSION`` and
#             ``dotpad-sdk.json`` into.  Defaults to ``maidr/static``.
#
# The resolved version is written to ``<DEST_DIR>/VERSION`` and printed as the
# final line of stdout so callers can capture it, e.g.
# ``VERSION=$(fetch-maidr-bundle.sh)``.  All progress output goes to stderr to
# keep stdout limited to the version string.
set -euo pipefail

VERSION="${1:-}"
DEST_DIR="${2:-maidr/static}"

# Overridable so a test can stand in for the registry; nothing in CI sets it.
REGISTRY="${MAIDR_NPM_REGISTRY:-https://registry.npmjs.org/maidr}"

# How long to wait for a version that was just published to show up.
#
# The registry's per-version document lags ``npm publish`` by minutes: maidr
# 4.9.0 was published at 15:16 UTC and ``maidr/4.9.0`` still answered 404 at
# 15:16:18, when the dispatch that publish sent had already started this
# script; the document appeared around 15:26. So a requested version that
# the registry does not know yet is retried, at ``RETRY_DELAY`` seconds
# apart for up to ``MAX_ATTEMPTS`` attempts -- fifteen minutes by default,
# comfortably past the lag seen -- rather than failing the refresh and
# leaving ``main`` on the previous bundle until somebody re-runs it.
# Both overridable so a test can exercise the loop without waiting.
MAX_ATTEMPTS="${MAIDR_FETCH_MAX_ATTEMPTS:-30}"
RETRY_DELAY="${MAIDR_FETCH_RETRY_DELAY:-30}"

if [ -z "$VERSION" ]; then
  VERSION=$(curl -sSfL "$REGISTRY/latest" | jq -r '.version')
fi
if [ -z "$VERSION" ] || [ "$VERSION" = "null" ]; then
  echo "Failed to resolve maidr.js version" >&2
  exit 1
fi

# Validate the version shape before splicing it into any URL.  This rejects
# malformed or hostile values (e.g. a caller-supplied version) so they cannot
# build an unintended request path.
#
# Spelled out as semver's real grammar -- numeric identifiers with no leading
# zeros, then an optional "-prerelease" of non-empty dot-separated
# identifiers, then an optional "+build" -- to stay in step with _VERSION_RE
# in maidr/util/dependencies.py, so this script cannot bundle a version the
# library would refuse to pin.
#
# That parity is enforced, not just asserted here:
# tests/core/test_cdn_version.py::test_shell_guard_matches_the_python_validator
# runs this exact pattern and length cap against the Python validator over a
# shared corpus, so the two cannot silently diverge. The patterns are spelled
# differently on purpose -- bash's [[ =~ ]] takes POSIX ERE, which has no
# (?:...) -- so only a behavioural comparison can check them.
#
# Uses bash's [[ =~ ]] rather than grep because `grep -qE '^...$'` matches if
# *any* line matches, so a VERSION with an embedded newline passed here while
# Python's \Z anchor rejected it. [[ =~ ]] tests the whole string.
#
# This is not a ReDoS fix -- GNU grep -E is DFA-based and does not backtrack,
# whereas glibc regexec does. The catastrophic-backtracking problem was in the
# Python pattern, and was fixed there.
#
# Length is checked first, mirroring _is_valid_version's size-before-shape
# order, so an oversized value never reaches the regex engine.
NUM_ID='0|[1-9][0-9]*'
PRE_ID="0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
VERSION_RE="^($NUM_ID)\.($NUM_ID)\.($NUM_ID)(-($PRE_ID)(\.($PRE_ID))*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$"
if [ "${#VERSION}" -gt 128 ] || ! [[ "$VERSION" =~ $VERSION_RE ]]; then
  echo "Refusing to fetch: '$VERSION' is not a valid maidr version" >&2
  exit 1
fi

echo "Fetching bundled maidr.js v${VERSION} into ${DEST_DIR}" >&2

# Fetch the registry metadata for this exact version to get the tarball URL
# and its published integrity hash, waiting out the publish lag described
# at ``MAX_ATTEMPTS``.  Every failure is retried, not only a 404: the same
# window has answered with a 5xx from a replica that has not caught up, and
# a version that genuinely does not exist costs the same fifteen minutes
# either way, which is cheaper than a refresh missed for a day.
attempt=0
while ! META=$(curl -sSfL "$REGISTRY/$VERSION"); do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge "$MAX_ATTEMPTS" ]; then
    echo "maidr@$VERSION is not on the registry after $attempt attempts; giving up" >&2
    exit 1
  fi
  echo "maidr@$VERSION is not on the registry yet (attempt $attempt of $MAX_ATTEMPTS);" \
    "retrying in ${RETRY_DELAY}s" >&2
  sleep "$RETRY_DELAY"
done
TARBALL=$(printf '%s' "$META" | jq -r '.dist.tarball // empty')
INTEGRITY=$(printf '%s' "$META" | jq -r '.dist.integrity // empty')
SHASUM=$(printf '%s' "$META" | jq -r '.dist.shasum // empty')
if [ -z "$TARBALL" ]; then
  echo "Failed to resolve npm tarball URL for maidr@$VERSION" >&2
  exit 1
fi

WORK=$(mktemp -d)
# shellcheck disable=SC2064  # expand WORK now so the trap removes this dir
trap "rm -rf '$WORK'" EXIT
TGZ="$WORK/maidr.tgz"
curl -sSfL -o "$TGZ" "$TARBALL"

# Verify the tarball against the registry-published hash.  Prefer the SRI
# ``integrity`` field (sha512); fall back to the legacy ``shasum`` (sha1).
if [ -n "$INTEGRITY" ]; then
  ALGO=${INTEGRITY%%-*}
  EXPECTED=${INTEGRITY#*-}
  ACTUAL=$(openssl dgst "-${ALGO}" -binary "$TGZ" | openssl base64 -A)
  if [ "$ACTUAL" != "$EXPECTED" ]; then
    echo "Integrity check failed for maidr@$VERSION tarball ($ALGO)" >&2
    exit 1
  fi
  echo "Verified tarball ${ALGO} integrity" >&2
elif [ -n "$SHASUM" ]; then
  ACTUAL=$(sha1sum "$TGZ" | awk '{print $1}')
  if [ "$ACTUAL" != "$SHASUM" ]; then
    echo "Shasum check failed for maidr@$VERSION tarball" >&2
    exit 1
  fi
  echo "Verified tarball shasum" >&2
else
  echo "No integrity/shasum in registry metadata for maidr@$VERSION" >&2
  exit 1
fi

# Extract the bundled assets from the verified tarball.  npm tarballs place
# published files under ``package/``.
#
# ``maidr-math.css`` is KaTeX, which maidr 3.75.1 split out of ``maidr.css``
# so that pages stop paying ~360 kB for maths they will probably never
# render.  ``maidr.js`` fetches it at runtime, resolved *relative to the URL
# it was itself loaded from* -- so an offline render that ships ``maidr.js``
# without it renders LaTeX in AI chat responses unstyled, quietly, and only
# for readers who opened the chat.  It has to travel with the bundle.
#
# Checked before extracting so a maidr older than 3.75.1 fails with a
# sentence rather than with tar's "Not found in archive".  py-maidr stopped
# linking ``maidr.css`` when that release turned it into a placeholder, so a
# bundle without ``maidr-math.css`` has no stylesheet at all.
#
# Listed into a variable first, then matched from a here-string: under
# ``set -o pipefail`` a ``tar | grep -q`` pipeline reports failure on
# *success*, because grep exits at the first match and tar dies of SIGPIPE.
TARBALL_FILES=$(tar -tzf "$TGZ")
if ! grep -qx 'package/dist/maidr-math.css' <<<"$TARBALL_FILES"; then
  echo "maidr@$VERSION does not ship dist/maidr-math.css." >&2
  echo "py-maidr requires maidr >= 3.75.1; refusing to bundle $VERSION." >&2
  exit 1
fi

tar -xzf "$TGZ" -C "$WORK" \
  package/dist/maidr.js package/dist/maidr-math.css
mkdir -p "$DEST_DIR"
cp "$WORK/package/dist/maidr.js" "$DEST_DIR/maidr.js"
cp "$WORK/package/dist/maidr-math.css" "$DEST_DIR/maidr-math.css"
printf "%s\n" "$VERSION" > "$DEST_DIR/VERSION"

# ``dotpad-sdk.json`` names the DotPad tactile-display SDK ``maidr.js`` is
# pinned to -- version, mirror repository, commit, and the size and digest
# of every file -- and is the single source ``maidr/util/dotpad.py`` reads
# its pins from, so a bundle refresh moves the Python side along with the
# JavaScript one.  Releases before it shipped have no manifest to copy;
# the one already in ``DEST_DIR`` then stays as it is, and the log says so.
if grep -qx 'package/dist/dotpad-sdk.json' <<<"$TARBALL_FILES"; then
  tar -xzf "$TGZ" -C "$WORK" package/dist/dotpad-sdk.json
  cp "$WORK/package/dist/dotpad-sdk.json" "$DEST_DIR/dotpad-sdk.json"
  test -s "$DEST_DIR/dotpad-sdk.json"
  # Everything ``maidr/util/dotpad.py`` reads, down to the shape of each
  # file entry, so a manifest that changed shape upstream fails here
  # rather than reaching an install.  This workflow commits to ``main``
  # and CI does not run on that push, so this check is the gate.
  if ! jq -e '
        def nonempty: type == "string" and length > 0;
        (.version | nonempty)
        and (.repository | nonempty)
        and (.commit | nonempty)
        and (.baseUrl | nonempty)
        and (.module | nonempty)
        and (.assetDir | nonempty)
        and (.files | type == "object")
        and ((.files | length) > 0)
        and (.files | all(.bytes | type == "number" and . > 0))
        and (.files | all(.sha256 | test("^[0-9a-f]{64}$")))
        and (.files | keys | all(
              (test("\\\\") | not)
              and (test("^([/~]|[A-Za-z]:)") | not)
              and (split("/") | all(. != "" and . != "." and . != ".."))
            ))
        and (.files | all(if has("md5")
                          then (.md5 | test("^[0-9a-f]{32}$"))
                          else true end))
      ' \
      "$DEST_DIR/dotpad-sdk.json" >/dev/null; then
    echo "dist/dotpad-sdk.json in maidr@$VERSION is not a DotPad SDK manifest" >&2
    exit 1
  fi
  SDK_VERSION=$(jq -r '.version' "$DEST_DIR/dotpad-sdk.json")
  echo "Copied dist/dotpad-sdk.json (DotPad SDK ${SDK_VERSION})" >&2
else
  echo "maidr@$VERSION ships no dist/dotpad-sdk.json;" \
    "leaving ${DEST_DIR}/dotpad-sdk.json as it is" >&2
fi

# Defense-in-depth sanity checks: non-empty, and not an HTML error page
# masquerading as JS / CSS.  The check is a positive match: fail when the
# payload *starts* with an HTML marker.
test -s "$DEST_DIR/maidr.js"
test -s "$DEST_DIR/maidr-math.css"
test -s "$DEST_DIR/VERSION"
for asset in maidr.js maidr-math.css; do
  if head -c 128 "$DEST_DIR/${asset}" | grep -qiE "^[[:space:]]*<!DOCTYPE|^[[:space:]]*<html"; then
    echo "${asset} looks like an HTML error page" >&2
    exit 1
  fi
done

echo "$VERSION"
