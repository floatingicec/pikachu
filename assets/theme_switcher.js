/**
 * Dynamic Theme, Typography, Mantine Scheme & Plotly Relayout Bus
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

  var initialSelectorSyncDone = false;
  var activeTheme = 'stitch1';
  var relayoutTimer = null;

  function isLightTheme(theme) {
    return Boolean(theme && LIGHT_THEMES[theme]);
  }

  function restyleSinglePlot(plotEl) {
    if (!plotEl || !window.Plotly || typeof window.Plotly.relayout !== 'function') return;
    if (!plotEl._fullLayout) return;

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

    // Guard against redundant relayout loops
    if (plotEl._pikachuStyledTheme === activeTheme && plotEl._fullLayout.paper_bgcolor === bgCard) {
      return;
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
      'legend.bgcolor': 'rgba(0,0,0,0)'
    };

    var fl = plotEl._fullLayout;
    Object.keys(fl).forEach(function(key) {
      if (/^(x|y)axis\d*$/.test(key)) {
        update[key + '.gridcolor'] = borderSubtle;
        update[key + '.zerolinecolor'] = borderSubtle;
        update[key + '.linecolor'] = borderSubtle;
        update[key + '.tickfont.color'] = textMuted;
        update[key + '.tickfont.family'] = fontData;
        update[key + '.title.font.color'] = textSecondary;
        update[key + '.title.font.family'] = fontCaption;
      }
    });

    plotEl._pikachuStyledTheme = activeTheme;
    try {
      window.Plotly.relayout(plotEl, update);
    } catch (e) {}
  }

  function restyleAllPlots() {
    var plots = document.querySelectorAll('.js-plotly-plot');
    for (var i = 0; i < plots.length; i++) {
      restyleSinglePlot(plots[i]);
    }
  }

  function schedulePlotRestyle() {
    if (relayoutTimer) clearTimeout(relayoutTimer);
    relayoutTimer = setTimeout(restyleAllPlots, 60);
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
    });
  } else {
    applyTheme(savedTheme, { fromStorageInit: true });
    applyNavMode(savedMode);
  }

  // Observe newly mounted Plotly charts across tab navigations
  var plotObserver = new MutationObserver(function(mutations) {
    for (var i = 0; i < mutations.length; i++) {
      var m = mutations[i];
      if (m.addedNodes && m.addedNodes.length > 0) {
        for (var j = 0; j < m.addedNodes.length; j++) {
          var node = m.addedNodes[j];
          if (node && node.nodeType === 1) {
            if ((node.classList && node.classList.contains('js-plotly-plot')) ||
                (node.querySelector && node.querySelector('.js-plotly-plot'))) {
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
