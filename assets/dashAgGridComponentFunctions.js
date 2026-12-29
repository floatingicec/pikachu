/**
 * Custom Dash AG Grid Cell Renderers & Zero-Callback Toolbar Handlers
 * - StitchActionLink: parses "[Label](/route?query)" into an SPA pill link via React.createElement.
 * - StitchStatusPill: renders theme-tokenized semantic status badges (LONG/SHORT/NEUTRAL/UNAVAILABLE).
 * - Delegated toolbar handlers for data-ag-quickfilter, data-ag-export, and data-ag-fit.
 */
(function () {
  'use strict';

  var dagfuncs = (window.dashAgGridComponentFunctions = window.dashAgGridComponentFunctions || {});

  function navigateSpa(href) {
    if (!href || typeof href !== 'string') return;
    if (!href.startsWith('/') || href.startsWith('//')) {
      window.open(href, '_blank', 'noopener,noreferrer');
      return;
    }
    var qIdx = href.indexOf('?');
    var pathname = qIdx >= 0 ? href.slice(0, qIdx) : href;
    var search = qIdx >= 0 ? href.slice(qIdx) : '';
    if (window.dash_clientside && typeof window.dash_clientside.set_props === 'function') {
      try {
        window.dash_clientside.set_props('url', { pathname: pathname, search: search });
        return;
      } catch (e) {}
    }
    window.location.href = href;
  }

  dagfuncs.StitchActionLink = function (props) {
    var React = window.React;
    var raw = props && props.value;
    if (!raw || raw === '-' || raw === '—') {
      return React.createElement('span', { style: { color: 'var(--text-muted)' } }, '—');
    }
    var label = String(raw);
    var href = null;
    if (typeof raw === 'object' && raw.href) {
      href = String(raw.href);
      label = String(raw.label || 'Open');
    } else {
      var m = label.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (m) {
        label = m[1].trim();
        href = m[2].trim();
      }
    }
    if (!href) {
      return React.createElement('span', null, label);
    }
    return React.createElement(
      'a',
      {
        href: href,
        className: 'stitch-ag-stage-btn',
        onClick: function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          navigateSpa(href);
        }
      },
      label
    );
  };

  dagfuncs.StitchStatusPill = function (props) {
    var React = window.React;
    var raw = props && props.value != null ? String(props.value) : '';
    var cleaned = raw.replace(/[\u{1F300}-\u{1FAFF}\u2600-\u27BF]/gu, '').trim();
    if (!cleaned) {
      return React.createElement('span', { style: { color: 'var(--text-muted)' } }, '—');
    }
    var upper = cleaned.toUpperCase();
    var cls = 'stitch-ag-status-pill';
    if (
      upper.indexOf('+KRW') !== -1 ||
      upper === 'ACTUAL' ||
      upper.indexOf('DAO LIVE') !== -1 ||
      upper.indexOf('LONG') !== -1 ||
      upper.indexOf('PASS') !== -1 ||
      upper.indexOf('READY') !== -1 ||
      upper.indexOf('BULL') !== -1 ||
      upper.indexOf('RECEIVE') !== -1 ||
      upper.indexOf('BUY') !== -1 ||
      upper.indexOf('ACCOMMODATIVE') !== -1 ||
      upper.indexOf('LOOSE') !== -1 ||
      upper.indexOf('DOVISH') !== -1 ||
      upper.indexOf('INFLOW') !== -1 ||
      upper.indexOf('ONLINE') !== -1 ||
      (upper.indexOf('ACTIVE') !== -1 && upper.indexOf('SETTLEMENT') === -1) ||
      upper.indexOf('CONFIGURED') !== -1 ||
      upper.indexOf('OPERATIONAL') !== -1 ||
      upper.indexOf('SUCCESS') !== -1 ||
      upper.indexOf('TARGET_HIT') !== -1 ||
      upper.indexOf('SYNCHRONIZED') !== -1 ||
      upper.indexOf('VALIDATED') !== -1 ||
      upper.indexOf('UP TO DATE') !== -1 ||
      upper.indexOf('FRESH') !== -1 ||
      upper === 'CURRENT' ||
      upper === 'OK' ||
      upper === 'INFO'
    ) {
      cls += ' is-long';
    } else if (
      upper.indexOf('−KRW') !== -1 ||
      upper.indexOf('-KRW') !== -1 ||
      upper.indexOf('ACTIVE SETTLEMENT') !== -1 ||
      upper.indexOf('SHORT') !== -1 ||
      upper.indexOf('BLOCK') !== -1 ||
      upper.indexOf('FAIL') !== -1 ||
      upper.indexOf('BEAR') !== -1 ||
      upper.indexOf('ERROR') !== -1 ||
      upper.indexOf('CRITICAL') !== -1 ||
      upper.indexOf('RESTRICTIVE') !== -1 ||
      upper.indexOf('TIGHT') !== -1 ||
      upper.indexOf('HAWKISH') !== -1 ||
      upper.indexOf('OUTFLOW') !== -1 ||
      upper.indexOf('MISSING') !== -1 ||
      upper.indexOf('STOPPED') !== -1 ||
      upper.indexOf('REJECTED') !== -1 ||
      upper.indexOf('PAY') !== -1 ||
      upper.indexOf('SELL') !== -1
    ) {
      cls += ' is-short';
    } else if (
      upper.indexOf('UPCOMING') !== -1 ||
      upper.indexOf('FLASH') !== -1 ||
      upper.indexOf('PENDING') !== -1 ||
      upper.indexOf('DEGRADED') !== -1 ||
      upper.indexOf('WARN') !== -1 ||
      upper.indexOf('STALE') !== -1 ||
      upper.indexOf('NEVER') !== -1 ||
      upper.indexOf('REVIEWING') !== -1
    ) {
      cls += ' is-warn';
    } else if (
      upper === 'DEBUG' ||
      upper.indexOf('RUN-RATE') !== -1 ||
      upper.indexOf('SETTLED') !== -1 ||
      upper.indexOf('MONITORING') !== -1 ||
      upper.indexOf('STAGED') !== -1
    ) {
      cls += ' is-info';
    }
    var hasLeadingGlyph = /^[▲▼↗↘↔→←—]/.test(cleaned);
    return React.createElement(
      'span',
      { className: cls },
      hasLeadingGlyph ? null : React.createElement('span', { className: 'stitch-ag-status-dot' }),
      cleaned
    );
  };

  dagfuncs.StitchPnlCell = function (props) {
    var React = window.React;
    var val = props ? props.value : null;
    if (val === null || val === undefined || val === '') {
      return React.createElement('span', { style: { color: 'var(--text-muted)' } }, '—');
    }
    var txt = (props && props.valueFormatted != null) ? String(props.valueFormatted) : String(val);
    var normTxt = txt.replace(/\u2212/g, '-');
    var num = typeof val === 'number' ? val : parseFloat(normTxt.replace(/[^0-9.\-+]/g, ''));
    var color = 'var(--text-primary)';
    var weight = '600';
    if (!isNaN(num)) {
      if (num > 0) color = 'var(--accent-green)';
      else if (num < 0) color = 'var(--accent-red)';
      else weight = '500';
    }
    return React.createElement('span', { style: { color: color, fontWeight: weight, fontVariantNumeric: 'tabular-nums' } }, txt);
  };

  function resolveTaylorStanceStyle(stanceOrGap) {
    if (typeof stanceOrGap === 'number' && !isNaN(stanceOrGap)) {
      if (stanceOrGap >= 200) return { fg: '#ff1744', bg: 'rgba(255, 23, 68, 0.14)', border: 'rgba(255, 23, 68, 0.42)' };
      if (stanceOrGap >= 50) return { fg: '#ffa000', bg: 'rgba(255, 160, 0, 0.14)', border: 'rgba(255, 160, 0, 0.42)' };
      if (stanceOrGap >= -50) return { fg: '#00c853', bg: 'rgba(0, 200, 83, 0.14)', border: 'rgba(0, 200, 83, 0.42)' };
      if (stanceOrGap >= -200) return { fg: '#2979ff', bg: 'rgba(41, 121, 255, 0.14)', border: 'rgba(41, 121, 255, 0.42)' };
      return { fg: '#7c4dff', bg: 'rgba(124, 77, 255, 0.14)', border: 'rgba(124, 77, 255, 0.42)' };
    }
    var u = String(stanceOrGap || '').toUpperCase();
    if (u.indexOf('SIGNIFICANTLY LOOSE') !== -1) return { fg: '#ff1744', bg: 'rgba(255, 23, 68, 0.14)', border: 'rgba(255, 23, 68, 0.42)' };
    if (u.indexOf('MODERATELY LOOSE') !== -1 || u.indexOf('LOOSE') !== -1) return { fg: '#ffa000', bg: 'rgba(255, 160, 0, 0.14)', border: 'rgba(255, 160, 0, 0.42)' };
    if (u.indexOf('NEUTRAL') !== -1) return { fg: '#00c853', bg: 'rgba(0, 200, 83, 0.14)', border: 'rgba(0, 200, 83, 0.42)' };
    if (u.indexOf('SIGNIFICANTLY TIGHT') !== -1) return { fg: '#7c4dff', bg: 'rgba(124, 77, 255, 0.14)', border: 'rgba(124, 77, 255, 0.42)' };
    if (u.indexOf('MODERATELY TIGHT') !== -1 || u.indexOf('TIGHT') !== -1) return { fg: '#2979ff', bg: 'rgba(41, 121, 255, 0.14)', border: 'rgba(41, 121, 255, 0.42)' };
    return { fg: 'var(--text-secondary)', bg: 'rgba(120, 144, 156, 0.14)', border: 'rgba(120, 144, 156, 0.35)' };
  }

  dagfuncs.StitchTaylorStancePill = function (props) {
    var React = window.React;
    var raw = props && props.value != null ? String(props.value).trim() : '';
    if (!raw) {
      return React.createElement('span', { style: { color: 'var(--text-muted)' } }, '—');
    }
    var st = resolveTaylorStanceStyle(raw);
    return React.createElement(
      'span',
      {
        className: 'stitch-ag-status-pill',
        style: {
          color: st.fg,
          backgroundColor: st.bg,
          borderColor: st.border,
          fontWeight: '600',
        },
      },
      React.createElement('span', { className: 'stitch-ag-status-dot', style: { backgroundColor: st.fg } }),
      raw
    );
  };

  dagfuncs.StitchTaylorGapCell = function (props) {
    var React = window.React;
    var val = props ? props.value : null;
    if (val === null || val === undefined || val === '') {
      return React.createElement('span', { style: { color: 'var(--text-muted)' } }, '—');
    }
    var num = typeof val === 'number' ? val : parseFloat(String(val).replace(/[^0-9.\-+]/g, ''));
    var txt = !isNaN(num) ? (num > 0 ? '+' + Math.round(num) : String(Math.round(num))) : String(val);
    var st = resolveTaylorStanceStyle(num);
    return React.createElement(
      'span',
      { style: { color: st.fg, fontWeight: '600', fontVariantNumeric: 'tabular-nums' } },
      txt
    );
  };

  function getGridApi(gridId) {
    if (!gridId || !window.dash_ag_grid || typeof window.dash_ag_grid.getApi !== 'function') {
      return null;
    }
    try {
      return window.dash_ag_grid.getApi(gridId);
    } catch (e) {
      return null;
    }
  }

  // Delegated 0ms clientside quick-filter search box
  document.addEventListener('input', function (ev) {
    var target = ev.target;
    if (!target || target.tagName !== 'INPUT' || !target.closest) return;
    var wrap = target.closest('[data-ag-quickfilter]');
    if (!wrap) return;
    var gridId = wrap.getAttribute('data-ag-quickfilter');
    var api = getGridApi(gridId);
    if (api && typeof api.setGridOption === 'function') {
      api.setGridOption('quickFilterText', target.value || '');
    } else if (api && typeof api.setQuickFilter === 'function') {
      api.setQuickFilter(target.value || '');
    }
  });

  // Delegated 0ms CSV export & Fit columns toolbar buttons
  document.addEventListener('click', function (ev) {
    var expBtn = ev.target && ev.target.closest ? ev.target.closest('button[data-ag-export]') : null;
    if (expBtn) {
      ev.preventDefault();
      var gridId = expBtn.getAttribute('data-ag-export');
      var api = getGridApi(gridId);
      if (api && typeof api.exportDataAsCsv === 'function') {
        api.exportDataAsCsv();
      } else if (window.dash_clientside && typeof window.dash_clientside.set_props === 'function') {
        window.dash_clientside.set_props(gridId, { exportDataAsCsv: true });
      }
      if (window.PikachuBanner && typeof window.PikachuBanner.showToast === 'function') {
        window.PikachuBanner.showToast('Exported AG Grid CSV');
      }
      return;
    }

    var fitBtn = ev.target && ev.target.closest ? ev.target.closest('button[data-ag-fit]') : null;
    if (fitBtn) {
      ev.preventDefault();
      var fitGridId = fitBtn.getAttribute('data-ag-fit');
      var fitApi = getGridApi(fitGridId);
      if (fitApi && typeof fitApi.sizeColumnsToFit === 'function') {
        fitApi.sizeColumnsToFit();
      }
    }
  });
})();
