# Every seaborn patch below is applied from a `wrapt.when_imported("seaborn")`
# hook rather than at import time, so a process that never imports seaborn
# never pays for loading it (~0.8 s of `import maidr`), and a process without
# seaborn installed -- it is the `maidr[seaborn]` extra, not a requirement --
# never needs it. The hooks fire in the order they are registered,
# immediately when seaborn is already loaded and at the end of
# `import seaborn` otherwise -- so `import seaborn; import maidr` and
# `import maidr; import seaborn` patch the same names in the same order.
#
# Each is registered through `when_seaborn_imported`, which checks the
# version first: the modules below wrap seaborn internals by name, and on a
# seaborn too old to have them `wrapt` raises an AttributeError that names
# neither seaborn nor a version (#441). An old seaborn is instead left
# unpatched with one warning that says what to install, so it never breaks
# `import seaborn` for someone not using it with maidr.

# Import all patches to ensure they are applied
from . import (  # noqa: F401
    areaplot,
    barplot,
    boxenplot,
    boxplot,
    clear,
    clustermap,
    colorbar,
    contour,
    correlogram,
    errorbar,
    eventplot,
    fillbetween,
    filled_density,
    gantt,
    grid_panel,
    heatmap,
    hexbin,
    highlight,
    histogram,
    lineplot,
    stem,
    stripplot,
    pieplot,
    pointplot,
    scatterplot,
    triplot,
    spanplot,
    stairs,
    regplot,
    rugplot,
    kdeplot,
    candlestick,
    mplfinance,
    violinplot,
    seaborn_objects,
    seaborn_probe,
    roc,
    pr_curve,
    survival,
    network_graph,
    wordcloud,
)

# Records which Bokeh graphs `from_networkx` makes from a directed graph, read
# by `maidr/bokeh/layers.py`; a post-import hook, so Bokeh stays unimported.
from maidr.bokeh import graph as _bokeh_graph  # noqa: E402, F401
