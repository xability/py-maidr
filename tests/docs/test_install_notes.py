"""A docs page that imports seaborn, mplfinance or pandas says how to get it.

``pip install maidr`` installs none of the three: seaborn and mplfinance are
the ``seaborn`` and ``mplfinance`` extras, and pandas, which used to arrive
with them, now arrives only with an extra whose library needs it.  A reader
who copies an example after a plain ``pip install maidr`` meets
``ModuleNotFoundError`` on its first line unless the page names the install
that brings what the example imports.

So every page whose code imports one of them must carry a ``pip install``
that provides it: the extra of that name, an extra whose library depends on
it, or the package itself.  The check reads every fenced Python block, run or
shown, since a reader copies either.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

try:  # pragma: no cover - the import itself is the version check
    import tomllib
except ModuleNotFoundError:  # Python 3.9 and 3.10; this package supports 3.9+
    tomllib = None

DOCS = Path(__file__).parents[2] / "docs"

#: The extras whose libraries install pandas (read from ``uv.lock``): a page
#: that installs one of them has pandas without naming it.
PANDAS_EXTRAS = frozenset(
    {"seaborn", "mplfinance", "plotnine", "streamlit", "gradio", "mlflow"}
)

#: What each import needs a page to install, as the extras and packages that
#: provide it.
PROVIDERS = {
    "seaborn": frozenset({"seaborn"}),
    "mplfinance": frozenset({"mplfinance"}),
    "pandas": PANDAS_EXTRAS | {"pandas"},
}

FENCE = re.compile(r"^```\s*\{?\.?(\w+)")
IMPORT = re.compile(r"^\s*(?:import|from)\s+(seaborn|mplfinance|pandas)\b")
#: An install in inline code, which prose may wrap across a line break, or
#: on a line of its own in a code block.
INSTALL = re.compile(r"`(pip install[^`]*)`|^\s*(pip install[^\n]*)$", re.MULTILINE)
EXTRAS = re.compile(r"maidr\[([^\]]+)\]")
NAME = re.compile(r"[A-Za-z][\w.-]*")

PAGES = sorted(DOCS.rglob("*.qmd"))


def _imports(text: str) -> set[str]:
    """The optional libraries the page's Python blocks import."""
    found: set[str] = set()
    language = None
    for line in text.splitlines():
        if line.startswith("```"):
            opened = FENCE.match(line)
            if language is None and opened:
                language = opened.group(1).lower()
            else:
                language = None
            continue
        if language == "python":
            match = IMPORT.match(line)
            if match:
                found.add(match.group(1))
    return found


def _installed(text: str) -> set[str]:
    """Every extra and package a ``pip install`` on the page names."""
    names: set[str] = set()
    for inline, line in INSTALL.findall(text):
        command = (inline or line)[len("pip install") :]
        for extras in EXTRAS.findall(command):
            names.update(extra.strip() for extra in extras.split(","))
        for word in EXTRAS.sub("", command).split():
            word = word.strip("\"'")
            if word.startswith("-"):
                continue
            name = NAME.match(word)
            if name:
                names.add(name.group())
    return names


def test_the_pages_are_found() -> None:
    importing = [page for page in PAGES if _imports(page.read_text("utf-8"))]
    assert len(importing) >= 10, importing


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(DOCS)))
def test_a_page_installs_what_its_examples_import(page: Path) -> None:
    text = page.read_text("utf-8")
    installed = _installed(text)
    missing = sorted(
        library for library in _imports(text) if not PROVIDERS[library] & installed
    )
    assert not missing, (
        f"{page.relative_to(DOCS)} imports {', '.join(missing)} but no "
        f"`pip install` on it provides {'it' if len(missing) == 1 else 'them'}"
        f"; pip install maidr no longer does"
    )


def test_a_wrapped_install_is_read_whole() -> None:
    text = (
        "Needs networkx (`pip install\nmaidr[networkx]`) and `pip install -U pandas`."
    )
    assert _installed(text) == {"networkx", "pandas"}


@pytest.mark.skipif(tomllib is None, reason="tomllib is Python 3.11+")
def test_the_pandas_extras_are_the_ones_the_lock_says() -> None:
    """``PANDAS_EXTRAS`` is the lockfile's answer, kept in step with it.

    An extra whose library stops depending on pandas, or a new one that
    starts, changes which pages need to name pandas. Skipped on Python 3.9 and
    3.10, which have no ``tomllib``.
    """
    root = DOCS.parent
    with open(root / "pyproject.toml", "rb") as handle:
        extras = tomllib.load(handle)["project"]["optional-dependencies"]
    with open(root / "uv.lock", "rb") as handle:
        packages = {
            package["name"]: package for package in tomllib.load(handle)["package"]
        }

    def brings_pandas(requirement: str) -> bool:
        name = re.split(r"[<>=!~\[; ]", requirement, maxsplit=1)[0].lower()
        package = packages.get(name, {})
        return any(dep["name"] == "pandas" for dep in package.get("dependencies", []))

    from_lock = {
        extra
        for extra, requirements in extras.items()
        if extra not in {"test", "visualization"}
        and any(brings_pandas(requirement) for requirement in requirements)
    }
    assert from_lock == set(PANDAS_EXTRAS)
