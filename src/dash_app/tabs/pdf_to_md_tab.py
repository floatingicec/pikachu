"""Document → Markdown Parser tab.

Uses DocumentConverter which auto-selects:
  - PaddleOCR (PP-StructureV3) for PDFs when pymupdf + paddleocr are installed
  - MarkItDown for everything else (and PDFs as fallback)
"""

import base64
import datetime
import glob
import json
import os
import tempfile

from dash import Input, Output, State, callback, callback_context, dcc, html, no_update
import dash_bootstrap_components as dbc
from src.dash_app.components.ag_grid import create_ag_grid

from src.analytics.engines.pdf_to_markdown_engine import (
    DocumentConverter,
    SUPPORTED_EXTENSIONS,
    _paddle_available,
    _docling_available,
)

# Singleton converter (engines are lazy-inited on first use)
_converter = DocumentConverter()


def _load_recent_parsed_documents(processed_root: str = "data/processed"):
    """Load real processed research sidecars from disk (Zero-Mock, newest first)."""
    rows = []
    if not os.path.isdir(processed_root):
        return rows
    for entry in sorted(os.scandir(processed_root), key=lambda e: e.stat().st_mtime, reverse=True):
        if not entry.is_dir():
            continue
        sidecar_files = glob.glob(os.path.join(entry.path, "*_sidecar.json"))
        md_files = glob.glob(os.path.join(entry.path, "*_source.md"))
        if not sidecar_files and not md_files:
            continue
        doc_name = entry.name
        engine_label = "Sidecar / Markdown"
        charts_cnt = 0
        chunks_cnt = 0
        char_count = 0
        mtime_dt = datetime.datetime.fromtimestamp(entry.stat().st_mtime)
        if sidecar_files:
            try:
                with open(sidecar_files[0], "r", encoding="utf-8") as fh:
                    sc = json.load(fh)
                meta = sc.get("metadata", {}) or {}
                doc_name = meta.get("doc_name") or meta.get("doc_id") or entry.name
                charts_cnt = len(sc.get("charts", []) or [])
                chunks_cnt = len(sc.get("chunks", []) or []) or int(meta.get("chunks_count", 0) or 0)
                if sc.get("parser_engine"):
                    engine_label = str(sc.get("parser_engine"))
                elif meta.get("parser_engine"):
                    engine_label = str(meta.get("parser_engine"))
            except Exception:
                pass
        if md_files:
            try:
                char_count = os.path.getsize(md_files[0])
                mtime_dt = datetime.datetime.fromtimestamp(os.path.getmtime(md_files[0]))
            except OSError:
                pass
        rows.append({
            "Document Name": str(doc_name),
            "Format": "Markdown Sidecar",
            "Pages": chunks_cnt if chunks_cnt > 0 else 1,
            "Parser Engine": engine_label,
            "Status": "PARSED_SUCCESS",
            "Extracted Tables": charts_cnt,
            "Character Count": int(char_count),
            "Date Ingested": mtime_dt.strftime("%Y-%m-%d %H:%M:%S"),
        })
    return rows


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def layout():
    docling_ok = _docling_available()
    paddle_ok = _paddle_available()

    if docling_ok:
        pdf_backend_label = "Docling (IBM TableFormer & Multi-Column)"
        pdf_badge_color = "success"
        pdf_badge_icon = "⚡"
    elif paddle_ok:
        pdf_backend_label = "PaddleOCR (PP-StructureV3)"
        pdf_badge_color = "success"
        pdf_badge_icon = "✅"
    else:
        pdf_backend_label = "MarkItDown / Fast Document Engine"
        pdf_badge_color = "info"
        pdf_badge_icon = "📄"

    backend_info = dbc.Card(
        dbc.CardBody([
            html.Div([
                html.B("Active PDF backend: ", style={"color": "#f8fafc"}),
                dbc.Badge(f"{pdf_badge_icon} {pdf_backend_label}", color=pdf_badge_color, className="ms-1 me-3"),
                html.Span("· Other formats: ", style={"color": "#cbd5e1"}),
                dbc.Badge("MarkItDown", color="info", className="ms-1 me-2"),
                html.Span(
                    "IBM Docling active — multi-column broker reports & nested financial tables supported."
                    if docling_ok else (
                        "PaddleOCR active — scanned PDFs, tables, and CJK text supported."
                        if paddle_ok else
                        "Docling / PaddleOCR optional extras inactive; using built-in MarkItDown engine."
                    ),
                    className="small",
                    style={"color": "#cbd5e1"},
                ),
            ], className="d-flex flex-wrap align-items-center gap-1"),
        ], className="py-2 px-3"),
        className="mb-3",
        style={"backgroundColor": "#0f172a", "border": "1px solid #334155"},
    )

    ocr_note = (
        "PaddleOCR multi-language OCR enabled."
        if paddle_ok
        else "PaddleOCR optional engine disabled (set ENABLE_PADDLEOCR=1 to enable OCR language selection)."
    )

    ocr_controls = dbc.Row([
        dbc.Col([
            html.Label("OCR Language (PDFs)", className="fw-semibold small mb-1", style={"color": "#cbd5e1"}),
            dbc.Select(
                id="ocr-lang-select",
                options=[
                    {"label": "Chinese + English (ch) — recommended", "value": "ch"},
                    {"label": "English only (en)", "value": "en"},
                    {"label": "Japanese (japan)", "value": "japan"},
                    {"label": "Korean (korean)", "value": "korean"},
                ],
                value="ch",
                disabled=not paddle_ok,
            ),
            html.Small(ocr_note, className="d-block mt-1", style={"color": "#94a3b8"}),
        ], md=4, className="mb-2"),
        dbc.Col([
            html.Label("PDF Backend Selection", className="fw-semibold small mb-1", style={"color": "#cbd5e1"}),
            dbc.RadioItems(
                id="pdf-backend-select",
                options=[
                    {"label": "Auto (Best Available)", "value": "auto"},
                    {"label": "Force Docling (IBM)", "value": "docling"},
                    {"label": "Force PaddleOCR", "value": "paddleocr"},
                    {"label": "Force MarkItDown", "value": "markitdown"},
                ],
                value="auto",
                inline=True,
                className="mt-1",
                style={"color": "#e2e8f0"},
            ),
        ], md=4, className="mb-2"),
        dbc.Col([
            html.Label("URL Parser", className="fw-semibold small mb-1", style={"color": "#cbd5e1"}),
            dbc.InputGroup([
                dbc.Input(id="doc-url-input", placeholder="https://… (web page or document URL)", type="url"),
                dbc.Button("Parse URL", id="doc-url-btn", color="info", outline=True, className="fw-semibold"),
            ]),
        ], md=4, className="mb-2"),
    ], className="mb-3")

    real_rows = _load_recent_parsed_documents()
    audit_table = create_ag_grid(
        real_rows,
        id="pdf-audit-table",
        title="Parsed Document Audit Trail",
        height=380,
        page_size=10,
        floating_filter=True,
        quick_filter=True,
        csv_filename="pdf_ingestion_audit.csv",
        column_defs=[
            {"field": "Document Name", "headerName": "DOCUMENT NAME", "pinned": "left", "minWidth": 200, "flex": 1.3, "tooltipField": "Document Name"},
            {"field": "Format", "headerName": "FORMAT", "minWidth": 90},
            {"field": "Pages", "headerName": "PAGES / CHUNKS", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter"},
            {"field": "Parser Engine", "headerName": "EXTRACTION ENGINE", "minWidth": 130},
            {"field": "Status", "headerName": "AUDIT STATUS", "cellRenderer": "StitchStatusPill", "minWidth": 145},
            {"field": "Extracted Tables", "headerName": "EXHIBITS / TABLES", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter"},
            {"field": "Character Count", "headerName": "SIZE / CHARS", "type": "rightAligned", "cellClass": "stitch-ag-num", "headerClass": "ag-right-aligned-header", "filter": "agNumberColumnFilter", "valueFormatter": {"function": "params.value == null ? '—' : Number(params.value).toLocaleString()"}},
            {"field": "Date Ingested", "headerName": "INGESTION TIMESTAMP", "minWidth": 150},
        ],
    )

    return dbc.Container([
        dcc.Store(id="pdf-session-history", storage_type="session", data=[]),
        html.H2("📄 PDF Parser & Document Markdown Converter", className="mb-1 fw-bold", style={"color": "#f8fafc"}),
        html.P(
            "Extract text, tables, and images from PDFs, Office docs, HTML, "
            "and URLs into structured Markdown for LLM ingestion.",
            className="mb-3",
            style={"color": "#cbd5e1"},
        ),

        backend_info,
        ocr_controls,

        # Upload zone
        dcc.Upload(
            id="doc-upload",
            children=html.Div([
                html.I(className="me-2", style={"fontSize": "2rem"}, children="📂"),
                html.Span("Drag & Drop or ", style={"color": "#e2e8f0"}),
                html.A("Select a Document", style={"color": "#38bdf8", "textDecoration": "underline", "cursor": "pointer", "fontWeight": "600"}),
                html.Br(),
                html.Small(
                    "Supported: PDF, DOCX, PPTX, XLSX, HTML, CSV, JSON, XML, "
                    "EPUB, ZIP, MSG, images, audio",
                    style={"color": "#94a3b8"},
                ),
            ], className="text-center py-4"),
            style={
                "width": "100%",
                "border": "2px dashed #475569",
                "borderRadius": "12px",
                "backgroundColor": "#0f172a",
                "cursor": "pointer",
                "transition": "border-color 0.2s",
            },
            multiple=False,
        ),

        # Progress + output
        html.Div(id="doc-progress-area", className="mt-3"),
        dcc.Loading(
            html.Div(id="doc-output", className="mt-3"),
            type="circle",
            color="#38bdf8",
        ),
        html.Hr(className="my-4", style={"borderColor": "#334155"}),
        html.H5("Ingested Dealer Research & Document Parsing Audit Blotter", className="fw-bold mb-3", style={"color": "#f8fafc"}),
        audit_table,
    ], fluid=True, className="mt-4 pb-5")


# ---------------------------------------------------------------------------
# Callback: file upload OR URL parse
# ---------------------------------------------------------------------------
@callback(
    Output("doc-output", "children"),
    Output("doc-progress-area", "children"),
    Output("pdf-session-history", "data"),
    Input("doc-upload", "contents"),
    Input("doc-url-btn", "n_clicks"),
    State("doc-upload", "filename"),
    State("ocr-lang-select", "value"),
    State("pdf-backend-select", "value"),
    State("doc-url-input", "value"),
    State("pdf-session-history", "data"),
    prevent_initial_call=True,
)
def parse_document(contents, url_clicks, filename, ocr_lang, pdf_backend, url_value, session_history=None):
    ctx = callback_context
    try:
        triggered = ctx.triggered[0]["prop_id"] if ctx.triggered else ""
    except Exception:
        triggered = "doc-url-btn.n_clicks" if url_clicks and not contents else ("doc-upload.contents" if contents else "")
    if not triggered:
        return html.Div(), html.Div(), no_update

    history = list(session_history or [])

    # --- URL parse path ---
    if "doc-url-btn" in triggered:
        clean_url = (url_value or "").strip()
        if not clean_url or not clean_url.lower().startswith(("http://", "https://")):
            return (
                dbc.Alert(
                    "Please enter a valid http:// or https:// URL before clicking Parse URL.",
                    color="warning",
                ),
                html.Div(),
                no_update,
            )
        try:
            conv = DocumentConverter(force_markitdown=True)
            result = conv.convert_url(clean_url)
        except Exception as exc:
            return dbc.Alert(f"URL parse error: {exc}", color="danger"), html.Div(), no_update
        if result.get("success"):
            history.insert(0, {
                "Document Name": clean_url,
                "Format": "URL / Web",
                "Pages": int(result.get("pages") or 1),
                "Parser Engine": str(result.get("engine") or "markitdown"),
                "Status": "PARSED_SUCCESS",
                "Extracted Tables": 0,
                "Character Count": len(result.get("text", "")),
                "Date Ingested": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
        return _render_result(result, clean_url), html.Div(), (history if result.get("success") else no_update)

    # --- File upload path ---
    if not contents or not filename:
        return html.Div(), html.Div(), no_update

    try:
        _content_type, content_string = contents.split(",", 1)
        decoded = base64.b64decode(content_string)
    except Exception as exc:
        return dbc.Alert(f"Could not decode uploaded file: {exc}", color="danger"), html.Div(), no_update

    max_mb = 50
    if len(decoded) > max_mb * 1024 * 1024:
        return (
            dbc.Alert(
                f"'{filename}' is {len(decoded) / 1048576:.1f} MB — exceeds {max_mb} MB limit.",
                color="warning",
            ),
            html.Div(),
            no_update,
        )

    ext = os.path.splitext(filename)[1].lower() or ".tmp"

    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(decoded)
        tmp_path = tmp.name

    try:
        backend_choice = pdf_backend or "auto"
        force_mid = backend_choice == "markitdown"
        conv = DocumentConverter(
            ocr_lang=ocr_lang or "ch",
            force_markitdown=force_mid,
            preferred_pdf_backend=backend_choice,
        )
        result = conv.convert_path(tmp_path)
        result["filename"] = filename  # restore original name
        if result.get("success"):
            history.insert(0, {
                "Document Name": filename,
                "Format": ext.lstrip(".").upper() or "FILE",
                "Pages": int(result.get("pages") or 1),
                "Parser Engine": str(result.get("engine") or "markitdown"),
                "Status": "PARSED_SUCCESS",
                "Extracted Tables": 0,
                "Character Count": len(result.get("text", "")),
                "Date Ingested": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            })
        return _render_result(result, filename), html.Div(), (history if result.get("success") else no_update)
    except Exception as exc:
        return dbc.Alert(f"Conversion error: {exc}", color="danger"), html.Div(), no_update
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


@callback(
    Output("pdf-audit-table", "rowData"),
    Input("pdf-session-history", "data"),
    prevent_initial_call=True,
)
def refresh_pdf_audit_table(session_history):
    """Combine live session conversions with processed sidecar documents on disk."""
    return list(session_history or []) + _load_recent_parsed_documents()


# ---------------------------------------------------------------------------
# Result renderer
# ---------------------------------------------------------------------------
def _render_result(result: dict, display_name: str):
    if not result.get("success"):
        return dbc.Alert(
            [html.B("Error: "), result.get("error", "Unknown error")],
            color="danger",
        )

    md_text: str = result.get("text", "")
    engine: str = str(result.get("engine", "unknown")).lower()
    pages: int = int(result.get("pages", 0) or 0)

    if engine == "docling":
        badge_txt, badge_clr = "⚡ Docling (IBM)", "success"
    elif engine == "paddleocr":
        badge_txt, badge_clr = "🧠 PaddleOCR", "success"
    else:
        badge_txt, badge_clr = "📝 MarkItDown", "info"

    engine_badge = dbc.Badge(badge_txt, color=badge_clr, className="me-2")
    page_badge = (
        dbc.Badge(f"{pages} pages", color="secondary", className="me-2")
        if pages else html.Span()
    )
    char_badge = dbc.Badge(f"{len(md_text):,} chars", color="secondary")

    # Inline download link via data URI
    import urllib.parse
    encoded = urllib.parse.quote(md_text)
    safe_name = os.path.splitext(display_name)[0] + ".md"
    download_href = f"data:text/markdown;charset=utf-8,{encoded}"

    return html.Div([
        dbc.Alert([
            html.H5([
                "✅ ", html.Code(display_name), " parsed successfully",
            ], className="alert-heading mb-2"),
            html.Div([engine_badge, page_badge, char_badge], className="mb-0"),
        ], color="success", className="mb-3"),

        # Toolbar: copy hint + download
        dbc.Row([
            dbc.Col(
                html.Small("Scroll to review output below ↓", className="text-muted"),
                width="auto",
            ),
            dbc.Col(
                html.A(
                    dbc.Button("⬇ Download .md", color="primary", size="sm", outline=True),
                    href=download_href,
                    download=safe_name,
                ),
                width="auto",
                className="ms-auto",
            ),
        ], className="align-items-center mb-2"),

        # Rendered preview
        dbc.Card(
            dbc.CardBody(
                dcc.Markdown(
                    md_text,
                    style={
                        "maxHeight": "600px",
                        "overflowY": "auto",
                        "fontSize": "0.85rem",
                        "lineHeight": "1.6",
                    },
                )
            ),
            className="bg-dark text-white border-secondary",
        ),

        # Raw text toggle
        html.Details([
            html.Summary("📋 Show raw Markdown", style={"cursor": "pointer", "color": "#aaa"}),
            dbc.Card(
                dbc.CardBody(
                    html.Pre(
                        md_text,
                        style={
                            "maxHeight": "400px",
                            "overflowY": "auto",
                            "fontSize": "0.78rem",
                            "whiteSpace": "pre-wrap",
                            "color": "#ccc",
                        },
                    )
                ),
                className="bg-dark border-secondary mt-2",
            ),
        ], className="mt-3"),
    ])
