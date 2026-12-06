"""A test's ``rcParams`` changes do not reach the next test.

``mplfinance.plot`` applies its style to the global ``rcParams`` and leaves it
there (``axes.grid``, ``grid.color`` and ``image.cmap`` among them). Before the
autouse ``_restore_rcparams`` fixture in ``tests/conftest.py``, every test
that ran after the first mplfinance test in the process drew under that
style, and a pixel check in ``test_pcolorfast_cell_names.py`` read a white
grid line as a cell (#996).

The two tests run in file order: the first changes the style, the second
checks that it starts from the style the first one started from.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd
import pytest

import maidr  # noqa: F401  (installs the patches)


@pytest.fixture(scope="module")
def baseline() -> dict:
    """The ``rcParams`` right before this module's first test.

    Taken when the first test starts, not when the module is imported:
    collecting other modules may still change keys such as
    ``backend_fallback`` after this one is imported. ``backend`` is left out,
    since ``rc_context`` leaves it to the tests that switch it. Both tests
    need mplfinance, so without it both are skipped together.
    """
    pytest.importorskip("mplfinance")
    return {
        key: value for key, value in matplotlib.rcParams.items() if key != "backend"
    }


def test_mplfinance_leaves_its_style_in_rcparams(baseline: dict) -> None:
    """The leak the fixture exists for, still there in mplfinance."""
    import mplfinance as mpf

    index = pd.date_range("2024-01-01", periods=5, freq="D")
    prices = pd.DataFrame(
        {
            "Open": np.arange(5.0) + 10,
            "High": np.arange(5.0) + 12,
            "Low": np.arange(5.0) + 9,
            "Close": np.arange(5.0) + 11,
        },
        index=index,
    )
    mpf.plot(prices, type="candle", returnfig=True)

    changed = {
        key for key, value in baseline.items() if matplotlib.rcParams[key] != value
    }
    assert {"axes.grid", "grid.color", "image.cmap"} <= changed


def test_the_next_test_starts_from_the_style_before_it(baseline: dict) -> None:
    changed = sorted(
        key for key, value in baseline.items() if matplotlib.rcParams[key] != value
    )

    assert changed == []
