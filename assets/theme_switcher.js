/**
 * Dynamic Theme, Typography, Mantine Scheme, Plotly Relayout Bus & Live Desk Clock
 * Supports Themes: "stitch1", "stitch2", "emerald", "copper", "swiss", "ft_paper",
 *                  "cyborg", "bloomberg", "slate", "dawn"
 * Supports Nav Modes: "foldable" (hover-rail), "accordion" (classic fixed), "expanded" (flat open tree)
 */
(function() {
  var LIGHT_THEMES = {
    dawn: true,
    swiss: true,
    ft_paper: true,
    Dawn: true
  };

  // Per-theme Google Font lazy loader (eliminates 250+ unused @font-face rules on cold boot)
  var THEME_FONT_URLS = {
    stitch2: 'https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap',
    emerald: 'https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&family=Outfit:wght@500;600;700&display=swap',
    copper: 'https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Sans+Condensed:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500;600;700&display=swap',
    swiss: 'https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700&family=Fira+Code:wght@400;500;600;700&display=swap',
    ft_paper: 'https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400..700;1,6..72,400..600&family=Source+Sans+3:wght@400;500;600;700&family=Libre+Franklin:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500;600;700&display=swap',
    bloomberg: 'https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600;700&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap',
    cyborg: 'https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;600;700&family=Fira+Code:wght@400;500;600;700&display=swap',
    slate: 'https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600;700&display=swap',
    dawn: 'https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700&family=Source+Sans+3:wght@400;500;600;700&display=swap'
  };

  function ensureThemeFonts(theme) {
    var key = (theme || 'stitch1').toLowerCase();
    var href = THEME_FONT_URLS[key];
    if (!href) return;
    if (document.querySelector('link[data-pikachu-font="' + key + '"]')) return;
    try {
      var link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = href;
      link.setAttribute('data-pikachu-font', key);
      document.head.appendChild(link);
    } catch (e) {}
  }

  var initialSelectorSyncDone = false;
  var activeTheme = 'stitch1';
  var relayoutTimers = [];

  function isLightTheme(theme) {
    return Boolean(theme && LIGHT_THEMES[theme]);
  }

  function parseColorLuminance(colorStr) {
    if (!colorStr || typeof colorStr !== 'string') return null;
    var c = colorStr.trim().toLowerCase();
    if (c === 'white') return 255;
    if (c === 'black') return 0;
    var hex = c.match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/);
    if (hex) {
      var h = hex[1];
      var r = h.length === 3 ? parseInt(h[0] + h[0], 16) : parseInt(h.slice(0, 2), 16);
      var g = h.length === 3 ? parseInt(h[1] + h[1], 16) : parseInt(h.slice(2, 4), 16);
      var b = h.length === 3 ? parseInt(h[2] + h[2], 16) : parseInt(h.slice(4, 6), 16);
      return 0.299 * r + 0.587 * g + 0.114 * b;
    }
    var rgb = c.match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/);
    if (rgb) {
      return 0.299 * (+rgb[1]) + 0.587 * (+rgb[2]) + 0.114 * (+rgb[3]);
    }
    return null;
  }

  function needsContrastFlip(colorStr, lightMode) {
    var lum = parseColorLuminance(colorStr);
    if (lum === null) return true; // unset / inherited from plotly_dark
    return lightMode ? lum > 175 : lum < 80;
  }

  function restyleSinglePlot(plotEl) {
    if (!plotEl || !window.Plotly || typeof window.Plotly.relayout !== 'function') return false;
    if (!plotEl._fullLayout || plotEl._pikachuRestyling) return false;

    var targetEl = document.body || document.documentElement;
    var cs = window.getComputedStyle(targetEl);
    var bgCard = cs.getPropertyValue('--bg-card').trim() || '#141419';
    var textPrimary = cs.getPropertyValue('--text-primary').trim() || '#ffffff';
    var textSecondary = cs.getPropertyValue('--text-secondary').trim() || '#d8dee6';
    var textMuted = cs.getPropertyValue('--text-muted').trim() || '#a3afbf';
    var borderSubtle = cs.getPropertyValue('--border-subtle').trim() || 'rgba(255, 255, 255, 0.08)';
    var fontUi = cs.getPropertyValue('--font-ui').trim() || 'Inter, sans-serif';
    var fontHeading = cs.getPropertyValue('--font-heading').trim() || fontUi;
    var fontCaption = cs.getPropertyValue('--font-caption').trim() || fontUi;
    var fontData = cs.getPropertyValue('--font-data').trim() || 'JetBrains Mono, monospace';
    var light = isLightTheme(activeTheme);

    var fl = plotEl._fullLayout;
    // Also detect if Plotly replaced layout via newPlot/react with plotly_dark white font
    var curFontColor = fl.font && fl.font.color ? fl.font.color : '';
    var fontMismatch = needsContrastFlip(curFontColor, light);
    if (
      plotEl._pikachuStyledTheme === activeTheme &&
      fl.paper_bgcolor === bgCard &&
      !fontMismatch
    ) {
      return true;
    }

    var update = {
      paper_bgcolor: bgCard,
      plot_bgcolor: bgCard,
      'font.color': textSecondary,
      'font.family': fontUi,
      'title.font.color': textPrimary,
      'title.font.family': fontHeading,
      'legend.font.color': textSecondary,
      'legend.font.family': fontCaption,
      'legend.bgcolor': 'rgba(0,0,0,0)',
      'hoverlabel.bgcolor': bgCard,
      'hoverlabel.bordercolor': borderSubtle,
      'hoverlabel.font.color': textPrimary,
      'hoverlabel.font.family': fontData
    };

    Object.keys(fl).forEach(function(key) {
      if (/^(x|y)axis\d*$/.test(key)) {
        update[key + '.gridcolor'] = borderSubtle;
        update[key + '.zerolinecolor'] = borderSubtle;
        update[key + '.linecolor'] = borderSubtle;
        update[key + '.tickfont.color'] = textMuted;
        update[key + '.tickfont.family'] = fontData;
        update[key + '.title.font.color'] = textSecondary;
        update[key + '.title.font.family'] = fontCaption;
      } else if (/^coloraxis\d*$/.test(key)) {
        update[key + '.colorbar.tickfont.color'] = textMuted;
        update[key + '.colorbar.tickfont.family'] = fontData;
        update[key + '.colorbar.title.font.color'] = textSecondary;
        update[key + '.colorbar.title.font.family'] = fontCaption;
      } else if (/^polar\d*$/.test(key)) {
        update[key + '.bgcolor'] = bgCard;
        update[key + '.angularaxis.gridcolor'] = borderSubtle;
        update[key + '.angularaxis.tickfont.color'] = textMuted;
        update[key + '.radialaxis.gridcolor'] = borderSubtle;
        update[key + '.radialaxis.tickfont.color'] = textMuted;
      }
    });

    // Global weekend-gap continuity + subtle weekend separators for any date-axis chart
    // that did not already configure rangebreaks or server-side weekend_continuity.
    try {
      var layoutMeta = (plotEl.layout && plotEl.layout.meta) || (fl && fl.meta) || {};
      if (!layoutMeta.weekend_continuity && !plotEl._pikachuWeekendDone) {
        var fullDataAll = Array.isArray(plotEl._fullData) ? plotEl._fullData : [];
        var axisDateMap = {};
        var cartTypes = { scatter: 1, scattergl: 1, candlestick: 1, ohlc: 1, bar: 1 };
        for (var di = 0; di < fullDataAll.length; di++) {
          var dtr = fullDataAll[di];
          if (!dtr || !cartTypes[(dtr.type || '').toLowerCase()]) continue;
          var xarr = dtr.x;
          if (!Array.isArray(xarr) || xarr.length < 4) continue;
          var axRef = dtr.xaxis || 'x';
          var axKey = (axRef === 'x') ? 'xaxis' : ('xaxis' + axRef.slice(1));
          var axObj = fl[axKey];
          if (!axObj || axObj.type !== 'date') continue;
          if (Array.isArray(axObj.rangebreaks) && axObj.rangebreaks.length > 0) continue;
          if (!axisDateMap[axRef]) axisDateMap[axRef] = [];
          for (var xi = 0; xi < xarr.length; xi++) {
            var xv = xarr[xi];
            if (xv == null) continue;
            var ms = (typeof xv === 'number') ? xv : Date.parse(String(xv));
            if (isFinite(ms)) axisDateMap[axRef].push(ms);
          }
        }

        var existingShapes = (plotEl.layout && Array.isArray(plotEl.layout.shapes))
          ? plotEl.layout.shapes.filter(function(sh) { return !sh || sh.name !== '__weekend_sep__'; })
          : [];
        var shapesAdded = false;
        var sepColor = light ? 'rgba(100, 116, 139, 0.30)' : 'rgba(148, 163, 184, 0.26)';

        Object.keys(axisDateMap).forEach(function(axRef) {
          var rawMs = axisDateMap[axRef];
          if (rawMs.length < 4) return;
          rawMs.sort(function(a, b) { return a - b; });
          // Deduplicate sorted timestamps
          var uniq = [rawMs[0]];
          for (var u = 1; u < rawMs.length; u++) {
            if (rawMs[u] !== rawMs[u - 1]) uniq.push(rawMs[u]);
          }
          if (uniq.length < 4) return;

          var diffsH = [];
          var sunCount = 0;
          var satMidCount = 0;
          for (var k = 0; k < uniq.length; k++) {
            var dtObj = new Date(uniq[k]);
            var dow = dtObj.getDay(); // 0=Sun, 6=Sat
            if (dow === 0) sunCount++;
            if (dow === 6 && dtObj.getHours() >= 9) satMidCount++;
            if (k > 0) {
              var dh = (uniq[k] - uniq[k - 1]) / 3600000;
              if (dh > 0) diffsH.push(dh);
            }
          }
          if (diffsH.length < 3) return;
          diffsH.sort(function(a, b) { return a - b; });
          var medianH = diffsH[Math.floor(diffsH.length / 2)];
          // Skip monthly/quarterly macro charts and 24/7 crypto assets
          if (medianH >= 20 * 24) return;
          if (sunCount / uniq.length > 0.08 || satMidCount / uniq.length > 0.08) return;

          var axKey = (axRef === 'x') ? 'xaxis' : ('xaxis' + axRef.slice(1));
          var rbs = [];
          var sepMs = [];

          if (medianH < 12) {
            var stepMs = medianH * 3600000;
            for (var m = 1; m < uniq.length; m++) {
              var gapH = (uniq[m] - uniq[m - 1]) / 3600000;
              if (gapH >= 18) {
                var spansWe = false;
                for (var h = 0; h <= gapH; h += 6) {
                  var dw = new Date(uniq[m - 1] + h * 3600000).getDay();
                  if (dw === 0 || dw === 6) { spansWe = true; break; }
                }
                if (spansWe) {
                  var b0 = uniq[m - 1] + stepMs;
                  var b1 = uniq[m] - 1000;
                  if (b0 < b1) {
                    rbs.push({ bounds: [new Date(b0).toISOString(), new Date(b1).toISOString()] });
                    sepMs.push(uniq[m]);
                  }
                }
              }
            }
          } else {
            rbs.push({ bounds: ['sat', 'mon'] });
            for (var d = 1; d < uniq.length; d++) {
              var gapD = (uniq[d] - uniq[d - 1]) / 86400000;
              var dCurr = new Date(uniq[d]).getDay();
              var dPrev = new Date(uniq[d - 1]).getDay();
              if (gapD >= 2 && (dCurr === 1 || dPrev === 5)) {
                sepMs.push(uniq[d]);
              }
            }
          }

          if (rbs.length > 0) {
            update[axKey + '.rangebreaks'] = rbs;
            if (sepMs.length > 0 && sepMs.length <= 26) {
              var yKey = (axRef === 'x') ? 'yaxis' : ('yaxis' + axRef.slice(1));
              var yRef = fl[yKey] ? ((axRef === 'x' ? 'y' : ('y' + axRef.slice(1))) + ' domain') : 'paper';
              for (var s = 0; s < sepMs.length; s++) {
                var iso = new Date(sepMs[s]).toISOString();
                existingShapes.push({
                  type: 'line',
                  name: '__weekend_sep__',
                  xref: axRef,
                  yref: yRef,
                  x0: iso,
                  x1: iso,
                  y0: 0,
                  y1: 1,
                  layer: 'below',
                  line: { color: sepColor, width: 1, dash: 'dot' }
                });
                shapesAdded = true;
              }
            }
          }
        });

        if (shapesAdded) {
          update.shapes = existingShapes;
        }
        plotEl._pikachuWeekendDone = true;
      }
    } catch (weErr) {}

    // Recolor subplot titles & layout annotations whose font color clashes with active theme
    var anns = (plotEl.layout && Array.isArray(plotEl.layout.annotations))
      ? plotEl.layout.annotations
      : (Array.isArray(fl.annotations) ? fl.annotations : []);
    for (var ai = 0; ai < anns.length; ai++) {
      var ann = anns[ai];
      if (!ann) continue;
      var annColor = (ann.font && ann.font.color) || (fl.annotations && fl.annotations[ai] && fl.annotations[ai].font && fl.annotations[ai].font.color);
      if (needsContrastFlip(annColor, light)) {
        update['annotations[' + ai + '].font.color'] = textPrimary;
      }
    }

    // Collect bar/scatter/indicator traces with white-on-light or dark-on-dark data labels
    var traceIndicesToFlip = [];
    var fullData = Array.isArray(plotEl._fullData) ? plotEl._fullData : [];
    for (var ti = 0; ti < fullData.length; ti++) {
      var tr = fullData[ti];
      if (!tr) continue;
      if (tr.type === 'heatmap' || tr.type === 'surface' || tr.type === 'choropleth') continue;
      if (tr.text !== undefined || tr.texttemplate !== undefined) {
        var pos = tr.textposition || 'auto';
        if (pos === 'inside') continue;
        var tfColor = tr.textfont && tr.textfont.color;
        if (needsContrastFlip(tfColor, light)) {
          traceIndicesToFlip.push(ti);
        }
      }
    }

    plotEl._pikachuRestyling = true;
    plotEl._pikachuStyledTheme = activeTheme;
    try {
      var p = window.Plotly.relayout(plotEl, update);
      var finish = function() {
        if (traceIndicesToFlip.length > 0 && typeof window.Plotly.restyle === 'function') {
          try {
            var pr = window.Plotly.restyle(plotEl, { 'textfont.color': textPrimary }, traceIndicesToFlip);
            if (pr && typeof pr.finally === 'function') {
              pr.finally(function() { plotEl._pikachuRestyling = false; });
              return;
            }
          } catch (e2) {}
        }
        plotEl._pikachuRestyling = false;
      };
      if (p && typeof p.then === 'function') {
        p.then(finish, finish);
      } else {
        finish();
      }
    } catch (e) {
      plotEl._pikachuRestyling = false;
    }
    return true;
  }

  function restyleAllPlots() {
    var plots = document.querySelectorAll('.js-plotly-plot');
    var allDone = true;
    for (var i = 0; i < plots.length; i++) {
      if (!restyleSinglePlot(plots[i])) {
        allDone = false;
      }
    }
    return allDone;
  }

  function schedulePlotRestyle() {
    for (var i = 0; i < relayoutTimers.length; i++) {
      clearTimeout(relayoutTimers[i]);
    }
    relayoutTimers = [];
    // Multi-step retry catches async React/Plotly mount after SPA route swaps
    var delays = [50, 240, 700, 1400];
    delays.forEach(function(ms) {
      var tid = setTimeout(function() {
        restyleAllPlots();
      }, ms);
      relayoutTimers.push(tid);
    });
  }

  function installPlotlyHooks() {
    if (!window.Plotly || !window.Plotly.newPlot || window.Plotly._pikachuThemeHooked) {
      return Boolean(window.Plotly && window.Plotly._pikachuThemeHooked);
    }
    var origNewPlot = window.Plotly.newPlot;
    window.Plotly.newPlot = function(gd) {
      var res = origNewPlot.apply(this, arguments);
      var el = (typeof gd === 'string') ? document.getElementById(gd) : gd;
      if (el) {
        el._pikachuStyledTheme = null;
        el._pikachuWeekendDone = false;
        if (res && typeof res.then === 'function') {
          res.then(function() { restyleSinglePlot(el); });
        } else {
          setTimeout(function() { restyleSinglePlot(el); }, 20);
        }
      }
      return res;
    };
    if (typeof window.Plotly.react === 'function') {
      var origReact = window.Plotly.react;
      window.Plotly.react = function(gd) {
        var res = origReact.apply(this, arguments);
        var el = (typeof gd === 'string') ? document.getElementById(gd) : gd;
        if (el) {
          el._pikachuStyledTheme = null;
          if (res && typeof res.then === 'function') {
            res.then(function() { restyleSinglePlot(el); });
          } else {
            setTimeout(function() { restyleSinglePlot(el); }, 20);
          }
        }
        return res;
      };
    }
    window.Plotly._pikachuThemeHooked = true;
    restyleAllPlots();
    return true;
  }

  // Wait for Dash-bundled Plotly.js to load, then wrap newPlot/react
  if (!installPlotlyHooks()) {
    var hookTries = 0;
    var hookTimer = setInterval(function() {
      if (installPlotlyHooks() || ++hookTries > 150) {
        clearInterval(hookTimer);
      }
    }, 100);
  }

  function applyTheme(theme, options) {
    var opts = options || {};
    if (!theme) theme = 'stitch1';

    // On initial Dash clientside mount, preserve user's saved localStorage theme
    // if #theme-selector mounted with its static default "stitch1"
    if (!opts.fromStorageInit && !initialSelectorSyncDone) {
      initialSelectorSyncDone = true;
      var stored = null;
      try {
        stored = localStorage.getItem('pikachu_active_theme');
      } catch (e) {}
      if (stored && stored !== theme && theme === 'stitch1') {
        theme = stored;
        if (window.dash_clientside && typeof window.dash_clientside.set_props === 'function') {
          try {
            window.dash_clientside.set_props('theme-selector', { value: stored });
          } catch (e) {}
        }
      }
    }

    activeTheme = theme;
    ensureThemeFonts(theme);
    var light = isLightTheme(theme);
    var scheme = light ? 'light' : 'dark';

    document.documentElement.setAttribute('data-theme', theme);
    document.documentElement.setAttribute('data-mantine-color-scheme', scheme);

    if (document.body) {
      document.body.setAttribute('data-theme', theme);
      document.body.setAttribute('data-mantine-color-scheme', scheme);
      document.body.className = document.body.className.replace(/\btheme-\S+/g, '').trim() + ' theme-' + theme;
    }

    try {
      localStorage.setItem('pikachu_active_theme', theme);
    } catch (e) {}

    window.requestAnimationFrame(function() {
      schedulePlotRestyle();
      try {
        window.dispatchEvent(new CustomEvent('pikachu:themechange', {
          detail: { theme: theme, isLight: light, colorScheme: scheme }
        }));
      } catch (e) {}
    });
  }

  function applyNavMode(mode) {
    if (!mode) mode = 'foldable';
    document.documentElement.setAttribute('data-nav-mode', mode);
    if (document.body) {
      document.body.setAttribute('data-nav-mode', mode);
    }
    try {
      localStorage.setItem('pikachu_nav_mode', mode);
    } catch (e) {}
  }

  // Live zero-server-cost UTC / NY desk clock in sidebar footer
  function tickDeskClock() {
    var utcEl = document.getElementById('stitch-live-utc');
    var nyEl = document.getElementById('stitch-live-est');
    if (!utcEl && !nyEl) return;
    var now = new Date();
    if (utcEl) {
      var hh = String(now.getUTCHours()).padStart(2, '0');
      var mm = String(now.getUTCMinutes()).padStart(2, '0');
      var ss = String(now.getUTCSeconds()).padStart(2, '0');
      utcEl.textContent = 'UTC ' + hh + ':' + mm + ':' + ss;
    }
    if (nyEl) {
      try {
        var nyTime = new Intl.DateTimeFormat('en-GB', {
          timeZone: 'America/New_York',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          hour12: false
        }).format(now);
        nyEl.textContent = 'NY ' + nyTime;
      } catch (e) {
        var est = new Date(now.getTime() - 5 * 3600 * 1000);
        nyEl.textContent = 'EST ' +
          String(est.getUTCHours()).padStart(2, '0') + ':' +
          String(est.getUTCMinutes()).padStart(2, '0') + ':' +
          String(est.getUTCSeconds()).padStart(2, '0');
      }
    }
  }
  setInterval(tickDeskClock, 1000);

  // Initial load: read saved theme and nav mode
  var savedTheme = 'stitch1';
  var savedMode = 'foldable';
  try {
    savedTheme = localStorage.getItem('pikachu_active_theme') || 'stitch1';
  } catch (e) {}
  try {
    savedMode = localStorage.getItem('pikachu_nav_mode') || 'foldable';
  } catch (e) {}

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function() {
      applyTheme(savedTheme, { fromStorageInit: true });
      applyNavMode(savedMode);
      tickDeskClock();
    });
  } else {
    applyTheme(savedTheme, { fromStorageInit: true });
    applyNavMode(savedMode);
    tickDeskClock();
  }

  // Observe newly mounted Plotly charts across tab navigations
  var plotObserver = new MutationObserver(function(mutations) {
    for (var i = 0; i < mutations.length; i++) {
      var m = mutations[i];
      if (m.addedNodes && m.addedNodes.length > 0) {
        for (var j = 0; j < m.addedNodes.length; j++) {
          var node = m.addedNodes[j];
          if (node && node.nodeType === 1) {
            if ((node.classList && (node.classList.contains('js-plotly-plot') || node.classList.contains('dash-graph'))) ||
                (node.querySelector && node.querySelector('.js-plotly-plot, .dash-graph'))) {
              installPlotlyHooks();
              schedulePlotRestyle();
              return;
            }
          }
        }
      }
    }
  });

  plotObserver.observe(document.documentElement, {
    childList: true,
    subtree: true
  });

  // Hook into native change events if triggered directly
  document.addEventListener('change', function(e) {
    if (e.target && e.target.id === 'theme-selector') {
      initialSelectorSyncDone = true;
      applyTheme(e.target.value);
    }
    if (e.target && e.target.id === 'sidebar-mode-selector') {
      applyNavMode(e.target.value);
    }
  });

  window.PikachuTheme = {
    apply: function(theme) { applyTheme(theme); },
    get: function() {
      try {
        return localStorage.getItem('pikachu_active_theme') || activeTheme || 'stitch1';
      } catch (e) {
        return activeTheme || 'stitch1';
      }
    },
    isLight: function(theme) { return isLightTheme(theme || activeTheme); },
    restylePlots: restyleAllPlots
  };

  // Instant 0ms clientside sidebar filter & active route highlight (zero HTTP calls)
  function normRoute(p) {
    var s = String(p || '/').trim().toLowerCase().replace(/\/+$/, '');
    return (!s || s === '/home') ? '/' : s;
  }

  function syncSidebarClient(pathname, query) {
    var norm = normRoute(pathname);
    var q = String(query || '').trim().toLowerCase();

    // 1. Update Home link active highlight
    var homeLink = document.querySelector('#sidebar-home-slot a');
    if (homeLink) {
      var isHome = (norm === '/');
      homeLink.classList.toggle('active', isHome);
      var homeIcon = homeLink.querySelector('svg');
      if (homeIcon) homeIcon.style.color = isHome ? 'var(--accent-gold)' : 'var(--text-muted)';
      var homeTxt = homeLink.querySelector('.stitch-rail-text');
      if (homeTxt) homeTxt.style.fontWeight = isHome ? '600' : '500';
    }

    var navRoot = document.getElementById('sidebar-nav');
    if (!navRoot) return;

    // 2. Highlight active links across foldable, accordion, and expanded modes
    var rows = navRoot.querySelectorAll('.stitch-nav-row');
    var visibleCount = 0;
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      var a = row.querySelector('a[href]');
      if (!a) continue;
      var href = normRoute(a.getAttribute('href'));
      var isActive = (href === norm);
      a.classList.toggle('active', isActive);
      if (a.classList.contains('mantine-NavLink-root')) {
        if (isActive) {
          a.setAttribute('data-active', 'true');
          a.style.color = 'var(--accent-gold)';
          a.style.backgroundColor = 'var(--accent-soft-bg)';
        } else {
          a.removeAttribute('data-active');
          a.style.color = 'var(--text-secondary)';
          a.style.backgroundColor = 'transparent';
        }
      }
      var ico = a.querySelector('svg');
      if (ico) ico.style.color = isActive ? 'var(--accent-gold)' : 'var(--text-muted)';

      // Filter match against link label, href, or parent group title
      var labelTxt = (a.getAttribute('title') || a.textContent || '').toLowerCase();
      var grpWrap = row.closest('.stitch-rail-group, .mantine-Accordion-item, .stitch-expanded-nav-container > div');
      var grpTitleEl = grpWrap ? grpWrap.querySelector('.stitch-rail-group-title, .mantine-Text-root') : null;
      var grpTitle = grpTitleEl ? (grpTitleEl.textContent || '').toLowerCase() : '';
      var isPinnedGrp = Boolean(grpWrap && (grpWrap.classList.contains('pinned-group') || grpTitle.trim() === 'pinned'));
      var matched = !q || labelTxt.indexOf(q) !== -1 || href.indexOf(q) !== -1 || (!isPinnedGrp && grpTitle.indexOf(q) !== -1);
      row.style.display = matched ? '' : 'none';
      if (matched) visibleCount++;
    }

    // 3. Update group container visibility, active flags & filter auto-expand
    var railGroups = navRoot.querySelectorAll('.stitch-rail-group');
    for (var rg = 0; rg < railGroups.length; rg++) {
      var gEl = railGroups[rg];
      var isPin = gEl.classList.contains('pinned-group');
      var gRows = gEl.querySelectorAll('.stitch-nav-row');
      var anyVis = false;
      var anyAct = false;
      for (var k = 0; k < gRows.length; k++) {
        if (gRows[k].style.display !== 'none') anyVis = true;
        var ga = gRows[k].querySelector('a.active');
        if (ga) anyAct = true;
      }
      gEl.style.display = anyVis ? '' : 'none';
      var hdr = gEl.querySelector('.stitch-rail-group-header');
      if (hdr) {
        hdr.classList.toggle('active', anyAct);
        var hSvg = hdr.querySelector('.stitch-rail-icon-box svg');
        if (hSvg && !isPin) hSvg.style.color = anyAct ? 'var(--accent-gold)' : 'var(--text-muted)';
      }
      if (!isPin) {
        var itemsBox = gEl.querySelector('.stitch-group-items');
        if (itemsBox) {
          itemsBox.classList.toggle('active-open', anyAct);
          itemsBox.classList.toggle('filter-open', Boolean(q && anyVis));
        }
        gEl.classList.toggle('active-group', anyAct || Boolean(q && anyVis));
      }
    }
    var divider = navRoot.querySelector('.stitch-rail-divider');
    if (divider) {
      var pinGrp = navRoot.querySelector('.pinned-group');
      divider.style.display = (pinGrp && pinGrp.style.display !== 'none') ? '' : 'none';
    }

    var accItems = navRoot.querySelectorAll('.mantine-Accordion-item');
    for (var ai = 0; ai < accItems.length; ai++) {
      var aEl = accItems[ai];
      var aVis = Array.prototype.some.call(aEl.querySelectorAll('.stitch-nav-row'), function(r) { return r.style.display !== 'none'; });
      aEl.style.display = aVis ? '' : 'none';
      aEl.classList.toggle('stitch-filter-match-open', Boolean(q && aVis));
    }

    var expBlocks = navRoot.querySelectorAll('.stitch-expanded-nav-container > div');
    for (var eb = 0; eb < expBlocks.length; eb++) {
      var eEl = expBlocks[eb];
      var eRows = eEl.querySelectorAll('.stitch-nav-row');
      if (eRows.length === 0) continue;
      var eVis = Array.prototype.some.call(eRows, function(r) { return r.style.display !== 'none'; });
      eEl.style.display = eVis ? '' : 'none';
    }

    // 4. Empty state indicator when filter matches 0 items
    var emptyEl = document.getElementById('sidebar-empty-filter-client');
    if (q && visibleCount === 0) {
      if (!emptyEl) {
        emptyEl = document.createElement('div');
        emptyEl.id = 'sidebar-empty-filter-client';
        emptyEl.className = 'stitch-empty-filter-msg';
        emptyEl.textContent = 'No matching tools';
        navRoot.appendChild(emptyEl);
      }
      emptyEl.style.display = 'block';
    } else if (emptyEl) {
      emptyEl.style.display = 'none';
    }
  }

  // Non-blocking 2px top route-transition progress bar + opacity dim (eliminates stale-page flash)
  var routeSafetyTimer = null;
  var lastRoutePath = normRoute(window.location.pathname);

  function getProgressBar() {
    var bar = document.getElementById('stitch-route-progress');
    if (!bar && document.body) {
      bar = document.createElement('div');
      bar.id = 'stitch-route-progress';
      document.body.appendChild(bar);
    }
    return bar;
  }

  function startRouteProgress() {
    var bar = getProgressBar();
    var pc = document.getElementById('page-content');
    if (bar) {
      bar.classList.remove('done');
      void bar.offsetWidth;
      bar.classList.add('active');
    }
    if (pc) pc.classList.add('stitch-route-loading');
    if (routeSafetyTimer) clearTimeout(routeSafetyTimer);
    routeSafetyTimer = setTimeout(finishRouteProgress, 6000);
  }

  function finishRouteProgress() {
    if (routeSafetyTimer) {
      clearTimeout(routeSafetyTimer);
      routeSafetyTimer = null;
    }
    var bar = document.getElementById('stitch-route-progress');
    var pc = document.getElementById('page-content');
    if (pc) pc.classList.remove('stitch-route-loading');
    if (bar && bar.classList.contains('active')) {
      bar.classList.remove('active');
      bar.classList.add('done');
      setTimeout(function() {
        if (bar) bar.classList.remove('done');
      }, 240);
    }
  }

  function attachPageContentObserver() {
    var pc = document.getElementById('page-content');
    if (!pc || pc._pikachuRouteObserved) return;
    pc._pikachuRouteObserved = true;
    var ro = new MutationObserver(function() {
      finishRouteProgress();
    });
    ro.observe(pc, { childList: true });
  }

  document.addEventListener('click', function(e) {
    var link = e.target && typeof e.target.closest === 'function'
      ? e.target.closest('#app-sidebar a[href^="/"], #sidebar-home-slot a[href^="/"]')
      : null;
    if (!link) return;
    var target = normRoute(link.getAttribute('href'));
    if (target !== lastRoutePath) {
      lastRoutePath = target;
      startRouteProgress();
    }
  }, true);

  window.PikachuSidebar = {
    sync: function(pathname, query) {
      attachPageContentObserver();
      var next = normRoute(pathname);
      if (next !== lastRoutePath) {
        lastRoutePath = next;
        startRouteProgress();
      }
      syncSidebarClient(pathname, query);
    }
  };

  window.PikachuRouteProgress = {
    start: startRouteProgress,
    finish: finishRouteProgress
  };

  window.PikachuNavMode = {
    apply: applyNavMode,
    get: function() {
      try {
        return localStorage.getItem('pikachu_nav_mode') || 'foldable';
      } catch (e) {
        return 'foldable';
      }
    }
  };
})();
