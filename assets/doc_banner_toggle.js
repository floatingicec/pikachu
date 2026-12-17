/**
 * Page Doc Banner Collapsible Toggle & Ribbon Actions (EXPORT, SYNC BOOK, F9)
 */
(function () {
    'use strict';

    function showBannerToast(message) {
        var existing = document.getElementById('stitch-action-toast');
        if (!existing) {
            existing = document.createElement('div');
            existing.id = 'stitch-action-toast';
            existing.style.position = 'fixed';
            existing.style.bottom = '68px';
            existing.style.right = '18px';
            existing.style.zIndex = '100002';
            existing.style.backgroundColor = 'var(--bg-card, #141419)';
            existing.style.color = 'var(--text-primary, #f8fafc)';
            existing.style.border = '1px solid var(--border-accent, rgba(255, 212, 59, 0.45))';
            existing.style.borderRadius = 'var(--card-radius, 8px)';
            existing.style.padding = '8px 14px';
            existing.style.fontFamily = 'var(--font-ui, Inter, sans-serif)';
            existing.style.fontSize = 'var(--fs-body, 12px)';
            existing.style.fontWeight = '600';
            existing.style.boxShadow = '0 6px 20px rgba(0, 0, 0, 0.25)';
            existing.style.transition = 'opacity 0.2s ease';
            document.body.appendChild(existing);
        }
        existing.textContent = message;
        existing.style.display = 'block';
        existing.style.opacity = '1';
        clearTimeout(existing._hideTimer);
        existing._hideTimer = setTimeout(function () {
            existing.style.opacity = '0';
            setTimeout(function () {
                existing.style.display = 'none';
            }, 220);
        }, 3000);
    }

    function runBannerExport(btn) {
        var title = btn.getAttribute('data-page-title') || document.title || 'Pikachu View';
        var route = btn.getAttribute('data-route') || window.location.pathname || '/';
        var wrapper = btn.closest('.stitch-page-header-wrapper');
        var desc = btn.getAttribute('data-page-desc') || '';
        if (!desc && wrapper) {
            var strip = wrapper.querySelector('.stitch-subtitle-strip');
            if (strip) desc = (strip.innerText || '').trim();
        }
        var pageRoot = document.getElementById('page-content');
        var bodyPreview = pageRoot ? (pageRoot.innerText || '').trim().slice(0, 6000) : '';
        var now = new Date();
        var stamp = now.toISOString().replace(/[:\-T]/g, '').slice(0, 14);
        var slug = route.replace(/[^a-zA-Z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'home';
        var md = [
            '# ' + title,
            '- Route: `' + route + '`',
            '- Exported At: ' + now.toISOString(),
            desc ? '\n## Summary & Metadata\n' + desc : '',
            bodyPreview ? '\n## Snapshot Text\n\n```\n' + bodyPreview + '\n```' : '',
        ].filter(Boolean).join('\n') + '\n';

        var blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'pikachu_' + slug + '_' + stamp + '.md';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
        showBannerToast('Exported ' + title + ' (.md)');
    }

    function isVisibleEnabledButton(el) {
        if (!el || el.disabled || el.getAttribute('aria-disabled') === 'true') {
            return false;
        }
        var style = window.getComputedStyle ? window.getComputedStyle(el) : null;
        if (style && (style.display === 'none' || style.visibility === 'hidden')) {
            return false;
        }
        return el.offsetParent !== null || el.getClientRects().length > 0;
    }

    function bumpBannerFreshness(btn) {
        var wrapper = btn ? btn.closest('.stitch-page-header-wrapper') : null;
        var badges = wrapper
            ? wrapper.querySelectorAll('[data-banner-mounted-at]')
            : document.querySelectorAll('[data-banner-mounted-at]');
        var nowSec = Math.floor(Date.now() / 1000);
        for (var i = 0; i < badges.length; i++) {
            badges[i].setAttribute('data-banner-mounted-at', String(nowSec));
        }
        refreshBannerAges();
    }

    function pulseRefreshButton(btn) {
        if (!btn) return;
        btn.style.opacity = '0.6';
        setTimeout(function () {
            btn.style.opacity = '';
        }, 350);
    }

    function runBannerSync(btn) {
        var title = btn.getAttribute('data-page-title') || 'Active View';
        var pageRoot = document.getElementById('page-content');
        var targetBtn = null;
        pulseRefreshButton(btn);

        if (pageRoot) {
            // Pass 1: prefer explicit visible data-sync-target="true" controls
            var explicitTargets = pageRoot.querySelectorAll('button[data-sync-target="true"]');
            for (var e = 0; e < explicitTargets.length; e++) {
                var exp = explicitTargets[e];
                if (exp.closest('.stitch-page-header-wrapper')) continue;
                if (isVisibleEnabledButton(exp)) {
                    targetBtn = exp;
                    break;
                }
            }

            // Pass 2: safe heuristic for visible non-mutating refresh/reload buttons
            if (!targetBtn) {
                var buttons = pageRoot.querySelectorAll('button');
                for (var i = 0; i < buttons.length; i++) {
                    var candidate = buttons[i];
                    if (candidate.closest('.stitch-page-header-wrapper')) continue;
                    if (!isVisibleEnabledButton(candidate)) continue;
                    var txt = (candidate.innerText || '').trim().toLowerCase();
                    var cid = (candidate.id || '').toLowerCase();
                    // Never click destructive or state-mutating buttons (e.g. "+ Add / Update" on /database)
                    if (
                        /\b(delete|remove|drop|reset|export|restart|clear|save|confirm|add|create|edit|submit|apply|update|switch|connect|stage|execute|send|approve)\b/.test(txt) ||
                        /(delete|remove|reset|export|restart|clear|save|confirm|add|create|edit|submit|apply|update|switch|connect)/.test(cid)
                    ) {
                        continue;
                    }
                    if (
                        /\b(refresh|reload)\b/.test(txt) ||
                        /^(sync\b|run nowcast\b)/.test(txt) ||
                        /(refresh|reload)/.test(cid)
                    ) {
                        targetBtn = candidate;
                        break;
                    }
                }
            }
        }

        if (targetBtn) {
            targetBtn.click();
            bumpBannerFreshness(btn);
            var label = (targetBtn.innerText || '').trim();
            showBannerToast(label ? ('Refreshed ' + title + ' (' + label + ')') : ('Refreshed ' + title));
            return;
        }

        // Fallback: trigger a genuine Dash route re-render via page-refresh-store when available
        var refreshHost = document.getElementById('page-refresh-host');
        if (
            refreshHost &&
            window.dash_clientside &&
            typeof window.dash_clientside.set_props === 'function'
        ) {
            try {
                window.dash_clientside.set_props('page-refresh-store', { data: Date.now() });
                bumpBannerFreshness(btn);
                showBannerToast('Refreshed active view: ' + title);
                return;
            } catch (err) {
                console.warn('page-refresh-store update failed, reloading page:', err);
            }
        }

        showBannerToast('Reloading ' + title + '...');
        window.location.reload();
    }

    function runBannerF9() {
        var toggleBtn = document.getElementById('header-sidebar-toggle-btn');
        if (toggleBtn) {
            toggleBtn.click();
            showBannerToast('Toggled sidebar layout (F9)');
        }
    }

    window.PikachuBanner = { showToast: showBannerToast };

    document.addEventListener('click', function (event) {
        var actionBtn = event.target.closest('button[data-banner-action]');
        if (actionBtn) {
            event.preventDefault();
            var action = actionBtn.getAttribute('data-banner-action');
            if (action === 'export') {
                runBannerExport(actionBtn);
            } else if (action === 'sync') {
                runBannerSync(actionBtn);
            } else if (action === 'f9') {
                runBannerF9();
            }
            return;
        }

        var btn = event.target.closest('button[id^="doc-btn-"]');
        if (!btn) return;

        event.preventDefault();
        var btnId = btn.id;
        var cleanPath = btnId.replace('doc-btn-', '');
        var collapseId = 'doc-collapse-' + cleanPath;

        var collapseElem = document.getElementById(collapseId);
        if (!collapseElem) return;

        var isShowing = collapseElem.classList.contains('show');
        if (isShowing) {
            collapseElem.classList.remove('show');
            collapseElem.style.display = 'none';
            var arrow = btn.querySelector('span:last-child');
            if (arrow) arrow.textContent = ' ▾';
        } else {
            collapseElem.classList.add('show');
            collapseElem.style.display = 'block';
            var arrow2 = btn.querySelector('span:last-child');
            if (arrow2) arrow2.textContent = ' ▴';
        }
    });

    document.addEventListener('keydown', function (event) {
        if (event.key === 'F9') {
            var active = document.activeElement;
            var tag = active ? active.tagName.toLowerCase() : '';
            if (tag === 'input' || tag === 'textarea' || (active && active.isContentEditable)) {
                return;
            }
            event.preventDefault();
            runBannerF9();
        }
    });

    // Live elapsed freshness counter on page header badges (replaces hardcoded "4s ago")
    function refreshBannerAges() {
        var badges = document.querySelectorAll('[data-banner-mounted-at]');
        var nowSec = Math.floor(Date.now() / 1000);
        for (var i = 0; i < badges.length; i++) {
            var el = badges[i];
            var ts = parseInt(el.getAttribute('data-banner-mounted-at') || '0', 10);
            if (!ts) continue;
            var diff = Math.max(0, nowSec - ts);
            if (diff < 15) {
                el.textContent = 'LIVE · just now';
            } else if (diff < 60) {
                el.textContent = 'LIVE · ' + diff + 's ago';
            } else if (diff < 3600) {
                el.textContent = 'LIVE · ' + Math.floor(diff / 60) + 'm ago';
            } else {
                el.textContent = 'LIVE · ' + Math.floor(diff / 3600) + 'h ago';
            }
        }
    }
    setInterval(refreshBannerAges, 15000);
})();
