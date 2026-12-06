/**
 * Pikachu Command Center — Apache ECharts v5.6 Theme-Reactive Bridge
 *
 * - Auto-mounts any `[data-ec-chart="1"]` host inserted by Dash (initial load or callbacks).
 * - Cleans up ECharts instances & ResizeObservers on unmount (zero leaks on SPA transitions).
 * - Recursively resolves `$token:<var>`, `$alpha:<var>:<0..1>`, and `$font:<slot>` placeholders
 *   directly against active CSS custom properties across all 10 Pikachu themes (dark & light).
 * - Live-rethemes whenever `data-theme` or `data-mantine-color-scheme` changes (zero reload).
 * - Delegated 0ms toolbar controls: Reset Zoom and PNG export (`getDataURL`).
 * - Pure DOM APIs — never uses innerHTML.
 */
(function () {
  'use strict';

  var INSTANCES = new Map(); // hostEl -> state
  var probeEl = null;

  var FALLBACKS_DARK = {
    'bg-card': '#101218',
    'bg-secondary': '#161922',
    'bg-tertiary': '#1d2230',
    'text-primary': '#e6eaf2',
    'text-secondary': '#b6c0d2',
    'text-muted': '#8b95a7',
    'border-subtle': '#242936',
    'accent-gold': '#f5c542',
    'accent-cyan': '#38bdf8',
    'accent-green': '#22c55e',
    'accent-red': '#ef4444',
    'accent-amber': '#f59e0b'
  };

  var FALLBACKS_LIGHT = {
    'bg-card': '#ffffff',
    'bg-secondary': '#f8fafc',
    'bg-tertiary': '#f1f5f9',
    'text-primary': '#0f172a',
    'text-secondary': '#334155',
    'text-muted': '#64748b',
    'border-subtle': '#cbd5e1',
    'accent-gold': '#2563eb',
    'accent-cyan': '#0284c7',
    'accent-green': '#059669',
    'accent-red': '#dc2626',
    'accent-amber': '#d97706'
  };

  function resolveCssVar(name, isLight) {
    try {
      if (!probeEl) {
        probeEl = document.createElement('span');
        probeEl.style.position = 'fixed';
        probeEl.style.left = '-9999px';
        probeEl.style.top = '-9999px';
        probeEl.style.visibility = 'hidden';
        probeEl.style.pointerEvents = 'none';
        document.body.appendChild(probeEl);
      }
      probeEl.style.color = '';
      probeEl.style.color = 'var(--' + name + ')';
      var c = getComputedStyle(probeEl).color;
      if (c && (c.indexOf('rgb') === 0 || c.indexOf('#') === 0)) {
        return c;
      }
    } catch (e) {}
    return (isLight ? FALLBACKS_LIGHT : FALLBACKS_DARK)[name] || (isLight ? '#0f172a' : '#e6eaf2');
  }

  function withAlpha(rgbStr, alpha) {
    var m = String(rgbStr || '').match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
    if (m) {
      return 'rgba(' + m[1] + ',' + m[2] + ',' + m[3] + ',' + alpha + ')';
    }
    return rgbStr;
  }

  function buildResolver() {
    var root = document.documentElement;
    var isLight = (root.getAttribute('data-mantine-color-scheme') || 'dark') === 'light';
    var cs = getComputedStyle(root);
    var cache = {};
    var fonts = {
      data: (cs.getPropertyValue('--font-data') || '').trim() || "'JetBrains Mono', monospace",
      ui: (cs.getPropertyValue('--font-ui') || '').trim() || "'Inter', sans-serif",
      heading: (cs.getPropertyValue('--font-heading') || '').trim() || "'Inter', sans-serif",
      caption: (cs.getPropertyValue('--font-caption') || '').trim() || "'Inter', sans-serif"
    };

    function getColor(name) {
      if (!cache[name]) cache[name] = resolveCssVar(name, isLight);
      return cache[name];
    }

    function walk(val) {
      if (typeof val === 'string') {
        if (val.indexOf('$token:') === 0) {
          return getColor(val.slice(7));
        }
        if (val.indexOf('$alpha:') === 0) {
          var parts = val.slice(7).split(':');
          var col = getColor(parts[0]);
          var a = parseFloat(parts[1]);
          return withAlpha(col, isNaN(a) ? 0.25 : a);
        }
        if (val.indexOf('$font:') === 0) {
          return fonts[val.slice(6)] || fonts.ui;
        }
        return val;
      }
      if (Array.isArray(val)) {
        var arr = new Array(val.length);
        for (var i = 0; i < val.length; i++) arr[i] = walk(val[i]);
        return arr;
      }
      if (val && typeof val === 'object') {
        var out = {};
        var keys = Object.keys(val);
        for (var k = 0; k < keys.length; k++) {
          var key = keys[k];
          out[key] = walk(val[key]);
        }
        return out;
      }
      return val;
    }

    return {
      isLight: isLight,
      bgCard: getColor('bg-card'),
      resolve: walk
    };
  }

  function applyResolvedOption(state, notMerge) {
    if (!state || !state.chart || state.chart.isDisposed()) return;
    var res = buildResolver();
    var opt = res.resolve(state.rawOption);
    state.bgCard = res.bgCard;
    state.chart.setOption(opt, Boolean(notMerge));
  }

  function unmountHost(hostEl) {
    var st = INSTANCES.get(hostEl);
    if (!st) return;
    INSTANCES.delete(hostEl);
    if (st.resizeObserver) {
      try { st.resizeObserver.disconnect(); } catch (e) {}
    }
    if (st.chart && !st.chart.isDisposed()) {
      try { st.chart.dispose(); } catch (e) {}
    }
  }

  function mountHost(hostEl) {
    if (!window.echarts) return;
    var raw = hostEl.getAttribute('data-ec-payload');
    if (!raw) return;

    var existing = INSTANCES.get(hostEl);
    if (existing && existing.rawPayload === raw) {
      return;
    }
    if (existing) {
      unmountHost(hostEl);
    }

    var payload;
    try {
      payload = JSON.parse(raw);
    } catch (e) {
      console.error('[EChartsBridge] Invalid payload JSON:', e);
      return;
    }

    var canvasEl = hostEl.querySelector('.stitch-ec-canvas');
    if (!canvasEl) return;

    var height = parseInt(hostEl.getAttribute('data-ec-height') || '360', 10) || 360;
    canvasEl.style.height = height + 'px';

    var chart = window.echarts.init(canvasEl, null, { renderer: 'canvas' });
    var state = {
      hostEl: hostEl,
      canvasEl: canvasEl,
      rawPayload: raw,
      rawOption: payload.option || {},
      pngFilename: payload.pngFilename || 'chart.png',
      bgCard: '#101218',
      chart: chart,
      resizeObserver: null
    };

    applyResolvedOption(state, true);

    if (typeof ResizeObserver === 'function') {
      var ro = new ResizeObserver(function (entries) {
        for (var i = 0; i < entries.length; i++) {
          var cr = entries[i].contentRect;
          if (cr && cr.width > 40 && !chart.isDisposed()) {
            chart.resize({ width: Math.floor(cr.width), height: height });
          }
        }
      });
      ro.observe(canvasEl);
      state.resizeObserver = ro;
    }

    INSTANCES.set(hostEl, state);
  }

  function scanAndSync() {
    INSTANCES.forEach(function (_st, hostEl) {
      if (!document.body.contains(hostEl)) {
        unmountHost(hostEl);
      }
    });
    var nodes = document.querySelectorAll('[data-ec-chart="1"]');
    for (var i = 0; i < nodes.length; i++) {
      mountHost(nodes[i]);
    }
  }

  var scanPending = false;
  function scheduleScan() {
    if (scanPending) return;
    scanPending = true;
    requestAnimationFrame(function () {
      scanPending = false;
      scanAndSync();
    });
  }

  // Delegated 0ms toolbar controls
  document.addEventListener('click', function (ev) {
    var btn = ev.target && ev.target.closest ? ev.target.closest('button[data-ec-action]') : null;
    if (!btn) return;
    ev.preventDefault();
    var action = btn.getAttribute('data-ec-action');
    var targetId = btn.getAttribute('data-ec-target');
    var el = targetId ? document.getElementById(targetId) : null;
    var st = el ? INSTANCES.get(el) : null;
    if (!st || !st.chart || st.chart.isDisposed()) return;

    if (action === 'reset') {
      st.chart.dispatchAction({ type: 'dataZoom', start: 0, end: 100 });
    } else if (action === 'png') {
      try {
        var url = st.chart.getDataURL({
          type: 'png',
          pixelRatio: 2,
          backgroundColor: st.bgCard || '#101218'
        });
        var a = document.createElement('a');
        a.href = url;
        a.download = st.pngFilename || (targetId + '.png');
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        if (window.PikachuBanner && typeof window.PikachuBanner.showToast === 'function') {
          window.PikachuBanner.showToast('Saved ECharts PNG snapshot');
        }
      } catch (e) {
        console.warn('[EChartsBridge] PNG snapshot failed:', e);
      }
    }
  });

  window.PikachuECharts = {
    sync: scanAndSync,
    retheme: function () {
      INSTANCES.forEach(function (st) { applyResolvedOption(st, true); });
    },
    count: function () { return INSTANCES.size; }
  };

  function boot() {
    scanAndSync();

    var domObs = new MutationObserver(scheduleScan);
    domObs.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['data-ec-payload']
    });

    var themeObs = new MutationObserver(function () {
      requestAnimationFrame(function () {
        INSTANCES.forEach(function (st) { applyResolvedOption(st, true); });
      });
    });
    themeObs.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-mantine-color-scheme', 'class', 'style']
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
