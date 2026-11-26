/* assets/execution_hud.js
 * Institutional Activity & Execution HUD for DeepSeek Harness / Pikachu Dash.
 * Monitors user-initiated Dash callback execution.
 * Ignores background dcc.Interval polling and auto-recovers on timeout or dismiss.
 */

(function() {
    let activeRequests = 0;
    let requestStartTime = null;
    let timerInterval = null;
    let lastActionTarget = "Server Operation";
    let lastUserClickTime = 0;
    let dismissedCurrentBatch = false;
    let hudElement = null;

    function isBackgroundPollPayload(body) {
        if (!body || typeof body !== 'string') return false;
        try {
            const parsed = JSON.parse(body);
            const changed = parsed.changedPropIds || [];
            if (Array.isArray(changed) && changed.length > 0) {
                const allIntervals = changed.every(function(id) {
                    return typeof id === 'string' && id.indexOf('.n_intervals') !== -1;
                });
                if (allIntervals) return true;
            }
            const out = String(parsed.output || '');
            if (
                out.indexOf('header-datafeed-status') !== -1 ||
                out.indexOf('sidebar-status-card') !== -1 ||
                out.indexOf('readiness-btn-') !== -1
            ) {
                return true;
            }
        } catch (e) {
            return false;
        }
        return false;
    }

    function createHudElement() {
        if (hudElement || document.getElementById('dash-execution-hud')) return;

        hudElement = document.createElement('div');
        hudElement.id = 'dash-execution-hud';
        hudElement.style.cssText = `
            position: fixed;
            top: 14px;
            left: 50%;
            transform: translate(-50%, -20px);
            max-width: 90vw;
            background: rgba(15, 23, 42, 0.94);
            border: 1px solid rgba(0, 212, 255, 0.7);
            border-radius: 9999px;
            box-shadow: 0 8px 30px rgba(0, 212, 255, 0.35), 0 4px 14px rgba(0,0,0,0.7);
            backdrop-filter: blur(12px);
            -webkit-backdrop-filter: blur(12px);
            z-index: 9999999;
            padding: 7px 18px;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
            color: #f8fafc;
            display: none;
            transition: opacity 0.22s ease-out, transform 0.22s cubic-bezier(0.16, 1, 0.3, 1);
            opacity: 0;
            cursor: default;
            user-select: none;
        `;

        hudElement.innerHTML = `
            <div style="display: flex; align-items: center; gap: 12px; font-size: 12px; white-space: nowrap;">
                <div style="display: flex; align-items: center; gap: 7px;">
                    <span style="display: inline-block; width: 9px; height: 9px; border-radius: 50%; background: #00d4ff; box-shadow: 0 0 10px #00d4ff; animation: hud-pulse 1s infinite alternate;"></span>
                    <strong style="color: #38bdf8; font-size: 11px; letter-spacing: 0.05em; text-transform: uppercase;">EXECUTING</strong>
                </div>
                <div style="width: 1px; height: 14px; background: rgba(255,255,255,0.2);"></div>
                <div style="display: flex; align-items: center; gap: 6px;">
                    <span id="hud-action" style="color: #f1f5f9; font-weight: 600; max-width: 220px; overflow: hidden; text-overflow: ellipsis;">Server Operation</span>
                </div>
                <div style="width: 1px; height: 14px; background: rgba(255,255,255,0.2);"></div>
                <span id="hud-status" style="color: #94a3b8; font-size: 11px;">Computing...</span>
                <div style="width: 60px; height: 4px; background: rgba(255,255,255,0.15); border-radius: 2px; overflow: hidden; position: relative;">
                    <div id="hud-progress-bar" style="height: 100%; width: 40%; background: linear-gradient(90deg, #0284c7, #38bdf8); border-radius: 2px; animation: hud-indeterminate 1.5s infinite linear;"></div>
                </div>
                <span id="hud-timer" style="font-weight: 700; color: #fbbf24; font-family: ui-monospace, monospace; font-size: 12px; min-width: 32px; text-align: right;">0.0s</span>
                <span id="hud-dismiss-btn" style="color: #64748b; font-size: 14px; cursor: pointer; padding: 0 4px; line-height: 1; transition: color 0.15s;" onmouseover="this.style.color='#f1f5f9'" onmouseout="this.style.color='#64748b'">&times;</span>
            </div>
        `;

        const style = document.createElement('style');
        style.textContent = `
            @keyframes hud-pulse {
                0% { opacity: 0.4; transform: scale(0.9); }
                100% { opacity: 1; transform: scale(1.1); }
            }
            @keyframes hud-indeterminate {
                0% { transform: translateX(-100%); width: 30%; }
                50% { width: 60%; }
                100% { transform: translateX(350%); width: 30%; }
            }
        `;
        document.head.appendChild(style);
        document.body.appendChild(hudElement);

        document.getElementById('hud-dismiss-btn').addEventListener('click', function(e) {
            e.stopPropagation();
            dismissedCurrentBatch = true;
            activeRequests = 0;
            requestStartTime = null;
            hideHud();
        });
    }

    function showHud() {
        if (dismissedCurrentBatch) return;
        if (!hudElement) createHudElement();
        if (!hudElement) return;
        hudElement.style.display = 'block';
        setTimeout(() => {
            hudElement.style.opacity = '1';
            hudElement.style.transform = 'translate(-50%, 0)';
        }, 10);
    }

    function hideHud() {
        if (!hudElement) return;
        hudElement.style.opacity = '0';
        hudElement.style.transform = 'translate(-50%, -20px)';
        setTimeout(() => {
            if (activeRequests === 0) {
                hudElement.style.display = 'none';
            }
        }, 220);
        if (timerInterval) {
            clearInterval(timerInterval);
            timerInterval = null;
        }
    }

    function updateHud(elapsed) {
        const timerEl = document.getElementById('hud-timer');
        const actionEl = document.getElementById('hud-action');
        const statusEl = document.getElementById('hud-status');

        if (timerEl) timerEl.textContent = elapsed.toFixed(1) + 's';
        if (actionEl) actionEl.textContent = lastActionTarget;

        if (statusEl) {
            if (elapsed > 15) {
                statusEl.textContent = "Data feed wait / heavy compute...";
                statusEl.style.color = "#f87171";
            } else if (elapsed > 7) {
                statusEl.textContent = "Querying database / provider...";
                statusEl.style.color = "#fbbf24";
            } else {
                statusEl.textContent = "Computing analytics...";
                statusEl.style.color = "#94a3b8";
            }
        }
    }

    function trackStart() {
        activeRequests++;
        if (activeRequests === 1) {
            dismissedCurrentBatch = false;
            requestStartTime = Date.now();
            if (timerInterval) clearInterval(timerInterval);
            timerInterval = setInterval(function() {
                if (!requestStartTime) return;
                const elapsed = (Date.now() - requestStartTime) / 1000;
                // Auto-release safety valve so HUD never sticks indefinitely
                if (elapsed >= 20.0) {
                    activeRequests = 0;
                    requestStartTime = null;
                    hideHud();
                    return;
                }
                const userTriggeredRecently = (Date.now() - lastUserClickTime) < 30000;
                const threshold = userTriggeredRecently ? 2.5 : 6.0;
                if (elapsed >= threshold) {
                    showHud();
                    updateHud(elapsed);
                }
            }, 200);
        }
    }

    function trackEnd() {
        activeRequests = Math.max(0, activeRequests - 1);
        if (activeRequests === 0) {
            requestStartTime = null;
            hideHud();
        }
    }

    // Intercept user clicks to capture the button / tab triggering the action
    document.addEventListener('click', function(e) {
        const target = e.target.closest('button, .btn, a, .nav-link, input[type="submit"]');
        if (target) {
            lastUserClickTime = Date.now();
            const text = target.innerText || target.textContent || target.id || "User Action";
            lastActionTarget = text.trim().substring(0, 32) || "User Action";
        }
    }, true);

    // Intercept XMLHttpRequest (Dash uses XHR for _dash-update-component)
    const origOpen = XMLHttpRequest.prototype.open;
    const origSend = XMLHttpRequest.prototype.send;

    XMLHttpRequest.prototype.open = function(method, url) {
        this._isDashCall = typeof url === 'string' && url.includes('_dash-update-component');
        return origOpen.apply(this, arguments);
    };

    XMLHttpRequest.prototype.send = function(body) {
        if (this._isDashCall && !isBackgroundPollPayload(body)) {
            trackStart();
            this.addEventListener('loadend', function() {
                trackEnd();
            });
        }
        return origSend.apply(this, arguments);
    };

    // Intercept Fetch API
    const origFetch = window.fetch;
    if (origFetch) {
        window.fetch = function(input, init) {
            const url = (typeof input === 'string') ? input : (input && input.url) ? input.url : '';
            const body = init && init.body ? init.body : null;
            const isDashCall = url.includes('_dash-update-component') && !isBackgroundPollPayload(body);
            if (isDashCall) trackStart();
            return origFetch.apply(this, arguments).finally(function() {
                if (isDashCall) trackEnd();
            });
        };
    }

    // Initialize HUD DOM when document is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', createHudElement);
    } else {
        createHudElement();
    }
})();
