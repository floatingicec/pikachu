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
        if (pspWorkerPromise) return pspWorkerPromise;

        pspWorkerPromise = (async () => {
            try {
                loadCssOnce(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/css/pro-dark.css`);
                const [pspMod] = await Promise.all([
                    import(`${CDN_BASE}/@finos/perspective@${PSP_VERSION}/dist/cdn/perspective.js`),
                    import(`${CDN_BASE}/@finos/perspective-viewer@${PSP_VERSION}/dist/cdn/perspective-viewer.js`),
                    import(`${CDN_BASE}/@finos/perspective-viewer-datagrid@${PSP_VERSION}/dist/cdn/perspective-viewer-datagrid.js`),
                    import(`${CDN_BASE}/@finos/perspective-viewer-d3fc@${PSP_VERSION}/dist/cdn/perspective-viewer-d3fc.js`),
                ]);
                const perspective = pspMod.default || pspMod;
                return await perspective.worker();
            } catch (err) {
                console.warn("[PerspectiveBridge] Offline or CDN blocked; keeping styled Dash DataTable fallback.", err);
                pspLoadFailed = true;
                return null;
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

                    let viewer = viewerSlot.querySelector("perspective-viewer");
                    if (!viewer) {
                        viewer = document.createElement("perspective-viewer");
                        viewer.setAttribute("theme", "Pro Dark");
                        viewerSlot.innerHTML = "";
                        viewerSlot.appendChild(viewer);
                    }
                    container._pspViewer = viewer;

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
                        group_by: [],
                        split_by: [],
                    };
                    await viewer.restore(initialConfig);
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
                columns: numericCols.slice(0, 2),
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
