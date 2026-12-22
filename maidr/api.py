from __future__ import annotations

import json
import os
import warnings
from collections.abc import Sequence
from typing import Any, Literal

from htmltools import Tag
from matplotlib.axes import Axes
from matplotlib.collections import PathCollection
from matplotlib.container import BarContainer
from matplotlib.figure import Figure

from maidr.core import Maidr
from maidr.core.enum import PlotType
from maidr.core.figure_manager import FigureManager
from maidr.core.plot.scatterplot import ScatterPlot
from maidr.core.plot.volcano import VolcanoPlot, threshold_options
from maidr.excel import ExcelChart
from maidr.office import PowerPointChart, WordChart
from maidr.tensorboard import TensorBoardChart
from maidr.util.metric_chart import MetricChart
from maidr.exception.unsupported_plot_error import UnsupportedPlotError
from maidr.util.environment import Environment
from maidr.util.fallback import fallback_tag, warn_unsupported
from maidr.util.hover_mode import HoverMode, check_hover_mode
from maidr.util.pyodide_display import warn_no_page


def _is_altair_chart(plot: Any) -> bool:
    """Check if the plot is an Altair chart object.

    Parameters
    ----------
    plot : Any
        The object to check.

    Returns
    -------
    bool
        ``True`` if the object is an Altair chart, ``False`` otherwise
        (including when the optional ``altair`` extra is not installed).
    """
    try:
        from maidr.altair.utils import is_altair_chart

        return is_altair_chart(plot)
    except ImportError:
        return False


def _is_bokeh_model(plot: Any) -> bool:
    """Check if the plot is a Bokeh figure or layout, without importing Bokeh.

    Parameters
    ----------
    plot : Any
        The object to check.

    Returns
    -------
    bool
        ``True`` for a Bokeh ``LayoutDOM`` -- a ``figure``, ``gridplot``,
        ``row``/``column``, ``GridBox`` or ``Tabs`` -- and ``False``
        otherwise, including when Bokeh is not installed or not loaded.
    """
    from maidr.bokeh.utils import is_bokeh_model

    return is_bokeh_model(plot)


def _get_bokeh_maidr(model: Any) -> Any:
    """
    Create a BokehMaidr instance from a Bokeh plot or layout.

    Parameters
    ----------
    model : bokeh.models.LayoutDOM
        The Bokeh figure or layout.

    Returns
    -------
    BokehMaidr
        The BokehMaidr instance for the given model.
    """
    from maidr.bokeh.bokeh_maidr import BokehMaidr

    return BokehMaidr(model)


def _is_plotnine_plot(plot: Any) -> bool:
    """Check if the plot is a plotnine ``ggplot``, without importing plotnine.

    Parameters
    ----------
    plot : Any
        The object to check.

    Returns
    -------
    bool
        ``True`` for a ``plotnine.ggplot``, and ``False`` otherwise, including
        when plotnine is not installed or not loaded.
    """
    from maidr.plotnine.utils import is_plotnine_plot

    return is_plotnine_plot(plot)


def _get_plotnine_maidr(plot: Any) -> Any:
    """
    Create a PlotnineMaidr instance from a plotnine ``ggplot``.

    Parameters
    ----------
    plot : plotnine.ggplot
        The plot.

    Returns
    -------
    PlotnineMaidr
        The PlotnineMaidr instance for the given plot.
    """
    from maidr.plotnine.plotnine_maidr import PlotnineMaidr

    return PlotnineMaidr(plot)


def _is_qeviz_plot(plot: Any) -> bool:
    """Check if the plot is a qeviz ``QEPlot``, without importing qeviz.

    Parameters
    ----------
    plot : Any
        The object to check.

    Returns
    -------
    bool
        ``True`` for a ``qeviz.QEPlot``, and ``False`` otherwise, including
        when qeviz is not installed or not loaded.
    """
    from maidr.qeviz.utils import is_qeviz_plot

    return is_qeviz_plot(plot)


def _get_qeviz_maidr(plot: Any) -> Any:
    """
    Create a QevizMaidr instance from a qeviz ``QEPlot``.

    Parameters
    ----------
    plot : qeviz.QEPlot
        The plot.

    Returns
    -------
    QevizMaidr
        The QevizMaidr instance for the given plot.
    """
    from maidr.qeviz.qeviz_maidr import QevizMaidr

    return QevizMaidr(plot)


# ---------------------------------------------------------------------------
# Module-level default for ``use_cdn``
# ---------------------------------------------------------------------------
#
# Users can override the default via ``maidr.set_use_cdn(...)`` or by
# setting the ``MAIDR_USE_CDN`` environment variable.  The env var is
# read lazily on first access so that ``import maidr`` does not have any
# order-dependent side effects.

_USE_CDN_ENV_VAR = "MAIDR_USE_CDN"
_use_cdn_default: bool | Literal["auto"] | None = None

# ---------------------------------------------------------------------------
# Notebook load-once state for ``init_notebook``
# ---------------------------------------------------------------------------
#
# Mirrors the pattern used by Plotly (``init_notebook_mode``) and Bokeh
# (``output_notebook``): the bundled ``maidr.js`` / ``maidr-math.css`` are
# stashed as strings in the parent notebook page, and iframe outputs pull
# them from ``window.parent`` rather than duplicating the ~1.7 MB bundle
# per cell.  This flag keeps ``import maidr`` and repeated calls from
# stashing them again; each ``show()`` still does (``force=True``), so that
# its cell stands on its own -- see ``_init_notebook_for_show``.

_NOTEBOOK_LOADED: bool = False


def _coerce_use_cdn(value: Any) -> bool | Literal["auto"]:
    """Normalize an arbitrary value into ``bool`` or ``"auto"``.

    Accepts strings (``"1"``, ``"true"``, ``"auto"``, ``"0"``, ``"false"``,
    ``""``) as well as proper booleans.  Unknown / missing / empty values
    fall back to ``"auto"`` — this default emits the CDN loader with a
    client-side ``onerror`` handler that swaps in the bundled copy when
    the CDN is unreachable, giving users offline resilience with zero
    configuration.
    """
    if isinstance(value, bool):
        return value
    if value is None:
        return "auto"
    text = str(value).strip().lower()
    if text == "auto":
        return "auto"
    if text in {"0", "false", "no", "off"}:
        return False
    if text in {"1", "true", "yes", "on"}:
        return True
    # Empty / unknown strings fall back to the safe ``"auto"`` mode.
    return "auto"


def set_use_cdn(value: bool | Literal["auto"]) -> None:
    """Set the process-wide default for ``use_cdn``.

    Parameters
    ----------
    value : bool or {"auto"}
        The new default used by :func:`render`, :func:`show`, and
        :func:`save_html` when they are called without an explicit
        ``use_cdn=`` keyword argument.  Also picked up by the
        matplotlib backend when the user calls ``plt.show()``.
    """
    global _use_cdn_default
    _use_cdn_default = _coerce_use_cdn(value)


def get_use_cdn() -> bool | Literal["auto"]:
    """Return the current default for ``use_cdn``.

    Reads ``MAIDR_USE_CDN`` from the environment on first call so
    that ``MAIDR_USE_CDN=auto python ...`` works without requiring
    callers to invoke :func:`set_use_cdn` themselves.

    Notes
    -----
    The built-in default is ``"auto"`` — this mode emits a CDN
    ``<script>`` with a client-side ``onerror`` handler that falls
    back to the bundled copy on network failure.  The browser remains
    the authoritative signal for CDN *reachability*; Python never
    probes that.

    Python does make one network request on the CDN paths (``True``
    and ``"auto"``): resolving the published ``maidr`` version so the
    emitted URL is immutable instead of the mutable ``@latest``
    dist-tag, which browsers cache for a week.  It runs once per
    process, is bounded by ``MAIDR_CDN_TIMEOUT`` (3s total), and falls
    back to ``@latest`` on failure.  Set ``MAIDR_CDN_VERSION=latest``
    to skip it entirely.  ``use_cdn=False`` never makes any request.

    With one exception, which this setting cannot reach: the Altair
    adapter always loads from the CDN and always resolves, because
    ``use_cdn`` is not plumbed through it.  So an Altair chart can
    still spend the lookup budget under ``MAIDR_USE_CDN=false``.
    ``MAIDR_CDN_VERSION=bundled`` is the setting that stops it, and
    :func:`save_html` / :func:`show` say the same.
    """
    global _use_cdn_default
    if _use_cdn_default is None:
        _use_cdn_default = _coerce_use_cdn(
            os.environ.get(_USE_CDN_ENV_VAR)
        )
    return _use_cdn_default


def _resolve_use_cdn(
    value: bool | Literal["auto"] | None,
) -> bool | Literal["auto"]:
    """Resolve a user-supplied ``use_cdn`` value to a concrete mode.

    When ``value`` is ``None`` the process-wide default (from
    :func:`get_use_cdn` / :data:`MAIDR_USE_CDN`) is consulted.
    Explicit values are validated: only ``True``, ``False`` and ``"auto"``
    are accepted.  Anything else used to pass through untouched, and the
    consumers branch ``is False`` / ``== "auto"`` / else-CDN, so a slip
    like ``use_cdn="false"`` or ``use_cdn=0`` -- the string and integer
    forms :func:`set_use_cdn` and ``MAIDR_USE_CDN`` do accept -- rendered
    a CDN-only page with no offline fallback for the one reader who had
    asked for offline, and said nothing.  Resolving the mode itself makes
    no network request: offline *detection* is performed in the browser
    via a ``<script onerror>`` fallback, not by probing from Python.  (The
    CDN modes do resolve the published version over the network when
    they build a URL — see :func:`get_use_cdn`.)

    Raises
    ------
    TypeError
        If ``value`` is not ``None``, ``True``, ``False`` or ``"auto"``.
        Identity checks, so ``0`` and ``1`` are rejected rather than
        passing as equal to ``False`` and ``True``.
    """
    if value is None:
        return get_use_cdn()
    if value is True or value is False:
        return value
    # The string check is guarded by `isinstance` so that a value with a
    # vectorised `__eq__` -- a numpy array, a pandas Series -- gets the
    # TypeError below rather than an "ambiguous truth value" ValueError
    # from `value == "auto"` being asked for a bool.
    if isinstance(value, str) and value == "auto":
        return value
    raise TypeError(
        f"use_cdn must be True, False or 'auto', got {value!r}; "
        "set_use_cdn() and MAIDR_USE_CDN accept the string forms"
    )


#: What the Altair path fetches remotely, named in the warning so a reader
#: can see what would have to travel with the page rather than being told
#: only that something will not.
#:
#: A tuple rather than the prose it becomes, so a test can compare it to
#: what the adapter really requests. As one string it could not be: `vega`
#: is a substring of both `vega-lite` and `vega-embed`, so a check for it
#: passes whether or not plain `vega` is still fetched, and a dependency
#: quietly dropped would go on being named.
#: `tests/core/test_altair_use_cdn_is_not_silent.py` holds it to the four.
_ALTAIR_REMOTE_RUNTIME = ("vega", "vega-lite", "vega-embed", "vegalite.js")


def _listed() -> str:
    """Render :data:`_ALTAIR_REMOTE_RUNTIME` as prose for the warning."""
    *rest, last = _ALTAIR_REMOTE_RUNTIME
    return f"{', '.join(rest)} and maidr's own {last}"


def _warn_altair_ignores_use_cdn(
    use_cdn: bool | Literal["auto"] | None, *, stacklevel: int
) -> None:
    """Say that ``use_cdn=False`` cannot be honored for an Altair chart.

    The Altair path delegates to the upstream Vega-Lite adapter, which is
    loaded from a CDN and has no bundled counterpart -- so the flag was
    accepted and discarded, and the reader who most needs to know is the
    one it fails for: ``use_cdn=False`` means they cannot reach a CDN, and
    without this they get a chart that never initializes and no reason why
    (#521).

    Only an explicit ``False`` warns. ``"auto"`` is the CDN with a fallback
    that this path does not have either, but a reader on ``"auto"`` has not
    said they are offline, and warning them on every render would be noise
    on the common case.

    Parameters
    ----------
    use_cdn : bool, {"auto"}, or None
        The caller's value, unresolved. Resolved here rather than by the
        caller because ``None`` defers to the process default, which may
        itself be ``False``.
    stacklevel : int
        Passed through to :func:`warnings.warn`. Keyword-only because it is
        a frame count rather than a value about the chart, and the three
        entry points that pass it sit at the same depth today -- so a
        positional argument would read as one more thing about `use_cdn`
        and silently become wrong the moment one of them grew a wrapper.
    """
    if _resolve_use_cdn(use_cdn) is not False:
        return

    warnings.warn(
        "maidr: use_cdn=False cannot be honored for an Altair chart. That "
        "path renders through the upstream Vega-Lite adapter, which is only "
        f"published on a CDN, so the page still loads {_listed()} remotely "
        "and will not initialize without network access. Render the "
        "same data through matplotlib or seaborn for an offline chart.",
        stacklevel=stacklevel,
    )


def _warn_altair_ignores_hover_mode(
    hover_mode: HoverMode | None, *, stacklevel: int
) -> None:
    """Say that ``hover_mode`` cannot be honored for an Altair chart.

    The Altair path builds no schema in Python: the upstream Vega-Lite
    adapter builds it in the browser, from the spec, and the options its
    ``embed`` takes (``id``, ``title``, ``domOrder``) do not reach the
    schema's top-level fields. So there is nowhere to put ``hoverMode``,
    and the chart starts in maidr.js's default mode whatever was asked.

    Parameters
    ----------
    hover_mode : {"pointermove", "click", "off"} or None
        The caller's value, already checked. ``None`` asks for nothing and
        does not warn.
    stacklevel : int
        Passed through to :func:`warnings.warn`; see
        :func:`_warn_altair_ignores_use_cdn`.
    """
    if hover_mode is None:
        return

    warnings.warn(
        f"maidr: hover_mode={hover_mode!r} cannot be honored for an Altair "
        "chart. That path renders through the upstream Vega-Lite adapter, "
        "which builds the chart's schema in the browser and takes no hover "
        "mode, so the chart starts in maidr.js's default mode. A reader can "
        "still change Hover Mode in the chart's settings.",
        stacklevel=stacklevel,
    )


def init_notebook(
    use_cdn: bool | Literal["auto"] | None = None,
    force: bool = False,
) -> None:
    """Stash the bundled ``maidr.js`` / ``maidr-math.css`` in the notebook page.

    Mirrors the ``plotly.offline.init_notebook_mode`` / ``bokeh.io.output_notebook``
    pattern: put the library in the notebook's page once instead of
    duplicating the ~1.7 MB bundle in every iframe ``srcdoc``.  The source
    strings are stashed on ``window.__maidrJsSource`` /
    ``window.__maidrMathCssSource`` in the parent document so that later
    iframe outputs can evaluate them in their own JS context without the
    bundle re-appearing in the notebook file.

    The stylesheet stashed alongside the script is ``maidr-math.css``, the
    KaTeX rules that style LaTeX in AI chat responses.  It travels as a
    source string for the same reason the script does: an iframe rendered
    from ``srcdoc`` has no base URL, so ``maidr.js`` cannot fetch the file
    for itself the way it does on a page that loaded it over HTTP.

    Nothing this emits runs ``maidr.js`` in the notebook's own page: only
    the chart frames run it.  Where the frames load the CDN copy, the page
    prefetches it for them, with a ``<link rel="prefetch">`` rather than a
    ``<script src>``, which the require.js of classic Notebook and of
    nbconvert's HTML exports would swallow and every other frontend would
    run again for each chart.  Not in a Quarto render, whose charts load
    the version the render resolves, which need not be the one prefetched.

    Parameters
    ----------
    use_cdn : bool, {"auto"}, or None, optional
        * ``True``: stash nothing, and prefetch the CDN copy the frames
          load.
        * ``False``: read the bundled ``maidr.js`` / ``maidr-math.css``
          from the installed package and embed them as strings on
          ``window``.  Nothing else: the frames run only that copy, so
          when the bundle cannot be read this warns and emits nothing.
        * ``"auto"``: stash them as for ``False``, as the fallback of
          frames that try the CDN first, and prefetch the CDN copy.
        * ``None`` (default): defer to :func:`get_use_cdn`.
    force : bool, default False
        Re-inject even if :data:`_NOTEBOOK_LOADED` is already ``True``.
        Useful in Colab where each cell renders in isolation and the
        parent context is reset between cells.

    Notes
    -----
    No-op outside notebook environments (``Environment.is_notebook()``
    returns ``False``).  Safe to call multiple times — the guard flag
    prevents re-injection unless ``force=True``.

    Pins its prefetch to the *bundled* version rather than resolving one.
    ``maidr/__init__.py`` calls this at import, and resolving here would
    put a blocking network request inside ``import maidr`` — before the
    user has run anything, and before the documented opt-outs could be
    applied.  A stalled DNS resolver is not reliably bounded by a socket
    timeout, so that wait has no dependable ceiling.

    The bundled version needs no request and is still immutable, so the
    prefetch is cache-safe: naming ``@latest`` here would have left the
    parent document subject to the same seven-day cache lifetime this
    module exists to remove.  Plots themselves render in iframes that
    inject their own ``<script>`` at the *resolved* version, so the first
    ``render()`` / ``save_html()`` is where a lookup happens.  In a
    notebook that is the bundled version too, unless a pin or an explicit
    :func:`maidr.bundle_status` names another, so the frames load the very
    URL prefetched here.

    That split has a known, accepted cost: whenever the bundle is behind
    the published release and a lookup has moved the frames past it
    — the very case :func:`maidr.bundle_status` exists to report — a
    notebook session fetches *two* different ``maidr.js`` builds, and this
    prefetch is one the plots do not end up using.  It is still the right
    trade: the alternative is resolving at import time, which is the
    blocking request described above, and the duplicate cost falls away as
    soon as the bundle is refreshed at release time.  Please do not "fix"
    this by resolving here.
    """
    global _NOTEBOOK_LOADED

    from maidr.util.environment import Environment

    if not Environment.is_notebook():
        return
    if _NOTEBOOK_LOADED and not force:
        return
    # A chart in a Quarto render carries its copy in its own output, and the
    # first one of the render has put it in the page already.
    if not force and Environment.is_quarto() and _quarto_page_has_stash():
        return

    try:
        from IPython.display import HTML, display
    except ImportError:
        # IPython not importable — nothing to display into.
        return

    from maidr.util.bundle_freshness import (
        warn_bundle_unreadable,
        warn_if_bundle_is_stale,
    )

    mode = _resolve_use_cdn(use_cdn)
    # ``False`` or ``"auto"``: the bundled source strings, for the frames to
    # evaluate.  None under ``True``, whose frames load the CDN copy alone,
    # and when the bundle cannot be read.
    stash = None if mode is True else _bundle_stash_script()
    if stash is None and mode is False:
        # The stash is the only copy a frame runs under ``False``, so its
        # charts get no runtime at all.  Nothing is fetched in its place:
        # these frames never load the CDN copy, and the caller opted out
        # of the network.
        warn_bundle_unreadable(cdn_fallback=False)

    prefetch = ""
    # Under ``True`` and ``"auto"`` the frames load the CDN copy (``"auto"``
    # first, before the stash), so the page starts that download early.  No
    # stylesheet: each frame's maidr.js resolves maidr-math.css against the
    # URL it was loaded from.  Not in a Quarto render: its charts load the
    # version the render resolves (#888), which need not be the one named
    # here.
    if mode is not False and not Environment.is_quarto():
        prefetch = _prefetch_tag()

    if mode is not True:
        # The bundled source is what we just stashed on ``window``, so
        # tell the user if it has drifted behind the published release.
        # Offline-safe: never resolves over the network by itself.
        warn_if_bundle_is_stale(bundle_is_primary=mode is False)

    html = f"{stash or ''}{prefetch}"
    if html:
        display(HTML(html))
    _NOTEBOOK_LOADED = True


def _init_notebook_on_import() -> None:
    """Stash the bundle when ``import maidr`` runs in a notebook.

    Not in a Quarto render. The cell that imports maidr there is often a
    setup cell whose output Quarto drops (``include: false``), and the copy
    would go with it, so the first chart stashes it instead; see
    :func:`_init_notebook_for_show`.
    """
    from maidr.util.environment import Environment

    if Environment.is_quarto():
        return
    init_notebook()


#: Set in the namespace a Quarto render runs a document's cells in once a
#: chart has stashed the bundle in the page being built. Quarto's cleanup cell
#: clears that namespace (``%reset``) after every render, so a render that
#: reuses the kernel, as ``quarto preview`` does, stashes it in its own page.
_QUARTO_STASHED = "_maidr_bundle_stashed"


def _init_notebook_for_show(use_cdn: bool | Literal["auto"] | None) -> None:
    """Stash the bundle ahead of the iframe a ``show()`` is about to display.

    ``Tag.get_html_string()`` drops ``HTMLDependency`` children when the
    chart is serialized into the iframe's ``srcdoc``, so in a notebook the
    frame's copy of ``maidr.js`` -- its only source under ``use_cdn=False``,
    its offline fallback under ``"auto"`` -- is the one stashed on the page.

    In a notebook every chart stashes its own copy (``force=True``) so that
    its cell stands on its own: cell-isolated frontends (Google Colab,
    Databricks) give each output its own ``window``, a cleared output takes
    the import-time copy with it, and a reopened notebook has run nothing.

    A Quarto render builds one document in one pass, so none of that
    applies: every chart's frame reaches the same ``window``, and each
    further copy is the same 2 MB again (#888). Under ``"auto"`` there the
    first chart of each render stashes it and the rest reuse it; see
    :data:`_QUARTO_STASHED`. ``use_cdn=False`` keeps a copy per chart: it is
    each chart's only source, so no chart may depend on another chart's
    output, which a cell can hide.

    Parameters
    ----------
    use_cdn : bool, {"auto"}, or None
        The mode the chart is rendered with. ``True`` loads ``maidr.js``
        from the CDN alone and needs no copy.
    """
    from maidr.util.environment import Environment

    if use_cdn is True or not Environment.is_notebook():
        return
    if not (Environment.is_quarto() and _resolve_use_cdn(use_cdn) == "auto"):
        init_notebook(use_cdn=use_cdn, force=True)
        return

    from IPython import get_ipython

    shell = get_ipython()
    if shell is not None and shell.user_ns.get(_QUARTO_STASHED):
        return
    init_notebook(use_cdn=use_cdn, force=True)
    if shell is not None:
        # Hidden from ``%who``, and cleared with the rest of the namespace.
        shell.push({_QUARTO_STASHED: True}, interactive=False)


def _quarto_page_has_stash() -> bool:
    """Whether a chart of this Quarto render has put the bundle in its page."""
    from IPython import get_ipython

    shell = get_ipython()
    return bool(shell is not None and shell.user_ns.get(_QUARTO_STASHED))


def _prefetch_tag() -> str:
    """The ``<link>`` that fetches the CDN ``maidr.js`` into the browser's cache.

    Put in the notebook's own page, where nothing needs ``maidr.js`` to run:
    every chart is a ``srcdoc`` frame that loads its own copy, from the CDN
    or from the stash, and reads nothing else from the page. So a
    ``<script src>`` here would only do harm. On a page with require.js --
    classic Notebook (nbclassic) and nbconvert's HTML exports -- the UMD
    build is taken for an anonymous module, never runs, and the page's next
    ``require()`` fails with "Mismatched anonymous define()". Where it does
    run -- JupyterLab, and those pages too once ``maidr.js`` is not UMD --
    each ``show()`` would start another copy over the whole notebook, which
    warns that ``window.maidrLive`` is being redefined and binds the
    notebook's plain Plotly figures as charts of its own.

    A prefetch runs nothing. It puts the file in the HTTP cache, which a
    ``srcdoc`` frame shares with its page, so a frame's own load of the same
    URL is still served from there. A browser that does not prefetch skips
    it, and the frame fetches the file itself.

    Returns
    -------
    str
        The tag, naming the bundled version unless a pin or a completed
        lookup names another; see :func:`maidr.util.cdn.bundled_cdn_url`.
    """
    from maidr.util.cdn import bundled_cdn_url
    from maidr.util.dependencies import MAIDR_JS_FILENAME

    return (
        f'<link rel="prefetch" as="script" '
        f'href="{bundled_cdn_url(MAIDR_JS_FILENAME)}">'
    )


def _bundle_stash_script() -> str | None:
    """The ``<script>`` that stashes the bundled source on ``window``.

    Returns
    -------
    str or None
        The script, or None when the bundle cannot be read.
    """
    from maidr.util.dependencies import read_bundled_js, read_bundled_math_css

    try:
        js_source = read_bundled_js()
        math_css_source = read_bundled_math_css()
    except (FileNotFoundError, OSError):
        return None
    # json.dumps produces a JS-safe string literal (escapes quotes,
    # backslashes, newlines, etc.).  ``ensure_ascii=True`` (the
    # default) also escapes U+2028 / U+2029 which JS treats as
    # line terminators.  We then rewrite ``</`` to ``<\/`` so
    # that a stray ``</script>`` inside the JS source cannot
    # terminate the outer ``<script>`` tag early — the leading
    # backslash is a legal (redundant) JSON escape.
    js_literal = json.dumps(js_source).replace("</", "<\\/")
    math_css_literal = json.dumps(math_css_source).replace("</", "<\\/")
    return (
        f"<script>"
        f"window.__maidrJsSource = {js_literal};"
        f"window.__maidrMathCssSource = {math_css_literal};"
        f"</script>"
    )


def _quarto_stash(use_cdn: bool | Literal["auto"] | None) -> str | None:
    """The bundle a chart in a Quarto render carries in its own output.

    The same copies :func:`_init_notebook_for_show` stashes, with the same
    rule for how many: under ``"auto"`` the first chart of each render
    carries it and the rest, and a Plotly or Bokeh frame in the same
    document, use that one; under ``use_cdn=False`` every chart carries its
    own; under ``True`` none does. What differs is where: inside the chart's
    own output rather than in one displayed ahead of it, which Quarto made a
    subfigure of a ``fig-`` cell, and which a chart written into the page
    (#895) would be loaded without.

    Only a chart ``show()`` displays counts as that first chart. One from
    ``render()`` carries a copy while none has been put in the page, but its
    caller may never put it there, so the next chart carries one too.

    Parameters
    ----------
    use_cdn : bool, {"auto"}, or None
        The mode the chart is rendered with.

    Returns
    -------
    str or None
        The ``<script>`` to put in the chart's output, or None when it needs
        none -- or when the bundle cannot be read, which under ``False`` is
        said.
    """
    from maidr.util.bundle_freshness import warn_bundle_unreadable
    from maidr.util.inline_chart import is_showing

    mode = _resolve_use_cdn(use_cdn)
    if mode is True:
        return None
    shell = None
    if mode == "auto":
        from IPython import get_ipython

        shell = get_ipython()
        if shell is not None and shell.user_ns.get(_QUARTO_STASHED):
            return None
    stash = _bundle_stash_script()
    if stash is None:
        if mode is False:
            warn_bundle_unreadable()
        return None
    if shell is not None and is_showing():
        # Hidden from ``%who``, and cleared with the rest of the namespace.
        shell.push({_QUARTO_STASHED: True}, interactive=False)
    return stash


def _is_plotly_figure(obj: Any) -> bool:
    """
    Check if an object is a Plotly figure without importing plotly at top level.

    Parameters
    ----------
    obj : Any
        The object to check.

    Returns
    -------
    bool
        True if the object is a Plotly figure.
    """
    module = getattr(type(obj), "__module__", "")
    return module.startswith("plotly.")


def _get_plotly_maidr(fig: Any) -> Any:
    """
    Create a PlotlyMaidr instance from a Plotly figure.

    Parameters
    ----------
    fig : plotly.graph_objects.Figure
        The Plotly figure.

    Returns
    -------
    PlotlyMaidr
        The PlotlyMaidr instance for the given figure.
    """
    from maidr.plotly import PlotlyMaidr

    return PlotlyMaidr(fig)


def _get_plot_or_current(plot: Any | None) -> Any:
    """
    Get the plot object or current matplotlib figure if plot is None.

    Parameters
    ----------
    plot : Any or None
        The plot object. If None, returns the current matplotlib figure.

    Returns
    -------
    Any
        The plot object or current matplotlib figure.
    """
    if plot is None:
        # Lazy import matplotlib.pyplot when needed
        import matplotlib.pyplot as plt

        return plt.gcf()
    return plot


def _resolve_figure(plot: Any) -> Figure | None:
    """
    The figure ``plot`` lives on, resolved once for every entry point.

    ``render``, ``show``, ``save_html`` and ``close`` all need the same
    thing -- the ``Figure`` whose ``Maidr`` holds the registered layers --
    and each used to work it out from :meth:`FigureManager.get_axes` on
    its own. A ``Figure`` is an ``Artist``, so ``get_axes`` answers it
    with ``fig.axes``, a list; three of the four grew a branch that walked
    that list, one ``get_maidr`` lookup per axes, and the fourth did not
    and raised. Walking it also meant the ``plot=None`` and ``plot=fig``
    forms went through a different branch from ``plot=ax``, which is how
    ``clear_fig`` came to be forwarded on one path and not the other, and
    how a figure with no axes at all -- an empty list -- never bound the
    ``Maidr`` and raised ``UnboundLocalError`` where a figure with an
    empty *axes* reached the #443 fallback.

    Parameters
    ----------
    plot : Any
        A matplotlib ``Figure``, ``Axes``, artist or container, or a
        seaborn ``FacetGrid``/``JointGrid``/``PairGrid`` -- anything
        :meth:`FigureManager.get_axes` resolves.

    Returns
    -------
    Figure or None
        The figure, or ``None`` when nothing resolves. A ``Figure`` is
        returned as it is, whether or not it has axes yet, so that
        :meth:`FigureManager.get_maidr` can raise the empty-figure
        ``UnsupportedPlotError`` for it rather than this function guessing.
    """
    if isinstance(plot, Figure):
        return plot
    if isinstance(
        plot, (ExcelChart, MetricChart, PowerPointChart, WordChart, TensorBoardChart)
    ):
        return plot.figure
    # A raw list of artists resolves to its first entry's figure: every
    # documented input maps to one figure, so first and last agree.
    ax = FigureManager.get_axes(plot)
    if isinstance(ax, list):
        # A seaborn Grid resolves to every axes of its figure; any one of
        # them names the figure, and the list branch picks the first.
        ax = FigureManager.get_axes(ax)
    return None if ax is None else ax.get_figure()


def _figure_or_raise(plot: Any) -> Figure:
    """The figure for ``plot``, or a ``TypeError`` that names what was passed.

    The failure used to be ``AttributeError: 'NoneType' object has no
    attribute 'get_figure'``, which names maidr's bookkeeping rather than
    the caller's mistake.
    """
    fig = _resolve_figure(plot)
    if fig is None:
        raise TypeError(
            f"maidr cannot find a figure for {plot!r}; pass a matplotlib "
            "Figure, Axes or artist, or a seaborn FacetGrid, JointGrid or "
            "PairGrid"
        )
    return fig


def render(
    plot: Any | None = None,
    use_cdn: bool | Literal["auto"] | None = None,
    *,
    hover_mode: HoverMode | None = None,
) -> Tag:
    """
    Render a MAIDR plot to HTML.

    Parameters
    ----------
    plot : Any or None, optional
        The plot object to render. Supports matplotlib/seaborn artists,
        Plotly figures, Bokeh figures and layouts, plotnine ``ggplot``
        objects, qeviz plots, and Altair chart objects. If None, uses the
        current matplotlib figure.
    use_cdn : bool, {"auto"}, or None, default=None
        * ``True``: load ``maidr.js`` from the public jsDelivr CDN only
          (no offline fallback).
        * ``False``: reference the copy bundled inside the installed
          ``maidr`` package.  Use this in air-gapped environments.
        * ``"auto"``: emit a CDN ``<script>`` with a client-side
          ``onerror`` handler that swaps in the bundled copy when the
          CDN is unreachable.  This is the default mode.  Reachability
          is decided in the browser, but building the URL resolves the
          published version over the network once per process (bounded
          by ``MAIDR_CDN_TIMEOUT``; set ``MAIDR_CDN_VERSION=latest`` to
          skip it).
        * ``None`` (default): use the process-wide default set via
          :func:`set_use_cdn` or the ``MAIDR_USE_CDN`` env var (both
          default to ``"auto"``).

        Altair charts always use the CDN — this argument is not
        plumbed through that adapter, so ``False`` warns rather than
        taking effect (#521).
    hover_mode : {"pointermove", "click", "off"} or None, default=None
        The chart's starting value for the reader's Hover Mode setting,
        written to the MAIDR schema as ``hoverMode``:

        * ``"pointermove"``: moving the pointer over the chart moves the
          reader's position and highlights what is under it (maidr.js's
          default).
        * ``"click"``: the position moves only when the reader clicks.
        * ``"off"``: the pointer is ignored; the chart is keyboard only.
        * ``None`` (default): leave ``hoverMode`` out, so maidr.js uses its
          default.

        A reader who has changed Hover Mode in the chart's settings keeps
        their own choice. A maidr.js release older than the field ignores
        it. Altair charts do not support it -- their schema is built by the
        upstream Vega-Lite adapter -- so a value other than ``None`` warns
        there and has no effect.

    Returns
    -------
    htmltools.Tag
        The rendered HTML representation of the plot.

    Raises
    ------
    ValueError
        If ``hover_mode`` is not one of the values above.
    """
    hover_mode = check_hover_mode(hover_mode)
    if _is_altair_chart(plot):
        from maidr.altair import AltairMaidr

        _warn_altair_ignores_use_cdn(use_cdn, stacklevel=3)
        _warn_altair_ignores_hover_mode(hover_mode, stacklevel=3)

        return AltairMaidr(plot).render()

    use_cdn = _resolve_use_cdn(use_cdn)
    if plot is not None and _is_plotly_figure(plot):
        return _get_plotly_maidr(plot).render(use_cdn=use_cdn, hover_mode=hover_mode)
    if plot is not None and _is_bokeh_model(plot):
        return _get_bokeh_maidr(plot).render(use_cdn=use_cdn, hover_mode=hover_mode)
    if plot is not None and _is_plotnine_plot(plot):
        return _get_plotnine_maidr(plot).render(use_cdn=use_cdn, hover_mode=hover_mode)
    if plot is not None and _is_qeviz_plot(plot):
        return _get_qeviz_maidr(plot).render(use_cdn=use_cdn, hover_mode=hover_mode)

    fig = _figure_or_raise(_get_plot_or_current(plot))
    try:
        maidr = FigureManager.get_maidr(fig)
        return maidr.render(use_cdn=use_cdn, hover_mode=hover_mode)
    except UnsupportedPlotError as error:
        warn_unsupported(error, stacklevel=3)
        return fallback_tag(error.fig, error.message)


def show(
    plot: Any | None = None,
    renderer: Literal["auto", "ipython", "browser"] = "auto",
    clear_fig: bool = True,
    use_cdn: bool | Literal["auto"] | None = None,
    *,
    hover_mode: HoverMode | None = None,
) -> object:
    """
    Display a MAIDR plot.

    Parameters
    ----------
    plot : Any or None, optional
        The plot object to display. Supports matplotlib/seaborn artists,
        Plotly figures, Bokeh figures and layouts, plotnine ``ggplot``
        objects, qeviz plots, and Altair chart objects. If None, uses the
        current matplotlib figure.
    renderer : {"auto", "ipython", "browser"}, default "auto"
        The renderer to use for display.
    clear_fig : bool, default True
        Whether to clear the figure after displaying.
    use_cdn : bool, {"auto"}, or None, default=None
        See :func:`render` for the three possible modes.  ``None``
        defers to :func:`get_use_cdn` (the process-wide default).

        The two CDN modes (``True`` and ``"auto"``) resolve the published
        version over the network once per process when building the URL,
        bounded by ``MAIDR_CDN_TIMEOUT``; ``MAIDR_CDN_VERSION`` skips it.
        ``False`` makes no request.  Altair charts always use the CDN —
        this argument is not plumbed through that adapter.
    hover_mode : {"pointermove", "click", "off"} or None, default=None
        The chart's starting hover mode, written to the schema as
        ``hoverMode``. See :func:`render` for the values. ``None`` leaves
        it out; Altair charts warn and ignore it.

    Returns
    -------
    object
        The display result.

    Raises
    ------
    ValueError
        If ``hover_mode`` is not one of the values :func:`render` lists.

    Notes
    -----
    In Pyodide with no page -- a web worker, or Node.js -- there is nowhere
    to show the chart, whatever ``renderer`` says. This warns instead and
    leaves the figure open, so :func:`render` can still give its HTML to the
    page.
    """
    # A Pyodide web worker, or Node.js, has no page to put a chart in, and
    # every renderer below would end in `webbrowser.open`, which raises
    # there. Nothing is drawn or closed, so the figure is still there for
    # the `maidr.render` the warning points to.
    hover_mode = check_hover_mode(hover_mode)
    if Environment.is_pyodide_without_page():
        return warn_no_page()

    if _is_altair_chart(plot):
        from maidr.altair import AltairMaidr

        _warn_altair_ignores_use_cdn(use_cdn, stacklevel=3)
        _warn_altair_ignores_hover_mode(hover_mode, stacklevel=3)

        return AltairMaidr(plot).show(renderer)

    use_cdn = _resolve_use_cdn(use_cdn)
    if plot is not None and _is_plotly_figure(plot):
        return _get_plotly_maidr(plot).show(
            renderer, use_cdn=use_cdn, hover_mode=hover_mode
        )
    if plot is not None and _is_bokeh_model(plot):
        return _get_bokeh_maidr(plot).show(
            renderer, use_cdn=use_cdn, hover_mode=hover_mode
        )
    if plot is not None and _is_plotnine_plot(plot):
        return _get_plotnine_maidr(plot).show(
            renderer, use_cdn=use_cdn, hover_mode=hover_mode
        )
    if plot is not None and _is_qeviz_plot(plot):
        return _get_qeviz_maidr(plot).show(
            renderer, use_cdn=use_cdn, hover_mode=hover_mode
        )

    fig = _figure_or_raise(_get_plot_or_current(plot))
    try:
        maidr = FigureManager.get_maidr(fig)
        return maidr.show(
            renderer, clear_fig=clear_fig, use_cdn=use_cdn, hover_mode=hover_mode
        )
    except UnsupportedPlotError as error:
        warn_unsupported(error, stacklevel=3)
        return fallback_tag(error.fig, error.message).show()


def save_html(
    plot: Any | None = None,
    file: str | None = None,
    *,
    lib_dir: str | None = "lib",
    include_version: bool = True,
    data_in_svg: bool = True,
    use_cdn: bool | Literal["auto"] | None = None,
    hover_mode: HoverMode | None = None,
) -> str:
    """
    Save a MAIDR plot as HTML file.

    Parameters
    ----------
    plot : Any or None, optional
        The plot object to save. Supports matplotlib/seaborn artists,
        Plotly figures, Bokeh figures and layouts, plotnine ``ggplot``
        objects, qeviz plots, and Altair chart objects. If None, uses the
        current matplotlib figure.
    file : str
        The file path where to save the HTML. Required; may be passed
        positionally, as in ``maidr.save_html(plot, "output.html")``, the
        form the getting-started tutorial uses and the form
        :meth:`Maidr.save_html` and its Plotly and Altair counterparts
        take.
    lib_dir : str or None, default "lib"
        Directory name for libraries.
    include_version : bool, default True
        Whether to include version information.
    data_in_svg : bool, default True
        Controls where the MAIDR JSON payload is placed in the HTML or SVG.
    use_cdn : bool, {"auto"}, or None, default=None
        * ``True``: reference the public jsDelivr CDN only (no files
          copied, no offline fallback).
        * ``False``: bundle ``maidr.js`` and its assets into ``lib_dir``
          next to the saved HTML and reference the script with a
          relative path.  The resulting directory is self-contained and
          works without any network access.
        * ``"auto"``: copy the bundle alongside the HTML and emit a
          CDN loader with a client-side ``onerror`` fallback, so the
          HTML works both online and offline.  This is the default mode.
        * ``None`` (default): use the process-wide default (see
          :func:`set_use_cdn` / ``MAIDR_USE_CDN``).  Both default to
          ``"auto"``.

        The two CDN modes (``True`` and ``"auto"``) resolve the published
        version over the network once per process when building the URL,
        bounded by ``MAIDR_CDN_TIMEOUT``; ``MAIDR_CDN_VERSION`` skips it.
        ``False`` makes no request.  Altair charts always use the CDN —
        this argument is not plumbed through that adapter.
    hover_mode : {"pointermove", "click", "off"} or None, default=None
        The chart's starting hover mode, written to the schema as
        ``hoverMode``. See :func:`render` for the values. ``None`` leaves
        it out; Altair charts warn and ignore it.

    Returns
    -------
    str
        The path to the saved HTML file.

    Raises
    ------
    TypeError
        If ``file`` is not given.
    ValueError
        If ``hover_mode`` is not one of the values :func:`render` lists.
    """
    # `file` has a default only so that it can follow the optional `plot`
    # positionally; it is no less required than it was as a keyword-only
    # argument, and saying so here reads better than the AttributeError a
    # `None` path would raise from inside htmltools.
    if file is None:
        raise TypeError("save_html() missing required argument: 'file'")
    hover_mode = check_hover_mode(hover_mode)

    if _is_altair_chart(plot):
        from maidr.altair import AltairMaidr

        _warn_altair_ignores_use_cdn(use_cdn, stacklevel=3)
        _warn_altair_ignores_hover_mode(hover_mode, stacklevel=3)

        return AltairMaidr(plot).save_html(
            file,
            lib_dir=lib_dir,
            include_version=include_version,
            data_in_svg=data_in_svg,
        )

    use_cdn = _resolve_use_cdn(use_cdn)
    if plot is not None and _is_plotly_figure(plot):
        return _get_plotly_maidr(plot).save_html(
            file,
            lib_dir=lib_dir,
            include_version=include_version,
            use_cdn=use_cdn,
            hover_mode=hover_mode,
        )
    if plot is not None and _is_bokeh_model(plot):
        return _get_bokeh_maidr(plot).save_html(
            file,
            lib_dir=lib_dir,
            include_version=include_version,
            use_cdn=use_cdn,
            hover_mode=hover_mode,
        )
    if plot is not None and _is_qeviz_plot(plot):
        return _get_qeviz_maidr(plot).save_html(
            file,
            lib_dir=lib_dir,
            include_version=include_version,
            use_cdn=use_cdn,
            hover_mode=hover_mode,
        )
    if plot is not None and _is_plotnine_plot(plot):
        return _get_plotnine_maidr(plot).save_html(
            file,
            lib_dir=lib_dir,
            include_version=include_version,
            data_in_svg=data_in_svg,
            use_cdn=use_cdn,
            hover_mode=hover_mode,
        )

    # Resolved to the figure once. The Figure form -- which includes the
    # default, `plt.gcf()` -- used to walk `fig.axes` and build a whole
    # HTML document per axes, keeping only the last: a `subplots(3, 3)`
    # rendered nine times for one file (#694).
    fig = _figure_or_raise(_get_plot_or_current(plot))
    try:
        maidr = FigureManager.get_maidr(fig)
        return maidr.save_html(
            file,
            lib_dir=lib_dir,
            include_version=include_version,
            data_in_svg=data_in_svg,
            use_cdn=use_cdn,
            hover_mode=hover_mode,
        )
    except UnsupportedPlotError as error:
        # A file still gets written, holding the image and the reason. Raising
        # instead would leave a build step that expected an artefact with
        # nothing on disk and a traceback, which is the worse of the two
        # failures -- and it is what `plt.show()` has always avoided.
        warn_unsupported(error, stacklevel=3)
        return fallback_tag(error.fig, error.message).save_html(file)


def stacked(plot: Axes | BarContainer) -> Maidr:
    ax = FigureManager.get_axes(plot)
    return FigureManager.create_maidr(ax, PlotType.STACKED)


def volcano(
    points: Axes | PathCollection | Sequence[PathCollection],
    *,
    significance: float,
    effect: float | None = None,
    significance_direction: Literal["above", "below"] = "above",
    labels: Sequence[Any] | None = None,
    groups: Sequence[Any] | None = None,
) -> Maidr:
    """
    Declare a scatter a volcano plot. Experimental.

    A volcano plot puts effect size (x, usually log2 fold change) against
    significance (y, usually -log10 p). Declared one, the chart opens with
    how many points clear the threshold and which, offers a rotor over just
    those points, and announces each point's name -- the gene a reader came
    for rather than two numbers the axes already describe.

    Nothing in the drawing says where the threshold is, so it is never
    guessed: ``significance`` is required.

    Parameters
    ----------
    points : Axes, PathCollection or sequence of PathCollection
        What ``ax.scatter`` returned, several of them (one per color, say),
        or the axes they are drawn on -- which is what ``sns.scatterplot``
        returns -- for every scatter on it. They become one layer, in the
        order given, or the order they were drawn for an ``Axes``. Given one
        scatter of several on an axes, only that one is converted; the
        others stay plain scatter layers. Declaring points again replaces
        the layer an earlier call made of them.
    significance : float
        The cutoff on the y axis: 1.3 for p < 0.05 on a -log10(p) axis.
    effect : float or None, optional
        The cutoff on the magnitude of x: 1 for a two-fold change on a log2
        axis. ``None`` declares none.
    significance_direction : {"above", "below"}, default "above"
        Which side of ``significance`` the significant points are on.
        ``"below"`` is for a raw p-value axis.
    labels : sequence or None, optional
        A name per point, in the order the points were given to the scatter
        calls -- the gene names.
    groups : sequence or None, optional
        A region per point, in the same order, announced beside it.

    Returns
    -------
    Maidr
        The figure's Maidr, now holding the volcano layer in place of the
        scatter layers of those points.

    Raises
    ------
    TypeError
        If ``points`` is not a scatter or axes, or a cutoff is not a number.
    ValueError
        If there is no scatter to declare, a cutoff is invalid, or ``labels``
        or ``groups`` does not hold one entry per point.

    Examples
    --------
    >>> import matplotlib.pyplot as plt
    >>> import maidr
    >>> fig, ax = plt.subplots()
    >>> points = ax.scatter([-2.5, 0.1, 3.2], [6.0, 0.4, 8.1])
    >>> _ = maidr.volcano(
    ...     points, significance=1.3, effect=1.0, labels=["TP53", "GAPDH", "MYC"]
    ... )
    """
    return _declare_threshold_layer(
        PlotType.VOLCANO,
        points,
        threshold_options(
            significance, direction=significance_direction, effect=effect
        ),
        labels,
        groups,
    )


def manhattan(
    points: Axes | PathCollection | Sequence[PathCollection],
    *,
    significance: float,
    significance_direction: Literal["above", "below"] = "above",
    labels: Sequence[Any] | None = None,
    groups: Sequence[Any] | None = None,
) -> Maidr:
    """
    Declare a scatter a Manhattan plot. Experimental.

    A Manhattan plot puts genomic position (x) against significance (y,
    usually -log10 p). Declared one, the chart opens with how many points
    clear the threshold, which they are and which chromosomes they fall on,
    offers a rotor over just those points, and announces each point's name
    and chromosome.

    There is no effect cutoff: x is a position on the genome, not a size.
    Nothing in the drawing says where the threshold is, so it is never
    guessed: ``significance`` is required.

    Parameters
    ----------
    points : Axes, PathCollection or sequence of PathCollection
        What ``ax.scatter`` returned -- often one call per chromosome --
        or the axes they are drawn on, for every scatter on it. They become
        one layer, in the order given, or the order they were drawn for an
        ``Axes``. Given some scatters of several on an axes, only those are
        converted; the others stay plain scatter layers. Declaring points
        again replaces the layer an earlier call made of them.
    significance : float
        The cutoff on the y axis: 7.3 for genome-wide significance
        (p < 5e-8) on a -log10(p) axis.
    significance_direction : {"above", "below"}, default "above"
        Which side of ``significance`` the significant points are on.
        ``"below"`` is for a raw p-value axis.
    labels : sequence or None, optional
        A name per point, in the order the points were given to the scatter
        calls -- the SNP ids.
    groups : sequence or None, optional
        A chromosome per point, in the same order.

    Returns
    -------
    Maidr
        The figure's Maidr, now holding the Manhattan layer in place of the
        scatter layers of those points.

    Raises
    ------
    TypeError
        If ``points`` is not a scatter or axes, or the cutoff is not a number.
    ValueError
        If there is no scatter to declare, the cutoff is invalid, or
        ``labels`` or ``groups`` does not hold one entry per point.

    Examples
    --------
    >>> import matplotlib.pyplot as plt
    >>> import maidr
    >>> fig, ax = plt.subplots()
    >>> points = ax.scatter([10, 120, 260], [2.1, 8.4, 1.0])
    >>> _ = maidr.manhattan(
    ...     points,
    ...     significance=7.3,
    ...     labels=["rs1", "rs2", "rs3"],
    ...     groups=["chr1", "chr1", "chr2"],
    ... )
    """
    return _declare_threshold_layer(
        PlotType.MANHATTAN,
        points,
        threshold_options(significance, direction=significance_direction),
        labels,
        groups,
    )


def _declare_threshold_layer(
    plot_type: PlotType,
    points: Axes | PathCollection | Sequence[PathCollection],
    thresholds: dict[str, Any],
    labels: Sequence[Any] | None,
    groups: Sequence[Any] | None,
) -> Maidr:
    """
    Replace the scatter layers of some points with one threshold layer.

    Parameters
    ----------
    plot_type : PlotType
        :attr:`PlotType.VOLCANO` or :attr:`PlotType.MANHATTAN`.
    points : Axes, PathCollection or sequence of PathCollection
        As :func:`volcano` takes it.
    thresholds : dict
        The layer's ``thresholdOptions``.
    labels, groups : sequence or None
        A name and a region per point.

    Returns
    -------
    Maidr
        The figure's Maidr, holding the new layer.
    """
    if isinstance(points, Axes):
        ax = points
        collections: list[PathCollection] | None = None
    else:
        given = [points] if isinstance(points, PathCollection) else list(points)
        if not given or not all(isinstance(c, PathCollection) for c in given):
            raise TypeError(
                f"maidr.{plot_type.value} takes what ax.scatter returned, a list "
                "of them, or the axes they are drawn on"
            )
        ax = given[0].axes
        if ax is None or any(c.axes is not ax for c in given):
            raise ValueError(
                f"maidr.{plot_type.value} needs scatters drawn on one axes"
            )
        collections = given

    fig = ax.get_figure()
    if fig is None:
        raise ValueError(f"No figure found for axis: {ax}.")
    maidr = FigureManager._get_maidr(fig, plot_type)

    # Plain scatter layers, and a threshold layer an earlier call declared, so
    # declaring the same points again -- a notebook cell run with a new cutoff
    # -- replaces that layer rather than adding a second beside it. Not any
    # `ScatterPlot`: a dash or a text layer is one too, and reads artists that
    # are not points.
    def drawn(layer: Any) -> list[PathCollection]:
        return list(layer._own_points or layer._swept())

    scatters = [
        layer
        for layer in maidr.plots
        if type(layer) in (ScatterPlot, VolcanoPlot) and layer.ax is ax
    ]
    if collections is None:
        collections = []
        for layer in scatters:
            collections.extend(c for c in drawn(layer) if c not in collections)
        if not collections:
            raise ValueError(f"maidr.{plot_type.value}: no scatter on these axes")

    replaced = [
        layer for layer in scatters if any(c in collections for c in drawn(layer))
    ]
    for layer in replaced:
        missing = [c for c in drawn(layer) if c not in collections]
        if missing:
            # The layer reads points beyond the ones given, and replacing it
            # would drop them from the chart without a word.
            raise ValueError(
                f"maidr.{plot_type.value}: a layer already reads these points "
                "together with others that were not given; pass all of them, "
                "or the axes"
            )

    layer = VolcanoPlot(
        ax,
        plot_type,
        points=collections,
        thresholds=thresholds,
        labels=labels,
        groups=groups,
    )
    FigureManager.replace_plots(maidr, replaced, layer)
    return maidr


def close(plot: Any | None = None) -> None:
    """
    Close a MAIDR plot and clean up resources.

    Parameters
    ----------
    plot : Any or None, optional
        The plot object to close: a matplotlib ``Figure``, ``Axes`` or
        artist, or a seaborn Grid. Plotly, Bokeh, plotnine and qeviz plots
        are accepted and need no cleanup. If None, uses the current
        matplotlib figure.
    """
    if plot is not None and (
        _is_plotly_figure(plot)
        or _is_bokeh_model(plot)
        or _is_plotnine_plot(plot)
        or _is_qeviz_plot(plot)
    ):
        # Plotly, Bokeh, plotnine and qeviz plots are never registered with
        # FigureManager, so there is nothing to clean up.
        return

    # Nothing resolved is nothing to close: `destroy` already treats an
    # unregistered figure as done, and closing is the one call that should
    # not raise about what it was handed.
    fig = _resolve_figure(_get_plot_or_current(plot))
    if fig is not None:
        FigureManager.destroy(fig)
