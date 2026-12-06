/* assets/perspective_bridge.js
 * Client-side WebAssembly bridge for J.P. Morgan / FINOS Perspective (@finos/perspective).
 * Decodes pyarrow base64 Apache Arrow IPC streams into WebAssembly tables, mounts
 * <perspective-viewer theme="Pro Dark">, wires 1-click toolbar presets, and preserves
 * the styled Dash DataTable fallback if the browser is offline.
 */
(function () {
    const CDN_BASE = "https://cdn.jsdelivr.net/npm";
    const PSP_VERSION = "3.1.3";
    let pspWorkerPromise = null;
    let pspLoadFailed = false;

    function loadCssOnce(href) {
        if (document.querySelector(`link[href="${href}"]`)) return;
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.href = href;
        document.head.appendChild(link);
    }

    async function getPerspectiveWorker() {
        if (pspLoadFailed) return null;
        if (typeof navigator !== "undefined" && navigator.onLine === false) {
            console.warn("[PerspectiveBridge] Browser offline; keeping styled Dash DataTable fallback.");
            pspLoadFailed = true;
            return null;
        }
        if (pspWorkerPromise) return pspWorkerPromise;

        pspWorkerPromise = (async () => {
            const CDN_TIMEOUT_MS = 4000;
            let timeoutId = null;
            try {
                const loadTask = (async () => {
                    loadCssOnce(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/css/pro.css`);
                    loadCssOnce(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/css/pro-dark.css`);
                    loadCssOnce(`${CDN_BASE}/@finos/perspective-viewer-datagrid@${PSP_VERSION}/dist/css/perspective-viewer-datagrid.css`);
                    const [pspMod] = await Promise.all([
                        import(`${CDN_BASE}/@finos/perspective@${PSP_VERSION}/dist/cdn/perspective.js`),
                        import(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/cdn/perspective-viewer.js`),
                        import(`${CDN_BASE}/@finos/perspective-viewer-datagrid@${PSP_VERSION}/dist/cdn/perspective-viewer-datagrid.js`),
                        import(`${CDN_BASE}/@finos/perspective-viewer-d3fc@${PSP_VERSION}/dist/cdn/perspective-viewer-d3fc.js`),
                    ]);
                    const perspective = pspMod.default || pspMod;
                    return await perspective.worker();
                })();
                const timeoutPromise = new Promise((_, reject) => {
                    timeoutId = setTimeout(() => reject(new Error(`CDN load timed out after ${CDN_TIMEOUT_MS}ms`)), CDN_TIMEOUT_MS);
                });
                return await Promise.race([loadTask, timeoutPromise]);
            } catch (err) {
                console.warn("[PerspectiveBridge] Offline or CDN blocked/slow; keeping styled Dash DataTable fallback.", err);
                pspLoadFailed = true;
                return null;
            } finally {
                if (timeoutId !== null) clearTimeout(timeoutId);
            }
        })();
        return pspWorkerPromise;
    }

    function base64ToUint8Array(b64) {
        const binStr = window.atob(b64);
        const len = binStr.length;
        const bytes = new Uint8Array(len);
        for (let i = 0; i < len; i++) {
            bytes[i] = binStr.charCodeAt(i);
        }
        return bytes;
    }

    function bailIfStaleOrDetached(container, mountSeq) {
        if (!container.isConnected) {
            container._pspInFlightB64 = null;
            container._pspInFlightCfg = null;
            cleanupDetachedNode(container);
            return true;
        }
        return container._pspMountSeq !== mountSeq;
    }

    function readBaseConfig(container) {
        const raw = container.getAttribute("data-psp-config");
        if (raw) {
            try {
                const parsed = JSON.parse(raw);
                container._pspBaseConfig = parsed;
                return parsed;
            } catch (err) {
                console.warn("[PerspectiveBridge] Invalid data-psp-config JSON:", err);
            }
        }
        return container._pspBaseConfig || {};
    }

    function getFirstTextColumn(baseConfig) {
        const cols = baseConfig.columns || [];
        const colStyles = (baseConfig.plugin_config && baseConfig.plugin_config.columns) || {};
        return cols.find((c) => !colStyles[c]) || cols[0];
    }

    function downloadCsv(csvText, tableId) {
        const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${tableId || "perspective_export"}.csv`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function escapeCsvCell(text) {
        const value = String(text ?? "").replace(/\r?\n/g, " ");
        if (/[",]/.test(value)) {
            return `"${value.replace(/"/g, '""')}"`;
        }
        return value;
    }

    function exportCsvFromFallback(container) {
        const tableEl = container.querySelector(".psp-fallback-slot table");
        if (!tableEl) return;
        const lines = [];
        tableEl.querySelectorAll("tr").forEach((tr) => {
            if (tr.classList.contains("dash-filter") || tr.querySelector("input")) return;
            const cells = Array.from(tr.querySelectorAll("th, td"));
            if (cells.length === 0) return;
            lines.push(cells.map((cell) => escapeCsvCell(cell.textContent.trim())).join(","));
        });
        if (lines.length === 0) return;
        downloadCsv(lines.join("\n"), container.getAttribute("data-table-id"));
    }

    function isCurrentThemeLight() {
        if (window.PikachuTheme && typeof window.PikachuTheme.isLight === "function") {
            return Boolean(window.PikachuTheme.isLight());
        }
        const scheme = document.documentElement.getAttribute("data-mantine-color-scheme");
        return scheme === "light";
    }

    function applyPerspectiveTheme(viewer) {
        if (!viewer) return;
        try {
            const isLight = isCurrentThemeLight();
            const pspTheme = isLight ? "Pro Light" : "Pro Dark";
            const cs = window.getComputedStyle(document.body || document.documentElement);

            const bgCard = cs.getPropertyValue("--bg-card").trim() || (isLight ? "#ffffff" : "#12161f");
            const bgHover = cs.getPropertyValue("--bg-card-hover").trim() || (isLight ? "#f1f5f9" : "rgba(255, 255, 255, 0.06)");
            const textPrimary = cs.getPropertyValue("--text-primary").trim() || (isLight ? "#0f172a" : "#e6edf3");
            const textSecondary = cs.getPropertyValue("--text-secondary").trim() || (isLight ? "#334155" : "#7dc3f0");
            const textMuted = cs.getPropertyValue("--text-muted").trim() || (isLight ? "#64748b" : "#8b949e");
            const borderSubtle = cs.getPropertyValue("--border-subtle").trim() || "rgba(148, 163, 184, 0.16)";
            const accentCyan = cs.getPropertyValue("--accent-cyan").trim() || (isLight ? "#0284c7" : "#00d4ff");
            const accentGreen = cs.getPropertyValue("--accent-green").trim() || (isLight ? "#059669" : "#00e676");
            const accentRed = cs.getPropertyValue("--accent-red").trim() || (isLight ? "#dc2626" : "#ff5252");

            const fontCaption = cs.getPropertyValue("--font-caption").trim() || "'JetBrains Mono', Consolas, monospace";
            const fontData = cs.getPropertyValue("--font-data").trim() || "'JetBrains Mono', Consolas, monospace";
            const fsTableHeader = cs.getPropertyValue("--fs-table-header").trim() || "11px";
            const fsTableCell = cs.getPropertyValue("--fs-table-cell").trim() || "12px";
            const ttCaption = cs.getPropertyValue("--tt-caption").trim() || "uppercase";
            const lsCaption = cs.getPropertyValue("--ls-caption").trim() || "0.05em";
            const fwCaption = cs.getPropertyValue("--fw-caption").trim() || "700";

            viewer.setAttribute("theme", pspTheme);
            viewer.style.color = textPrimary;
            viewer.style.backgroundColor = bgCard;
            viewer.style.setProperty("--root--background", bgCard);
            viewer.style.setProperty("--plugin--background", bgCard);
            viewer.style.setProperty("--inactive--color", textMuted);
            viewer.style.setProperty("--inactive--border-color", borderSubtle);
            viewer.style.setProperty("--active--color", accentCyan);
            viewer.style.setProperty("--icon--color", textPrimary);
            viewer.style.setProperty("--rt-pos-cell--color", accentGreen);
            viewer.style.setProperty("--rt-neg-cell--color", accentRed);

            const shadowCss = `
                :host {
                    color: ${textPrimary} !important;
                    background-color: ${bgCard} !important;
                }
                #main_panel_container {
                    background-color: ${bgCard} !important;
                    color: ${textPrimary} !important;
                }
                regular-table {
                    color: ${textPrimary} !important;
                    background-color: ${bgCard} !important;
                }
                regular-table table {
                    color: ${textPrimary} !important;
                    font-family: ${fontData} !important;
                    font-size: ${fsTableCell} !important;
                }
                regular-table th,
                regular-table th span {
                    color: ${accentCyan} !important;
                    font-family: ${fontCaption} !important;
                    font-size: ${fsTableHeader} !important;
                    font-weight: ${fwCaption} !important;
                    letter-spacing: ${lsCaption} !important;
                    text-transform: ${ttCaption} !important;
                }
                regular-table td {
                    color: ${textPrimary} !important;
                    font-family: ${fontData} !important;
                    font-size: ${fsTableCell} !important;
                    font-variant-numeric: tabular-nums !important;
                    border-bottom-color: ${borderSubtle} !important;
                }
                regular-table td.psp-align-left {
                    color: ${textPrimary} !important;
                    font-weight: 500 !important;
                }
                regular-table td.psp-align-right:not(.psp-positive):not(.psp-negative) {
                    color: ${textSecondary} !important;
                }
                regular-table tr:hover td {
                    background-color: ${bgHover} !important;
                }
            `;

            if (viewer.shadowRoot) {
                let style = viewer.shadowRoot.querySelector("#psp-high-contrast-style");
                if (!style) {
                    style = document.createElement("style");
                    style.id = "psp-high-contrast-style";
                    viewer.shadowRoot.appendChild(style);
                }
                style.textContent = shadowCss;
            }

            const datagrid = viewer.querySelector("perspective-viewer-datagrid");
            if (datagrid && datagrid.shadowRoot) {
                let dgStyle = datagrid.shadowRoot.querySelector("#psp-datagrid-contrast-style");
                if (!dgStyle) {
                    dgStyle = document.createElement("style");
                    dgStyle.id = "psp-datagrid-contrast-style";
                    datagrid.shadowRoot.appendChild(dgStyle);
                }
                dgStyle.textContent = shadowCss;
            }
        } catch (e) {
            console.warn("[PerspectiveBridge] Could not apply active theme:", e);
        }
    }

    const applyHighContrastDarkTheme = applyPerspectiveTheme;

    function applyOfflineState(container) {
        const viewerSlot = container.querySelector(".psp-viewer-slot");
        const fallbackSlot = container.querySelector(".psp-fallback-slot");
        if (viewerSlot) viewerSlot.style.display = "none";
        if (fallbackSlot) fallbackSlot.style.display = "";

        const toolbar = container.querySelector(".psp-toolbar");
        if (toolbar && !toolbar.querySelector(".psp-offline-badge")) {
            const badge = document.createElement("span");
            badge.className = "psp-offline-badge badge bg-secondary ms-2";
            badge.textContent = "Offline: Fallback Grid";
            badge.title = "Perspective WebAssembly bundle unavailable; showing styled Dash DataTable.";
            toolbar.appendChild(badge);
        }

        container.querySelectorAll(".psp-mode-btn").forEach((btn) => {
            if (btn.getAttribute("data-psp-action") !== "csv") {
                btn.disabled = true;
                btn.setAttribute("aria-disabled", "true");
                btn.classList.add("disabled");
            }
        });

        bindToolbar(container);
    }

    function clearOfflineState(container) {
        const badge = container.querySelector(".psp-toolbar .psp-offline-badge");
        if (badge) badge.remove();

        container.querySelectorAll(".psp-mode-btn").forEach((btn) => {
            btn.disabled = false;
            btn.removeAttribute("aria-disabled");
            btn.classList.remove("disabled");
        });
    }

    async function deleteTableSafely(table) {
        if (!table || typeof table.delete !== "function") return;
        try {
            await table.delete();
        } catch (err) {
            console.warn("[PerspectiveBridge] Failed to release Perspective table:", err);
        }
    }

    async function mountContainer(container) {
        const b64 = container.getAttribute("data-arrow-b64");
        if (!b64) return;
        const cfgRaw = container.getAttribute("data-psp-config") || "{}";
        if (container._pspRenderedB64 === b64 && container._pspRenderedCfg === cfgRaw) {
            if (Boolean(container._pspInFlightB64 || container._pspInFlightCfg)) {
                container._pspMountSeq = (container._pspMountSeq || 0) + 1;
                container._pspInFlightB64 = null;
                container._pspInFlightCfg = null;
            }
            return;
        }
        if (container._pspInFlightB64 === b64 && container._pspInFlightCfg === cfgRaw) return;

        const mountSeq = (container._pspMountSeq || 0) + 1;
        container._pspMountSeq = mountSeq;
        container._pspInFlightB64 = b64;
        container._pspInFlightCfg = cfgRaw;

        container._pspMountQueue = (container._pspMountQueue || Promise.resolve())
            .catch(() => {})
            .then(async () => {
                if (container._pspMountSeq !== mountSeq || !container.isConnected) return;

                const worker = await getPerspectiveWorker();
                if (bailIfStaleOrDetached(container, mountSeq)) return;
                if (!worker) {
                    container._pspRenderedB64 = b64;
                    container._pspRenderedCfg = cfgRaw;
                    container._pspInFlightB64 = null;
                    container._pspInFlightCfg = null;
                    applyOfflineState(container);
                    return;
                }

                let table = null;
                try {
                    const baseConfig = readBaseConfig(container);
                    const viewerSlot = container.querySelector(".psp-viewer-slot");
                    const fallbackSlot = container.querySelector(".psp-fallback-slot");
                    if (!viewerSlot) {
                        container._pspInFlightB64 = null;
                        container._pspInFlightCfg = null;
                        return;
                    }

                    const activePspTheme = isCurrentThemeLight() ? "Pro Light" : "Pro Dark";
                    let viewer = viewerSlot.querySelector("perspective-viewer");
                    if (!viewer) {
                        viewer = document.createElement("perspective-viewer");
                        viewer.setAttribute("theme", activePspTheme);
                        viewerSlot.innerHTML = "";
                        viewerSlot.appendChild(viewer);
                    }
                    container._pspViewer = viewer;
                    applyPerspectiveTheme(viewer);

                    const arrowBytes = base64ToUint8Array(b64);
                    table = await worker.table(arrowBytes.buffer);
                    if (bailIfStaleOrDetached(container, mountSeq)) {
                        await deleteTableSafely(table);
                        return;
                    }

                    await viewer.load(table);
                    const prevTable = container._pspTable;
                    container._pspTable = table;
                    container._pspViewer = viewer;
                    container._pspRenderedB64 = null;
                    container._pspRenderedCfg = null;
                    const loadedTable = table;
                    table = null;
                    if (prevTable && prevTable !== loadedTable) {
                        await deleteTableSafely(prevTable);
                    }
                    if (bailIfStaleOrDetached(container, mountSeq)) return;

                    const initialConfig = {
                        ...baseConfig,
                        theme: isCurrentThemeLight() ? "Pro Light" : "Pro Dark",
                        group_by: [],
                        split_by: [],
                    };
                    await viewer.restore(initialConfig);
                    applyPerspectiveTheme(viewer);
                    if (bailIfStaleOrDetached(container, mountSeq)) return;

                    container._pspRenderedB64 = b64;
                    container._pspRenderedCfg = cfgRaw;
                    container._pspInFlightB64 = null;
                    container._pspInFlightCfg = null;

                    const heightAttr = container.getAttribute("data-psp-height");
                    if (heightAttr && /^\d+$/.test(heightAttr)) {
                        viewerSlot.style.height = `${heightAttr}px`;
                    }
                    clearOfflineState(container);
                    viewerSlot.style.display = "block";
                    if (fallbackSlot) fallbackSlot.style.display = "none";

                    bindToolbar(container);
                } catch (err) {
                    if (table) {
                        await deleteTableSafely(table);
                    }
                    if (bailIfStaleOrDetached(container, mountSeq)) return;
                    container._pspRenderedB64 = b64;
                    container._pspRenderedCfg = cfgRaw;
                    container._pspInFlightB64 = null;
                    container._pspInFlightCfg = null;
                    console.warn("[PerspectiveBridge] Failed to mount viewer; keeping fallback DataTable.", err);
                    applyOfflineState(container);
                }
            });
        return container._pspMountQueue;
    }

    function getNumericColumns(baseConfig) {
        const cols = Array.isArray(baseConfig.columns) ? baseConfig.columns : [];
        const colCfg = (baseConfig.plugin_config && baseConfig.plugin_config.columns) || {};
        const aggs = baseConfig.aggregates || {};
        const numeric = cols.filter((c) => Boolean(colCfg[c]) || aggs[c] === "avg" || aggs[c] === "sum");
        return numeric.length > 0 ? numeric : cols;
    }

    function buildToolbarConfig(action, baseConfig) {
        const firstTextCol = getFirstTextColumn(baseConfig);
        const defaultGroupBy = (baseConfig.group_by && baseConfig.group_by.length > 0)
            ? baseConfig.group_by
            : (firstTextCol ? [firstTextCol] : []);
        const numericCols = getNumericColumns(baseConfig);

        const presets = {
            grid: {
                ...baseConfig,
                plugin: "Datagrid",
                group_by: [],
                split_by: [],
            },
            pivot: {
                ...baseConfig,
                plugin: "Datagrid",
                group_by: defaultGroupBy,
            },
            bar: {
                ...baseConfig,
                plugin: "Y Bar",
                group_by: defaultGroupBy,
                split_by: [],
                columns: numericCols.slice(0, 4),
                plugin_config: {},
            },
            line: {
                ...baseConfig,
                plugin: "Y Line",
                group_by: defaultGroupBy,
                split_by: [],
                columns: numericCols.slice(0, 4),
                plugin_config: {},
            },
            scatter: {
                ...baseConfig,
                plugin: "X/Y Scatter",
                group_by: defaultGroupBy,
                split_by: [],
                columns: (
                    numericCols.length === 1 && baseConfig.aggregates && baseConfig.aggregates._tenor_order
                        ? ["_tenor_order", numericCols[0]]
                        : numericCols.slice(0, 2)
                ),
                plugin_config: {},
            },
            heatmap: {
                ...baseConfig,
                plugin: "Heatmap",
                group_by: defaultGroupBy,
                plugin_config: {},
            },
            treemap: {
                ...baseConfig,
                plugin: "Treemap",
                group_by: defaultGroupBy,
                plugin_config: {},
            },
        };
        return presets[action] || null;
    }

    function bindToolbar(container) {
        if (container.getAttribute("data-psp-toolbar-bound") === "1") return;
        container.setAttribute("data-psp-toolbar-bound", "1");

        container.addEventListener("click", async (e) => {
            const btn = e.target && e.target.closest ? e.target.closest(".psp-mode-btn") : null;
            if (!btn || btn.closest(".psp-grid-container") !== container) return;
            e.preventDefault();
            if (btn.disabled) return;
            const action = btn.getAttribute("data-psp-action");
            const viewer = container._pspViewer;

            try {
                if (action === "csv") {
                    const viewerSlot = container.querySelector(".psp-viewer-slot");
                    if (viewerSlot && viewerSlot.style.display !== "none" && viewer && typeof viewer.getView === "function") {
                        const view = await viewer.getView();
                        const csv = await view.to_csv();
                        downloadCsv(csv, container.getAttribute("data-table-id"));
                    } else {
                        exportCsvFromFallback(container);
                    }
                    return;
                }

                if (!viewer) return;
                const baseConfig = readBaseConfig(container);
                const nextConfig = buildToolbarConfig(action, baseConfig);
                if (nextConfig) {
                    await viewer.restore(nextConfig);
                    applyHighContrastDarkTheme(viewer);
                }
            } catch (err) {
                console.warn("[PerspectiveBridge] Toolbar action failed:", err);
            }
        });
    }

    function cleanupDetachedNode(node) {
        if (!node || node.nodeType !== 1) return;
        const targets = [];
        if (node.matches && node.matches(".psp-grid-container")) {
            targets.push(node);
        }
        if (node.querySelectorAll) {
            node.querySelectorAll(".psp-grid-container").forEach((el) => targets.push(el));
        }
        targets.forEach((el) => {
            if (el.isConnected) return;
            el._pspInFlightB64 = null;
            el._pspInFlightCfg = null;
            if (el._pspTable || el._pspViewer) {
                const staleViewer = el._pspViewer;
                const staleTable = el._pspTable;
                el._pspTable = null;
                el._pspViewer = null;
                el._pspRenderedB64 = null;
                el._pspRenderedCfg = null;

                let viewerCleanup = Promise.resolve();
                if (staleViewer && typeof staleViewer.delete === "function") {
                    try {
                        viewerCleanup = Promise.resolve(staleViewer.delete()).catch((err) => {
                            console.warn("[PerspectiveBridge] Failed to delete detached viewer:", err);
                        });
                    } catch (err) {
                        console.warn("[PerspectiveBridge] Failed to delete detached viewer:", err);
                    }
                }
                viewerCleanup.finally(() => {
                    deleteTableSafely(staleTable);
                });
            }
        });
    }

    function scanAllContainers() {
        document.querySelectorAll(".psp-grid-container[data-arrow-b64]").forEach((el) => {
            mountContainer(el);
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", scanAllContainers);
    } else {
        scanAllContainers();
    }

    window.addEventListener("pikachu:themechange", () => {
        document.querySelectorAll("perspective-viewer").forEach((viewer) => {
            applyPerspectiveTheme(viewer);
        });
    });

    const observer = new MutationObserver((mutations) => {
        for (const mutation of mutations) {
            if (mutation.type === "childList" && mutation.removedNodes.length > 0) {
                mutation.removedNodes.forEach(cleanupDetachedNode);
            }
        }
        scanAllContainers();
    });
    observer.observe(document.documentElement, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["data-arrow-b64", "data-psp-config"],
    });
})();
