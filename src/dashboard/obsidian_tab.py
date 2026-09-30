# -*- coding: utf-8 -*-
"""
Obsidian News Vault — read-only browser for an Obsidian-style markdown
vault.  Reads ``.md`` files from a configurable directory, indexes them
by frontmatter (YAML) tags and last-modified date, and lets the user
preview any note inside the dashboard.  No data is fabricated.
"""

import os
import re
import datetime as _dt
import logging
from pathlib import Path
from typing import List, Dict, Optional

import pandas as pd
import streamlit as st

logger = logging.getLogger(__name__)

DEFAULT_VAULT_DIRS = [
    r"U:\PythonN\obsidian",
    r"U:\PythonN\notes",
    os.path.expanduser(r"~\Documents\Obsidian"),
    os.path.expanduser(r"~\Obsidian"),
]

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_TAG_RE = re.compile(r"(?:^|\s)#([A-Za-z][A-Za-z0-9_\-/]+)")


def _is_safe_path(base_dir: str, target_path: str) -> bool:
    """Check if target_path is within base_dir."""
    try:
        base = Path(base_dir).resolve()
        target = Path(target_path).resolve()
        return base in target.parents or base == target
    except Exception:
        return False


def _resolve_vault_dir(user_input: str) -> Optional[str]:
    """Pick the first existing directory from the user's input or the
    default search list.  Returns ``None`` if nothing is found."""
    candidates: List[str] = []
    if user_input:
        # Sanitize and validate the user-provided directory
        safe_path = Path(user_input).resolve()
        if safe_path.is_dir():
            candidates.append(str(safe_path))
            
    candidates.extend(DEFAULT_VAULT_DIRS)
    for c in candidates:
        try:
            if c and os.path.isdir(c):
                return c
        except Exception:
            continue
    return None


def _parse_frontmatter(text: str) -> Dict[str, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return {}
    raw = m.group(1)
    out: Dict[str, str] = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        out[k.strip().lower()] = v.strip().strip('"').strip("'")
    return out


def _scan_vault(vault_dir: str) -> pd.DataFrame:
    rows: List[Dict] = []
    for root, _dirs, files in os.walk(vault_dir):
        for fn in files:
            if not fn.lower().endswith(".md"):
                continue
            full = os.path.join(root, fn)
            try:
                stat = os.stat(full)
                mtime = _dt.datetime.fromtimestamp(stat.st_mtime)
            except OSError:
                continue
            try:
                with open(full, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
            except OSError:
                continue
            fm = _parse_frontmatter(content)
            tags_in_body = _TAG_RE.findall(content[:2000])
            tags = []
            if "tags" in fm:
                tags = [t.strip() for t in re.split(r"[,;\s]+", fm["tags"]) if t.strip()]
            tags = sorted(set(tags + tags_in_body))
            rows.append({
                "path": full,
                "name": fn[:-3],
                "title": fm.get("title", fn[:-3]),
                "tags": ", ".join(tags) if tags else "",
                "modified": mtime,
                "size_kb": round(stat.st_size / 1024, 1),
            })
    if not rows:
        return pd.DataFrame(columns=["path", "name", "title", "tags", "modified", "size_kb"])
    df = pd.DataFrame(rows).sort_values("modified", ascending=False).reset_index(drop=True)
    return df


def render_obsidian_tab():
    st.markdown("### 📓 Obsidian News Vault")
    st.caption(
        "Read-only browser for an Obsidian-style markdown vault.  Notes "
        "are scanned on the fly — no data is generated or stored by this tab."
    )

    col_dir, col_refresh = st.columns([4, 1])
    with col_dir:
        user_dir = st.text_input(
            "Vault directory",
            value=st.session_state.get("obsidian_dir", ""),
            placeholder=r"e.g. U:\PythonN\obsidian",
            key="obsidian_dir_input",
        )
    with col_refresh:
        st.write("")
        st.write("")
        refresh = st.button("🔄 Rescan", key="obsidian_rescan")

    vault_dir = _resolve_vault_dir(user_dir)
    if vault_dir is None:
        st.warning(
            "No Obsidian vault found.  Set the directory above to a folder "
            "containing `.md` files.  Default search paths: "
            f"{', '.join(DEFAULT_VAULT_DIRS)}"
        )
        return

    st.success(f"📂 Vault: `{vault_dir}`")

    if "obsidian_index" not in st.session_state or refresh:
        with st.spinner("Scanning vault..."):
            st.session_state["obsidian_index"] = _scan_vault(vault_dir)
            st.session_state["obsidian_vault_path"] = vault_dir

    if st.session_state.get("obsidian_vault_path") != vault_dir:
        with st.spinner("Scanning vault..."):
            st.session_state["obsidian_index"] = _scan_vault(vault_dir)
            st.session_state["obsidian_vault_path"] = vault_dir

    df = st.session_state.get("obsidian_index", pd.DataFrame())
    if df is None or df.empty:
        st.warning(f"No `.md` files found under `{vault_dir}`.")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Notes", len(df))
    c2.metric("Tags", df["tags"].fillna("").str.split(", ").explode().replace("", pd.NA).dropna().nunique())
    last_mod = df["modified"].max()
    c3.metric("Last modified", last_mod.strftime("%Y-%m-%d %H:%M") if pd.notna(last_mod) else "—")

    all_tags = sorted(
        {t.strip() for s in df["tags"].dropna() for t in s.split(",") if t.strip()}
    )
    filter_col1, filter_col2 = st.columns([1, 2])
    with filter_col1:
        tag_choice = st.selectbox("Filter by tag", ["(all)"] + all_tags, key="obsidian_tag")
    with filter_col2:
        name_query = st.text_input("Search title/name", key="obsidian_q")

    view = df.copy()
    if tag_choice and tag_choice != "(all)":
        view = view[view["tags"].fillna("").str.contains(tag_choice, case=False, na=False)]
    if name_query:
        view = view[
            view["title"].str.contains(name_query, case=False, na=False)
            | view["name"].str.contains(name_query, case=False, na=False)
        ]

    if view.empty:
        st.info("No notes match the current filter.")
        return

    st.dataframe(
        view[["title", "tags", "modified", "size_kb"]].assign(
            modified=lambda d: d["modified"].dt.strftime("%Y-%m-%d %H:%M")
        ),
        width="stretch",
    )

    note_titles = (view["title"] + "  —  " + view["path"]).tolist()
    choice = st.selectbox("Open note", note_titles, key="obsidian_open")
    if choice:
        raw_path = choice.split("  —  ", 1)[1]
        # Validate path
        if not _is_safe_path(vault_dir, raw_path):
            st.error(f"Access denied: {raw_path} is outside the vault directory.")
            return

        try:
            with open(raw_path, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            st.divider()
            st.markdown(f"#### 📄 {os.path.basename(raw_path)}")
            st.caption(f"`{raw_path}`")
            st.markdown(content)
        except OSError as exc:
            st.error(f"Could not read {raw_path}: {exc}")
