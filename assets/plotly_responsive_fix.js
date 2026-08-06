/* plotly_responsive_fix.js
 * Disable Plotly's responsive auto-resize to prevent the chart areas from
 * continuously expanding after page load. We hook into the global Plotly.newPlot
 * and Plotly.react wrappers (Dash bundles Plotly.js) and override the config
 * to set responsive=false, which stops the recursive resize feedback loop.
 */
(function() {
    function patchPlot() {
        if (typeof Plotly === 'undefined' || !Plotly.newPlot) return false;
        if (Plotly._pikachuPatched) return true;
        var origNewPlot = Plotly.newPlot;
        Plotly.newPlot = function(gd, data, layout, config) {
            config = config || {};
            if (config.responsive === undefined || config.responsive === true) {
                config.responsive = false;
            }
            return origNewPlot.apply(this, arguments);
        };
        if (Plotly.react) {
            var origReact = Plotly.react;
            Plotly.react = function(gd, data, layout, config) {
                config = config || {};
                if (config.responsive === undefined || config.responsive === true) {
                    config.responsive = false;
                }
                return origReact.apply(this, arguments);
            };
        }
        Plotly._pikachuPatched = true;
        return true;
    }

    // Try to patch immediately and retry until Plotly.js is loaded.
    if (!patchPlot()) {
        var tries = 0;
        var timer = setInterval(function() {
            if (patchPlot() || ++tries > 100) clearInterval(timer);
        }, 50);
    }
})();
