/**
 * Pikachu Command Center — TradingView Lightweight Charts v4.2.3 Bridge
 *
 * - Auto-mounts any `[data-tv-chart="1"]` host inserted by Dash (initial load or callbacks).
 * - Cleans up chart instances & ResizeObservers on unmount (zero memory leaks across SPA routes).
 * - Resolves CSS custom properties across all 10 themes (dark + light) and live-updates
 *   charts whenever `data-theme` or `data-mantine-color-scheme` changes.
 * - Zero-callback delegated toolbar controls: 1M/3M/6M/1Y/ALL, Candles/Area, SMA 20, Log, Fit, PNG.
 * - Uses pure DOM APIs (textContent / createElement) — zero innerHTML.
 */
(function () {
  'use strict';

  var INSTANCES = new Map(); // hostEl -> state object
  var probeEl = null;

  function resolveCssColor(varExpr, fallback) {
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
      probeEl.style.color = varExpr;
      var computed = getComputedStyle(probeEl).color;
      if (computed && (computed.indexOf('rgb') === 0 || computed.indexOf('#') === 0)) {
        return computed;
      }
    } catch (e) {}
    return fallback;
  }

  function withAlpha(rgbStr, alpha) {
    var m = String(rgbStr || '').match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
    if (m) {
      return 'rgba(' + m[1] + ',' + m[2] + ',' + m[3] + ',' + alpha + ')';
    }
    return rgbStr;
  }

  function readThemeTokens() {
    var root = document.documentElement;
    var scheme = root.getAttribute('data-mantine-color-scheme') || 'dark';
    var isLight = scheme === 'light';
    var cs = getComputedStyle(root);
    var fontData = (cs.getPropertyValue('--font-data') || '').trim() || "'JetBrains Mono', monospace";

    var bgCard = resolveCssColor('var(--bg-card)', isLight ? '#ffffff' : '#101218');
    var textPrimary = resolveCssColor('var(--text-primary)', isLight ? '#0f172a' : '#e6eaf2');
    var textMuted = resolveCssColor('var(--text-muted)', isLight ? '#64748b' : '#8b95a7');
    var borderSubtle = resolveCssColor('var(--border-subtle)', isLight ? '#e2e8f0' : '#242936');
    var green = resolveCssColor('var(--accent-green)', isLight ? '#059669' : '#22c55e');
    var red = resolveCssColor('var(--accent-red)', isLight ? '#dc2626' : '#ef4444');
    var gold = resolveCssColor('var(--accent-gold)', isLight ? '#2563eb' : '#f5c542');
    var cyan = resolveCssColor('var(--accent-cyan)', isLight ? '#0284c7' : '#38bdf8');

    return {
      isLight: isLight,
      fontData: fontData,
      bgCard: bgCard,
      textPrimary: textPrimary,
      textMuted: textMuted,
      borderSubtle: borderSubtle,
      gridColor: withAlpha(borderSubtle, isLight ? 0.65 : 0.42),
      crosshairColor: withAlpha(gold, 0.72),
      green: green,
      red: red,
      gold: gold,
      cyan: cyan
    };
  }

  function computeSma(points, period) {
    var out = [];
    var sum = 0;
    for (var i = 0; i < points.length; i++) {
      var v = points[i].close != null ? points[i].close : points[i].value;
      sum += v;
      if (i >= period) {
        var old = points[i - period].close != null ? points[i - period].close : points[i - period].value;
        sum -= old;
      }
      if (i >= period - 1) {
        out.push({ time: points[i].time, value: sum / period });
      }
    }
    return out;
  }

  function fmtNum(v, prec) {
    if (v === null || v === undefined || isNaN(v)) return '—';
    return Number(v).toLocaleString(undefined, {
      minimumFractionDigits: prec,
      maximumFractionDigits: prec
    });
  }

  function addLegendChip(parent, label, val, color) {
    var chip = document.createElement('span');
    chip.className = 'stitch-tv-chip';
    if (label) {
      var lbl = document.createElement('span');
      lbl.className = 'stitch-tv-chip-lbl';
      lbl.textContent = label + ' ';
      chip.appendChild(lbl);
    }
    var sp = document.createElement('span');
    sp.className = 'stitch-tv-chip-val';
    sp.textContent = String(val);
    if (color) sp.style.color = color;
    chip.appendChild(sp);
    parent.appendChild(chip);
  }

  function renderLegend(state, timeKey, barObj, tokens) {
    var el = state.legendEl;
    if (!el) return;
    while (el.firstChild) el.removeChild(el.firstChild);

    var payload = state.payload;
    var prec = payload.precision != null ? payload.precision : 2;
    if (!barObj) {
      var src = payload.hasOhlc ? payload.ohlc : payload.area;
      if (!src || !src.length) {
        addLegendChip(el, '', 'No price bars available', tokens.textMuted);
        return;
      }
      barObj = src[src.length - 1];
      timeKey = barObj.time;
    }

    var tStr = typeof timeKey === 'object' && timeKey !== null && timeKey.year
      ? (timeKey.year + '-' + String(timeKey.month).padStart(2, '0') + '-' + String(timeKey.day).padStart(2, '0'))
      : String(timeKey);
    addLegendChip(el, '', tStr, tokens.textMuted);

    if (barObj.open != null && barObj.close != null) {
      var up = barObj.close >= barObj.open;
      var cClr = up ? tokens.green : tokens.red;
      addLegendChip(el, payload.openInferred ? 'O*' : 'O', fmtNum(barObj.open, prec), cClr);
      addLegendChip(el, 'H', fmtNum(barObj.high, prec), cClr);
      addLegendChip(el, 'L', fmtNum(barObj.low, prec), cClr);
      addLegendChip(el, 'C', fmtNum(barObj.close, prec), cClr);
    } else if (barObj.value != null) {
      addLegendChip(el, 'C', fmtNum(barObj.value, prec), tokens.cyan);
    }

    if (state.smaEnabled && state.smaMap && state.smaMap[tStr] != null) {
      addLegendChip(el, 'SMA20', fmtNum(state.smaMap[tStr], prec), tokens.gold);
    }

    if (state.extraLineMeta && state.extraLineMeta.length) {
      for (var li = 0; li < state.extraLineMeta.length; li++) {
        var lm = state.extraLineMeta[li];
        var lv = lm.map[tStr];
        if (lv != null) {
          addLegendChip(el, lm.name, fmtNum(lv, prec), lm.color || tokens.gold);
        }
      }
    }

    var meta = payload.barMeta && payload.barMeta[tStr];
    if (meta) {
      if (meta.ret !== undefined && meta.ret !== null) {
        var rNum = Number(meta.ret);
        var rClr = rNum > 0 ? tokens.green : (rNum < 0 ? tokens.red : tokens.textMuted);
        addLegendChip(el, '1D', (rNum > 0 ? '+' : '') + rNum.toFixed(2) + '%', rClr);
      }
      if (meta.dd !== undefined && meta.dd !== null) {
        var dNum = Number(meta.dd);
        addLegendChip(el, 'DD', dNum.toFixed(2) + '%', dNum < 0 ? tokens.red : tokens.textMuted);
      }
      if (meta.ewma_sig !== undefined && meta.ewma_sig !== null) {
        var eNum = Number(meta.ewma_sig);
        var eClr = eNum > 0 ? tokens.green : (eNum < 0 ? tokens.red : tokens.textMuted);
        addLegendChip(el, 'Sig', (eNum > 0 ? '+' : '') + eNum.toFixed(2), eClr);
      }
      if (meta.setup !== undefined && meta.setup !== null) {
        var sNum = Number(meta.setup);
        var sClr = sNum > 0 ? tokens.green : (sNum < 0 ? tokens.red : tokens.textMuted);
        addLegendChip(el, 'TD Setup', (sNum > 0 ? '+' : '') + sNum, sClr);
      }
      if (meta.countdown !== undefined && meta.countdown !== null) {
        var cdNum = Number(meta.countdown);
        var cdClr = Math.abs(cdNum) >= 13 ? tokens.gold : (cdNum > 0 ? tokens.green : (cdNum < 0 ? tokens.red : tokens.textMuted));
        addLegendChip(el, 'CD', (cdNum > 0 ? '+' : '') + cdNum, cdClr);
      }
      if (meta.signal && meta.signal !== '—' && meta.signal !== '-') {
        var sigU = String(meta.signal).toUpperCase();
        var sigClr = sigU.indexOf('BUY') !== -1 ? tokens.green : (sigU.indexOf('SELL') !== -1 ? tokens.red : tokens.gold);
        addLegendChip(el, 'SIG', meta.signal, sigClr);
      }
    }

    if (payload.openInferred && state.mode === 'candles') {
      var note = document.createElement('span');
      note.className = 'stitch-tv-note';
      note.textContent = '*O = prev close';
      el.appendChild(note);
    }
  }

  function applyRange(state, rangeKey) {
    var payload = state.payload;
    var src = payload.hasOhlc ? payload.ohlc : payload.area;
    if (!src || !src.length || !state.chart) return;
    var ts = state.chart.timeScale();
    if (rangeKey === 'ALL') {
      ts.fitContent();
      return;
    }
    var daysMap = { '1M': 31, '3M': 92, '6M': 184, '1Y': 366 };
    var lookbackDays = daysMap[rangeKey];
    if (!lookbackDays) {
      ts.fitContent();
      return;
    }
    var lastTime = src[src.length - 1].time;
    if (typeof lastTime === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(lastTime)) {
      var endMs = Date.parse(lastTime + 'T00:00:00Z');
      var cutMs = endMs - lookbackDays * 86400 * 1000;
      var fromIdx = 0;
      for (var i = src.length - 1; i >= 0; i--) {
        if (Date.parse(src[i].time + 'T00:00:00Z') <= cutMs) {
          fromIdx = i;
          break;
        }
      }
      ts.setVisibleLogicalRange({ from: Math.max(0, fromIdx - 1), to: src.length + 2 });
    } else {
      var barCount = Math.min(src.length, Math.round(lookbackDays * 0.72));
      ts.setVisibleLogicalRange({ from: Math.max(0, src.length - barCount), to: src.length + 2 });
    }
  }

  function buildMainSeries(state, tokens) {
    var payload = state.payload;
    var chart = state.chart;
    if (state.mainSeries) {
      try { chart.removeSeries(state.mainSeries); } catch (e) {}
      state.mainSeries = null;
    }

    var priceFormat = {
      type: 'price',
      precision: payload.precision != null ? payload.precision : 2,
      minMove: payload.minMove != null ? payload.minMove : 0.01
    };

    if (state.mode === 'candles' && payload.hasOhlc) {
      state.mainSeries = chart.addCandlestickSeries({
        upColor: tokens.green,
        downColor: tokens.red,
        borderUpColor: tokens.green,
        borderDownColor: tokens.red,
        wickUpColor: tokens.green,
        wickDownColor: tokens.red,
        priceFormat: priceFormat
      });
      state.mainSeries.setData(payload.ohlc);
    } else {
      state.mainSeries = chart.addAreaSeries({
        lineColor: tokens.cyan,
        topColor: withAlpha(tokens.cyan, tokens.isLight ? 0.22 : 0.28),
        bottomColor: withAlpha(tokens.cyan, 0.01),
        lineWidth: 2,
        priceFormat: priceFormat
      });
      state.mainSeries.setData(payload.area);
    }

    if (payload.markers && payload.markers.length && typeof state.mainSeries.setMarkers === 'function') {
      state.mainSeries.setMarkers(payload.markers);
    }

    if (payload.priceLines && payload.priceLines.length) {
      for (var i = 0; i < payload.priceLines.length; i++) {
        var pl = payload.priceLines[i];
        state.mainSeries.createPriceLine({
          price: pl.price,
          color: pl.color || tokens.gold,
          lineWidth: pl.lineWidth || 1,
          lineStyle: pl.lineStyle != null ? pl.lineStyle : 2,
          axisLabelVisible: true,
          title: pl.title || ''
        });
      }
    }
  }

  function applyThemeToState(state) {
    if (!state || !state.chart) return;
    var tokens = readThemeTokens();
    var LWC = window.LightweightCharts;
    state.chart.applyOptions({
      layout: {
        background: { type: LWC.ColorType.Solid, color: tokens.bgCard },
        textColor: tokens.textMuted,
        fontFamily: tokens.fontData,
        fontSize: 11
      },
      grid: {
        vertLines: { color: tokens.gridColor },
        horzLines: { color: tokens.gridColor }
      },
      crosshair: {
        mode: LWC.CrosshairMode.Normal,
        vertLine: { color: tokens.crosshairColor, labelBackgroundColor: tokens.isLight ? '#1e293b' : '#2b3245' },
        horzLine: { color: tokens.crosshairColor, labelBackgroundColor: tokens.isLight ? '#1e293b' : '#2b3245' }
      },
      rightPriceScale: {
        borderColor: tokens.borderSubtle,
        mode: state.logScale ? LWC.PriceScaleMode.Logarithmic : LWC.PriceScaleMode.Normal,
        scaleMargins: state.payload.histogram
          ? { top: 0.08, bottom: Math.max(0.24, 1 - state.payload.histogram.topMargin + 0.04) }
          : { top: 0.08, bottom: 0.08 }
      },
      timeScale: {
        borderColor: tokens.borderSubtle,
        timeVisible: false,
        secondsVisible: false,
        rightOffset: 4
      }
    });

    if (state.mainSeries) {
      if (state.mode === 'candles') {
        state.mainSeries.applyOptions({
          upColor: tokens.green,
          downColor: tokens.red,
          borderUpColor: tokens.green,
          borderDownColor: tokens.red,
          wickUpColor: tokens.green,
          wickDownColor: tokens.red
        });
      } else {
        state.mainSeries.applyOptions({
          lineColor: tokens.cyan,
          topColor: withAlpha(tokens.cyan, tokens.isLight ? 0.22 : 0.28),
          bottomColor: withAlpha(tokens.cyan, 0.01)
        });
      }
    }
    if (state.smaSeries) {
      state.smaSeries.applyOptions({ color: tokens.gold });
    }
    renderLegend(state, null, null, tokens);
  }

  function unmountHost(hostEl) {
    var st = INSTANCES.get(hostEl);
    if (!st) return;
    INSTANCES.delete(hostEl);
    if (st.resizeObserver) {
      try { st.resizeObserver.disconnect(); } catch (e) {}
    }
    if (st.chart) {
      try { st.chart.remove(); } catch (e) {}
    }
    if (st.canvasEl) {
      while (st.canvasEl.firstChild) st.canvasEl.removeChild(st.canvasEl.firstChild);
    }
  }

  function mountHost(hostEl) {
    if (!window.LightweightCharts) return;
    var raw = hostEl.getAttribute('data-tv-payload');
    if (!raw) return;

    var existing = INSTANCES.get(hostEl);
    if (existing && existing.rawPayload === raw) {
      return; // already mounted with identical data
    }
    if (existing) {
      unmountHost(hostEl);
    }

    var payload;
    try {
      payload = JSON.parse(raw);
    } catch (e) {
      console.error('[TvChartBridge] Invalid payload JSON:', e);
      return;
    }

    var canvasEl = hostEl.querySelector('.stitch-tv-canvas');
    var legendEl = hostEl.querySelector('.stitch-tv-legend');
    if (!canvasEl) return;

    var height = parseInt(hostEl.getAttribute('data-tv-height') || '460', 10) || 460;
    var width = Math.max(260, canvasEl.clientWidth || hostEl.clientWidth || 800);
    var tokens = readThemeTokens();
    var LWC = window.LightweightCharts;

    var chart = LWC.createChart(canvasEl, {
      width: width,
      height: height,
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true }
    });

    var state = {
      hostEl: hostEl,
      canvasEl: canvasEl,
      legendEl: legendEl,
      rawPayload: raw,
      payload: payload,
      chart: chart,
      mainSeries: null,
      histSeries: null,
      smaSeries: null,
      smaMap: {},
      extraLines: [],
      mode: payload.mode || (payload.hasOhlc ? 'candles' : 'area'),
      smaEnabled: Boolean(payload.defaultSma),
      logScale: false,
      activeRange: payload.defaultRange || 'ALL',
      resizeObserver: null
    };

    // Secondary histogram (e.g. TD Sequential Setup or Volume)
    if (payload.histogram && payload.histogram.data && payload.histogram.data.length) {
      var psId = payload.histogram.priceScaleId || 'hist';
      state.histSeries = chart.addHistogramSeries({
        priceScaleId: psId,
        priceFormat: { type: 'price', precision: 0, minMove: 1 },
        lastValueVisible: false,
        priceLineVisible: false
      });
      state.histSeries.setData(payload.histogram.data);
      chart.priceScale(psId).applyOptions({
        scaleMargins: {
          top: payload.histogram.topMargin != null ? payload.histogram.topMargin : 0.78,
          bottom: payload.histogram.bottomMargin != null ? payload.histogram.bottomMargin : 0.0
        },
        borderVisible: false
      });
    }

    // Main price series (Candles or Area)
    buildMainSeries(state, tokens);

    // Optional explicit line overlays
    state.extraLineMeta = [];
    if (payload.lines && payload.lines.length) {
      for (var j = 0; j < payload.lines.length; j++) {
        var ln = payload.lines[j];
        var lnColor = ln.color || tokens.gold;
        var ls = chart.addLineSeries({
          color: lnColor,
          lineWidth: ln.lineWidth || 2,
          lineStyle: ln.lineStyle || 0,
          priceLineVisible: false,
          lastValueVisible: false,
          priceFormat: {
            type: 'price',
            precision: payload.precision != null ? payload.precision : 2,
            minMove: payload.minMove != null ? payload.minMove : 0.01
          }
        });
        ls.setData(ln.data);
        state.extraLines.push(ls);
        var lMap = {};
        for (var lp = 0; lp < ln.data.length; lp++) {
          lMap[String(ln.data[lp].time)] = ln.data[lp].value;
        }
        state.extraLineMeta.push({ name: ln.name || 'Line', color: lnColor, map: lMap });
      }
    }

    // Optional toggleable SMA 20
    var basePts = payload.hasOhlc ? payload.ohlc : payload.area;
    if (basePts && basePts.length >= 20) {
      var smaData = computeSma(basePts, 20);
      for (var k = 0; k < smaData.length; k++) {
        state.smaMap[String(smaData[k].time)] = smaData[k].value;
      }
      if (state.smaEnabled) {
        var smaPriceFmt = {
          type: 'price',
          precision: payload.precision != null ? payload.precision : 2,
          minMove: payload.minMove != null ? payload.minMove : 0.01
        };
        state.smaSeries = chart.addLineSeries({
          color: tokens.gold,
          lineWidth: 1.5,
          priceLineVisible: false,
          lastValueVisible: false,
          priceFormat: smaPriceFmt
        });
        state.smaSeries.setData(smaData);
      }
      state.smaData = smaData;
    }

    applyThemeToState(state);
    applyRange(state, state.activeRange);

    chart.subscribeCrosshairMove(function (param) {
      var tk = readThemeTokens();
      if (!param || !param.time || !param.seriesData || !state.mainSeries) {
        renderLegend(state, null, null, tk);
        return;
      }
      var datum = param.seriesData.get(state.mainSeries);
      renderLegend(state, param.time, datum, tk);
    });

    if (typeof ResizeObserver === 'function') {
      var ro = new ResizeObserver(function (entries) {
        for (var eIdx = 0; eIdx < entries.length; eIdx++) {
          var cr = entries[eIdx].contentRect;
          if (cr && cr.width > 80) {
            chart.applyOptions({ width: Math.floor(cr.width), height: height });
          }
        }
      });
      ro.observe(canvasEl);
      state.resizeObserver = ro;
    }

    INSTANCES.set(hostEl, state);
  }

  function scanAndSync() {
    // Cleanup removed DOM nodes
    INSTANCES.forEach(function (_st, hostEl) {
      if (!document.body.contains(hostEl)) {
        unmountHost(hostEl);
      }
    });
    // Mount new / updated nodes
    var nodes = document.querySelectorAll('[data-tv-chart="1"]');
    for (var i = 0; i < nodes.length; i++) {
      mountHost(nodes[i]);
    }
  }

  var scanScheduled = false;
  function scheduleScan() {
    if (scanScheduled) return;
    scanScheduled = true;
    requestAnimationFrame(function () {
      scanScheduled = false;
      scanAndSync();
    });
  }

  function findStateById(chartId) {
    if (!chartId) return null;
    var el = document.getElementById(chartId);
    return el ? INSTANCES.get(el) : null;
  }

  // Delegated 0ms toolbar controls
  document.addEventListener('click', function (ev) {
    var btn = ev.target && ev.target.closest ? ev.target.closest('button[data-tv-action]') : null;
    if (!btn) return;
    ev.preventDefault();
    var action = btn.getAttribute('data-tv-action');
    var targetId = btn.getAttribute('data-tv-target');
    var val = btn.getAttribute('data-tv-val');
    var st = findStateById(targetId);
    if (!st) return;

    if (action === 'range') {
      st.activeRange = val || 'ALL';
      applyRange(st, st.activeRange);
      var sibs = st.hostEl.querySelectorAll('button[data-tv-action="range"]');
      for (var i = 0; i < sibs.length; i++) {
        sibs[i].classList.toggle('is-active', sibs[i] === btn);
      }
    } else if (action === 'mode') {
      if (val !== st.mode && (val === 'area' || st.payload.hasOhlc)) {
        st.mode = val;
        var tk = readThemeTokens();
        buildMainSeries(st, tk);
        renderLegend(st, null, null, tk);
        var mBtns = st.hostEl.querySelectorAll('button[data-tv-action="mode"]');
        for (var j = 0; j < mBtns.length; j++) {
          mBtns[j].classList.toggle('is-active', mBtns[j] === btn);
        }
      }
    } else if (action === 'sma') {
      st.smaEnabled = !st.smaEnabled;
      btn.classList.toggle('is-active', st.smaEnabled);
      var tk2 = readThemeTokens();
      if (st.smaEnabled && st.smaData && !st.smaSeries) {
        st.smaSeries = st.chart.addLineSeries({
          color: tk2.gold,
          lineWidth: 1.5,
          priceLineVisible: false,
          lastValueVisible: false,
          priceFormat: {
            type: 'price',
            precision: st.payload.precision != null ? st.payload.precision : 2,
            minMove: st.payload.minMove != null ? st.payload.minMove : 0.01
          }
        });
        st.smaSeries.setData(st.smaData);
      } else if (!st.smaEnabled && st.smaSeries) {
        try { st.chart.removeSeries(st.smaSeries); } catch (e) {}
        st.smaSeries = null;
      }
      renderLegend(st, null, null, tk2);
    } else if (action === 'log') {
      st.logScale = !st.logScale;
      btn.classList.toggle('is-active', st.logScale);
      applyThemeToState(st);
    } else if (action === 'fit') {
      st.activeRange = 'ALL';
      st.chart.timeScale().fitContent();
      var rBtns = st.hostEl.querySelectorAll('button[data-tv-action="range"]');
      for (var k = 0; k < rBtns.length; k++) {
        rBtns[k].classList.toggle('is-active', rBtns[k].getAttribute('data-tv-val') === 'ALL');
      }
    } else if (action === 'png') {
      try {
        var shot = st.chart.takeScreenshot();
        var a = document.createElement('a');
        a.href = shot.toDataURL('image/png');
        a.download = st.payload.pngFilename || (targetId + '.png');
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        if (window.PikachuBanner && typeof window.PikachuBanner.showToast === 'function') {
          window.PikachuBanner.showToast('Saved chart PNG snapshot');
        }
      } catch (e) {
        console.warn('[TvChartBridge] PNG snapshot failed:', e);
      }
    }
  });

  // Expose tiny inspection/refresh hook
  window.PikachuTvCharts = {
    sync: scanAndSync,
    retheme: function () {
      INSTANCES.forEach(function (st) { applyThemeToState(st); });
    },
    count: function () { return INSTANCES.size; }
  };

  function boot() {
    scanAndSync();

    // Watch DOM for Dash dynamic route/callback updates
    var domObs = new MutationObserver(scheduleScan);
    domObs.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['data-tv-payload']
    });

    // Watch root theme attributes for live 10-theme switching
    var themeObs = new MutationObserver(function () {
      requestAnimationFrame(function () {
        INSTANCES.forEach(function (st) { applyThemeToState(st); });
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
