import os
import streamlit as st
from pathlib import Path

from src.dashboard.engines.pdf_to_markdown_engine import DocumentConverter, SUPPORTED_EXTENSIONS, UPLOAD_EXTENSIONS

_TMP_DIR = Path("/tmp/opencode") / "markitdown_uploads"

def _output_dir() -> Path:
    from src.core.config import PROJECT_ROOT
    d = PROJECT_ROOT / "markdown"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _default_dir() -> str:
    from src.core.config import PDF_CONVERT_DIR
    if PDF_CONVERT_DIR and Path(PDF_CONVERT_DIR).exists():
        return PDF_CONVERT_DIR
    env = os.getenv("PDF_CONVERT_DIR", "")
    if env and Path(env).exists():
        return env
    for candidate in ["U:/nicetohave", "U:\\nicetohave", "/mnt/u/nicetohave"]:
        if Path(candidate).exists():
            return candidate
    from src.core.config import DATA_DIR
    return str(DATA_DIR)


def render_pdf_to_md_tab():
    st.title("Document → Markdown Converter")
    st.caption(
        "Convert documents to clean, LLM-ready Markdown using **IBM Docling / MarkItDown**. "
        "Supports PDF (financial reports & tables), Word, Excel, PowerPoint, HTML, CSV, and more."
    )

    engine = DocumentConverter()
    input_mode = st.radio("Input", ["Upload File", "Browse Local Path", "URL"], horizontal=True, key="md_input_mode")

    if input_mode == "Upload File":
        uploaded = st.file_uploader(
            "Choose files (single or multiple)",
            type=UPLOAD_EXTENSIONS,
            accept_multiple_files=True,
            key="md_uploader",
        )
        if uploaded:
            st.info(f"{len(uploaded)} file(s) selected")
            if st.button("Convert All to Markdown", key="md_convert_btn", type="primary"):
                _convert_multi(engine, [(u, u.name) for u in uploaded], is_stream=True)

    elif input_mode == "Browse Local Path":
        default_dir = _default_dir()
        browse_paths = st.session_state.get("md_browse_paths")
        browse_names = st.session_state.get("md_browse_names")

        browse_col, path_col = st.columns([1, 4])
        with browse_col:
            browsed = st.file_uploader(
                "Browse",
                type=UPLOAD_EXTENSIONS,
                accept_multiple_files=True,
                key="md_browse_picker",
                label_visibility="collapsed",
            )
            if browsed:
                upload_sig = frozenset(u.name for u in browsed)
                if upload_sig != st.session_state.get("md_browse_sig"):
                    _TMP_DIR.mkdir(parents=True, exist_ok=True)
                    paths = []
                    names = []
                    for u in browsed:
                        tmp_path = _TMP_DIR / u.name
                        tmp_path.write_bytes(u.read())
                        paths.append(str(tmp_path))
                        names.append(u.name)
                    st.session_state["md_browse_paths"] = paths
                    st.session_state["md_browse_names"] = names
                    st.session_state["md_browse_sig"] = upload_sig
                    st.rerun()

        with path_col:
            if browse_paths and browse_names:
                st.caption(f"{len(browse_names)} file(s) uploaded via Browse")
                file_path = st.text_input(
                    "File or directory path",
                    value=str(Path(browse_paths[0]).parent),
                    key="md_path",
                    help="Enter a path manually, or click Browse to pick files.",
                )
                selected = st.multiselect(
                    "Select files",
                    options=browse_names,
                    default=list(browse_names),
                    key="md_uploaded_selector",
                )
                if selected:
                    st.write(f"{len(selected)} of {len(browse_names)} files selected")
                    if st.button("Convert Selected to Markdown", key="md_convert_uploaded", type="primary"):
                        name_to_path = dict(zip(browse_names, browse_paths))
                        items = [(Path(name_to_path[n]), n) for n in selected]
                        _convert_multi(engine, items)
            else:
                file_path = st.text_input(
                    "File or directory path",
                    value=default_dir,
                    key="md_path",
                    help="Enter a path manually, or click Browse to pick files.",
                )

            if file_path and Path(file_path).exists():
                p = Path(file_path)
                if p.is_dir():
                    supported_files = []
                    for ext in SUPPORTED_EXTENSIONS:
                        supported_files.extend(sorted(p.glob(f"*{ext}")))
                        supported_files.extend(sorted(p.glob(f"*{ext.upper()}")))
                    seen = set()
                    unique = []
                    for f in sorted(supported_files, key=lambda x: x.name.lower()):
                        if f.name not in seen:
                            seen.add(f.name)
                            unique.append(f)
                    if unique:
                        selected = st.multiselect(
                            "Select files",
                            options=[f.name for f in unique],
                            default=[unique[0].name],
                            key="md_file_selector",
                        )
                        if selected:
                            st.write(f"{len(selected)} of {len(unique)} files selected")
                            if st.button("Convert Selected to Markdown", key="md_convert_sel", type="primary"):
                                items = [(p / s, s) for s in selected]
                                _convert_multi(engine, items)
                    else:
                        exts = ", ".join(SUPPORTED_EXTENSIONS.keys())
                        st.info(f"No supported files found. Supported: {exts}")
                else:
                    ext = p.suffix.lower()
                    if ext in SUPPORTED_EXTENSIONS:
                        label = SUPPORTED_EXTENSIONS[ext]
                        st.write(f"Type: **{label}**  |  Size: {p.stat().st_size / 1024:.1f} KB")
                        if st.button("Convert to Markdown", key="md_convert_file", type="primary"):
                            _convert_multi(engine, [(p, p.name)])
                    else:
                        st.warning(f"Unsupported file type `{ext}`. Supported: {', '.join(SUPPORTED_EXTENSIONS.keys())}")
            elif file_path:
                st.info("Path does not exist.")

    else:
        url = st.text_input(
            "URL",
            placeholder="https://example.com/page  or  https://youtube.com/watch?v=...",
            key="md_url",
        )
        if url:
            if st.button("Fetch & Convert", key="md_url_btn", type="primary"):
                with st.spinner("Fetching URL..."):
                    res = engine.convert_url(url)
                if res['success']:
                    _show_result(res, url)
                else:
                    st.error(f"Conversion failed: {res['error']}")


def _convert_multi(engine: MarkItDownEngine, items: list, is_stream: bool = False):
    """Convert multiple files and show results one by one."""
    n = len(items)
    progress = st.progress(0, text="Preparing...")
    results = []
    for i, (source, name) in enumerate(items):
        progress.progress((i) / n, text=f"Converting {name} ({i+1}/{n})...")
        if is_stream:
            res = engine.convert_stream(source, name)
        else:
            res = engine.convert_path(str(source))
        results.append((res, name))

    progress.progress(1.0, text=f"Done — {sum(1 for r, _ in results if r['success'])}/{n} succeeded")
    progress.empty()

    ok_results = [(r, n) for r, n in results if r['success']]
    fail_results = [(r, n) for r, n in results if not r['success']]

    if fail_results:
        with st.expander(f"Failures ({len(fail_results)})", expanded=False):
            for r, name in fail_results:
                st.error(f"**{name}**: {r['error']}")

    if ok_results:
        st.success(f"Converted {len(ok_results)}/{n} files")
        for r, name in ok_results:
            with st.container(border=True):
                _show_result(r, name)


def _show_result(res: dict, filename: str):
    text = res['text']
    lines = text.count("\n") + 1
    chars = len(text)

    stem = Path(filename).stem if res.get('ext') != '.url' else "page"
    output_name = stem + ".md"

    out_dir = _output_dir()
    out_path = out_dir / output_name
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(text)

    st.markdown(f"**{filename}**  —  {chars:,} chars, {lines:,} lines")
    st.caption(f"Saved to `{out_path}`")

    with st.expander("Preview", expanded=False):
        st.text(text[:2000] + ("\n..." if len(text) > 2000 else ""))

    dl_key = "md_dl_" + filename.replace("/", "_").replace("\\", "_").replace(".", "_").replace(":", "_")
    st.download_button(
        label="Download .md",
        data=text,
        file_name=output_name,
        mime="text/markdown",
        key=dl_key,
    )
