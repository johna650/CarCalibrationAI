from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import plotly.express as px
import streamlit as st

from app.core.decoder import read_xdf_table_core
from app.core.files import list_files
from app.core.paths import APPROVED_BIN_FOLDERS, DEFINITION_ROOT
from app.core.xdf import search_xdf_items_core


st.set_page_config(
    page_title="Car Calibration AI",
    page_icon="🛠️",
    layout="wide",
)

st.title("Car Calibration AI")
st.caption("Read-only ME7 calibration workbench")

bin_files = []
for folder_name, folder_path in APPROVED_BIN_FOLDERS.items():
    for filename in list_files(folder_path, ".bin"):
        bin_files.append(f"{folder_name}/{filename}")

xdf_files = list_files(DEFINITION_ROOT, ".xdf")

with st.sidebar:
    st.header("Project files")

    selected_bin = st.selectbox(
        "BIN file",
        options=sorted(bin_files),
        index=0 if bin_files else None,
        placeholder="No BIN files found",
    )

    selected_xdf = st.selectbox(
        "XDF file",
        options=xdf_files,
        index=0 if xdf_files else None,
        placeholder="No XDF files found",
    )

    query = st.text_input("Map search", value="LDRXN")
    search_clicked = st.button("Search maps", use_container_width=True)

if not selected_bin or not selected_xdf:
    st.warning(
        "Place a BIN in calibrations/original or calibrations/working "
        "and an XDF in definitions."
    )
    st.stop()

if "matches" not in st.session_state:
    st.session_state.matches = []

if search_clicked or (
    query
    and not st.session_state.matches
):
    try:
        result = search_xdf_items_core(
            selected_xdf,
            query,
            item_type="all",
            maximum_results=100,
        )
        st.session_state.matches = result["results"]
    except Exception as exc:
        st.error(str(exc))
        st.stop()

matches = st.session_state.matches

if not matches:
    st.info("Search for a map, for example LDRXN.")
    st.stop()

labels = [
    f"{item['item_index']} — {item.get('title') or '(untitled)'}"
    for item in matches
]

selected_label = st.selectbox("Matching map", options=labels)
selected_index = labels.index(selected_label)
selected_item = matches[selected_index]

if selected_item.get("item_type") != "XDFTABLE":
    st.warning(
        "The first workbench version currently displays XDFTABLE items only."
    )
    st.json(selected_item)
    st.stop()

try:
    decoded = read_xdf_table_core(
        selected_xdf,
        selected_bin,
        selected_item["item_index"],
        item_type="all",
    )
except Exception as exc:
    st.error(f"Map decoding failed: {exc}")
    st.stop()

title = decoded.get("title") or "Untitled map"
st.subheader(title)

x_meta = decoded["x_axis"]["metadata"]
y_meta = decoded["y_axis"]["metadata"]
z_meta = decoded["z_axis"]["metadata"]

col1, col2, col3, col4 = st.columns(4)
col1.metric("Dimensions", f"{len(decoded['y_axis']['values'])} × {len(decoded['x_axis']['values'])}")
col2.metric("Z address", z_meta.get("address_hex") or "—")
col3.metric("Units", z_meta.get("units") or "—")
col4.metric("Element size", f"{z_meta.get('element_size_bits')} bit")

with st.expander("Map metadata"):
    st.json(
        {
            "BIN": decoded["bin_name"],
            "BIN SHA-256": decoded["bin_sha256"],
            "XDF": decoded["xdf_name"],
            "item_index": decoded["item_index"],
            "x_axis": x_meta,
            "y_axis": y_meta,
            "z_axis": z_meta,
            "dimension_consistency": decoded["dimension_consistency"],
        }
    )

x_values = decoded["x_axis"]["values"]
y_values = decoded["y_axis"]["values"]
z_matrix = decoded["z_matrix"]

tab_grid, tab_chart, tab_raw = st.tabs(
    ["Numeric grid", "Graph", "Raw decoded data"]
)

with tab_grid:
    if len(y_values) == 1:
        row_label = y_values[0]
        index_label = "" if row_label is None else str(row_label)
        dataframe = pd.DataFrame(
            [z_matrix[0]],
            index=[index_label],
            columns=x_values,
        )
    else:
        dataframe = pd.DataFrame(
            z_matrix,
            index=y_values,
            columns=x_values,
        )

    dataframe.index.name = y_meta.get("units") or "Y"
    dataframe.columns.name = x_meta.get("units") or "X"
    st.dataframe(dataframe, use_container_width=True)

with tab_chart:
    if len(y_values) == 1:
        chart_df = pd.DataFrame(
            {
                "X": x_values,
                "Value": z_matrix[0],
            }
        )
        figure = px.line(
            chart_df,
            x="X",
            y="Value",
            markers=True,
            title=title,
            labels={
                "X": x_meta.get("units") or "X",
                "Value": z_meta.get("units") or "Value",
            },
        )
        st.plotly_chart(figure, use_container_width=True)
    else:
        figure = px.imshow(
            z_matrix,
            x=x_values,
            y=y_values,
            aspect="auto",
            text_auto=True,
            labels={
                "x": x_meta.get("units") or "X",
                "y": y_meta.get("units") or "Y",
                "color": z_meta.get("units") or "Value",
            },
            title=title,
        )
        st.plotly_chart(figure, use_container_width=True)

with tab_raw:
    st.json(decoded)

st.success("Read-only mode: no BIN data can be modified by this interface.")
