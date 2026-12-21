"""maidr works with neither seaborn, mplfinance nor pandas installed (#94).

seaborn and mplfinance are the ``maidr[seaborn]`` and ``maidr[mplfinance]``
extras, so ``pip install maidr`` installs neither -- nor pandas, which only
ever arrived with them. Every other test runs with all three installed, so
none of them can see a matplotlib chart that reaches for pandas: the
matplotlib violin and ``maidr.volcano`` with names both did, and raised
``ModuleNotFoundError`` in an environment that had only maidr.

Each run hides the three behind shadows whose ``__init__`` raises
``ImportError``, as ``test_collection_survives_missing_extras.py`` does, and
draws and renders charts in a process of its own. The ``bare-install`` job
in ``.github/workflows/ci.yml`` does the same from a real install with no
extras, which this cannot replace: it also proves what is *declared*.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

HIDDEN = ("seaborn", "mplfinance", "pandas")

#: One chart per entry, each drawn on a fresh figure as ``fig, ax`` and then
#: rendered. A failure is reported by name rather than ending the run, so one
#: chart that reaches for pandas does not hide the next.
CHARTS = {
    "bar": "ax.bar(['a', 'b'], [1, 2])",
    "line": "ax.plot([1, 2, 3], [3, 1, 2])",
    "histogram": "ax.hist(np.arange(20.0))",
    "box": "ax.boxplot([[1, 2, 3, 9], [2, 3, 4, 5]])",
    "violin": "ax.violinplot([[1, 2, 3, 4, 9], [2, 3, 4, 5, 6]])",
    "heatmap": "ax.imshow(np.arange(9.0).reshape(3, 3))",
    "volcano with names": (
        "maidr.volcano(ax.scatter([-2.5, 0.1, 3.2], [6.0, 0.4, 8.1]), "
        "significance=1.3, labels=['TP53', np.nan, np.float32('nan')])"
    ),
}

SCRIPT = """
import traceback

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

import maidr

failed = []
for name, draw in CHARTS.items():
    fig, ax = plt.subplots()
    try:
        exec(draw)
        html = str(maidr.render(fig))
        assert "maidr" in html, "no maidr markup"
    except Exception:
        failed.append(name)
        traceback.print_exc()
    plt.close(fig)

print("FAILED", failed)
"""


def test_charts_render_without_seaborn_mplfinance_or_pandas(tmp_path):
    shadows = tmp_path / "shadows"
    for package in HIDDEN:
        (shadows / package).mkdir(parents=True)
        (shadows / package / "__init__.py").write_text(
            f'raise ImportError("{package} is shadowed for this test")\n'
        )

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(shadows), env.get("PYTHONPATH", "")) if p
    )
    preamble = f"CHARTS = {CHARTS!r}\n"
    result = subprocess.run(
        [sys.executable, "-c", preamble + SCRIPT],
        cwd=pathlib.Path(__file__).resolve().parent.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )

    assert result.returncode == 0, result.stderr[-3000:]
    assert "FAILED []" in result.stdout, result.stderr[-3000:]
