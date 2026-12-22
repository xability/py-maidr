"""The page script that binds ``maidr.js`` to a chart another library drew.

The Bokeh and qeviz renderers both put the schema on a wrapper round a chart
their library draws in the page, and both highlight through ``onNavigate``,
since no CSS selector reaches the marks. :data:`BIND_CHART_JS` is what the two
share; each has its own script round it, which draws the chart and says what
to highlight.
"""

from __future__ import annotations

#: Function declarations for the inside of a renderer's script, which must
#: define ``schema``, ``wrapper`` and ``started`` (when it began, in ms), and
#: fill in the placeholders ``__LOADER__`` (from
#: :func:`maidr.util.bundle_loader.maidr_loader_js`) and ``__WAIT_MS__``.
#: ``whenParsed(then)`` waits for the document, ``bindChart()`` has maidr.js
#: mount the chart, and ``registerHighlight({onNavigate, clear})`` hands it
#: the callback.
BIND_CHART_JS = """    function whenParsed(then) {
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', then);
        } else {
            then();
        }
    }

    // The callback cannot travel in maidr-data, which is JSON, so it is
    // handed over through the live-data API once the chart has mounted:
    // maidr.js builds the chart's controller from the data stored there on
    // the next focus-in, and that is where onNavigate is wired.
    function registerHighlight(hl) {
        var article = 'maidr-article-' + schema.id;
        var full = Object.assign({}, schema, { onNavigate: hl.onNavigate });
        function attempt() {
            if (Date.now() - started > 2 * __WAIT_MS__) return;
            if (!window.maidrLive || !document.getElementById(article)) {
                setTimeout(attempt, 50);
                return;
            }
            // The article is committed a frame before the chart registers
            // itself for live data, in an effect.
            requestAnimationFrame(function() {
                requestAnimationFrame(function() {
                    if (!window.maidrLive.setData(full)) {
                        setTimeout(attempt, 100);
                        return;
                    }
                    // A reader who focused the chart before now has a
                    // controller built without the callback, and maidr.js
                    // builds another only on the next focus-in. A live
                    // update is the one thing it swaps into a running
                    // controller -- silently, keeping the reader's place --
                    // so the data goes once more as one, then back as the
                    // static chart it is for every later focus-in.
                    var el = document.getElementById(article);
                    if (el && el.contains(document.activeElement)) {
                        window.maidrLive.setData(
                            Object.assign({}, full, { live: true }));
                        window.maidrLive.setData(full);
                    }
                });
            });
        }
        attempt();
        // MAIDR tears its controller down when focus leaves the chart and
        // reports nothing, so the highlight is cleared here instead.
        document.addEventListener('focusout', function() {
            setTimeout(function() {
                var el = document.getElementById(article);
                if (el && !el.contains(document.activeElement)) hl.clear();
            }, 0);
        });
    }

    function announce() {
        wrapper.dispatchEvent(new CustomEvent('maidr:bindchart', { bubbles: true }));
    }

    // Puts the schema on the wrapper and has maidr.js mount it.
    function bindChart() {
        wrapper.setAttribute('maidr-data', JSON.stringify(schema));
        if (window.maidrLive) {
            announce();
            return;
        }
__LOADER__
        // maidr.js reads maidr-data on its first scan only when the page
        // holds no [maidr] chart, so beside a matplotlib or Plotly chart it
        // passes this one by. Once it has run, a chart it did not mount --
        // which it marks with data-maidr-value -- is announced to it.
        (function whenRuntime() {
            if (window.maidrLive) {
                if (!wrapper.hasAttribute('data-maidr-value')) announce();
            } else if (Date.now() - started < 2 * __WAIT_MS__) {
                setTimeout(whenRuntime, 50);
            }
        })();
    }
"""
