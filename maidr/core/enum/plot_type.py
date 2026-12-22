from enum import Enum


class PlotType(str, Enum):
    """An enumeration of plot types supported by MAIDR."""

    BAR = "bar"
    BOX = "box"
    #: A letter-value plot: the box plot's five-number summary generalised to a
    #: variable-depth ladder of quantiles, so a large sample's tails stay
    #: legible instead of collapsing into a whisker and a cloud of dots. A
    #: distinct type because :attr:`BOX` is fixed at one rung, and depth is the
    #: whole point of the chart.
    BOXEN = "boxen"
    #: A scalar field drawn as curves of constant value. The level is a
    #: number here rather than a color -- `QuadContourSet.levels` is the
    #: data, and `get_paths()` gives one path per level -- which is what
    #: separates `Axes.contour` from the same chart in a renderer that keeps
    #: its magnitude only in a fill.
    CONTOUR = "contour"
    COUNT = "count"
    #: Nodes joined by directed edges, each node naming the nodes that feed
    #: it, and grouped in scopes -- a neural network's layers, say, with the
    #: blocks they belong to. Stated as a node list rather than as positions,
    #: because where a box is drawn is layout, not data: the core walks a
    #: scope in topological order and follows edges between nodes.
    #: Registered by the readers that draw one, such as
    #: `maidr.keras.plot_model`. See `docs/stability.qmd` -- experimental.
    DIRECTED_GRAPH = "directed_graph"
    DODGED = "dodged_bar"
    ERRORBAR = "error_bar"
    #: A schedule of intervals in lanes. `Axes.broken_barh` is matplotlib's
    #: gantt chart: one call per lane, drawing that lane's intervals as a
    #: `PolyCollection`, so the shape the trace wants -- a lane and the two
    #: ends of each interval in it -- is what the call was given.
    GANTT = "gantt"
    HEAT = "heat"
    #: A hexagonal bin lattice: the standard answer to an overplotted scatter.
    #: Read as a grid of cells each carrying a count, which is a heatmap --
    #: except that alternate rows are offset by half a cell, so a bin's column
    #: index is not its position and the trace announces centers instead.
    HEXBIN = "hexbin"
    HIST = "hist"
    LINE = "line"
    #: One value per position, each marked and joined to a baseline.
    #: `Axes.stem` is matplotlib's spelling. A distinct type from `BAR`
    #: only in what is drawn at the position -- the core builds both on
    #: `BarTrace` -- and a distinct type from `LINE` in a way that matters:
    #: the marks are not joined to each other, and the baseline is a frame
    #: rather than a series (#574).
    LOLLIPOP = "lollipop"
    #: A filled band between a series and a baseline. Emitted for a single
    #: `stackplot` band, which has nothing stacked on it.
    AREA = "area"
    #: Bands stacked on one another, so a band's height is its own series'
    #: value while its top edge is the running total. A distinct type because
    #: a line layer announces one number per point with nothing to say which
    #: of those two it is.
    STACKED_AREA = "stacked_area"
    #: A stacked area rescaled so every position totals the same, the area
    #: counterpart of :attr:`NORMALIZED`. Distinct for the same reason: a band
    #: is a *share* of its position's total rather than a magnitude, and read
    #: as a plain stack the equal totals look like a property of the data
    #: rather than of the chart.
    NORMALIZED_AREA = "stacked_normalized_area"
    PIE = "pie"
    #: A distribution at each position drawn as nested bands around its
    #: median -- TensorBoard's distributions, a fan chart. Stated as the
    #: quantiles at each position rather than as one line per quantile,
    #: because the bands pair them from the outside in: read as lines, a
    #: reader heard nine series and was told nothing of the spread between
    #: them. Registered by the readers that draw one, such as
    #: `maidr.read_tensorboard_distributions`. See `docs/stability.qmd` --
    #: experimental.
    PERCENTILE_BAND = "percentile_band"
    #: A classifier's precision against its recall, one point per decision
    #: threshold, one curve per classifier or run. A distinct type from
    #: :attr:`ROC` because it is read against a different baseline: a
    #: classifier that guesses keeps the share of positives at every recall,
    #: a level line whose height depends on the data. Read as a line, that
    #: baseline and the average precision were only in the series name.
    #: Registered by the readers that draw one, such as
    #: `maidr.read_tensorboard_pr_curves`. See `docs/stability.qmd` --
    #: experimental.
    PR_CURVE = "pr_curve"
    #: A classifier's true positive rate against its false positive rate, one
    #: point per decision threshold, one curve per classifier. Drawn by
    #: `ax.plot` inside `RocCurveDisplay.plot`, and read as a line it answers
    #: the wrong questions: the min and max are 0 and 1 on every one, each
    #: curve's pitch is scaled to its own range so two classifiers sound
    #: alike, and the area the chart is quoted by is in the legend text and
    #: nowhere a reader is told. See `docs/stability.qmd` -- experimental.
    ROC = "roc"
    #: One distribution per group along a shared value axis, each drawn as a
    #: curve offset down the page so their shapes can be compared -- a
    #: ridgeline. The offset is presentation, so a layer carries each group's
    #: curve on its own terms, and the core pitches every group against the
    #: whole chart rather than its own peak. Registered by the readers that
    #: draw one, such as the TensorBoard histograms reader. See
    #: `docs/stability.qmd` -- experimental.
    RIDGELINE = "ridgeline"
    #: One tick per observation along one axis: where the raw data fell.
    #: Emitted as a scatter until maidr.js gained a trace of its own for it
    #: (xability/maidr#1264), and a distinct type for the reason
    #: xability/maidr#1132 measured -- read as a scatter the pitch axis is the
    #: constant one, so every tick played the same note and the clustering the
    #: chart is drawn to show reached the audio not at all. See
    #: `docs/stability.qmd` -- experimental.
    RUG = "rug"
    #: A Kaplan-Meier curve: the share still free of the event at each time,
    #: dropping in steps as events occur. A distinct type from :attr:`STEP`
    #: for the two facts the figure is read for: which times are censored --
    #: a subject who left without the event, where the curve does not step --
    #: and the median survival, which maidr.js states. Registered by
    #: `maidr.plot_survival` and by lifelines'
    #: `KaplanMeierFitter.plot_survival_function`. See `docs/stability.qmd` --
    #: experimental.
    SURVIVAL = "survival"
    SCATTER = "point"
    STACKED = "stacked_bar"
    NORMALIZED = "stacked_normalized_bar"
    STEP = "step"
    SMOOTH = "smooth"
    CANDLESTICK = "candlestick"
    VIOLIN_KDE = "violin_kde"
    VIOLIN_BOX = "violin_box"
    #: Spokes around a circle, one radius per angle. `RADAR` joins them into
    #: an outline and `POLAR_AREA` fills the wedge between them; a reader
    #: navigates the same spokes either way, which is why the core builds
    #: both on one trace.
    RADAR = "radar"
    POLAR_AREA = "polar_area"
    #: Regions of a map shaded by a value. Stated as a region and its number
    #: rather than as a grid, because a map has no rows and columns -- and
    #: without centroids, which a plotly trace does not carry, it is read as
    #: a list of regions in the order they were declared.
    CHOROPLETH = "choropleth"
    #: Categorical dimensions side by side, with a ribbon between adjacent
    #: ones for every combination that occurs -- a parallel sets diagram.
    #: The same weighted flow :attr:`SANKEY` carries, drawn without a
    #: left-to-right budget, which is why the core builds both on one trace.
    ALLUVIAL = "alluvial"
    #: Weighted flow between nodes, drawn as ribbons whose width is the
    #: magnitude. Stated as one point per link -- the two nodes it joins and
    #: how much moves -- rather than as a series, because the chart is a
    #: graph and there is no grid reading of it.
    SANKEY = "sankey"
    #: A hierarchy drawn as nested rectangles, and the two paintings of the
    #: same tree that differ from it only in shape: concentric rings for a
    #: sunburst, stacked bands for an icicle. Kept apart because the chart
    #: type is announced, and a reader told "treemap" about a sunburst has
    #: been told something false about the picture beside them.
    TREEMAP = "treemap"
    SUNBURST = "sunburst"
    ICICLE = "icicle"
    #: The same hierarchy again, drawn as nodes joined by links rather than as
    #: areas -- the reading maidr.js gives a dendrogram, whose clusters nest
    #: and whose leaves have no size. Emitted for the row and column trees of
    #: `seaborn.clustermap`. See `docs/stability.qmd` -- experimental.
    TREE = "tree"
    #: One measure against a dial, with the range it sits in and -- when the
    #: chart draws one -- the target it is measured against. The one type
    #: here whose payload is a single point rather than a list of them.
    GAUGE = "gauge"
    #: A population shrinking across ordered stages. Read as a bar layer is,
    #: with the one difference that decides whether the chart is legible: the
    #: number a reader wants is the *retention* between adjacent stages
    #: rather than the count, so that is what the core pitches. The counts
    #: are announced alongside it.
    FUNNEL = "funnel"
    #: Nodes joined by links that have no direction: an undirected networkx
    #: graph, or the network of an epistemic network analysis (qeviz). Stated
    #: as a link list, each naming its two ends and optionally its weight,
    #: negative where it is one group's connections minus another's; where a
    #: node is drawn is layout, not data, as it is for :attr:`DIRECTED_GRAPH`,
    #: which is the same drawing with arrows.
    #: See `docs/stability.qmd` -- experimental.
    NETWORK = "network"
    #: One polyline per observation crossing a row of vertical axes, each a
    #: different variable. Structurally a multi-line layer, which is what the
    #: core builds it on -- and a distinct type for the one thing that makes
    #: the chart legible: the columns are not one scale, so a value is
    #: pitched against *its own* axis rather than against the layer.
    PARALLEL = "parallel_coordinates"
    #: A starting value carried to an ending value through a sequence of
    #: signed contributions, each bar floating between the running total
    #: before it and the running total after it. A distinct type from `BAR`
    #: because a step carries two numbers a bar conflates -- the contribution
    #: it made and the total it produced -- and announcing either alone
    #: answers half the question the chart is drawn for.
    WATERFALL = "waterfall"
    #: A cloud of terms whose glyph size is the weight. The chart that carries
    #: real data while being readable only by eye: the weight is drawn as size
    #: and written down nowhere, so a term and its number is the whole of what
    #: it encodes. See `docs/stability.qmd` -- experimental.
    WORD_CLOUD = "word_cloud"
    #: A scatter read through a declared significance threshold: effect size
    #: against significance for a volcano, genomic position against it for a
    #: Manhattan. Each point carries the name of what it is -- a gene, a SNP
    #: -- and, on a Manhattan, the chromosome it sits on, which is what these
    #: charts are read for. Never inferred from a drawing: a scatter is
    #: declared one with `maidr.volcano` or `maidr.manhattan`, which take the
    #: threshold explicitly. See `docs/stability.qmd` -- experimental.
    VOLCANO = "volcano"
    MANHATTAN = "manhattan"

    @property
    def display_name(self) -> str:
        """
        Name for this plot type as a *user* would recognize it.

        A member's value is the MAIDR wire identifier, which does not always
        match what the user called: someone who ran ``ax.scatter`` should be
        told about "scatter", not about ``point``. Use this whenever a plot
        type is named in a message a user reads; use ``.value`` for the schema.

        Returns
        -------
        str
            The user-facing name, falling back to the wire value when the two
            are already the same.
        """
        return _DISPLAY_NAMES.get(self, self.value)


#: Overrides for the members whose wire value is not what a user would call the
#: plot. Members absent here already read naturally (``bar``, ``line``, ...).
#: Both violin layers display as "violin" because they are two layers of one
#: plot, and callers de-duplicate.
_DISPLAY_NAMES = {
    PlotType.DIRECTED_GRAPH: "directed graph",
    PlotType.DODGED: "dodged bar",
    PlotType.ERRORBAR: "error bar",
    PlotType.HEAT: "heatmap",
    PlotType.HIST: "histogram",
    PlotType.SCATTER: "scatter",
    PlotType.NORMALIZED: "100% stacked bar",
    PlotType.STACKED: "stacked bar",
    PlotType.STACKED_AREA: "stacked area",
    PlotType.NORMALIZED_AREA: "100% stacked area",
    PlotType.PARALLEL: "parallel coordinates",
    PlotType.PERCENTILE_BAND: "percentile band",
    PlotType.POLAR_AREA: "polar area",
    PlotType.PR_CURVE: "PR curve",
    PlotType.ROC: "ROC curve",
    PlotType.SURVIVAL: "survival curve",
    PlotType.VIOLIN_BOX: "violin",
    PlotType.VIOLIN_KDE: "violin",
    PlotType.WORD_CLOUD: "word cloud",
}
