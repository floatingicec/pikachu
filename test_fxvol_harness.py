import streamlit as st
from src.dashboard.fxvol_tab import render_fxvol_tab

st.set_page_config(layout="wide")
render_fxvol_tab()
