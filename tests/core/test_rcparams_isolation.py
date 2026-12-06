"""A test's ``rcParams`` changes do not reach the next test.

``mplfinance.plot`` applies its style to the global ``rcParams`` and leaves it
there (24 keys, ``axes.grid`` and ``image.cmap`` among them). Before the
autouse ``_restore_rcparams`` fixture in ``tests/conftest.py``, every test
that ran after the first mplfinance test in the process drew under that
style, and a pixel check in ``test_pcolorfast_cell_names.py`` read a white
grid line as a cell (#996).

The two tests run in file order: the first changes the style, the second
checks that it starts from the style the process had before.
"""

from __future__ import annotations

import matplotlib
import numpy as np
import pandas as pd
import pytest

import maidr  # noqa: F401  (installs the patches)

#: The style before any test in this module ran; ``backend`` aside, which
#: ``rc_context`` leaves to the tests that switch it.
_BEFORE = {key: value for key, value in matplotlib.rcParams.items() if key != "backend"}


def test_mplfinance_leaves_its_style_in_rcparams() -> None:
    """The leak the fixture exists for, still there in mplfinance."""
    mpf = pytest.importorskip("mplfinance")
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

    assert matplotlib.rcParams["axes.grid"] != _BEFORE["axes.grid"]


def test_the_next_test_starts_from_the_style_before_it() -> None:
    changed = sorted(
        key for key, value in _BEFORE.items() if matplotlib.rcParams[key] != value
    )

    assert changed == []
