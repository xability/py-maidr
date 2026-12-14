"""An unsupported seaborn must be left alone, and say so (#441, #94).

The patches wrap seaborn internals by name, and the ones under
``_CategoricalPlotter`` arrived in 0.13. On an older seaborn the failure
used to be::

    AttributeError: type object '_CategoricalPlotter' has no attribute 'plot_bars'

raised while ``maidr.patch`` was being imported -- so before any of the
user's own code ran, naming neither seaborn nor a version.

seaborn is now the ``maidr[seaborn]`` extra, so pip enforces the floor only
for someone who asked for it, and an old seaborn installed for something
else must keep importing. So the check warns once and the patches are
skipped, rather than ``import seaborn`` raising.

Reproduced against a real seaborn 0.12.2 before the first check existed;
these tests drive the check itself, since the suite runs on a supported
seaborn and cannot install an unsupported one to prove it.
"""

from __future__ import annotations

import sys
import types
import warnings

import pytest

from maidr.patch import _seaborn_version
from maidr.patch._seaborn_version import (
    MIN_SEABORN,
    check_seaborn_version,
    when_seaborn_imported,
)
from maidr.util.seaborn_version import parse as _parse


@pytest.fixture(autouse=True)
def _not_yet_warned(monkeypatch):
    """Each test starts as a process that has not warned yet."""
    monkeypatch.setattr(_seaborn_version, "_warned", False)


class TestParsingAVersion:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("0.13.2", (0, 13)),
            ("0.12.2", (0, 12)),
            ("1.0", (1, 0)),
            ("0.14.0.dev0", (0, 14)),
            ("0.13.2rc1", (0, 13)),
        ],
    )
    def test_it_reads_the_leading_numbers(self, text, expected):
        assert _parse(text) == expected

    @pytest.mark.parametrize("text", ["", "unknown", "v0.13"])
    def test_an_unreadable_version_yields_nothing(self, text):
        """Tolerated rather than guessed at.

        A version string this cannot read must not become a second, more
        confusing import failure than the one being replaced -- so it
        parses to nothing and the check lets the import proceed.
        """
        assert _parse(text) == ()


class TestTheCheck:
    @staticmethod
    def _with_seaborn(monkeypatch, version):
        module = types.ModuleType("seaborn")
        if version is not None:
            module.__version__ = version
        monkeypatch.setitem(sys.modules, "seaborn", module)

    def test_a_supported_seaborn_passes(self, monkeypatch):
        self._with_seaborn(monkeypatch, "0.13.2")
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert check_seaborn_version() is True

    def test_a_newer_seaborn_passes(self, monkeypatch):
        self._with_seaborn(monkeypatch, "0.14.0")
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert check_seaborn_version() is True

    def test_an_old_seaborn_warns_rather_than_raises(self, monkeypatch):
        self._with_seaborn(monkeypatch, "0.12.2")
        with pytest.warns(UserWarning) as caught:
            assert check_seaborn_version() is False

        message = str(caught[0].message)
        # What is installed, what is needed, and how to fix it -- the three
        # things the AttributeError this replaced did not say.
        assert "0.12.2" in message
        assert "0.13" in message
        assert 'pip install -U "maidr[seaborn]"' in message
        assert "unpatched" in message

    def test_an_old_seaborn_warns_once(self, monkeypatch):
        """One warning per process, however many patch modules ask.

        Every seaborn patch module runs the check from its own hook, so a
        warning per call would print the same sentence a dozen times out
        of one ``import seaborn``.
        """
        self._with_seaborn(monkeypatch, "0.12.2")
        with pytest.warns(UserWarning) as caught:
            for _ in range(5):
                assert check_seaborn_version() is False

        assert len(caught) == 1

    def test_an_unreadable_version_is_allowed_through(self, monkeypatch):
        """Better a later, specific failure than a wrong early one.

        Skipping the patches on a version string we merely failed to parse
        would quietly cost installs that work their seaborn support.
        """
        self._with_seaborn(monkeypatch, "not-a-version")
        assert check_seaborn_version() is True

    def test_a_seaborn_with_no_version_attribute_is_allowed_through(
        self, monkeypatch
    ):
        self._with_seaborn(monkeypatch, None)
        assert check_seaborn_version() is True


class TestTheGate:
    """`when_seaborn_imported` runs a patch only on a supported seaborn."""

    @staticmethod
    def _register_against(monkeypatch, version):
        """Register a hook with seaborn already "imported" at ``version``.

        ``wrapt`` runs a hook at once when its module is already in
        ``sys.modules``, which is the ``import seaborn; import maidr`` order.
        """
        module = types.ModuleType("seaborn")
        module.__version__ = version
        monkeypatch.setitem(sys.modules, "seaborn", module)

        calls = []

        def hook(seaborn):
            calls.append(seaborn)

        # Returned unchanged, so the decorated name is still the patch.
        assert when_seaborn_imported(hook) is hook
        return module, calls

    def test_a_supported_seaborn_is_patched(self, monkeypatch):
        module, calls = self._register_against(monkeypatch, "0.13.2")

        assert calls == [module]

    def test_an_old_seaborn_is_left_unpatched_with_a_warning(self, monkeypatch):
        with pytest.warns(UserWarning, match="unpatched"):
            _, calls = self._register_against(monkeypatch, "0.12.2")

        assert calls == []


def test_the_floor_matches_what_the_package_declares():
    """The check and `pyproject.toml` have to agree.

    Two floors that drift apart give the worst of both: an extra that
    installs a version the code then leaves unpatched, or the reverse.
    """
    import pathlib
    import re

    text = (pathlib.Path(__file__).parents[2] / "pyproject.toml").read_text()
    declared = set(re.findall(r'"seaborn>=([0-9.]+)"', text))

    expected = ".".join(str(part) for part in MIN_SEABORN)
    assert declared == {expected}, (
        f"pyproject declares seaborn floors {sorted(declared)}; the import "
        f"check enforces {expected}"
    )


@pytest.mark.parametrize(
    "imports",
    ["import maidr; import seaborn", "import seaborn; import maidr"],
    ids=["maidr-first", "seaborn-first"],
)
def test_an_old_seaborn_still_imports_in_either_order(tmp_path, imports):
    """The case #94 is about, end to end, in a process of its own.

    A seaborn below the floor -- here a stand-in that has a version and
    none of the internals the patches wrap, as 0.12 lacks them -- has to
    import beside maidr whichever comes first, with one warning saying
    why maidr left it alone. Before, the first patch's ``wrapt`` lookup
    raised out of whichever import came second.
    """
    import os
    import subprocess

    package = tmp_path / "seaborn"
    package.mkdir()
    (package / "__init__.py").write_text('__version__ = "0.12.2"\n')

    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), *sys.path]))
    script = f"{imports}; import seaborn; print(seaborn.__version__)"
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0.12.2"
    assert result.stderr.count("left seaborn unpatched") == 1, result.stderr
