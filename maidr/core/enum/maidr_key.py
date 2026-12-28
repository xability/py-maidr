from enum import Enum


class MaidrKey(str, Enum):
    # Maidr info keys.
    ID = "id"
    ORIENTATION = "orientation"
    SELECTOR = "selectors"
    TYPE = "type"
    #: The chart's starting value for the reader's Hover Mode setting:
    #: "pointermove", "click" or "off". Top-level only, and left out unless
    #: the author set one; see :mod:`maidr.util.hover_mode`.
    HOVER_MODE = "hoverMode"

    # Plot data keys.
    AXES = "axes"
    DATA = "data"
    FORMAT = "format"
    POINTS = "points"
    NODES = "nodes"
    LEVEL = "level"
    X = "x"
    Y = "y"

    # Plot legend keys.
    CAPTION = "caption"
    LABEL = "label"
    #: What this layer *is*, when a figure holds several of a kind: the hue
    #: group a split scatter reads, say. Distinct from `TITLE`, which names
    #: the chart and is carried by every layer of a figure alike
    #: (xability/maidr#828).
    NAME = "name"
    SUBTITLE = "subtitle"
    TITLE = "title"

    # Box plot keys.
    LOWER_OUTLIER = "lowerOutliers"
    MIN = "min"
    MAX = "max"
    MEAN = "mean"
    Q1 = "q1"
    Q2 = "q2"
    Q3 = "q3"
    UPPER_OUTLIER = "upperOutliers"
    IQ = "iq"
    MEDIAN = "median"

    # Boxen (letter-value) plot keys. A rung is a pair of quantiles symmetric
    # about the median, named by its *tail* probability -- `p = 0.25` spans the
    # middle half, `p = 0.125` the middle three quarters -- which is how the
    # letter-value literature defines it and how seaborn reports it.
    LEVELS = "levels"
    P = "p"
    LO = "lo"
    HI = "hi"
    # A boxen distribution's selectors: the group of its ladder, and the marks
    # of its outliers, both sides.
    LADDER = "ladder"
    OUTLIERS = "outliers"

    # Grouped bar, heatmap, and z-axis keys.
    Z = "z"
    #: A scatter point's category, apart from a numeric `z`, and the layer's
    #: legend for it: the variable's name and its levels in legend order
    #: (xability/maidr#1938). `LEVELS` above is the list's key.
    Z_GROUP = "zGroup"
    SCATTER_GROUPS = "scatterGroups"
    LABELS = "labels"
    #: The cluster each column and each row of a heatmap is in, one name (or
    #: ``None``) per entry of `X` and of `Y`. Left out where there is none;
    #: see :mod:`maidr.util.heat_clusters`.
    X_CLUSTERS = "xClusters"
    Y_CLUSTERS = "yClusters"
    DOM_MAPPING = "domMapping"

    # Scatter plot grid navigation keys.
    TICK_STEP = "tickStep"
    #: ``"log"`` on an axis drawn on a logarithmic scale of any base: the grid
    #: is then cut evenly along the axis as drawn.
    SCALE = "scale"

    # Hexbin keys. A bin carries its center and how many points fell in it.
    COUNT = "count"

    # Step plot keys. The per-point ordinal level name reuses LABEL above.
    STEP_DIRECTION = "stepDirection"

    # Pie keys. Where the first slice begins, in degrees clockwise from
    # 12 o'clock, and which way round the dial the slices follow one another
    # from there. The renderer walks a pie clockwise whichever way it was
    # drawn, and places each slice on the dial from these.
    START_ANGLE = "startAngle"
    DIRECTION = "direction"

    # Gantt keys. An interval carries the two ends of its span; its lane is
    # `X`, and the lane names live in `LANES` so that a lane holding nothing
    # still has somewhere to carry one.
    START = "start"
    END = "end"
    LANES = "lanes"

    # ROC keys. A curve's area is carried on its first operating point, the
    # way a series name is, so a chart of several classifiers reads each
    # area beside the curve it belongs to.
    AUC = "auc"

    # Survival keys. A subject left the study at this time without the event
    # happening; the curve does not step there. The confidence band at each
    # time reuses `Y_MIN` and `Y_MAX` below.
    CENSORED = "censored"

    # Flow keys. One link states the two nodes it joins and how much moves.
    # Only the source needs a key of its own: the amount reuses `VALUE` and
    # the far node reuses `TARGET`, both below. `TARGET` carrying two
    # meanings is the wire format's doing rather than ours -- a gauge's is
    # the value a bullet chart marks, a link's is the node it arrives at --
    # and they never appear in one payload, because a layer is one type.
    SOURCE = "source"

    # Hierarchy keys. A node carries its name in `X`, its declared value in
    # `Y` and the chain of ancestors above it here -- root first, and never
    # including the node itself.
    PATH = "path"

    # Gauge keys. One measure, the two ends of the dial it sits on -- which
    # reuse `MIN` and `MAX` above -- and the target a bullet chart marks.
    # The measure's own name reuses `LABEL`.
    VALUE = "value"
    TARGET = "target"

    # Waterfall keys. A step carries the two running totals it sits between
    # -- reusing `START` and `END` above, which mean the same two things a
    # gantt interval's ends do -- plus its own signed contribution and which
    # way it moved. `DELTA` is carried rather than derived because a producer
    # may round the two totals for display, and a delta recomputed from
    # rounded ends is not the number the chart's own label shows.
    DELTA = "delta"
    KIND = "kind"

    # Histogram plot keys.
    X_MIN = "xMin"
    X_MAX = "xMax"
    Y_MIN = "yMin"
    Y_MAX = "yMax"
    # A heatmap that bins both axes (a 2D histogram): the edges of its
    # columns and of its rows, one more than the labels, in the same order.
    X_EDGES = "xEdges"
    Y_EDGES = "yEdges"

    # Scatter plot keys. The category a coordinate is a *position* for, when
    # the axis carries names -- a strip plot, a swarm plot, any scatter on a
    # discrete scale. Suffixed per axis because either one can be the
    # categorical one, unlike LABEL above, which a step layer only ever needs
    # for its y.
    X_LABEL = "xLabel"
    Y_LABEL = "yLabel"

    # Volcano and Manhattan keys. A point names what it is -- reusing `LABEL`
    # above for the gene or SNP -- and the region it sits in, a chromosome on
    # a Manhattan plot. The cutoffs live once on the layer, under
    # `THRESHOLD_OPTIONS`, never on a point.
    GROUP = "group"
    THRESHOLD_OPTIONS = "thresholdOptions"
    SIGNIFICANCE = "significance"
    SIGNIFICANCE_DIRECTION = "significanceDirection"
    EFFECT = "effect"
