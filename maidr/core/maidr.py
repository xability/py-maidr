from __future__ import annotations

import json

import io
import os
import tempfile
import uuid
import webbrowser
import subprocess
from pathlib import Path
from typing import Any, Callable, Literal, cast
from collections import defaultdict

import matplotlib.pyplot as plt
from htmltools import HTML, HTMLDocument, Tag, tags
from lxml import etree
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from maidr.core.enum.plot_type import PlotType

from maidr.core.context_manager import HighlightContextManager
from maidr.core.enum.maidr_key import MaidrKey
from maidr.core.plot import MaidrPlot
from maidr.core.plot.barplot import BarPlot
from maidr.core.plot.grouped_barplot import GroupedBarPlot
from maidr.core.plot.lineplot import MultiLinePlot
from maidr.core.plot.mplfinance_lineplot import MplfinanceLinePlot
from maidr.core.plot.regplot import SmoothPlot
from maidr.util.caller_warning import warn_at_caller
from maidr.util.figure_lock import figure_lock
from maidr.util.hover_mode import HoverMode, with_hover_mode
from maidr.util.pyodide_display import show_in_page
from maidr.util.render_census import artist_census, warn_if_figure_changed
from maidr.util.seaborn_version import raise_if_drawn_with_unpatched_seaborn
from maidr.util.bundle_capability import (
    schema_trace_types,
    warn_if_bundle_cannot_render,
)
from maidr.util.bundle_freshness import warn_if_bundle_is_stale
from maidr.util.dependencies import (
    MAIDR_JS_FILENAME,
    OFFLINE_FALLBACK_REPORT,
    maidr_bundled_files_dependency,
    maidr_bundled_relative_dir,
    maidr_html_dependency,
)
from maidr.util.served_bundle import frame_bundle_tags, served_bundle_url
from maidr.util.svg_root import is_plain_svg, with_root_attributes
from maidr.util.svg_utils import settling
from maidr.util.cdn import (
    bundled_cdn_url,
    maidr_js_cdn_url,
)
from maidr.util.dotpad import dotpad_config_child, local_dotpad_sdk_dependency
from maidr.util.locale_pack import locale_config_child, locale_fallback_js
from maidr.util.drawn_text import drawn_text
from maidr.util.grid_position import topmost_subplotspec
from maidr.util.environment import Environment
from maidr.util.iframe_utils import (
    FRAME_SVG_CLASS,
    chart_title_of,
    iframe_title,
    with_chart_title,
    wrap_in_iframe_matplotlib,
)
from maidr.util.inline_chart import (
    InlineScope,
    InlineUnsupported,
    carries_copies,
    chart_tag as inline_chart_tag,
    in_quarto_render,
    inline_applies,
    loader_js,
    showing,
    size_like_plain_figure,
)
from maidr.util.notebook_display import note_displayed
from maidr.util.notebook_figure import (
    in_notebook_frame,
    in_shiny_frame,
    notebook_figure_format,
    plain_figure_defaults,
)
from maidr.util.quarto_cell import fig_alt as quarto_fig_alt

#: Layer classes a segmented bar layer on the same axes can supersede.
#:
#: ``GroupedBarPlot`` reads every ``BarContainer`` on its axes, so it already
#: describes whatever a ``BarPlot`` beside it would -- whether that ``BarPlot``
#: swept the axes too (the seaborn path) or narrowed to the one container its
#: own ``ax.bar()`` call drew (the matplotlib path, since #380). Either way the
#: segmented layer covers it, which is what makes it superseded.
#:
#: Asked by class rather than by ``plot.type``, and that distinction is not
#: pedantic: ``MplfinanceBarPlot`` also carries ``PlotType.BAR``, and it reads
#: the volume patches handed to it rather than sweeping the axes. A type-based
#: check would have made it eligible to be dropped by a stacked bar sharing
#: its axes, on a premise that is not true of it. ``HistPlot`` draws bars and
#: reads its own container too. Neither subclasses the two below, so neither
#: is in the family.
_AXES_WIDE_BAR_PLOTS = (BarPlot, GroupedBarPlot)

#: The subset of the above that describes a whole segmented chart, and so is
#: the layer to keep when one axes holds more than one of the family.
_SEGMENTED_BAR_PLOTS = (GroupedBarPlot,)

#: Plot types whose frontend model reads ``selectors`` as ONE string for every
#: mark. maidr.js 4.x hands a string to ``querySelectorAll()`` and pairs the
#: matches with the points by their drawn coordinates (``scatter.ts``,
#: ``layer.selectors as string``); an *array* is not a selector to it at all
#: -- ``Svg.isUsableSelector`` accepts strings only -- so a layer that emits a
#: list, one selector per point or a one-element list, loses its highlight
#: while navigation and speech keep working. Measured in headless Chromium
#: against the bundled 4.9.0: ``plt.scatter``, ``sns.scatterplot`` (plain and
#: ``hue=``), ``sns.stripplot``, ``sns.swarmplot``, ``ax.eventplot`` and a
#: ``hue=`` rug all announced every point and outlined nothing. A rug has
#: since become :attr:`PlotType.RUG`, whose frontend trace reads a list as one
#: selector per tick, so it is not here
#: (``tests/browser/test_rug_highlight.py``). The bar
#: family is deliberately NOT here: ``bar.ts`` reads an array as one selector
#: per point, which is the shape ``BarsHistPlot``, ``LollipopPlot`` and the
#: plotly bar emit on purpose when document order is not data order.
#: ``volcano`` and ``manhattan`` are built on the same trace and read their
#: selector the same way (``volcano.ts`` extends ``ScatterTrace``).
_SINGLE_SELECTOR_TYPES = frozenset(
    {PlotType.SCATTER, PlotType.VOLCANO, PlotType.MANHATTAN}
)


def _quarto_stash(use_cdn: bool | Literal["auto"]) -> str | None:
    """The bundle a chart in a Quarto render carries; see ``maidr.api``."""
    # Imported here: ``maidr.api`` imports this module.
    from maidr.api import _quarto_stash as stash

    return stash(use_cdn)


def _join_selector_list(selectors: Any) -> Any:
    """
    One string from a flat list of selectors, or the input untouched.

    The per-point selectors a grouped point layer names are kept, joined with
    ``", "``: ``querySelectorAll()`` resolves the list in document order, and
    the scatter model pairs each match with its point by where it was drawn,
    so the order the entries were written in does not matter. Anything that
    is not a flat list of non-empty strings -- a grid, a ``BoxSelector``
    object, an empty list, which stands for "no highlight" -- is returned as
    given.

    Parameters
    ----------
    selectors : Any
        A layer's ``selectors`` entry.

    Returns
    -------
    Any
        The joined string, or ``selectors`` unchanged.
    """
    if (
        isinstance(selectors, list)
        and selectors
        and all(isinstance(entry, str) and entry for entry in selectors)
    ):
        return ", ".join(selectors)
    return selectors


def _order_tagged_groups(tree, selector_id: str, elements: list) -> None:
    """Put one layer's tagged ``<g>`` groups into the order of its elements.

    The frontend resolves a positional selector in document order and pairs
    element k with data index k, while matplotlib writes each artist's group
    where its draw order falls. Where the two disagree the groups are moved,
    each into the slot another of them occupied, so the document lists them
    in ``elements`` order and nothing else about it changes -- the slots
    were the layer's own, so no other artist moves and no group changes
    parent.

    The groups are matched to the artists by gid, which is what matplotlib
    wrote as the group's ``id``. When that match is not one to one -- a
    user's own gid shared between artists (#753), an artist the layer lists
    that was not drawn -- the document is left as drawn: a selector that
    cannot be put in order is better left in the order it was in than
    scrambled on a guess.

    Parameters
    ----------
    tree : lxml.etree._Element
        The rendered SVG, modified in place.
    selector_id : str
        The value of the ``maidr`` attribute the layer's groups carry.
    elements : list
        The layer's artists, in the order its data walks them.
    """
    groups = tree.xpath("//*[local-name()='g'][@maidr=$id]", id=selector_id)
    wanted = [element.get_gid() for element in elements]
    if len(groups) != len(wanted):
        return

    by_gid = {group.get("id"): group for group in groups}
    if len(by_gid) != len(groups) or set(by_gid) != set(wanted):
        return

    if [group.get("id") for group in groups] == wanted:
        return

    # Mark every slot before moving anything: a group's index shifts as
    # soon as a sibling ahead of it moves, but a placeholder stays put.
    slots = []
    for group in groups:
        slot = etree.Comment("maidr slot")
        group.addprevious(slot)
        slots.append(slot)

    for slot, gid in zip(slots, wanted):
        # `replace` moves a group that is already in the tree rather than
        # copying it, so each one leaves its old place as it takes the new.
        slot.getparent().replace(slot, by_gid[gid])


class Maidr:
    """
    A class to handle the rendering and interaction
    of matplotlib figures with additional metadata.

    Attributes
    ----------
    _fig : Figure
        The matplotlib figure associated with this instance.
    _plots : list[MaidrPlot]
        A list of MaidrPlot objects which hold additional plot-specific configurations.
    _cached_version : str | None
        Cached version of maidr from npm registry to avoid repeated API calls.

    Methods
    -------
    render(lib_prefix=None, include_version=True)
        Creates and returns a rendered HTML representation of the figure.
    save_html(file, lib_dir=None, include_version=True)
        Saves the rendered HTML representation to a file.
    show(renderer='auto')
        Displays the rendered HTML content in the specified rendering context.

    Notes
    -----
    Since #456 this object is stored on its own figure, so **everything held
    here and on every :class:`~maidr.core.plot.MaidrPlot` participates in
    that figure's pickle and deepcopy**. Before, the registry lived off the
    figure and a figure was picklable regardless of maidr's state.

    So an unpicklable attribute -- a lock, a generator, an open handle, a
    closure kept on ``self`` rather than used within one call -- would break
    ``pickle.dumps(fig)`` for a plain-looking figure that merely happens to
    have been plotted through maidr, somewhere the user has no reason to
    look. Nothing enforces this; ``tests/core/test_figure_manager.py``
    round-trips a figure through both, which is what would notice.
    """

    def __init__(self, fig: Figure, plot_type: PlotType = PlotType.LINE) -> None:
        """
        Create a new Maidr for the given ``matplotlib.figure.Figure``.

        ``plot_type`` records the type of the first layer registered for the
        figure and is **descriptive only** -- nothing reads it to decide
        anything. It used to be maintained as a figure-wide "highest priority
        type seen" and consulted to decide whether bar layers should be
        collapsed, which is how a stacked bar in one panel came to delete
        layers from every other panel (#376). The question is asked per
        position now, so the priority table that maintained this is gone. The
        parameter is kept because ``Maidr`` is exported.
        """
        self._fig = fig
        self._plots = []
        self.maidr_id = None
        self.selector_ids = []
        self.plot_type = plot_type

    @property
    def fig(self) -> Figure:
        """Return the ``matplotlib.figure.Figure`` associated with this object."""
        return self._fig

    @property
    def plots(self) -> list[MaidrPlot]:
        """Return the list of plots extracted from the ``fig``."""
        return self._plots

    def render(
        self,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> Tag:
        """Return the maidr plot inside an iframe.

        Parameters
        ----------
        use_cdn : bool or {"auto"}, default="auto"
            Controls which copy of ``maidr.js`` the rendered HTML
            references:

            * ``True``: load from the public jsDelivr CDN only (no
              offline fallback).
            * ``False``: reference the copy bundled inside the installed
              ``maidr`` package.  Useful for air-gapped environments.
            * ``"auto"`` (default): attempt the CDN first and fall back
              to the bundled copy client-side via a ``<script onerror>``
              handler.

            .. note::
               The ``"auto"`` fallback resolves **outside** an iframe, in
               a notebook, and under
               :class:`maidr.widget.shiny.render_maidr`, which serves the
               bundled copy from the app and tells the frame where
               (#457). It does not resolve in a Flask render, where the
               chart is served inside an iframe: the ``HTMLDependency``
               that would have served the file is dropped when the
               wrapper serializes the tag, and nothing serves the
               relative ``lib/`` path it names. On an air-gapped Flask
               deployment use ``use_cdn=False``, which inlines the
               bundle. The browser console says so if the fallback is
               ever reached (#455).
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            The chart's starting value for the reader's Hover Mode setting,
            written to the schema as ``hoverMode``. ``None`` leaves it out,
            so maidr.js uses its default, ``"pointermove"``. See
            :func:`maidr.render`.
        """
        # In a notebook, a figure whose chart a cell has rendered is not
        # shown again at the end of the cell; see ``maidr.util.notebook_display``.
        note_displayed(self._fig)
        return self._create_html_tag(
            use_iframe=True, use_cdn=use_cdn, hover_mode=hover_mode
        )

    def save_html(
        self,
        file: str,
        *,
        lib_dir: str | None = "lib",
        include_version: bool = True,
        data_in_svg: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        hover_mode: HoverMode | None = None,
    ) -> str:
        """
        Save the HTML representation of the figure with MAIDR to a file.

        Parameters
        ----------
        file : str
            The file to save to.
        lib_dir : str, default="lib"
            The directory to save the dependencies to
            (relative to the file's directory).
        include_version : bool, default=True
            Whether to include the version number in the dependency folder name.
        data_in_svg : bool, default=True
            Controls where the MAIDR JSON payload is placed in the output HTML or SVG.
        use_cdn : bool or {"auto"}, default="auto"
            * ``True``: load ``maidr.js`` from the CDN only.
            * ``False``: copy the bundled ``maidr.js`` and its assets
              into ``lib_dir`` next to the saved HTML and reference the
              script with a relative path (no network access required).
              A DotPad SDK downloaded with
              :func:`maidr.download_dotpad_sdk` is copied there too, so
              a tactile display works offline as well.
            * ``"auto"`` (default): attempt the CDN first and fall back
              to the bundled copy client-side if the CDN request fails.
              The bundled files are still copied alongside the HTML so
              the fallback works offline.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            The chart's starting value for the reader's Hover Mode setting,
            written to the schema as ``hoverMode``. ``None`` leaves it out,
            so maidr.js uses its default, ``"pointermove"``. See
            :func:`maidr.render`.
        """
        # A reader with no network may still have a DotPad. When the SDK
        # has been downloaded (``maidr.download_dotpad_sdk()``) it rides
        # along in ``lib_dir`` like the bundle does, declared ahead of it;
        # see ``maidr.util.dotpad``.
        html = self._create_html_doc(
            use_iframe=False,
            data_in_svg=data_in_svg,
            use_cdn=use_cdn,
            hover_mode=hover_mode,
            prelude=local_dotpad_sdk_dependency(
                use_cdn=use_cdn, lib_prefix=lib_dir, include_version=include_version
            ),
        )  # Always use direct HTML for saving

        # Write the HTML ourselves with explicit UTF-8 encoding to avoid
        # UnicodeEncodeError on Windows where the default encoding (e.g.
        # cp1252) cannot represent characters like U+2212 (minus sign).
        destdir = str(Path(file).resolve().parent)
        if lib_dir:
            dep_destdir = os.path.join(destdir, lib_dir)
        else:
            dep_destdir = destdir

        rendered = html.render(lib_prefix=lib_dir, include_version=include_version)
        for dep in rendered["dependencies"]:
            dep.copy_to(dep_destdir, include_version=include_version)

        with open(file, "w", encoding="utf-8") as f:
            f.write(rendered["html"])
        return file

    def show(
        self,
        renderer: Literal["auto", "ipython", "browser"] = "auto",
        clear_fig: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> object:
        """
        Preview the HTML content using the specified renderer.

        Parameters
        ----------
        renderer : Literal["auto", "ipython", "browser"], default="auto"
            The renderer to use for the HTML preview.
        clear_fig : bool, default=True
            Whether to close the matplotlib figure after showing.
        use_cdn : bool or {"auto"}, default="auto"
            * ``True``: load ``maidr.js`` from the CDN only.
            * ``False``: render using the copy of ``maidr.js`` bundled
              with the installed package.  For the browser renderer
              the assets are copied next to the temporary HTML file.
            * ``"auto"`` (default): attempt the CDN first and fall back
              to the bundled copy client-side if the CDN request fails.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            The chart's starting value for the reader's Hover Mode setting,
            written to the schema as ``hoverMode``. ``None`` leaves it out,
            so maidr.js uses its default, ``"pointermove"``. See
            :func:`maidr.render`.
        """
        # Stash the bundled ``maidr.js`` and its KaTeX stylesheet on the
        # page right before the iframe is emitted: in a notebook it is the
        # frame's offline fallback (its only source under use_cdn=False).
        # ``_init_notebook_for_show`` says when a chart stashes its own copy.
        # A chart in a Quarto render carries it in its own output instead;
        # see ``_inject_plot``.
        if not in_quarto_render(True):
            try:
                from maidr.api import _init_notebook_for_show

                _init_notebook_for_show(use_cdn)
            except Exception:
                # Never block show() on notebook init; the iframe
                # bootstrap will surface a helpful console warning if
                # the bundle is unreachable.
                pass

        # In a notebook, a figure a cell has shown is not shown again at the
        # end of the cell; see ``maidr.util.notebook_display``.
        note_displayed(self._fig)

        # Use the passed renderer parameter, fallback to auto-detection
        if renderer == "auto":
            _renderer = cast(Literal["ipython", "browser"], Environment.get_renderer())
        else:
            _renderer = renderer

        # A bare Pyodide page has no browser to open and no file to open in
        # it, so the chart is placed in the page itself.
        if Environment.is_pyodide_page():
            html = self._create_html_tag(
                use_iframe=True, use_cdn=use_cdn, hover_mode=hover_mode
            )
            if clear_fig:
                plt.close(self._fig)
            return show_in_page(html)

        # Only try browser opening if explicitly requested as browser and not
        # in notebook. That path renders through `save_html`, which builds
        # the whole document itself, so the Tag must not be built ahead of
        # this decision: it would rasterise the SVG and dump the schema
        # twice and throw the first copy away.
        if _renderer == "browser" and not Environment.is_notebook():
            return self._open_plot_in_browser(use_cdn=use_cdn, hover_mode=hover_mode)

        # Displayed now, so the copy of the bundle it may carry is in the page
        # for the render's later charts; see ``maidr.api._quarto_stash``.
        with showing():
            html = self._create_html_tag(
                use_iframe=True, use_cdn=use_cdn, hover_mode=hover_mode
            )  # Always use iframe for display

        if clear_fig:
            # This figure, not pyplot's current one: `plt.close()` with no
            # argument closes whichever figure was created or activated
            # last, which is not the one just rendered whenever the caller
            # has more than one open (#694). A no-op for a `Figure()` that
            # pyplot never tracked, as before.
            plt.close(self._fig)
        return html.show(_renderer)

    def clear(self):
        """Forget every layer on this figure.

        ``selector_ids`` goes with them. It used to be left behind, and the
        two lists are paired by index -- see ``_drop_superseded_layers`` for
        the invariant -- so a figure cleared and then re-plotted tagged its
        new layer's artists with the id minted for a layer that no longer
        existed, and the new layer's own id was never used. Nothing raised
        (#499).
        """
        self._plots = []
        self.selector_ids = []

    def clear_axes(self, ax: Axes) -> None:
        """Forget the layers drawn on one axes, keeping the rest.

        ``clear()`` is right for ``Figure.clear``, where every layer is
        going. It is too broad for ``Axes.clear``: on a figure with more
        than one axes, clearing one must leave the others registered, or
        redrawing a single panel silently unregisters its neighbours.

        Keyed by ``_layer_axes_key`` rather than by grid position, for the
        reason recorded there -- ``ax.twinx()`` puts a second axes at the
        same ``(row, col)``, and clearing one of a twinned pair must not
        take the other with it.

        Idempotent: clearing an axes that holds no layers is a no-op. That
        is not only about being called twice by a caller -- it is what makes
        patching both ``Axes.clear`` and ``Axes.cla`` safe. The two delegate
        to each other, and the inner call resolves to the *patched* method,
        so a single ``ax.cla()`` fires the hook twice by construction. The
        second firing has to find nothing left to do.

        Parameters
        ----------
        ax : Axes
            The axes whose layers should be forgotten.
        """
        kept = [
            (plot, selector_id)
            for plot, selector_id in zip(self._plots, self.selector_ids)
            if self._layer_axes_key(plot) is not ax
        ]
        self._plots = [plot for plot, _ in kept]
        self.selector_ids = [selector_id for _, selector_id in kept]

    def destroy(self) -> None:
        del self._plots
        del self._fig

    def _open_plot_in_browser(
        self,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> None:
        """Open the rendered HTML content using a temporary file.

        Parameters
        ----------
        use_cdn : bool or {"auto"}, default="auto"
            When ``False`` (or ``"auto"``), copy the bundled
            ``maidr.js`` and its assets next to the temporary HTML file
            so the browser can load them over ``file://`` without any
            network access.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            Passed to :meth:`save_html`.
        """
        system_temp_dir = tempfile.gettempdir()
        static_temp_dir = os.path.join(system_temp_dir, "maidr")
        os.makedirs(static_temp_dir, exist_ok=True)

        temp_file_path = os.path.join(static_temp_dir, "maidr_plot.html")
        html_file_path = self.save_html(
            temp_file_path, use_cdn=use_cdn, hover_mode=hover_mode
        )  # This will use use_iframe=False
        if Environment.is_wsl():
            wsl_distro_name = Environment.get_wsl_distro_name()

            # Validate that WSL distro name is available
            if not wsl_distro_name:
                raise ValueError(
                    "WSL_DISTRO_NAME environment variable is not set or is empty. "
                    "Cannot construct WSL file URL. Please ensure you are running in a WSL environment."
                )

            # Ensure html_file_path is an absolute POSIX path for proper WSL URL construction
            html_file_path = Path(html_file_path).resolve().as_posix()

            url = f"file://wsl$/{wsl_distro_name}{html_file_path}"

            # Try to open the file in Windows using explorer.exe with robust path detection
            explorer_path = Environment.find_explorer_path()
            if explorer_path:
                try:
                    result = subprocess.run(
                        [explorer_path, url], capture_output=True, text=True, timeout=10
                    )

                    if result.returncode == 0:
                        return
                    else:
                        # Fall back to webbrowser.open() if explorer.exe fails
                        webbrowser.open(url)

                except subprocess.TimeoutExpired:
                    webbrowser.open(url)
                except Exception:
                    # Fall back to webbrowser.open() if explorer.exe fails
                    webbrowser.open(url)
            else:
                webbrowser.open(url)

        else:
            webbrowser.open(f"file://{html_file_path}")

    def _create_html_tag(
        self,
        use_iframe: bool = True,
        data_in_svg: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> Tag:
        """Create the MAIDR HTML using HTML tags, one render of a figure at a time.

        The lock is here rather than in the integrations because this is
        where the mutation is: ``savefig`` writes ``self._fig.dpi`` for its
        duration and restores it, so two renders of one figure at once race
        on that attribute and the loser draws the whole chart at the other
        call's dpi -- a complete, well-formed SVG at the wrong scale, with
        nothing raised (#454).

        Every render of a ``matplotlib`` figure funnels through here:
        ``render``, ``save_html`` and ``_create_html_doc`` all call it, and
        none of them re-enters it. Holding it at this one point is what
        makes a plain ``Lock`` safe -- a second lock at a caller would
        deadlock against this one rather than nest.

        The Shiny and Streamlit integrations held this lock themselves
        until #532. That covered the two doors this package ships and
        nothing else: a Flask app -- Werkzeug serves threaded, and
        ``Environment.is_flask`` makes it a supported embedding -- or any
        caller rendering from a thread pool met the same race with no lock
        at all. Measured through ``maidr.render`` with no widget involved,
        six threads on one figure: 1 of 5 trials came back with two
        distinct outputs.

        The lock covers the whole render rather than the ``savefig`` call
        alone. That is wider than the mutation strictly needs, and
        deliberate: the schema is extracted from the same artists
        ``savefig`` is writing, so a narrower lock would let one render's
        payload be built while another render mutates the figure under it.
        It is also what the two doors held before this, so nothing about
        contention changes for them. In a single-threaded script the lock
        is never contended and costs an uncontended acquire per render.

        Locking by ``self._fig`` also removes a resolution step that could
        disagree with the render. The integrations had to work out *which*
        figure a value named before they could lock it, and when that
        answer was wrong -- as it was for a ``Figure``, and for the current
        figure -- the lock was taken on nothing while the render went ahead
        (#531).

        Parameters
        ----------
        use_iframe : bool, default=True
            Whether to render the plot inside an iframe (for notebooks and similar envs).
        data_in_svg : bool, default=True
            If True, the MAIDR JSON is embedded in the root <svg> under attribute 'maidr'.
            If False, a <script>var maidr = {...}</script> tag is injected instead.
        use_cdn : bool or {"auto"}, default="auto"
            Controls how ``maidr.js`` is referenced.  See :meth:`render`
            for the three possible modes.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            Written to the schema as ``hoverMode``; see :meth:`render`.
        """
        # In a page a Quarto render builds, the chart is written into the page
        # rather than an iframe, which takes an SVG scoped to it (#895). The
        # schema has to be in the SVG there: a page holds many charts, and
        # the ``var maidr`` global can name only one. There, and in a
        # notebook's or a Shiny app's frame, the chart is cut to what is
        # drawn, as the plain figure is, and a figure's layout is kept as the
        # plain figure's is; see ``settle_layout``.
        in_page = data_in_svg and inline_applies(use_iframe)
        in_frame = not in_page and (
            in_notebook_frame(use_iframe) or in_shiny_frame(use_iframe)
        )
        with figure_lock(self._fig), settling(keep_layout=in_page or in_frame):
            return self._build_html_tag(
                use_iframe,
                data_in_svg,
                use_cdn=use_cdn,
                hover_mode=hover_mode,
                in_page=in_page,
                in_frame=in_frame,
            )

    def _build_html_tag(
        self,
        use_iframe: bool = True,
        data_in_svg: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
        in_page: bool = False,
        in_frame: bool = False,
    ) -> Tag:
        """Render the chart. Callers want :meth:`_create_html_tag`, which locks.

        Split out only so that the lock wraps the whole of this rather than
        this being indented under a ``with``: the body is long, and the
        split keeps the two concerns readable apart. Nothing but
        :meth:`_create_html_tag` should call this -- a caller reaching past
        it renders without the lock.
        """
        # Before anything is read: a chart an older seaborn drew, left
        # unpatched, would be read only through the matplotlib calls seaborn
        # made, and could reach a reader wrong with nothing to say so.
        raise_if_drawn_with_unpatched_seaborn(self._fig)

        # Before the artists are collected, not after: reading `plot.elements`
        # renders the layer, and a superseded `BarPlot` on a stacked axes
        # raises `ExtractionError` there -- which is fatal to the whole figure,
        # so collapsing later in `_flatten_maidr` would never be reached. It
        # also keeps one artist from appearing twice in the list below, where
        # `HighlightContextManager` resolves an artist by its *first* index and
        # would hand every bar the dropped layer's selector id (#376).
        self._drop_superseded_layers()

        tagged_elements: list[Any] = [
            element for plot in self._plots for element in plot.elements
        ]

        selector_ids = []
        for i, plot in enumerate(self._plots):
            for _ in plot.elements:
                selector_ids.append(self.selector_ids[i])

        # Build schema once so id stays consistent across SVG and global var
        drawn_before = artist_census(self._fig)
        schema = with_hover_mode(self._flatten_maidr(), hover_mode)

        # Ask the bundle whether it can draw what this render is about to
        # hand it. Distance in version numbers cannot answer that, and the
        # user who most needs the answer -- `use_cdn=False`, offline -- is
        # the one the staleness warning cannot reach (#358).
        # Kept in step with the `use_cdn` branching in _inject_plot, where
        # `warn_if_bundle_is_stale` is called: these are two readings of the
        # same decision in two places, and the schema this one needs is not
        # available down there. Change one and check the other.
        if use_cdn is not True:
            warn_if_bundle_cannot_render(
                schema_trace_types(schema), bundle_is_primary=use_cdn is False
            )

        # Written into a Quarto page (``in_page``): see `_create_html_tag`.
        chart_title = chart_title_of(schema)
        # The cell's ``fig-alt`` names the chart, as r-maidr's ``fig.alt``
        # does: in the page until maidr.js names it, or as its frame's name.
        # Read once for each chart the cell shows, which takes the next item
        # of a list.
        alt = quarto_fig_alt() if in_quarto_render(use_iframe) else None
        # Copies of what a maidr.js older than 4.15.0 lacks, decided from the
        # versions the page will load; see ``carries_copies``.
        inline = (
            InlineScope(
                alt or iframe_title(chart_title),
                alt=alt,
                compat=carries_copies(use_cdn),
            )
            if in_page
            else None
        )

        # In a notebook's frame, the chart stands where the notebook would
        # have shown the figure's image; see ``_plain_figure_shown_as``. In a
        # Shiny app's, it is that image with the inline backend's defaults,
        # which no kernel there changes.
        shown_as = None
        if in_frame:
            shown_as = (
                plain_figure_defaults()
                if in_shiny_frame(use_iframe)
                else self._plain_figure_shown_as()
            )
        with HighlightContextManager.set_maidr_elements(tagged_elements, selector_ids):
            svg = self._get_svg(
                embed_data=data_in_svg, schema=schema, inline=inline, shown_as=shown_as
            )

        if inline is not None and inline.refused is not None:
            # The SVG was left as it was; the iframe carries it as before.
            warn_at_caller(
                f"maidr: this chart is shown in an iframe rather than in the "
                f"page, because {inline.refused}.",
                through=("matplotlib",),
            )
            inline = None

        # The schema was read from the artists; the SVG was written from
        # them afterwards. Anything that drew into the figure in between
        # is in one and not the other -- see :mod:`maidr.util.render_census`.
        warn_if_figure_changed(drawn_before, self._fig)

        # Generate external payload if data is not embedded in SVG.
        # No `indent`: it would switch json to its pure-Python encoder
        # (~6x slower, twice the bytes at 100k points) for whitespace the
        # engine parses straight back out. Same in `_get_svg`.
        #
        # No circular-reference check either: the schema is built from fresh
        # dicts and lists and is never cyclic, and the check costs the encoder
        # an insert and a delete in a dict of ids for every container it
        # writes -- every point -- for the same bytes. Same in `_get_svg`.
        maidr = None
        if not data_in_svg:
            maidr = f"\nvar maidr = {json.dumps(schema, check_circular=False)}\n"

        # Inject plot's svg and MAIDR structure into html tag.
        return with_chart_title(
            Maidr._inject_plot(
                svg,
                maidr,
                self.maidr_id,
                use_iframe,
                use_cdn,
                chart_title,
                inline=inline,
                alt=alt,
            ),
            chart_title,
        )

    def _create_html_doc(
        self,
        use_iframe: bool = True,
        data_in_svg: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
        prelude: Any = None,
    ) -> HTMLDocument:
        """Create an HTML document from Tag objects.

        Parameters
        ----------
        use_iframe : bool, default=True
            Whether to render the plot inside an iframe (for notebooks and similar envs).
        data_in_svg : bool, default=True
            See _create_html_tag for details on payload placement strategy.
        use_cdn : bool or {"auto"}, default="auto"
            Controls how ``maidr.js`` is referenced.  See :meth:`render`.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            Written to the schema as ``hoverMode``; see :meth:`render`.
        prelude : TagChild, optional
            A child placed ahead of the chart, so a dependency it carries
            renders its head above the bundle's.
        """
        tag = self._create_html_tag(
            use_iframe, data_in_svg, use_cdn=use_cdn, hover_mode=hover_mode
        )
        children = [tag] if prelude is None else [prelude, tag]
        return HTMLDocument(*children, lang="en")

    @staticmethod
    def _layer_axes_key(plot: MaidrPlot) -> Axes:
        """
        What decides whether two layers can supersede one another.

        The axes itself, not the grid cell it sits in. The duplication this
        resolves comes from the extractor reading every container on
        ``self.ax``, so ``self.ax`` is the thing that makes two layers
        descriptions of the same bars -- and ``ax.twinx()`` gives a *second*
        axes at the *same* ``(row, col)``. Keyed by position, a stacked bar on
        each side of a twinned pair collapsed to one layer and the right-hand
        chart was announced nowhere.

        ``MaidrPlot.__init__`` takes a required ``Axes`` and assigns it, so
        every layer has one and there is no absent-axes case to handle. The
        axes is used as the key directly: ``Axes`` overrides neither
        ``__eq__`` nor ``__hash__``, so it already groups by identity.
        """
        return plot.ax

    @staticmethod
    def _superseded_bar_layers(group: list[MaidrPlot]) -> list[MaidrPlot]:
        """
        The bar layers a segmented layer on the same axes already describes.

        ``GroupedBarPlot`` reads *every* ``BarContainer`` on its axes, so a
        stacked chart built from three ``ax.bar()`` calls registers three
        layers that each describe the whole chart. The first survives; the
        rest are duplicates, and so is any ``BarPlot`` beside them -- whose
        bars, whether it swept the axes or narrowed to its own call's
        container, the segmented layer already covers.

        Layers of any other kind are left alone -- a line over a stacked bar
        is a second layer, not a duplicate of it.

        Parameters
        ----------
        group : list of MaidrPlot
            The layers registered against one axes.

        Returns
        -------
        list of MaidrPlot
            The layers this axes' segmented layer supersedes.
        """
        segmented = [plot for plot in group if isinstance(plot, _SEGMENTED_BAR_PLOTS)]
        if not segmented:
            return []
        survivor = segmented[0]
        return [
            plot
            for plot in group
            if plot is not survivor and isinstance(plot, _AXES_WIDE_BAR_PLOTS)
        ]

    @staticmethod
    def _superseded_line_layers(group: list[MaidrPlot]) -> list[MaidrPlot]:
        """
        The line layers whose every line a fitted curve on the axes reads.

        One ``Line2D`` can reach two layers. ``ax.plot(x, y, label="linear
        fit")`` passes through both patches of ``Axes.plot``: the line patch
        adds it to the axes' ``line`` layer and the smooth patch, matching
        the label, registers it as a ``smooth``. ``smooth`` is what it is, so
        the line is read once, there. A ``line`` layer is dropped when every
        series it would describe is a line a ``smooth`` on the same axes
        reads; a ``MultiLinePlot`` that also holds other series keeps them and
        only stops describing the fit (``MultiLinePlot.leave_out``). A line
        that is kept is also not given the band a ``smooth`` reads as its
        interval (``SmoothPlot.band_region``).

        The rule used to compare types rather than artists: any ``smooth`` on
        the axes dropped every ``line`` layer there. It was written when
        ``regplot`` drew its fit through the patched ``ax.plot``, so the fit
        always arrived twice. ``regplot``, ``residplot``, ``kdeplot`` and
        ``histplot(kde=True)`` now draw in the internal context and register
        only the ``smooth``, so what the type rule still dropped was the
        caller's own line: a reference line over a ``regplot``, a
        ``sns.lineplot`` beside a density, the series drawn before a lowess
        ``residplot``.

        Asked per axes. ``deduplicate_smooth_and_line`` used to ask it of the
        whole figure -- *any* smooth anywhere, then drop *every* line
        anywhere -- so a regression line in one panel deleted an unrelated
        line chart in another, and took that panel's grid column with it,
        since no surviving layer carried its index (#378).

        A ``line`` layer of another class is compared by the lines it reads
        where those are known: ``MplfinanceLinePlot`` reads every line on its
        axes, and cannot be narrowed, so it is kept unless all of them are
        fits. ``SegmentLinePlot`` reads a ``LineCollection``, which no
        ``smooth`` reads, so it is never superseded.

        Parameters
        ----------
        group : list of MaidrPlot
            The layers registered against one axes.

        Returns
        -------
        list of MaidrPlot
            The line layers with nothing left to describe but fitted curves.
        """
        # Only the line each smooth was handed at registration. A smooth
        # built without one guesses the first labelled line on the axes when
        # it is read, which can be the caller's own series, so it supersedes
        # nothing here: both layers are kept rather than the wrong one
        # dropped (`SmoothPlot.recorded_line`).
        smooths = [
            plot
            for plot in group
            if isinstance(plot, SmoothPlot) and plot.recorded_line() is not None
        ]
        fits = {plot.recorded_line() for plot in smooths}
        if not fits:
            return []
        bands = tuple(
            region
            for region in (plot.band_region() for plot in smooths)
            if region is not None
        )
        superseded: list[MaidrPlot] = []
        # Dispatched on the classes whose lines are known. A `line` layer of
        # any other class -- one added later included -- is kept: the rule
        # cannot say it duplicates a fit, and keeping a layer is the safe
        # side. `SegmentLinePlot` is a `MultiLinePlot` whose series are
        # stand-ins rebuilt from a `LineCollection`, so none is ever a fit's.
        for plot in group:
            if plot.type != PlotType.LINE:
                continue
            if isinstance(plot, MultiLinePlot):
                if not plot.leave_out(fits, bands):
                    superseded.append(plot)
            elif isinstance(plot, MplfinanceLinePlot):
                read = [line for line in plot.ax.get_lines() if line.get_xydata().size]
                # True for an empty `read` too, and meant: a layer with no
                # line to read raises `ExtractionError`, fatal to the figure,
                # and main dropped it beside a smooth as well. The same holds
                # for a `MultiLinePlot` left with nothing by `leave_out`.
                if all(line in fits for line in read):
                    superseded.append(plot)
        return superseded

    def _duplicate_smooth_layers(self) -> list[MaidrPlot]:
        """
        Fitted curves registered more than once under one ``_smooth_gid``.

        Deliberately still asked of the whole figure rather than per axes: a
        ``_smooth_gid`` names one curve, and whether the same one can be
        registered against two axes is not something this change measured. The
        scoping is left as it was; only the bookkeeping moves, so that these
        drops go through the same lockstep filter as the rest.

        This rule alone cannot fire on the pass's *first* run.
        ``_smooth_gid`` is assigned during extraction, which is what reading
        ``plot.elements`` triggers -- so when ``_create_html_tag`` runs the
        pass before collecting artists, every gid is still ``None``. Only the
        run inside ``_flatten_maidr`` can see a collision, by which point the
        artists are tagged. The consequence is bounded: a dropped layer's
        artists keep a tag no schema layer references, which is inert, and
        the surviving layers keep their own ids because the filter is
        lockstep. It is *not* the misattribution the other two rules caused,
        and it is worth knowing that this one rule sees a later snapshot than
        its neighbours.

        Returns
        -------
        list of MaidrPlot
            Every smooth layer whose gid was already claimed by an earlier one.
        """
        seen: set[str] = set()
        duplicates: list[MaidrPlot] = []
        for plot in self._plots:
            if plot.type != PlotType.SMOOTH:
                continue
            gid = getattr(plot, "_smooth_gid", None)
            if not gid:
                continue
            if gid in seen:
                duplicates.append(plot)
            else:
                seen.add(gid)
        return duplicates

    def _drop_superseded_layers(self) -> None:
        """
        Drop every layer another layer on the same axes already describes.

        ``GroupedBarPlot`` reads *every* ``BarContainer`` on its axes, so a
        stacked chart built from three ``ax.bar()`` calls registers three
        layers that each describe the whole chart. One has to survive and the
        rest are duplicates.

        Which one survives is the part that was wrong. This used to key off
        ``self.plot_type`` -- a *figure-wide* "highest priority type seen",
        where ``STACKED``/``DODGED`` outrank everything -- and then keep
        ``position_plots[0]``, the first layer registered at each position
        whatever its type. Three things followed, none of which errored (#376):

        * a stacked bar in one panel collapsed **every** panel to its first
          layer, so an unrelated scatter overlay in the next panel along
          simply stopped being announced;
        * which layer survived was registration order, so a reference line
          drawn before the bars meant the bar chart was the thing dropped;
        * matplotlib's own documented stacked bar -- ``bottom`` omitted on the
          first call, as everyone writes it -- registered ``BAR`` then
          ``STACKED``, kept the ``BAR``, and that layer's extractor then found
          six patches against three tick labels and raised ``ExtractionError``,
          which is fatal to the whole figure. Passing ``bottom=np.zeros(n)``
          on the first call avoided it, which is why every test wrote it that
          way.

        So the question is asked per *axes*, and it is asked once. Three rules
        used to answer it in three places, each filtering ``_plots`` on its
        own; they are gathered here so there is one filter and one statement
        of the pairing invariant below. See ``_layer_axes_key`` for why the
        axes and not the grid cell.

        Idempotent, and it has to be: it runs from ``_create_html_tag`` before
        the elements are collected *and* from ``_flatten_maidr``, which can be
        called on its own.

        ``selector_ids`` is filtered in step with ``_plots``. The two are
        paired by index in both directions -- ``_create_html_tag`` tags each
        layer's artists with ``selector_ids[i]``, and ``_flatten_maidr``
        stamps the same index into the layer's selector string -- so dropping
        a layer without dropping its id hands every surviving layer its
        neighbour's, and the highlight lands on the wrong mark with nothing
        raised. Two of the three rules gathered here did exactly that.
        """
        by_axes: dict[Axes, list[MaidrPlot]] = defaultdict(list)
        for plot in self._plots:
            by_axes[self._layer_axes_key(plot)].append(plot)

        # A set of the layers themselves: `MaidrPlot` defines neither
        # `__eq__` nor `__hash__`, so membership is identity, which is what
        # this wants -- two layers of the same type over the same bars are
        # still two objects and only one of them is dropped.
        superseded: set[MaidrPlot] = set()
        for group in by_axes.values():
            superseded.update(self._superseded_bar_layers(group))
            superseded.update(self._superseded_line_layers(group))
        superseded.update(self._duplicate_smooth_layers())

        if not superseded:
            return

        kept = [
            (plot, selector_id)
            for plot, selector_id in zip(self._plots, self.selector_ids)
            if plot not in superseded
        ]
        self._plots = [plot for plot, _ in kept]
        self.selector_ids = [selector_id for _, selector_id in kept]

    def _plain_figure_shown_as(self) -> tuple[str | None, dict[str, Any]]:
        """How a notebook shows this figure drawn without maidr.

        The image matplotlib_inline makes of it, from the kernel's
        ``InlineBackend`` settings; see
        :func:`maidr.util.notebook_figure.notebook_figure_format`. A chart in
        the notebook's frame takes its size and shape.

        Returns
        -------
        tuple of (str or None, dict)
            The figure format, and the arguments IPython's ``print_figure``
            saves the figure with.
        """
        return notebook_figure_format()

    def _figure_metadata(self) -> dict:
        """
        Extract figure-wide metadata for the top-level MAIDR schema.

        Maps matplotlib's figure-level artists onto the top-level MAIDR
        schema fields used by multi-panel figures:

        - ``Figure.suptitle`` -> ``title``
        - ``Figure.supxlabel`` -> ``axes.x.label``
        - ``Figure.supylabel`` -> ``axes.y.label``

        Only authored values are emitted, so figures without figure-level
        text keep their existing schema unchanged. Whitespace-only strings
        count as unauthored, matching the maidr JS engine's trimmed
        "authored" check, and so does a suptitle hidden with
        ``set_visible(False)``, which the figure does not draw. The ``axes``
        value follows the canonical per-axis ``AxisConfig`` form (only
        ``label`` applies at the figure level).

        Returns
        -------
        dict
            A sparse mapping with optional ``title`` and ``axes`` keys.
        """
        metadata: dict = {}

        suptitle = drawn_text(getattr(self._fig, "_suptitle", None)).strip()
        if suptitle:
            metadata[MaidrKey.TITLE] = suptitle

        figure_axes: dict = {}
        supxlabel = self._fig.get_supxlabel().strip()
        if supxlabel:
            figure_axes[MaidrKey.X] = MaidrPlot._axis_config(label=supxlabel)
        supylabel = self._fig.get_supylabel().strip()
        if supylabel:
            figure_axes[MaidrKey.Y] = MaidrPlot._axis_config(label=supylabel)
        if figure_axes:
            metadata[MaidrKey.AXES] = figure_axes

        return metadata

    def _grid_coordinates(self) -> tuple[Callable[[int], int], Callable[[int], int]]:
        """Return functions mapping a gridspec span start to a grid index.

        A panel is keyed by where its span starts, and the emitted grid is
        sized from the largest start seen. That reads a gridspec as a grid of
        positions, which it is only when every axes occupies one cell.

        A library that uses a gridspec for *proportions* breaks the reading.
        ``seaborn.jointplot`` lays three panels out on a 6x6 grid to get the
        marginal-to-joint size ratio, and they start at rows 0 and 1 and
        columns 0 and 5 -- so the largest start forced six columns for two
        occupied ones, and the reader met nine panels holding nothing on the
        way between the three real ones (#513).

        Ranking the starts collapses the rows and columns no axes begins in,
        which are the ones that exist for proportion rather than position.

        Returns
        -------
        tuple of callable
            ``(row_of, col_of)``, each mapping a span start to a grid index.

        Notes
        -----
        Ranked over every axes on the figure rather than only the ones
        carrying a layer, which is what keeps a position the author left
        empty: the middle panel of a ``subplots(1, 3)`` drawn on twice is an
        axes with frame and ticks, on the screen, and a reader should meet
        it. Its own start is what reserves it a column.

        An axes ranked but never occupied costs nothing, because the grid is
        still sized from the largest rank a *panel* reaches -- so a
        heatmap's colorbar, which carries a subplotspec of its own, adds a
        rank rather than a row to arrow through. Ranking preserves order, so
        one falling between two panels separates them exactly as before.
        """
        # Every panel's own spec as well as the figure's axes, so a panel
        # whose axes has been detached from the figure still gets a rank
        # rather than falling to the front of the grid.
        spans = [
            ss
            for ss in (
                *(topmost_subplotspec(ax) for ax in self._fig.axes),
                *(topmost_subplotspec(plot.ax) for plot in self._plots),
            )
            if ss is not None
        ]
        rows = {ss.rowspan.start for ss in spans}
        cols = {ss.colspan.start for ss in spans}
        row_rank = {start: rank for rank, start in enumerate(sorted(rows))}
        col_rank = {start: rank for rank, start in enumerate(sorted(cols))}
        return (
            lambda index: row_rank.get(index, 0),
            lambda index: col_rank.get(index, 0),
        )

    def _flatten_maidr(self) -> dict:
        """Return the top-level MAIDR schema for this figure."""
        # A layer that already describes what another drew is a duplicate of
        # it. Asked per axes rather than per figure -- see the method for what
        # asking it per figure cost (#376, #378).
        self._drop_superseded_layers()

        plot_schemas = []

        for i, plot in enumerate(self._plots):
            schema = plot.schema

            if MaidrKey.SELECTOR in schema and plot.type not in (
                PlotType.BOX,
                PlotType.VIOLIN_BOX,
            ):
                if isinstance(schema[MaidrKey.SELECTOR], str):
                    schema[MaidrKey.SELECTOR] = schema[MaidrKey.SELECTOR].replace(
                        "maidr='true'", f"maidr='{self.selector_ids[i]}'"
                    )
                if isinstance(schema[MaidrKey.SELECTOR], list):
                    for j in range(len(schema[MaidrKey.SELECTOR])):
                        # A string names the layer's own group. A row of a
                        # per-cell grid -- the shape a heatmap or a segmented
                        # bar may emit -- names its elements outright, and is
                        # left as it is.
                        if not isinstance(schema[MaidrKey.SELECTOR][j], str):
                            continue
                        schema[MaidrKey.SELECTOR][j] = schema[MaidrKey.SELECTOR][
                            j
                        ].replace("maidr='true'", f"maidr='{self.selector_ids[i]}'")
                # Decided here, where every layer passes through, against the
                # bundle actually shipped: the processors keep naming what
                # they drew, and the shape the frontend reads is one place to
                # look after the next bundle bump (see _SINGLE_SELECTOR_TYPES).
                if plot.type in _SINGLE_SELECTOR_TYPES:
                    schema[MaidrKey.SELECTOR] = _join_selector_list(
                        schema[MaidrKey.SELECTOR]
                    )

            plot_schemas.append(
                {
                    "schema": schema,
                    "row": getattr(plot, "row_index", 0),
                    "col": getattr(plot, "col_index", 0),
                }
            )

        row_of, col_of = self._grid_coordinates()
        for plot in plot_schemas:
            plot["row"] = row_of(plot.get("row", 0))
            plot["col"] = col_of(plot.get("col", 0))

        max_row = max([plot.get("row", 0) for plot in plot_schemas], default=0)
        max_col = max([plot.get("col", 0) for plot in plot_schemas], default=0)

        subplot_grid: list[list[dict[str, str | list[Any]]]] = [
            [{} for _ in range(max_col + 1)] for _ in range(max_row + 1)
        ]

        position_groups = {}
        for plot in plot_schemas:
            pos = (plot.get("row", 0), plot.get("col", 0))
            if pos not in position_groups:
                position_groups[pos] = []
            position_groups[pos].append(plot["schema"])

        # One entry per position, because `position_groups` already gathered
        # every layer that shares one -- a stacked bar, a violin's KDE and box
        # halves. The branch that used to guard this assignment against an
        # already-filled cell could not fire for that reason, and would have
        # nested a list inside `layers` rather than extending it if it had.
        for (row, col), layers in position_groups.items():
            subplot_grid[row][col] = {"id": Maidr._unique_id(), "layers": layers}

        # Backfill the positions no axes occupies. The grid is sized from the
        # largest row/col any layer reports, so a figure with a gap -- an axes
        # spanning two columns, a `subplots(1, 3)` whose middle axes is never
        # drawn on -- leaves holes between the cells that were filled above.
        #
        # These must carry an empty `layers` list rather than stay bare: the
        # JS core's `Subplot` constructor reads `subplot.layers.length`
        # unguarded, so a cell without the key throws on activation and the
        # whole figure fails to initialize -- not just the empty position.
        for i in range(len(subplot_grid)):
            subplot_grid[i] = [
                cell if cell else {"id": Maidr._unique_id(), "layers": []}
                for cell in subplot_grid[i]
            ]

        return {
            "id": Maidr._unique_id(),
            **self._figure_metadata(),
            "subplots": subplot_grid,
        }

    def _get_svg(
        self,
        embed_data: bool = True,
        schema: dict | None = None,
        inline: InlineScope | None = None,
        shown_as: tuple[str | None, dict[str, Any]] | None = None,
    ) -> HTML:
        """Extract the chart SVG from ``matplotlib.figure.Figure``.

        Parameters
        ----------
        embed_data : bool, default=True
            If True, embed the MAIDR JSON schema as an attribute named 'maidr' on
            the root <svg> element. If False, do not embed JSON in the SVG.
        schema : dict | None, default=None
            If provided, this schema will be used (ensuring a consistent id across
            the page). If None, a new schema will be generated.
        inline : InlineScope | None, default=None
            Scopes the SVG to the chart, for a page it shares with others. When
            it refuses, it says why in its ``refused`` and the SVG is left as
            it was.
        shown_as : tuple of (str or None, dict), optional
            Given for a chart in a notebook's frame: the format the notebook
            shows the plain figure in and the arguments it saves it with.
            The SVG is then given that figure's size and shape, and the
            frame's stylesheet a class to find it by.
        """
        svg_buffer = io.StringIO()
        self._fig.savefig(svg_buffer, format="svg")
        str_svg = svg_buffer.getvalue()

        etree.register_namespace("svg", "http://www.w3.org/2000/svg")

        # A chart that only gets the root's two attributes is written as
        # text, to the same bytes lxml would write; see `maidr.util.svg_root`.
        if (
            inline is None
            and shown_as is None
            and not self._changes_svg()
            and is_plain_svg(str_svg)
        ):
            current_schema = schema if schema is not None else self._flatten_maidr()
            attributes = {}
            if isinstance(current_schema, dict) and "id" in current_schema:
                attributes["id"] = str(current_schema["id"])
            if embed_data:
                attributes["maidr"] = json.dumps(current_schema, check_circular=False)
            text = with_root_attributes(str_svg, attributes)
            if text is not None:
                return HTML(text)

        tree_svg = etree.fromstring(str_svg.encode(), parser=None)

        # Matplotlib wrote the tagged groups in draw order. A layer that walks
        # its artists in another order needs the document to follow it, or
        # the positional selector lands every highlight on the wrong mark.
        for plot, selector_id in zip(self._plots, self.selector_ids):
            if plot.orders_svg_by_elements:
                _order_tagged_groups(tree_svg, selector_id, plot.elements)
            plot.finish_svg(tree_svg)

        root_svg = None
        # Find the `svg` tag and optionally embed MAIDR data.
        for element in tree_svg.iter(tag="{http://www.w3.org/2000/svg}svg"):
            current_schema = schema if schema is not None else self._flatten_maidr()
            # Ensure SVG id matches schema id in both modes
            if isinstance(current_schema, dict) and "id" in current_schema:
                element.attrib["id"] = str(current_schema["id"])  # ensure match
            if inline is not None and isinstance(current_schema, dict):
                try:
                    current_schema = inline.scope(element, current_schema)
                except InlineUnsupported as refusal:
                    inline.refused = refusal
                else:
                    # In the page, at the size and shape it gives the same
                    # figure without maidr; see ``size_like_plain_figure``.
                    size_like_plain_figure(self._fig, element)
            elif shown_as is not None:
                # In a notebook's frame, likewise, and shrinking with it; see
                # ``maidr/assets/frame.css``.
                size_like_plain_figure(self._fig, element, shown_as)
                element.set(
                    "class",
                    " ".join(filter(None, [element.get("class"), FRAME_SVG_CLASS])),
                )
            if embed_data:
                # Compact on purpose: an attribute value is one line to a
                # reader anyway (newlines become `&#10;`), and `indent`
                # would cost the C encoder -- see `_create_html_tag`, which
                # also says why the circular-reference check is skipped.
                element.attrib["maidr"] = json.dumps(
                    current_schema, check_circular=False
                )
            root_svg = element
            break

        svg_buffer = io.StringIO()  # Reset the buffer
        svg_buffer.write(
            etree.tostring(
                root_svg,
                # Not for a chart written into a page, whose indentation
                # would be text in the page; see ``InlineScope.scope``.
                pretty_print=inline is None or inline.refused is not None,
                encoding="unicode",  # type: ignore
            )
        )

        return HTML(svg_buffer.getvalue())

    def _changes_svg(self) -> bool:
        """Whether a layer changes the SVG matplotlib wrote, as `_get_svg` asks.

        Returns
        -------
        bool
            True when a layer has its tagged groups reordered, or changes the
            document in :meth:`~maidr.core.plot.MaidrPlot.finish_svg`.
        """
        return any(
            plot.orders_svg_by_elements
            or type(plot).finish_svg is not MaidrPlot.finish_svg
            for plot, _ in zip(self._plots, self.selector_ids)
        )

    def _set_maidr_id(self, maidr_id: str) -> None:
        """Set a unique identifier to each ``MaidrPlot``."""
        self.maidr_id = maidr_id
        for maidr in self._plots:
            maidr.set_id(maidr_id)

    @staticmethod
    def _unique_id() -> str:
        """Generate a unique identifier string using UUID4."""
        return str(uuid.uuid4())

    @staticmethod
    def _inject_plot(
        plot: HTML,
        maidr: str | None,
        maidr_id,
        use_iframe: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        chart_title: str | None = None,
        *,
        inline: InlineScope | None = None,
        alt: str | None = None,
    ) -> Tag:
        """Embed the plot and associated MAIDR scripts into the HTML structure.

        Parameters
        ----------
        plot : htmltools.HTML
            The rendered SVG markup for the chart.
        maidr : str | None
            Optional ``var maidr = {...}`` script body (used when the
            schema is not embedded in the SVG ``maidr`` attribute).
        maidr_id : Any
            Unused placeholder retained for backwards compatibility.
        use_iframe : bool, default=True
            Whether to wrap the output in an iframe for notebook display.
        use_cdn : bool or {"auto"}, default="auto"
            * ``True``: emit only a CDN ``<script>`` tag (no offline
              fallback).
            * ``False``: emit an :class:`htmltools.HTMLDependency`
              pointing at the bundled ``maidr.js``, whose directory
              ``htmltools`` copies into ``lib_dir``.
            * ``"auto"`` (default): emit a CDN loader with a
              client-side ``onerror`` handler that falls back to the
              bundled copy.  A no-tag dependency ensures the bundled
              files are copied to ``lib_dir`` so the fallback works
              without network access.
        chart_title : str, optional
            The chart's title, which names the iframe for screen readers.
            Passed in rather than read here: this is a static method, and the
            schema the title comes from belongs to the caller (#453).
        inline : InlineScope, optional
            Given when ``plot`` was scoped to be written into the page of a
            Quarto render (#895); see :func:`Maidr._inline_chart`.
        alt : str, optional
            The alt text of the Quarto cell the chart is drawn in, which
            names its iframe; see :func:`iframe_title`.
        """
        if inline is not None:
            return Maidr._inline_chart(plot, use_cdn, chart_title, inline)

        # In a Quarto render the bundle a frame falls back to is stashed in
        # the chart's own output, not one displayed ahead of it: Quarto makes
        # a figure of each output of a ``fig-`` cell, and the stash became a
        # subfigure that took the caption.
        quarto_stash = _quarto_stash(use_cdn) if in_quarto_render(use_iframe) else None

        # Decide whether the iframe-in-notebook "load-once" fast path applies.
        # ``Tag.get_html_string()`` (used by ``wrap_in_iframe_matplotlib``)
        # silently drops ``HTMLDependency`` children, so for iframe renders
        # we must not rely on htmltools to inject the bundled script.
        # Instead we emit a small bootstrap that evaluates the JS source
        # which :func:`maidr.api.init_notebook` has stashed on
        # ``window.__maidrJsSource`` in the parent document.  This matches
        # the Plotly/Bokeh "library loaded once per notebook" pattern and
        # keeps the .ipynb file small.
        #
        # That bootstrap only has a source to read in a notebook, because
        # ``init_notebook()`` returns early everywhere else.  Any other
        # iframed render -- Shiny, Flask -- therefore needs the bundle
        # inlined into the ``srcdoc`` itself; see ``iframe_inline_bundle``.
        in_notebook = Environment.is_notebook()
        will_iframe = use_iframe and (
            Environment.is_flask()
            or in_notebook
            or Environment.is_shiny()
            or Environment.is_pyodide_page()
        )
        iframe_in_notebook = will_iframe and in_notebook
        iframe_inline_bundle = will_iframe and not in_notebook

        children: list[Any]
        if use_cdn is False:
            # The bundled copy is the only source here, so its age is the
            # age of what runs.  Free and offline-safe: only compares
            # against an already-known published version.
            warn_if_bundle_is_stale()
            if iframe_in_notebook:
                # Pull the bundled source from the parent document instead
                # of emitting an ``HTMLDependency`` (which would be lost
                # when the iframe wrapper serializes the tag via
                # ``Tag.get_html_string()``).
                parent_source_script = """
                    (function() {
                        function run() { if (window.main) window.main(); }
                        function go() {
                            try {
                                var jsSrc = window.parent && window.parent.__maidrJsSource;
                                // KaTeX, for LaTeX in AI chat responses.
                                // maidr.js fetches this itself wherever it
                                // was loaded by URL, but an inline script in
                                // a srcdoc iframe gives it nothing to resolve
                                // against, so the rules are injected here.
                                var mathCss = window.parent && window.parent.__maidrMathCssSource;
                                if (mathCss) {
                                    var style = document.createElement('style');
                                    style.textContent = mathCss;
                                    document.head.appendChild(style);
                                    // maidr.js decides whether to fetch the
                                    // stylesheet by looking for a <link> that
                                    // carries this attribute, and a <style>
                                    // never matches. Without the marker it
                                    // logs that maths will render unstyled --
                                    // which is untrue here, the rules are
                                    // right above -- and the console line is
                                    // the only thing the reader would see.
                                    var mark = document.createElement('link');
                                    mark.setAttribute('data-maidr-math', '');
                                    document.head.appendChild(mark);
                                }
                                if (jsSrc) {
                                    var s = document.createElement('script');
                                    s.text = jsSrc;
                                    document.head.appendChild(s);
                                    run();
                                    return;
                                }
                            } catch (_) { /* cross-origin or missing parent */ }
                            // Fallback: init_notebook() was not called, log a hint.
                            if (window.console) {
                                console.warn(
                                    'maidr: use_cdn=False requires maidr.init_notebook() ' +
                                    'to be called once per notebook session, or the bundle ' +
                                    'to be available on window.parent.__maidrJsSource.'
                                );
                            }
                        }
                        if (document.readyState === 'loading') {
                            document.addEventListener('DOMContentLoaded', go);
                        } else {
                            go();
                        }
                    })();
                """
                children = []
                if maidr is not None:
                    children.append(tags.script(maidr, type="text/javascript"))
                children.append(
                    tags.script(parent_source_script, type="text/javascript")
                )
                children.append(tags.div(plot))
            elif iframe_inline_bundle:
                # An iframe outside a notebook: the ``HTMLDependency`` below
                # would be dropped by ``Tag.get_html_string()`` and there is
                # no ``window.parent.__maidrJsSource`` to fall back to, so
                # the frame has to bring the bundle itself -- by URL when
                # the host serves a copy (Shiny, #457), inline otherwise.
                # Without either the plot renders as a picture with no
                # MAIDR runtime attached to it -- no sonification, no
                # braille, no keyboard navigation, and no error to say so.
                bootstrap_script = """
                    (function() {
                        function run() { if (window.main) window.main(); }
                        if (document.readyState === 'loading') {
                            document.addEventListener('DOMContentLoaded', run);
                        } else {
                            run();
                        }
                    })();
                """
                bundle_tags = frame_bundle_tags()
                if bundle_tags is None:
                    # Bundle unreadable; ``inline_bundle_tags`` has already
                    # warned.  A CDN tag is the only remaining source, and
                    # a chart that needs the network beats one that cannot
                    # be read at all.  Same trade ``init_notebook`` makes.
                    bundle_tags = [tags.script(src=bundled_cdn_url(MAIDR_JS_FILENAME))]
                children = list(bundle_tags)
                if maidr is not None:
                    children.append(tags.script(maidr, type="text/javascript"))
                children.append(tags.script(bootstrap_script, type="text/javascript"))
                children.append(tags.div(plot))
            else:
                dep = maidr_html_dependency()
                # ``htmltools`` inserts the bundled ``maidr.js`` via a normal
                # ``<script src="...">`` tag; we still need the same
                # ``window.main()`` bootstrap that the CDN loader performs.
                bootstrap_script = """
                    (function() {
                        function run() { if (window.main) window.main(); }
                        if (document.readyState === 'loading') {
                            document.addEventListener('DOMContentLoaded', run);
                        } else {
                            run();
                        }
                    })();
                """
                children = [dep]
                if maidr is not None:
                    children.append(tags.script(maidr, type="text/javascript"))
                children.append(tags.script(bootstrap_script, type="text/javascript"))
                children.append(tags.div(plot))
        elif use_cdn == "auto":
            # Resolved lazily and only on the CDN paths: ``use_cdn=False``
            # must never touch the network.
            js_cdn_url = maidr_js_cdn_url()
            # Where the bundled copy finds its locale packs, declared only
            # once it is what runs: ``maidr.js`` prefers the global to its
            # own URL, so declaring it up front would hand the CDN copy the
            # bundled version's packs. See ``maidr.util.locale_pack``.
            locale_fallback = locale_fallback_js()
            # Resolution above has established the published version, so
            # the bundled fallback's age is now known for free.  It is a
            # fallback here, not the primary source, so report quietly.
            warn_if_bundle_is_stale(bundle_is_primary=False)
            if iframe_in_notebook:
                # Inside a notebook iframe, relative ``lib/maidr-.../maidr.js``
                # paths cannot be resolved (srcdoc iframes have no base URL).
                # Fall back to the parent-source string (populated by
                # :func:`maidr.api.init_notebook`) if the CDN fetch fails.
                auto_script = f"""
                    (function() {{
                        function bootstrap() {{
                            if (document.readyState === 'loading') {{
                                document.addEventListener('DOMContentLoaded', function() {{ if (window.main) window.main(); }});
                            }} else {{
                                if (window.main) window.main();
                            }}
                        }}
{OFFLINE_FALLBACK_REPORT}
                        function fallbackFromParent() {{
                            {locale_fallback}
                            try {{
                                var jsSrc = window.parent && window.parent.__maidrJsSource;
                                // See the use_cdn=False path: an inline
                                // script cannot resolve maidr-math.css on
                                // its own, so KaTeX travels as a string.
                                var mathCss = window.parent && window.parent.__maidrMathCssSource;
                                if (mathCss) {{
                                    var style = document.createElement('style');
                                    style.textContent = mathCss;
                                    document.head.appendChild(style);
                                    // See the use_cdn=False path: marks the
                                    // rules as already present so maidr.js
                                    // does not report them missing.
                                    var mark = document.createElement('link');
                                    mark.setAttribute('data-maidr-math', '');
                                    document.head.appendChild(mark);
                                }}
                                if (jsSrc) {{
                                    var s = document.createElement('script');
                                    s.text = jsSrc;
                                    document.head.appendChild(s);
                                    bootstrap();
                                }} else {{
                                    reportNoRuntime('the notebook page has no stashed copy');
                                }}
                            }} catch (_) {{
                                reportNoRuntime('the parent page is unreachable');
                            }}
                        }}
                        var s = document.createElement('script');
                        s.src = '{js_cdn_url}';
                        s.onload = bootstrap;
                        s.onerror = fallbackFromParent;
                        document.head.appendChild(s);
                    }})();
                """
                children = []
                if maidr is not None:
                    children.append(tags.script(maidr, type="text/javascript"))
                children.append(tags.script(auto_script, type="text/javascript"))
                children.append(tags.div(plot))
            else:
                # Non-iframe (e.g. ``save_html``): copy the bundle alongside
                # the HTML and emit a CDN loader with an ``onerror``
                # fallback to the relative bundled path.  The browser
                # decides which source to use based on network reachability.
                # An iframe outside a notebook takes this branch too; its
                # fallback resolves only where the host serves a copy and
                # says where (Shiny, #457), and the dependency is dropped.
                files_dep = maidr_bundled_files_dependency()
                bundled_js_rel = served_bundle_url() or (
                    f"{maidr_bundled_relative_dir()}/{MAIDR_JS_FILENAME}"
                )
                fallback_script = f"""
                    (function() {{{OFFLINE_FALLBACK_REPORT}
                        function bootstrap() {{
                            if (document.readyState === 'loading') {{
                                document.addEventListener('DOMContentLoaded', function() {{ if (window.main) window.main(); }});
                            }} else {{
                                if (window.main) window.main();
                            }}
                        }}
                        var existing = document.querySelector('script[src="{js_cdn_url}"]');
                        if (existing) {{ bootstrap(); return; }}
                        var s = document.createElement('script');
                        s.src = '{js_cdn_url}';
                        s.onload = bootstrap;
                        s.onerror = function() {{
                            {locale_fallback}
                            var fb = document.createElement('script');
                            fb.src = '{bundled_js_rel}';
                            fb.onload = bootstrap;
                            fb.onerror = function() {{
                                reportNoRuntime('the bundled copy at {bundled_js_rel} did not load');
                            }};
                            document.head.appendChild(fb);
                        }};
                        document.head.appendChild(s);
                    }})();
                """
                children = [files_dep]
                if maidr is not None:
                    children.append(tags.script(maidr, type="text/javascript"))
                children.append(tags.script(fallback_script, type="text/javascript"))
                children.append(tags.div(plot))
        else:
            # CDN-only: same loader shape as before, but pointed at the
            # resolved version so a browser cannot replay a stale
            # ``@latest`` response for up to a week.
            js_cdn_url = maidr_js_cdn_url()
            script = f"""
                (function() {{
                    var existing = document.querySelector('script[src="{js_cdn_url}"]');
                    if (!existing) {{
                        var s = document.createElement('script');
                        s.src = '{js_cdn_url}';
                        s.onload = function() {{ if (window.main) window.main(); }};
                        document.head.appendChild(s);
                    }} else {{
                        if (document.readyState === 'loading') {{
                            document.addEventListener('DOMContentLoaded', function() {{ if (window.main) window.main(); }});
                        }} else {{
                            if (window.main) window.main();
                        }}
                    }}
                }})();
            """

            children = []
            if maidr is not None:
                children.append(tags.script(maidr, type="text/javascript"))
            children.append(tags.script(script, type="text/javascript"))
            children.append(tags.div(plot))

        # Where the page should find the DotPad SDK, when the session says:
        # ahead of ``maidr.js`` on every path. A head dependency for a
        # document; a plain tag inside an iframe, which keeps only tags.
        dotpad_child = dotpad_config_child(inline=will_iframe)
        if dotpad_child is not None:
            children.insert(0, dotpad_child)

        # Where the bundled ``maidr.js`` finds its locale packs, declared in
        # the window it runs in and ahead of it; inside a notebook frame
        # that is the frame, before the stashed source is evaluated.
        locale_child = locale_config_child(use_cdn, inline=will_iframe)
        if locale_child is not None:
            children.insert(0, locale_child)

        base_html = tags.div(*children)

        # Render the plot inside an iframe in a Jupyter notebook, Google Colab
        # or VSCode notebook, and in a Quarto render whose output is not a
        # web page. ``will_iframe`` is the same condition, decided once above
        # so the branch that picks a source for ``maidr.js`` and the branch
        # that wraps the result cannot disagree about whether there is an
        # iframe.
        if will_iframe:
            base_html = wrap_in_iframe_matplotlib(
                base_html,
                chart_title,
                alt,
                in_notebook=in_notebook_frame(use_iframe),
                in_shiny=in_shiny_frame(use_iframe),
            )
            if quarto_stash is not None:
                # Ahead of the frame, which reads it once its document loads.
                base_html = tags.div(HTML(quarto_stash), base_html)

        return base_html

    @staticmethod
    def _inline_chart(
        plot: HTML,
        use_cdn: bool | Literal["auto"],
        chart_title: str | None,
        inline: InlineScope,
    ) -> Tag:
        """The chart as a page Quarto renders carries it: in the page (#895).

        ``maidr.js`` is loaded once for the page, by whichever chart's loader
        runs first, and binds every chart on it. Under ``"auto"`` the bundle
        it falls back to is stashed by the first chart of the render, as for
        an iframe; under ``use_cdn=False`` every chart carries it, since it is
        each chart's only source and a cell can hide its output.

        Parameters
        ----------
        plot : htmltools.HTML
            The SVG, already scoped by ``inline``.
        use_cdn : bool or {"auto"}
            Where ``maidr.js`` comes from; see :meth:`render`.
        chart_title : str or None
            The chart's title.
        inline : InlineScope
            What scoped the SVG.

        Returns
        -------
        htmltools.Tag
            One ``<div class="maidr-inline">``.
        """
        stash = _quarto_stash(use_cdn)
        cdn_url: str | None = None
        locale_fallback = ""
        mode = use_cdn
        if use_cdn is False:
            warn_if_bundle_is_stale()
            if stash is None:
                # The bundle could not be read, and ``_quarto_stash`` has said
                # so. The CDN copy of the same version is the only source left,
                # as for a frame outside a notebook.
                mode = True
                cdn_url = bundled_cdn_url(MAIDR_JS_FILENAME)
        else:
            cdn_url = maidr_js_cdn_url()
            # Under ``True`` as well: the loader falls back to a copy another
            # chart stashed in the page, and that copy is the bundled one.
            locale_fallback = locale_fallback_js()
            if use_cdn == "auto":
                warn_if_bundle_is_stale(bundle_is_primary=False)

        before_runtime: list[Any] = [
            locale_config_child(use_cdn, inline=True),
            dotpad_config_child(inline=True),
        ]
        if stash is not None:
            before_runtime.append(HTML(stash))
        return inline_chart_tag(
            plot,
            inline,
            chart_title,
            before_runtime=before_runtime,
            loader=loader_js(mode, cdn_url, locale_fallback, compat=inline.compat),
        )
