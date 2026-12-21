"""The seaborn and mplfinance patches wait for their library to be imported.

``import maidr`` used to import seaborn (~0.8 s) just to wrap it, and
mplfinance -- which brings pandas -- for the same reason, so a script that
only ever draws with matplotlib paid for both. The patches are now applied
from ``wrapt.when_imported`` hooks, which fire at once when the library is
already loaded and at the end of its import otherwise.

That is only a saving if it changes nothing else, so the reading is checked
in both import orders: whichever comes first, the same names end up wrapped
and a seaborn call registers the same layer types. Every check runs in a
fresh interpreter, because by the time any test here runs the suite has
already imported both libraries into this one.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import pytest

_ENV = {**os.environ, "MPLBACKEND": "Agg", "MAIDR_CDN_VERSION": "latest"}


def _run(code: str, *, extra_path: str | None = None) -> subprocess.CompletedProcess:
    env = dict(_ENV)
    if extra_path is not None:
        env["PYTHONPATH"] = os.pathsep.join(
            p for p in (extra_path, env.get("PYTHONPATH")) if p
        )
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", textwrap.dedent(code)],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )


def test_importing_maidr_alone_loads_none_of_the_heavy_optional_libraries():
    """The whole point: a matplotlib-only process does not pay for them."""
    result = _run(
        """
        import json, sys
        import maidr
        print(json.dumps({
            name: name in sys.modules
            for name in ("seaborn", "mplfinance", "pandas", "scipy")
        }))
        """
    )
    assert result.returncode == 0, result.stderr
    loaded = json.loads(result.stdout.strip().splitlines()[-1])
    assert loaded == {
        "seaborn": False,
        "mplfinance": False,
        "pandas": False,
        "scipy": False,
    }


_READ_THE_SEABORN_PATCHES = """
import json, sys
{imports}
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import wrapt
import seaborn.categorical
import seaborn.distributions
import seaborn._core.plot
from maidr.core.figure_manager import FigureManager

def wrapped(obj):
    return isinstance(obj, wrapt.ObjectProxy)

bindings = {{
    "seaborn.histplot": wrapped(seaborn.histplot),
    "seaborn.distributions.histplot": wrapped(seaborn.distributions.histplot),
    "seaborn.barplot": wrapped(seaborn.barplot),
    "_CategoricalPlotter.plot_bars": wrapped(
        seaborn.categorical._CategoricalPlotter.__dict__["plot_bars"]
    ),
    "_DistributionPlotter.plot_univariate_histogram": wrapped(
        seaborn.distributions._DistributionPlotter.__dict__[
            "plot_univariate_histogram"
        ]
    ),
    "seaborn.categorical._default_color": wrapped(
        seaborn.categorical._default_color
    ),
    "Plotter._plot_layer": wrapped(
        seaborn._core.plot.Plotter.__dict__["_plot_layer"]
    ),
}}

df = pd.DataFrame({{
    "g": ["a", "b", "c"] * 4,
    "h": ["x", "y"] * 6,
    "v": np.arange(12.0),
}})
layers = {{}}
for name, draw in {{
    "histplot": lambda ax: seaborn.histplot(df, x="v", hue="h", ax=ax),
    "barplot": lambda ax: seaborn.barplot(df, x="g", y="v", ax=ax, errorbar=None),
    "violinplot": lambda ax: seaborn.violinplot(df, x="g", y="v", ax=ax),
}}.items():
    fig, ax = plt.subplots()
    draw(ax)
    layers[name] = [p.type.value for p in FigureManager.get_maidr(fig).plots]
    plt.close(fig)

print(json.dumps({{"bindings": bindings, "layers": layers}}))
"""


def _read(imports: str) -> dict:
    result = _run(_READ_THE_SEABORN_PATCHES.format(imports=imports))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def seaborn_first() -> dict:
    return _read("import seaborn\nimport maidr")


@pytest.fixture(scope="module")
def maidr_first() -> dict:
    return _read("import maidr\nassert 'seaborn' not in sys.modules\nimport seaborn")


@pytest.mark.parametrize("order", ["seaborn_first", "maidr_first"])
def test_every_seaborn_binding_is_wrapped_whichever_is_imported_first(
    order, request
):
    bindings = request.getfixturevalue(order)["bindings"]
    assert bindings == {name: True for name in bindings}


@pytest.mark.parametrize("order", ["seaborn_first", "maidr_first"])
def test_a_seaborn_call_registers_as_seaborn_whichever_is_imported_first(
    order, request
):
    """Read as seaborn, not merely as the artists matplotlib was handed.

    A hue split ``histplot`` is the sharpest test of it: without the seaborn
    patch it arrives as bars, not as ``hist``.
    """
    layers = request.getfixturevalue(order)["layers"]
    assert layers == {
        "histplot": ["hist", "hist"],
        "barplot": ["bar"],
        "violinplot": ["violin_box", "violin_kde"],
    }


def test_both_orders_read_the_same(seaborn_first, maidr_first):
    assert seaborn_first == maidr_first


@pytest.mark.parametrize(
    "imports",
    [
        pytest.param("import mplfinance, maidr", id="mplfinance_first"),
        pytest.param("import maidr, mplfinance", id="maidr_first"),
    ],
)
def test_the_mplfinance_patches_apply_whichever_is_imported_first(imports):
    result = _run(
        f"""
        import json
        {imports}
        import wrapt
        import mplfinance
        from mplfinance import original_flavor
        print(json.dumps([
            isinstance(mplfinance.plot, wrapt.ObjectProxy),
            isinstance(original_flavor._candlestick, wrapt.ObjectProxy),
        ]))
        """
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [True, True]


@pytest.mark.parametrize(
    "imports",
    [
        pytest.param("import seaborn\nimport maidr", id="seaborn_first"),
        pytest.param("import maidr\nimport seaborn", id="maidr_first"),
    ],
)
def test_an_old_seaborn_is_left_alone_readably(tmp_path, imports):
    """#441's readable message survives the patches being deferred.

    seaborn is the ``maidr[seaborn]`` extra, so an older one installed for
    something else must not break either import. Both succeed, in either
    order, with one warning that names the version and the install that
    fixes it, and seaborn is left unpatched. A stand-in package plays the old
    seaborn, since the suite cannot install one.
    """
    fake = tmp_path / "seaborn"
    fake.mkdir()
    (fake / "__init__.py").write_text('__version__ = "0.12.2"\n')

    lines = imports.splitlines()
    result = _run(
        f"""
        import warnings
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            {lines[0]}
            {lines[1]}
        messages = [str(w.message) for w in caught if "seaborn" in str(w.message)]
        print(len(messages), messages[0] if messages else "")
        """,
        extra_path=str(tmp_path),
    )
    # A patch attempted on the stand-in would raise while wrapping an
    # attribute it lacks, so a clean exit is what shows none was.
    assert result.returncode == 0, result.stderr
    count, message = result.stdout.strip().splitlines()[-1].split(" ", 1)
    assert count == "1", result.stdout
    assert "0.12.2" in message and "seaborn >= 0.13" in message
    assert 'pip install -U "maidr[seaborn]"' in message
