"""Render qeviz plots with MAIDR accessibility.

The schema is built here in Python, from the plot's own model (see
:mod:`maidr.qeviz.layers`), and the page draws the plot with qeviz's own
JavaScript, which the ``qe-viz`` package carries: what a reader who can see it
gets is the plot ``qeviz`` shows. The page then puts the schema on a wrapper
round the plot and binds ``maidr.js`` to it, as the Bokeh path does
(:mod:`maidr.util.bind_chart`).

qeviz draws inside a shadow root, which the CSS selectors MAIDR highlights an
SVG chart with cannot reach, so the highlight is an ``onNavigate`` callback
too: it hands the mark being announced to ``setHighlight``, the method qeviz
gives a page for this, and rings the state a reader is on along a trajectory,
which that method has no word for.

Only what qeviz makes public is read: ``QEPlot.model``, and the HTML its
notebook display hook returns, which holds its script and the ``<qe-graph>``
element that says what is drawn.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
import webbrowser
from typing import Any, Literal, cast

from htmltools import HTML, HTMLDocument, Tag, tags

from maidr.core.enum.maidr_key import MaidrKey
from maidr.qeviz.layers import QevizLayer, QevizReader
from maidr.util.bind_chart import BIND_CHART_JS
from maidr.util.bundle_capability import (
    schema_trace_types,
    warn_if_bundle_cannot_render,
)
from maidr.util.bundle_loader import (
    iframe_mode,
    maidr_bundle_children,
    maidr_loader_js,
)
from maidr.util.caller_warning import warn_at_caller
from maidr.util.dotpad import dotpad_config_child, local_dotpad_sdk_dependency
from maidr.util.environment import Environment
from maidr.util.hover_mode import HoverMode, with_hover_mode
from maidr.util.iframe_utils import (
    chart_title_of,
    with_chart_title,
    wrap_in_iframe_plotly,
)
from maidr.util.inline_chart import in_quarto_render
from maidr.util.notebook_figure import in_notebook_frame, in_shiny_frame
from maidr.util.pyodide_display import show_in_page
from maidr.util.quarto_cell import fig_alt as quarto_fig_alt
from maidr.util.script_json import script_json

#: How long the page waits for ``maidr.js`` to mount the chart.
_WAIT_MS = 30000

#: qeviz's script, which comes first in what its display hook returns, and the
#: element that says what is drawn.
_SCRIPT = re.compile(r"\s*(<script\b.*?</script>)", re.DOTALL)
_GRAPH = re.compile(r"<qe-graph\b.*?</qe-graph>", re.DOTALL)


class QevizMaidr:
    """
    Render a qeviz plot with MAIDR accessibility.

    Parameters
    ----------
    plot : qeviz.QEPlot
        The plot, as ``qeviz.from_ena(model)`` or ``qeviz.plot(model)`` and
        the methods chained onto them return it.
    """

    def __init__(self, plot: Any) -> None:
        self.maidr_id = str(uuid.uuid4())
        # A round trip through JSON, by qeviz's own rules, leaves the plain
        # values its page is given: no NumPy number, no timestamp.
        self._model = json.loads(json.dumps(plot.model, default=str))
        page = plot._repr_html_()
        script = _SCRIPT.match(page)
        graph = _GRAPH.search(page, script.end() if script else 0)
        if script is None or graph is None:
            raise ValueError(
                "maidr could not read this qeviz plot: its HTML holds no "
                "<qe-graph>. Please report this with the version of qe-viz "
                "you have installed."
            )
        self._script = script.group(1)
        self._graph = graph.group(0)
        reader = QevizReader(self._model, self._graph)
        self._title = reader.title
        self._fills_width = reader.fills_width
        self._height = reader.height
        self._layers = reader.layers()
        # Every id is this one or starts with it, so Streamlit, which renames
        # the id its wrapper carries, renames them all and does not load an
        # unchanged chart again (``maidr/widget/_document.py``).
        for index, layer in enumerate(self._layers):
            layer.schema[MaidrKey.ID.value] = f"{self.maidr_id}-layer-{index}"
        if not self._layers:
            warn_at_caller(
                "maidr found nothing drawn in this qeviz plot; it is shown "
                "without keyboard, sound or braille access."
            )

    # ------------------------------------------------------------------ #
    #  Public API, mirroring BokehMaidr                                    #
    # ------------------------------------------------------------------ #

    def render(
        self,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> Tag:
        """Return the maidr plot, in an iframe where the host needs one.

        Parameters
        ----------
        use_cdn : bool or {"auto"}, default="auto"
            Where ``maidr.js`` comes from; see :func:`maidr.render`. qeviz's
            own script is always inlined from the installed package.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            Written to the schema as ``hoverMode``; see :func:`maidr.render`.
        """
        return self._create_html_tag(
            use_iframe=True, use_cdn=use_cdn, hover_mode=hover_mode
        )

    def show(
        self,
        renderer: Literal["auto", "ipython", "browser"] = "auto",
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> object:
        """Display the accessible qeviz plot.

        Parameters
        ----------
        renderer : {"auto", "ipython", "browser"}, default="auto"
            Renderer to use.
        use_cdn : bool or {"auto"}, default="auto"
            See :meth:`render`.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            See :meth:`render`.
        """
        # Stash the bundle on the notebook ``window`` for the iframe loader;
        # see ``PlotlyMaidr.show``, which this mirrors.
        try:
            from maidr.api import _init_notebook_for_show

            _init_notebook_for_show(use_cdn)
        except Exception:
            pass

        if renderer == "auto":
            _renderer = cast(Literal["ipython", "browser"], Environment.get_renderer())
        else:
            _renderer = renderer

        if not Environment.is_pyodide_page() and (
            _renderer == "browser" and not Environment.is_notebook()
        ):
            return self._open_plot_in_browser(use_cdn=use_cdn, hover_mode=hover_mode)

        html = self.render(use_cdn, hover_mode=hover_mode)
        if Environment.is_pyodide_page():
            return show_in_page(html)
        return html.show(_renderer)

    def save_html(
        self,
        file: str,
        *,
        lib_dir: str | None = "lib",
        include_version: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        hover_mode: HoverMode | None = None,
    ) -> str:
        """Save the accessible HTML representation to a file.

        Parameters
        ----------
        file : str
            Destination HTML file path.
        lib_dir : str | None, default="lib"
            Folder (relative to ``file``) used for static dependencies.
        include_version : bool, default=True
            Whether to stamp the dependency folder name with a version.
        use_cdn : bool or {"auto"}, default="auto"
            See :meth:`render`. When set to ``False`` or ``"auto"`` the
            bundled MAIDR JS assets are copied into ``lib_dir``.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            See :meth:`render`.
        """
        tag = self._create_html_tag(False, use_cdn=use_cdn, hover_mode=hover_mode)
        prelude = local_dotpad_sdk_dependency(
            use_cdn=use_cdn, lib_prefix=lib_dir, include_version=include_version
        )
        children = [tag] if prelude is None else [prelude, tag]
        return HTMLDocument(*children, lang="en").save_html(
            file, libdir=lib_dir, include_version=include_version
        )

    # ------------------------------------------------------------------ #
    #  Schema and HTML                                                     #
    # ------------------------------------------------------------------ #

    @property
    def layers(self) -> list[QevizLayer]:
        """Every layer of the plot, in the order a reader meets them."""
        return self._layers

    def _flatten_maidr(self) -> dict | None:
        """
        Build the MAIDR schema: one subplot holding every layer.

        Returns
        -------
        dict or None
            The schema, or ``None`` when the plot draws nothing to read.
        """
        if not self._layers:
            return None
        schema: dict[str, Any] = {MaidrKey.ID.value: self.maidr_id}
        if self._title:
            schema[MaidrKey.TITLE.value] = self._title
        schema["subplots"] = [
            [
                {
                    MaidrKey.ID.value: f"{self.maidr_id}-subplot",
                    "layers": [layer.schema for layer in self._layers],
                }
            ]
        ]
        return schema

    def _create_html_tag(
        self,
        use_iframe: bool = True,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> Tag:
        """Create HTML with the qeviz plot and MAIDR bound to it.

        Parameters
        ----------
        use_iframe : bool, default=True
            Wrap the output in an iframe in a notebook, Shiny or Flask.
        use_cdn : bool or {"auto"}, default="auto"
            See :meth:`render`.
        hover_mode : {"pointermove", "click", "off"} or None, default=None
            See :meth:`render`.
        """
        will_iframe, iframe_in_notebook, iframe_inline_bundle = iframe_mode(use_iframe)
        schema = self._flatten_maidr()
        if schema is not None:
            schema = with_hover_mode(schema, hover_mode)
            if use_cdn is not True:
                warn_if_bundle_cannot_render(
                    schema_trace_types(schema), bundle_is_primary=use_cdn is False
                )

        wrapper_id = f"maidr-qeviz-{self.maidr_id}"
        plot_id = f"{wrapper_id}-plot"
        values = {
            "MODEL": script_json(self._model),
            "SCHEMA": script_json(schema),
            "HIGHLIGHT": script_json(
                {layer.schema["id"]: layer.highlight for layer in self._layers}
            ),
            "WRAPPER": script_json(wrapper_id),
            "PLOT": script_json(plot_id),
            "WAIT_MS": str(_WAIT_MS),
            "LOADER": maidr_loader_js(use_cdn, iframe_in_notebook=iframe_in_notebook),
        }
        # One pass, so a value is never scanned for placeholders itself.
        init_script = _PLACEHOLDER.sub(
            lambda match: values[match.group(1)], _INIT_TEMPLATE
        )

        children: list[Any] = maidr_bundle_children(
            use_cdn,
            iframe_in_notebook=iframe_in_notebook,
            iframe_inline_bundle=iframe_inline_bundle,
        )
        dotpad_child = dotpad_config_child(inline=will_iframe)
        if dotpad_child is not None:
            children.insert(0, dotpad_child)
        base_html = tags.div(
            *children,
            HTML(self._script),
            tags.div(
                # As tall as the plot in it: qeviz lays the plot out at 100% of
                # an element with no height of its own, which came to that of
                # the frame while it was measured, none, and a Shiny app's
                # frame was then too short for maidr's text.
                Tag(
                    "qe-visual",
                    HTML(self._graph),
                    id=plot_id,
                    style=f"height: {self._height};" if self._height else None,
                ),
                id=wrapper_id,
            ),
            tags.script(HTML(init_script), type="text/javascript"),
        )

        chart_title = chart_title_of(schema or {})
        if will_iframe:
            # qeviz draws and maidr.js mounts after ``iframe.onload``, which
            # is the case the Plotly wrapper's delayed resizing handles.
            base_html = wrap_in_iframe_plotly(
                base_html,
                chart_title,
                quarto_fig_alt() if in_quarto_render(use_iframe) else None,
                in_notebook=in_notebook_frame(use_iframe),
                keep_padding=True,
                fill_width=self._fills_width,
                in_shiny=in_shiny_frame(use_iframe),
            )
        return with_chart_title(base_html, chart_title)

    def _open_plot_in_browser(
        self,
        use_cdn: bool | Literal["auto"] = "auto",
        *,
        hover_mode: HoverMode | None = None,
    ) -> None:
        """Open the rendered HTML in a browser via a temp file."""
        static_temp_dir = os.path.join(tempfile.gettempdir(), "maidr")
        os.makedirs(static_temp_dir, exist_ok=True)
        html_file_path = self.save_html(
            os.path.join(static_temp_dir, "maidr_qeviz_plot.html"),
            use_cdn=use_cdn,
            hover_mode=hover_mode,
        )
        webbrowser.open(f"file://{html_file_path}")


#: The placeholders :data:`_INIT_TEMPLATE` is filled in at.
_PLACEHOLDER = re.compile(r"__(MODEL|SCHEMA|HIGHLIGHT|WRAPPER|PLOT|WAIT_MS|LOADER)__")

#: The page script, built by placeholder replacement as the Bokeh one is.
_INIT_TEMPLATE = (
    """(function() {
    var schema = __SCHEMA__;
    var highlight = __HIGHLIGHT__;
    var wrapper = document.getElementById(__WRAPPER__);
    var plot = document.getElementById(__PLOT__);
    var started = Date.now();

"""
    + BIND_CHART_JS
    + """
    // --- Highlight: MAIDR's onNavigate, answered by qeviz. ---
    var graph = plot.querySelector('qe-graph');
    var rings = [];

    function clear() {
        if (graph.clearHighlight) graph.clearHighlight();
        rings.forEach(function(ring) { ring.remove(); });
        rings = [];
    }

    // A ring in a drawn group, its size given in CSS pixels.
    function ringAt(group, x, y, radius) {
        var scale = group.getScreenCTM && group.getScreenCTM();
        if (!scale || !scale.a) return;
        var pixel = 1 / Math.abs(scale.a);
        var ring = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        ring.setAttribute('cx', x);
        ring.setAttribute('cy', y);
        ring.setAttribute('r', radius * pixel);
        ring.setAttribute('fill', 'none');
        ring.setAttribute('stroke', '#f5a623');
        ring.setAttribute('stroke-width', 3 * pixel);
        ring.setAttribute('pointer-events', 'none');
        group.appendChild(ring);
        rings.push(ring);
    }

    // A state along a trajectory has no id to highlight by: ringed here, at
    // the place qeviz holds for it, in the coordinates it draws it in.
    function ringState(unit, index) {
        var drawn = graph.__data__ && graph.__data__.trajectories;
        var line = drawn && drawn.get && drawn.get(unit);
        var state = line && line.activePoints && line.activePoints[index];
        var group = graph.shadowRoot
            && graph.shadowRoot.querySelector('.qe-trajectory-group');
        if (state && group) ringAt(group.parentNode, state.x, state.y, 8);
    }

    // qeviz rings circles and squares, and puts the ring of any other mark --
    // a triangle, a diamond, the cube of a 2.5D mean -- at the plot's origin.
    // Those are ringed here. Returns whether the mark was one.
    function ringShape(id) {
        var mark = graph.shadowRoot && graph.shadowRoot.querySelector(
            '[data-point-id="' + CSS.escape(id) + '"]');
        if (!mark || /^(circle|rect)$/i.test(mark.tagName)) return false;
        var box = mark.getBBox();
        var scale = mark.getScreenCTM();
        ringAt(mark.parentNode, box.x + box.width / 2, box.y + box.height / 2,
            Math.max(box.width, box.height) / 2 * Math.abs(scale ? scale.a : 1) * 1.4 + 3);
        return true;
    }

    // A network reports the connections of the code a reader is on, not the
    // code: it is the end they share that has no others. The two codes of a
    // pair joined to nothing else cannot be told apart, and both are ringed.
    function codeOf(marks, edges) {
        var count = {};
        marks.forEach(function(mark) {
            mark.edges.forEach(function(edge) {
                if (edge[0] === edge[1]) return;
                edge.forEach(function(code) { count[code] = (count[code] || 0) + 1; });
            });
        });
        return [edges[0].source, edges[0].target].filter(function(code) {
            return count[code] === edges.length && edges.every(function(edge) {
                return edge.source === code || edge.target === code;
            });
        });
    }

    function onNavigate(info) {
        clear();
        var marks = info && highlight[info.layerId];
        if (!marks) return;
        if (marks[0].unit !== undefined) {
            var line = marks[info.row];
            if (line) ringState(line.unit, line.states[info.col]);
            return;
        }
        var edges = [], nodes = [];
        (info.pointIndices || []).forEach(function(i) {
            if (!marks[i]) return;
            marks[i].edges.forEach(function(edge) {
                edges.push({ source: edge[0], target: edge[1] });
            });
            nodes = nodes.concat(marks[i].nodes);
        });
        if (edges.length && !nodes.length) nodes = codeOf(marks, edges);
        nodes = nodes.filter(function(id) { return !ringShape(id); });
        if (graph.setHighlight) graph.setHighlight({ edges: edges, nodes: nodes });
    }

    whenParsed(function() {
        if (plot.setModelData) {
            plot.setModelData(__MODEL__);
        } else if (window.console) {
            console.error('[maidr] qeviz did not load, so the plot cannot be drawn.');
        }
        if (!schema) return;
        bindChart();
        registerHighlight({ onNavigate: onNavigate, clear: clear });
    });
})();"""
)
