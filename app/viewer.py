from __future__ import annotations

import sys
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app.core.comparison import compare_xdf_table_core
from app.core.decoder import read_xdf_table_core
from app.core.files import list_files
from app.core.paths import APPROVED_BIN_FOLDERS, DEFINITION_ROOT
from app.core.report import build_multi_map_report_core
from app.core.xdf import search_xdf_items_core


st.set_page_config(
    page_title="Car Calibration AI",
    page_icon="🛠️",
    layout="wide",
)

st.title("Car Calibration AI")
st.caption("Read-only ME7 calibration workbench")


def available_bin_files() -> list[str]:
    results: list[str] = []

    for folder_name, folder_path in APPROVED_BIN_FOLDERS.items():
        for filename in list_files(folder_path, ".bin"):
            results.append(f"{folder_name}/{filename}")

    return sorted(results)


def matrix_dataframe(
    matrix: list[list[float]],
    x_values: list,
    y_values: list,
    x_units: str | None,
    y_units: str | None,
) -> pd.DataFrame:
    if len(y_values) == 1:
        row_label = "" if y_values[0] is None else str(y_values[0])
        dataframe = pd.DataFrame(
            [matrix[0]],
            index=[row_label],
            columns=x_values,
        )
    else:
        dataframe = pd.DataFrame(
            matrix,
            index=y_values,
            columns=x_values,
        )

    dataframe.index.name = y_units or "Y"
    dataframe.columns.name = x_units or "X"
    return dataframe


bin_files = available_bin_files()
xdf_files = list_files(DEFINITION_ROOT, ".xdf")

with st.sidebar:
    st.header("Project files")

    mode = st.radio(
        "Mode",
        options=["Single BIN", "Compare BINs", "Multi-map report"],
        horizontal=False,
    )

    selected_bin = st.selectbox(
        "BIN file" if mode == "Single BIN" else "Reference BIN",
        options=bin_files,
        index=0 if bin_files else None,
        placeholder="No BIN files found",
    )

    comparison_bin = None

    if mode in {"Compare BINs", "Multi-map report"}:
        default_comparison_index = 1 if len(bin_files) > 1 else 0
        comparison_bin = st.selectbox(
            "Comparison BIN" if mode == "Compare BINs" else "Report comparison BIN",
            options=bin_files,
            index=default_comparison_index if bin_files else None,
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

    report_limit = 500
    report_scan_all = True
    report_indices_text = ""

    if mode == "Multi-map report":
        st.divider()
        st.subheader("Report scope")
        report_scan_all = st.checkbox(
            "Scan XDF tables automatically",
            value=True,
        )
        report_limit = st.number_input(
            "Maximum maps",
            min_value=1,
            max_value=5000,
            value=500,
            step=50,
        )
        if not report_scan_all:
            report_indices_text = st.text_area(
                "Item indices",
                placeholder="Example: 4293, 3936",
            )

if not selected_bin or not selected_xdf:
    st.warning(
        "Place BIN files in calibrations/original or calibrations/working "
        "and an XDF in definitions."
    )
    st.stop()

if mode != "Multi-map report":
    search_context = (selected_xdf, query)

    if st.session_state.get("search_context") != search_context:
        st.session_state.search_context = search_context
        st.session_state.matches = []

    if search_clicked or (query and not st.session_state.get("matches")):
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

    matches = st.session_state.get("matches", [])

    if not matches:
        st.info("Search for a map, for example LDRXN.")
        st.stop()

    labels = [
        f"{item['item_index']} — {item.get('title') or '(untitled)'}"
        for item in matches
    ]

    selected_label = st.selectbox("Matching map", options=labels)
    selected_item = matches[labels.index(selected_label)]

    if selected_item.get("item_type") != "XDFTABLE":
        st.warning(
            "The current workbench displays XDFTABLE items only."
        )
        st.json(selected_item)
        st.stop()

    item_index = selected_item["item_index"]

    if mode == "Single BIN":
        try:
            decoded = read_xdf_table_core(
                selected_xdf,
                selected_bin,
                item_index,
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
        col1.metric(
            "Dimensions",
            f"{len(decoded['y_axis']['values'])} × "
            f"{len(decoded['x_axis']['values'])}",
        )
        col2.metric("Z address", z_meta.get("address_hex") or "—")
        col3.metric("Units", z_meta.get("units") or "—")
        col4.metric(
            "Element size",
            f"{z_meta.get('element_size_bits')} bit",
        )

        x_values = decoded["x_axis"]["values"]
        y_values = decoded["y_axis"]["values"]
        z_matrix = decoded["z_matrix"]

        tab_grid, tab_chart, tab_raw = st.tabs(
            ["Numeric grid", "Graph", "Raw decoded data"]
        )

        with tab_grid:
            st.dataframe(
                matrix_dataframe(
                    z_matrix,
                    x_values,
                    y_values,
                    x_meta.get("units"),
                    y_meta.get("units"),
                ),
                use_container_width=True,
            )

        with tab_chart:
            if len(y_values) == 1:
                chart_df = pd.DataFrame(
                    {"X": x_values, "Value": z_matrix[0]}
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

    else:
        if not comparison_bin:
            st.warning("Select a comparison BIN.")
            st.stop()

        if comparison_bin == selected_bin:
            st.info(
                "The same BIN is selected on both sides. "
                "The map comparison should show no changes."
            )

        try:
            comparison = compare_xdf_table_core(
                xdf_name=selected_xdf,
                reference_bin=selected_bin,
                comparison_bin=comparison_bin,
                item_index=item_index,
                item_type="all",
            )
        except Exception as exc:
            st.error(f"Map comparison failed: {exc}")
            st.stop()

        title = comparison.get("title") or "Untitled map"
        st.subheader(title)

        summary = comparison["summary"]
        x_values = comparison["x_axis"]["values"]
        y_values = comparison["y_axis"]["values"]
        x_meta = comparison["x_axis"]["metadata"]
        y_meta = comparison["y_axis"]["metadata"]
        z_meta = comparison["z_metadata"]

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Changed cells", summary["changed_cells"])
        col2.metric(
            "Changed portion",
            f"{summary['changed_percentage']:.2f}%",
        )
        col3.metric(
            "Maximum absolute change",
            f"{summary['maximum_absolute_change']:.6g}",
        )
        col4.metric(
            "Map identical",
            "Yes" if summary["files_identical_for_this_map"] else "No",
        )

        tab_summary, tab_reference, tab_comparison, tab_difference, tab_graph, tab_changed, tab_raw = st.tabs(
            [
                "Summary",
                "Reference",
                "Comparison",
                "Absolute difference",
                "Graph",
                "Changed cells",
                "Raw comparison",
            ]
        )

        with tab_summary:
            st.write(f"**Reference:** `{comparison['reference_bin']}`")
            st.write(f"**Comparison:** `{comparison['comparison_bin']}`")
            st.write(
                f"**Axes match:** X={comparison['axes_match']['x']}, "
                f"Y={comparison['axes_match']['y']}"
            )
            st.json(summary)

        with tab_reference:
            st.dataframe(
                matrix_dataframe(
                    comparison["reference_matrix"],
                    x_values,
                    y_values,
                    x_meta.get("units"),
                    y_meta.get("units"),
                ),
                use_container_width=True,
            )

        with tab_comparison:
            st.dataframe(
                matrix_dataframe(
                    comparison["comparison_matrix"],
                    x_values,
                    y_values,
                    x_meta.get("units"),
                    y_meta.get("units"),
                ),
                use_container_width=True,
            )

        with tab_difference:
            difference_df = matrix_dataframe(
                comparison["absolute_difference_matrix"],
                x_values,
                y_values,
                x_meta.get("units"),
                y_meta.get("units"),
            )

            st.dataframe(
                difference_df.style.background_gradient(
                    cmap="RdBu",
                    axis=None,
                ),
                use_container_width=True,
            )

            if len(y_values) > 1:
                difference_figure = px.imshow(
                    comparison["absolute_difference_matrix"],
                    x=x_values,
                    y=y_values,
                    aspect="auto",
                    text_auto=True,
                    color_continuous_scale="RdBu",
                    color_continuous_midpoint=0,
                    labels={
                        "x": x_meta.get("units") or "X",
                        "y": y_meta.get("units") or "Y",
                        "color": f"Δ {z_meta.get('units') or 'value'}",
                    },
                    title="Absolute difference: comparison − reference",
                )
                st.plotly_chart(
                    difference_figure,
                    use_container_width=True,
                )

        with tab_graph:
            if len(y_values) == 1:
                figure = go.Figure()

                figure.add_trace(
                    go.Scatter(
                        x=x_values,
                        y=comparison["reference_matrix"][0],
                        mode="lines+markers",
                        name="Reference",
                    )
                )
                figure.add_trace(
                    go.Scatter(
                        x=x_values,
                        y=comparison["comparison_matrix"][0],
                        mode="lines+markers",
                        name="Comparison",
                    )
                )

                figure.update_layout(
                    title=title,
                    xaxis_title=x_meta.get("units") or "X",
                    yaxis_title=z_meta.get("units") or "Value",
                )

                st.plotly_chart(figure, use_container_width=True)
            else:
                graph_mode = st.radio(
                    "2D comparison view",
                    options=[
                        "Side-by-side heatmaps",
                        "Difference heatmap",
                    ],
                    horizontal=True,
                )

                if graph_mode == "Side-by-side heatmaps":
                    left, right = st.columns(2)

                    with left:
                        reference_figure = px.imshow(
                            comparison["reference_matrix"],
                            x=x_values,
                            y=y_values,
                            aspect="auto",
                            text_auto=True,
                            title="Reference",
                        )
                        st.plotly_chart(
                            reference_figure,
                            use_container_width=True,
                        )

                    with right:
                        comparison_figure = px.imshow(
                            comparison["comparison_matrix"],
                            x=x_values,
                            y=y_values,
                            aspect="auto",
                            text_auto=True,
                            title="Comparison",
                        )
                        st.plotly_chart(
                            comparison_figure,
                            use_container_width=True,
                        )
                else:
                    figure = px.imshow(
                        comparison["absolute_difference_matrix"],
                        x=x_values,
                        y=y_values,
                        aspect="auto",
                        text_auto=True,
                        color_continuous_scale="RdBu",
                        color_continuous_midpoint=0,
                        title="Absolute difference",
                    )
                    st.plotly_chart(figure, use_container_width=True)

        with tab_changed:
            changed_cells = comparison["changed_cells"]

            if not changed_cells:
                st.success("No changed cells were found in this map.")
            else:
                changed_df = pd.DataFrame(changed_cells)
                st.dataframe(changed_df, use_container_width=True)

                csv_data = changed_df.to_csv(index=False).encode("utf-8")
                st.download_button(
                    "Download changed cells as CSV",
                    data=csv_data,
                    file_name=f"map_changes_{item_index}.csv",
                    mime="text/csv",
                )

        with tab_raw:
            st.json(comparison)

else:
    if not comparison_bin:
        st.warning("Select a comparison BIN.")
        st.stop()

    st.subheader("Multi-map calibration change report")
    st.write(f"**Reference:** `{selected_bin}`")
    st.write(f"**Comparison:** `{comparison_bin}`")

    parsed_indices = None
    if not report_scan_all:
        try:
            parsed_indices = [
                int(part.strip())
                for part in report_indices_text.split(",")
                if part.strip()
            ]
        except ValueError:
            st.error("Item indices must be comma-separated integers.")
            st.stop()

        if not parsed_indices:
            st.warning("Enter at least one item index.")
            st.stop()

    if st.button("Build report", type="primary", use_container_width=True):
        try:
            with st.spinner("Comparing calibration maps..."):
                st.session_state.multi_map_report = build_multi_map_report_core(
                    xdf_name=selected_xdf,
                    reference_bin=selected_bin,
                    comparison_bin=comparison_bin,
                    item_indices=parsed_indices,
                    maximum_maps=int(report_limit),
                )
        except Exception as exc:
            st.error(f"Report generation failed: {exc}")
            st.stop()

    report = st.session_state.get("multi_map_report")
    if report is None:
        st.info("Choose the report scope and click **Build report**.")
        st.stop()

    summary = report["summary"]
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Attempted", summary["attempted_maps"])
    col2.metric("Decoded", summary["decoded_maps"])
    col3.metric("Changed maps", summary["changed_maps"])
    col4.metric("Unchanged maps", summary["unchanged_maps"])
    col5.metric("Failures", summary["failed_maps"])

    tab_overview, tab_changed, tab_unchanged, tab_failures, tab_json = st.tabs(
        ["Overview", "Changed maps", "Unchanged maps", "Failures", "JSON report"]
    )

    with tab_overview:
        st.json(summary)
        st.write(
            f"**Total changed cells:** {summary['total_changed_cells']} / "
            f"{summary['total_cells_compared']}"
        )
        st.write(
            f"**Overall changed-cell percentage:** "
            f"{summary['overall_changed_cell_percentage']:.6f}%"
        )
        st.write(f"**Reference SHA-256:** `{report['reference_bin_sha256']}`")
        st.write(f"**Comparison SHA-256:** `{report['comparison_bin_sha256']}`")

    with tab_changed:
        if report["changed_maps"]:
            st.dataframe(pd.DataFrame(report["changed_maps"]), use_container_width=True)
        else:
            st.success("No changes were found in decoded maps.")

    with tab_unchanged:
        if report["unchanged_maps"]:
            st.dataframe(pd.DataFrame(report["unchanged_maps"]), use_container_width=True)
        else:
            st.info("No unchanged decoded maps were reported.")

    with tab_failures:
        if report["failures"]:
            st.dataframe(pd.DataFrame(report["failures"]), use_container_width=True)
        else:
            st.success("All selected maps decoded successfully.")

    with tab_json:
        st.json(report)

    report_json = json.dumps(report, indent=2).encode("utf-8")
    st.download_button(
        "Download JSON report",
        data=report_json,
        file_name="multi_map_calibration_report.json",
        mime="application/json",
    )

st.success("Read-only mode: no BIN data can be modified by this interface.")
