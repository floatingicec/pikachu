# -*- coding: utf-8 -*-
"""
DBapp - MariaDB/SQL Database Dashboard
Allows viewing and editing MariaDB databases with dropdown selection

Usage:
    streamlit run DBapp.py
"""

import streamlit as st
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text, inspect
import sys
import os

# Set page config
st.set_page_config(
    page_title="DBapp - Database Viewer/Editor",
    page_icon="🗄️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ============================================================================
# Database Connection Setup
# ============================================================================

# Import connection strings from cfg_base
sys.path.append('U:/pythonN')
os.chdir('U:/pythonN')

from cfg_base import sql_string, sql_maria, sql_fast

# Available databases
DATABASES = ['daily_data', 'minute_data']


@st.cache_resource
def get_engine(db_name, conn_type='maria'):
    """Create and return database engine."""
    if conn_type == 'maria':
        conn_str = f"{sql_maria}{db_name}"
    elif conn_type == 'string':
        conn_str = f"{sql_string}{db_name}"
    else:
        conn_str = f"{sql_fast}{db_name}"
    
    return create_engine(conn_str, echo=False)


@st.cache_data(ttl=60)
def get_databases():
    """Get list of all databases on the server."""
    try:
        engine = get_engine('', 'maria')
        with engine.connect() as conn:
            result = conn.execute(text("SHOW DATABASES"))
            dbs = [row[0] for row in result]
        engine.dispose()
        # Filter out system databases
        return [db for db in dbs if db not in ['information_schema', 'mysql', 'performance_schema', 'sys']]
    except Exception as e:
        st.error(f"Error connecting to database: {e}")
        return DATABASES


@st.cache_data(ttl=60)
def get_tables(db_name):
    """Get list of tables in the selected database."""
    try:
        engine = get_engine(db_name)
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        # Filter out backup tables (ending with _1)
        tables = [t for t in tables if not t.endswith('_1')]
        engine.dispose()
        return tables
    except Exception as e:
        st.error(f"Error getting tables: {e}")
        return []


@st.cache_data(ttl=60)
def get_table_data(db_name, table_name, limit=1000, offset=0):
    """Get data from a specific table."""
    try:
        engine = get_engine(db_name)
        query = f"SELECT * FROM `{table_name}` LIMIT {limit} OFFSET {offset}"
        df = pd.read_sql(query, engine)
        engine.dispose()
        return df
    except Exception as e:
        st.error(f"Error loading table data: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=60)
def get_table_info(db_name, table_name):
    """Get table column information."""
    try:
        engine = get_engine(db_name)
        query = f"SHOW COLUMNS FROM `{table_name}`"
        df = pd.read_sql(query, engine)
        engine.dispose()
        return df
    except Exception as e:
        st.error(f"Error getting table info: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=60)
def get_table_row_count(db_name, table_name):
    """Get total row count for a table."""
    try:
        engine = get_engine(db_name)
        query = f"SELECT COUNT(*) as cnt FROM `{table_name}`"
        result = pd.read_sql(query, engine)
        engine.dispose()
        return result['cnt'].iloc[0] if not result.empty else 0
    except Exception as e:
        return 0


def update_table_data(db_name, table_name, df, original_df):
    """Update data in the table based on changes."""
    try:
        engine = get_engine(db_name)
        
        # Find changed rows
        changed_rows = []
        for idx in df.index:
            if idx in original_df.index:
                # Check if any column value changed
                for col in df.columns:
                    if df.loc[idx, col] != original_df.loc[idx, col]:
                        changed_rows.append({
                            'index': idx,
                            'new_data': df.loc[idx].to_dict(),
                            'original_data': original_df.loc[idx].to_dict()
                        })
                        break
        
        if not changed_rows:
            return 0, "No changes detected"
        
        # Get primary key column (usually 'datetime' or 'date')
        columns = df.columns.tolist()
        pk_col = 'datetime' if 'datetime' in columns else ('date' if 'date' in columns else None)
        
        if pk_col is None:
            return 0, "Cannot identify primary key column for updates"
        
        updated_count = 0
        with engine.connect() as conn:
            for row in changed_rows:
                pk_value = row['original_data'].get(pk_col)
                if pk_value is None:
                    continue
                
                # Build UPDATE statement
                set_clause = ", ".join([f"`{col}` = :{col}" for col in df.columns if col != pk_col])
                update_sql = text(f"UPDATE `{table_name}` SET {set_clause} WHERE `{pk_col}` = :pk_value")
                
                params = {col: row['new_data'][col] for col in df.columns if col != pk_col}
                params['pk_value'] = pk_value
                
                conn.execute(update_sql, params)
                updated_count += 1
            
            conn.commit()
        
        engine.dispose()
        return updated_count, "Success"
        
    except Exception as e:
        return 0, str(e)


def delete_rows(db_name, table_name, pk_values, pk_column):
    """Delete rows from table."""
    try:
        engine = get_engine(db_name)
        with engine.connect() as conn:
            for pk_val in pk_values:
                delete_sql = text(f"DELETE FROM `{table_name}` WHERE `{pk_column}` = :pk_val")
                conn.execute(delete_sql, {'pk_val': pk_val})
            conn.commit()
        engine.dispose()
        return len(pk_values), "Success"
    except Exception as e:
        return 0, str(e)


# ============================================================================
# Session State Initialization
# ============================================================================
if 'initialized' not in st.session_state:
    st.session_state.selected_db = 'daily_data'
    st.session_state.selected_table = None
    st.session_state.current_page = 1
    st.session_state.df_original = pd.DataFrame()
    st.session_state.initialized = True


# ============================================================================
# Sidebar - Database & Table Selection
# ============================================================================
st.sidebar.title("🗄️ DBapp")
st.sidebar.markdown("### Database Viewer/Editor")

# Database selector
st.sidebar.markdown("---")
st.sidebar.subheader("📂 Select Database")

available_dbs = get_databases()
selected_db = st.sidebar.selectbox(
    "Database",
    available_dbs,
    index=available_dbs.index(st.session_state.selected_db) 
          if st.session_state.selected_db in available_dbs else 0,
    key="db_selector"
)

st.session_state.selected_db = selected_db

# Table selector
st.sidebar.markdown("---")
st.sidebar.subheader("📋 Select Table")

tables = get_tables(selected_db)
if tables:
    selected_table = st.sidebar.selectbox(
        "Table",
        tables,
        index=0,
        key="table_selector"
    )
    st.session_state.selected_table = selected_table
else:
    st.sidebar.warning("No tables found")
    selected_table = None

# Refresh button
st.sidebar.markdown("---")
if st.sidebar.button("🔄 Refresh Data", type="primary"):
    st.cache_data.clear()
    st.rerun()

# ============================================================================
# Main Area - Data Display
# ============================================================================

if selected_table:
    st.title(f"🗄️ {selected_db} / {selected_table}")
    
    # Get table info and row count
    row_count = get_table_row_count(selected_db, selected_table)
    table_info = get_table_info(selected_db, selected_table)
    
    # Display metrics
    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Total Rows", f"{row_count:,}")
    with col2:
        st.metric("Columns", len(table_info) if not table_info.empty else 0)
    with col3:
        if not table_info.empty:
            first_col_type = table_info.iloc[0]['Type'] if 'Type' in table_info.columns else 'N/A'
            st.metric("Primary Key Type", first_col_type)
    
    # Pagination settings
    st.sidebar.markdown("---")
    st.sidebar.subheader("⚙️ Display Settings")
    
    rows_per_page = st.sidebar.select_slider(
        "Rows per page",
        options=[10, 25, 50, 100, 250, 500],
        value=100
    )
    
    total_pages = max(1, (row_count - 1) // rows_per_page + 1)
    current_page = st.sidebar.number_input(
        "Page",
        min_value=1,
        max_value=total_pages,
        value=st.session_state.current_page
    )
    st.session_state.current_page = current_page
    
    offset = (current_page - 1) * rows_per_page
    
    # Load data
    with st.spinner(f"Loading {selected_table}..."):
        df = get_table_data(selected_db, selected_table, limit=rows_per_page, offset=offset)
    
    if not df.empty:
        # Store original for comparison
        if st.session_state.df_original.empty:
            st.session_state.df_original = df.copy()
        
        # Data editor
        st.markdown("### 📝 Data Editor")
        st.markdown("*Edit cells directly in the table below. Changes will be saved when you click 'Save Changes'*")
        
        # Enable editing
        edited_df = st.data_editor(
            df,
            use_container_width=True,
            height=400,
            num_rows="dynamic",  # Allow adding/deleting rows
            key="data_editor"
        )
        
        # Action buttons
        col_save, col_clear = st.columns(2)
        
        with col_save:
            if st.button("💾 Save Changes", type="primary"):
                with st.spinner("Saving changes..."):
                    # Check if rows were added (new rows have different index)
                    added_rows = edited_df[~edited_df.index.isin(df.index)]
                    
                    if not added_rows.empty:
                        st.info(f"New rows detected: {len(added_rows)} rows. Adding new rows is not yet supported in this version.")
                    
                    # Update existing rows
                    count, msg = update_table_data(selected_db, selected_table, edited_df, df)
                    
                    if count > 0:
                        st.success(f"✓ Updated {count} rows successfully!")
                        st.session_state.df_original = edited_df.copy()
                    else:
                        if msg != "No changes detected":
                            st.error(f"Error: {msg}")
                        else:
                            st.info("No changes to save")
        
        with col_clear:
            if st.button("↩️ Reset Changes"):
                st.session_state.df_original = df.copy()
                st.rerun()
        
        # Delete rows section
        st.markdown("---")
        st.markdown("### 🗑️ Delete Rows")
        
        # Get primary key column
        pk_column = 'datetime' if 'datetime' in df.columns else ('date' if 'date' in df.columns else df.columns[0])
        
        # Multi-select for deletion
        pk_options = df[pk_column].astype(str).tolist() if pk_column in df.columns else []
        
        if pk_options:
            rows_to_delete = st.multiselect(
                "Select rows to delete (by primary key)",
                pk_options,
                key="delete_selector"
            )
            
            if st.button("🗑️ Delete Selected Rows", type="secondary"):
                if rows_to_delete:
                    with st.spinner("Deleting rows..."):
                        count, msg = delete_rows(selected_db, selected_table, rows_to_delete, pk_column)
                        if count > 0:
                            st.success(f"✓ Deleted {count} rows successfully!")
                            st.rerun()
                        else:
                            st.error(f"Error: {msg}")
                else:
                    st.warning("Please select rows to delete")
        
        # Show table info
        st.markdown("---")
        with st.expander("ℹ️ Table Structure"):
            if not table_info.empty:
                st.dataframe(table_info, use_container_width=True)
        
        # Raw data view
        st.markdown("---")
        with st.expander("📄 Raw Data (JSON)"):
            st.json(df.to_dict(orient='records')[:10])  # Show first 10 records
    
    else:
        st.warning("No data found in this table")

else:
    st.title("🗄️ DBapp - Database Viewer")
    st.markdown("""
    ## Welcome to DBapp
    
    Select a database and table from the sidebar to view and edit data.
    
    ### Features:
    - 📂 **Browse Databases**: Select from available MariaDB databases
    - 📋 **View Tables**: See all tables in the selected database
    - 📝 **Edit Data**: Modify cells directly and save changes
    - 🔍 **Pagination**: Navigate through large datasets
    - 🗑️ **Delete Rows**: Remove unwanted records
    """)
    
    # Show available databases
    st.markdown("### Available Databases")
    dbs = get_databases()
    for db in dbs:
        st.code(db)
