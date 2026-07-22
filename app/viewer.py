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
from app.core.paths import (
    APPROVED_BIN_FOLDERS,
    DEFINITION_ROOT,
    LOG_ROOT,
)
from app.core.report import build_multi_map_report_core
from app.core.knowledge import (
    AUTHORITY_LEVELS,
    KNOWLEDGE_FILES_ROOT,
    ingest_knowledge_document_core,
    list_knowledge_documents_core,
    read_knowledge_section_core,
    search_knowledge_core,
)
from app.core.diagnostic_workspace import (
    build_diagnostic_case_workspace_core,
)
from app.core.evidence_linking import (
    build_evidence_linked_recommendation_core,
)
from app.core.recommendation_engine import (
    build_calibration_recommendation_report_core,
)
from app.core.log_analysis import (
    build_log_diagnostic_report_core,
    read_me7_log_core,
)
from app.core.proposals import (
    build_map_proposal_core,
    list_map_proposals_core,
    read_map_proposal_core,
    save_map_proposal_core,
    set_map_proposal_status_core,
)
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
        options=[
            "Single BIN",
            "Compare BINs",
            "Multi-map report",
            "Calibration proposal",
            "Log diagnostics",
            "Guided recommendations",
            "Knowledge library",
            "Diagnostic workspace",
            "Evidence-linked review",
        ],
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

if mode not in {
    "Multi-map report",
    "Calibration proposal",
    "Log diagnostics",
    "Guided recommendations",
    "Knowledge library",
    "Diagnostic workspace",
    "Evidence-linked review",
}:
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


elif mode == "Calibration proposal":
    search_context = (selected_xdf, query, "proposal")

    if st.session_state.get("search_context") != search_context:
        st.session_state.search_context = search_context
        st.session_state.matches = []
        st.session_state.pop("proposal_preview", None)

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

    selected_label = st.selectbox("Proposal map", options=labels)
    selected_item = matches[labels.index(selected_label)]

    if selected_item.get("item_type") != "XDFTABLE":
        st.warning("Calibration proposals currently support XDFTABLE items.")
        st.stop()

    item_index = selected_item["item_index"]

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
    x_values = decoded["x_axis"]["values"]
    y_values = decoded["y_axis"]["values"]
    original_matrix = decoded["z_matrix"]
    x_meta = decoded["x_axis"]["metadata"]
    y_meta = decoded["y_axis"]["metadata"]
    z_meta = decoded["z_axis"]["metadata"]

    st.subheader(f"Proposal workspace — {title}")
    st.warning(
        "Editing below changes only an in-memory preview. "
        "Saving creates a JSON audit record; the BIN remains untouched."
    )

    proposal_title = st.text_input(
        "Proposal title",
        value=f"Calibration proposal: {title}",
    )
    rationale = st.text_area(
        "Overall rationale",
        placeholder="Explain the objective, evidence and expected effect.",
    )
    created_by = st.text_input("Created by", value="user")

    original_df = matrix_dataframe(
        original_matrix,
        x_values,
        y_values,
        x_meta.get("units"),
        y_meta.get("units"),
    )

    st.write("Edit the calibrated values in the table:")
    edited_df = st.data_editor(
        original_df,
        use_container_width=True,
        key=(
            f"proposal_editor_{selected_xdf}_{selected_bin}_{item_index}"
        ),
    )

    proposed_matrix = [
        [float(value) for value in row]
        for row in edited_df.to_numpy().tolist()
    ]

    changes = []

    for row_index, (original_row, proposed_row) in enumerate(
        zip(original_matrix, proposed_matrix)
    ):
        for column_index, (current_value, proposed_value) in enumerate(
            zip(original_row, proposed_row)
        ):
            if abs(float(proposed_value) - float(current_value)) > 1e-9:
                changes.append(
                    {
                        "row_index": row_index,
                        "column_index": column_index,
                        "current_value": float(current_value),
                        "proposed_value": float(proposed_value),
                        "reason": rationale.strip(),
                    }
                )

    col_validate, col_reset = st.columns(2)

    with col_validate:
        validate_clicked = st.button(
            "Validate proposal",
            type="primary",
            use_container_width=True,
        )

    with col_reset:
        if st.button("Clear proposal preview", use_container_width=True):
            st.session_state.pop("proposal_preview", None)
            st.rerun()

    if validate_clicked:
        if not changes:
            st.warning("No map values have been changed.")
        else:
            try:
                proposal = build_map_proposal_core(
                    xdf_name=selected_xdf,
                    bin_name=selected_bin,
                    item_index=item_index,
                    changes=changes,
                    item_type="all",
                    title=proposal_title,
                    rationale=rationale,
                    created_by=created_by,
                )
                st.session_state.proposal_preview = proposal
            except Exception as exc:
                st.error(f"Proposal validation failed: {exc}")

    proposal = st.session_state.get("proposal_preview")

    if proposal is not None:
        validation = proposal["validation"]

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Changes", validation["change_count"])
        col2.metric("Warnings", validation["warning_count"])
        col3.metric("Status", proposal["status"])
        col4.metric("BIN modified", "No")

        tab_changes, tab_preview, tab_warnings, tab_json = st.tabs(
            ["Changes", "Preview", "Warnings", "JSON"]
        )

        with tab_changes:
            st.dataframe(
                pd.DataFrame(proposal["changes"]),
                use_container_width=True,
            )

        with tab_preview:
            proposal_matrix = proposal["map"]["proposed_matrix"]

            if len(y_values) == 1:
                figure = go.Figure()
                figure.add_trace(
                    go.Scatter(
                        x=x_values,
                        y=original_matrix[0],
                        mode="lines+markers",
                        name="Current BIN",
                    )
                )
                figure.add_trace(
                    go.Scatter(
                        x=x_values,
                        y=proposal_matrix[0],
                        mode="lines+markers",
                        name="Proposed",
                    )
                )
                figure.update_layout(
                    xaxis_title=x_meta.get("units") or "X",
                    yaxis_title=z_meta.get("units") or "Value",
                )
                st.plotly_chart(figure, use_container_width=True)
            else:
                difference_matrix = [
                    [
                        float(proposal_matrix[row][column])
                        - float(original_matrix[row][column])
                        for column in range(len(x_values))
                    ]
                    for row in range(len(y_values))
                ]

                figure = px.imshow(
                    difference_matrix,
                    x=x_values,
                    y=y_values,
                    aspect="auto",
                    text_auto=True,
                    color_continuous_scale="RdBu",
                    color_continuous_midpoint=0,
                    title="Proposed difference",
                    labels={
                        "x": x_meta.get("units") or "X",
                        "y": y_meta.get("units") or "Y",
                        "color": f"Δ {z_meta.get('units') or 'value'}",
                    },
                )
                st.plotly_chart(figure, use_container_width=True)

        with tab_warnings:
            if validation["warnings"]:
                st.dataframe(
                    pd.DataFrame(validation["warnings"]),
                    use_container_width=True,
                )
            else:
                st.success("No mechanical review warnings were generated.")

        with tab_json:
            st.json(proposal)

        save_clicked = st.button(
            "Save draft proposal to audit folder",
            use_container_width=True,
        )

        if save_clicked:
            try:
                result = save_map_proposal_core(proposal)
                st.success(
                    f"Saved proposal `{result['proposal_id']}`. "
                    "No BIN was modified."
                )
                st.session_state.saved_proposal_id = result["proposal_id"]
            except FileExistsError:
                st.info("This proposal was already saved.")
            except Exception as exc:
                st.error(f"Proposal save failed: {exc}")

    st.divider()
    st.subheader("Saved proposals")

    saved_proposals = list_map_proposals_core()

    if not saved_proposals:
        st.info("No saved proposals were found.")
    else:
        proposal_labels = [
            (
                f"{item['proposal_id']} — "
                f"{item.get('status')} — "
                f"{item.get('map_title') or '(untitled)'}"
            )
            for item in saved_proposals
        ]

        selected_saved_label = st.selectbox(
            "Saved proposal",
            options=proposal_labels,
        )
        saved_summary = saved_proposals[
            proposal_labels.index(selected_saved_label)
        ]
        saved_proposal = read_map_proposal_core(
            saved_summary["proposal_id"]
        )

        st.json(
            {
                "proposal_id": saved_proposal["proposal_id"],
                "status": saved_proposal["status"],
                "proposal_title": saved_proposal["proposal_title"],
                "source": saved_proposal["source"],
                "validation": saved_proposal["validation"],
                "review_history": saved_proposal["review_history"],
            }
        )

        if saved_proposal["status"] == "draft":
            review_note = st.text_area(
                "Review note",
                key=f"review_note_{saved_proposal['proposal_id']}",
            )
            approve_col, reject_col = st.columns(2)

            with approve_col:
                if st.button(
                    "Approve proposal record",
                    use_container_width=True,
                ):
                    set_map_proposal_status_core(
                        saved_proposal["proposal_id"],
                        "approved",
                        actor=created_by,
                        note=review_note,
                    )
                    st.success(
                        "Proposal record approved. No BIN was modified."
                    )
                    st.rerun()

            with reject_col:
                if st.button(
                    "Reject proposal record",
                    use_container_width=True,
                ):
                    set_map_proposal_status_core(
                        saved_proposal["proposal_id"],
                        "rejected",
                        actor=created_by,
                        note=review_note,
                    )
                    st.success(
                        "Proposal record rejected. No BIN was modified."
                    )
                    st.rerun()


elif mode == "Log diagnostics":
    log_files = list_files(LOG_ROOT, ".csv")

    if not log_files:
        st.warning("No CSV logger files were found in the logs folder.")
        st.stop()

    selected_log = st.selectbox(
        "Logger file",
        options=log_files,
    )

    minimum_duration = st.number_input(
        "Minimum high-load segment duration (seconds)",
        min_value=0.5,
        max_value=20.0,
        value=1.0,
        step=0.5,
    )

    run_diagnostics = st.button(
        "Analyse logger file",
        type="primary",
        use_container_width=True,
    )

    if run_diagnostics:
        try:
            with st.spinner("Parsing log and analysing high-load segments..."):
                report = build_log_diagnostic_report_core(
                    selected_log,
                    minimum_segment_duration_s=float(minimum_duration),
                )
            st.session_state.log_diagnostic_report = report
        except Exception as exc:
            st.error(f"Log analysis failed: {exc}")
            st.stop()

    report = st.session_state.get("log_diagnostic_report")

    if report is None or report.get("log_name") != selected_log:
        st.info("Select a log and click **Analyse logger file**.")
        st.stop()

    summary = report["log_summary"]

    st.subheader("ME7 log diagnostic report")
    st.caption(
        "Recommendations below are investigation steps only. "
        "No map values or proposals are generated."
    )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Samples", summary["sample_count"])
    col2.metric("Duration", f"{summary['duration_s']:.1f} s")
    col3.metric(
        "Sample rate",
        (
            f"{summary['estimated_sample_rate_hz']:.2f} Hz"
            if summary["estimated_sample_rate_hz"]
            else "—"
        ),
    )
    col4.metric("High-load segments", len(report["segments"]))

    tab_findings, tab_segments, tab_charts, tab_signals, tab_json = st.tabs(
        [
            "Findings",
            "Segments",
            "Charts",
            "Signals",
            "JSON",
        ]
    )

    with tab_findings:
        if report["findings"]:
            findings_df = pd.DataFrame(report["findings"])
            st.dataframe(findings_df, use_container_width=True)
        else:
            st.success("No rule-based findings were generated.")

        st.subheader("Investigation recommendations")

        if report["recommendations"]:
            recommendations_df = pd.DataFrame(
                report["recommendations"]
            )
            st.dataframe(
                recommendations_df,
                use_container_width=True,
            )
        else:
            st.info("No investigation recommendations were generated.")

    with tab_segments:
        if report["segments"]:
            segment_rows = []

            for segment in report["segments"]:
                row = {
                    key: value
                    for key, value in segment.items()
                    if key != "metrics"
                }
                row.update(
                    {
                        key: value
                        for key, value in segment["metrics"].items()
                        if key != "ignition_retard"
                    }
                )
                segment_rows.append(row)

            st.dataframe(
                pd.DataFrame(segment_rows),
                use_container_width=True,
            )
        else:
            st.info("No high-load segments were detected.")

    with tab_charts:
        parsed = read_me7_log_core(selected_log)
        rows = parsed["rows"]

        chart_signals = [
            signal
            for signal in (
                "rpm",
                "boost_requested_mbar_abs",
                "boost_actual_mbar_abs",
                "load_requested_pct",
                "load_actual_pct",
                "lambda_requested",
                "lambda_actual",
                "wastegate_duty_pct",
                "throttle_pct",
            )
            if signal in parsed["available_signals"]
        ]

        if chart_signals:
            chart_data = {
                "time_s": [row["time_s"] for row in rows]
            }

            for signal in chart_signals:
                chart_data[signal] = [
                    row.get(signal)
                    for row in rows
                ]

            chart_df = pd.DataFrame(chart_data)
            selected_signals = st.multiselect(
                "Signals",
                options=chart_signals,
                default=chart_signals[:4],
            )

            if selected_signals:
                figure = px.line(
                    chart_df,
                    x="time_s",
                    y=selected_signals,
                    title=selected_log,
                )
                st.plotly_chart(figure, use_container_width=True)
        else:
            st.info("No chartable standardized signals were found.")

    with tab_signals:
        st.write("Standardized signals detected:")
        st.dataframe(
            pd.DataFrame(
                [
                    {"signal": signal}
                    for signal in summary["available_signals"]
                ]
            ),
            use_container_width=True,
        )

    with tab_json:
        st.json(report)


elif mode == "Guided recommendations":
    log_files = list_files(LOG_ROOT, ".csv")

    if not log_files:
        st.warning("No CSV logger files were found in the logs folder.")
        st.stop()

    selected_log = st.selectbox(
        "Logger file",
        options=log_files,
        key="guided_log_file",
    )

    selected_recommendation_xdf = st.selectbox(
        "Calibration definition",
        options=xdf_files,
        key="guided_xdf_file",
    )

    minimum_duration = st.number_input(
        "Minimum high-load segment duration (seconds)",
        min_value=0.5,
        max_value=20.0,
        value=1.0,
        step=0.5,
        key="guided_minimum_duration",
    )

    run_recommendations = st.button(
        "Build guided recommendation report",
        type="primary",
        use_container_width=True,
    )

    if run_recommendations:
        try:
            with st.spinner(
                "Connecting diagnostic evidence to calibration maps..."
            ):
                guided_report = (
                    build_calibration_recommendation_report_core(
                        log_name=selected_log,
                        xdf_name=selected_recommendation_xdf,
                        minimum_segment_duration_s=float(
                            minimum_duration
                        ),
                    )
                )
            st.session_state.guided_recommendation_report = (
                guided_report
            )
        except Exception as exc:
            st.error(
                f"Guided recommendation generation failed: {exc}"
            )
            st.stop()

    report = st.session_state.get(
        "guided_recommendation_report"
    )

    if (
        report is None
        or report.get("log_name") != selected_log
        or report.get("xdf_name") != selected_recommendation_xdf
    ):
        st.info(
            "Select the logger file and XDF, then build the report."
        )
        st.stop()

    st.subheader("Guided calibration recommendations")
    st.caption(
        "This report ranks investigation steps and relevant maps. "
        "It does not calculate exact values or create proposals."
    )

    readiness = report["exact_value_readiness"]

    col1, col2, col3 = st.columns(3)
    col1.metric("High-load segments", report["segment_count"])
    col2.metric(
        "Recommendation groups",
        len(report["recommendation_groups"]),
    )
    col3.metric(
        "Ready for exact values",
        "Yes" if readiness["ready"] else "No",
    )

    if not readiness["ready"]:
        st.warning(
            "Exact-value recommendations are currently blocked: "
            + " ".join(readiness["reasons_not_ready"])
        )

    tab_priorities, tab_maps, tab_measurements, tab_json = st.tabs(
        [
            "Priorities",
            "Relevant maps",
            "Next measurements",
            "JSON",
        ]
    )

    with tab_priorities:
        if not report["recommendation_groups"]:
            st.info("No recommendation groups were generated.")
        else:
            for group in report["recommendation_groups"]:
                with st.expander(
                    f"{group['priority'].upper()} — "
                    f"{group['category']}",
                    expanded=group["priority"] == "high",
                ):
                    st.write("**Observed findings**")
                    st.dataframe(
                        pd.DataFrame(group["findings"]),
                        use_container_width=True,
                    )

                    if group["hardware_checks"]:
                        st.write("**Hardware checks**")
                        for item in group["hardware_checks"]:
                            st.write(f"- {item}")

                    if group["calibration_checks"]:
                        st.write("**Calibration checks**")
                        for item in group["calibration_checks"]:
                            st.write(f"- {item}")

    with tab_maps:
        map_rows = []

        for group in report["recommendation_groups"]:
            for map_item in group[
                "relevant_maps_found_in_xdf"
            ]:
                map_rows.append(
                    {
                        "category": group["category"],
                        "priority": group["priority"],
                        "item_index": map_item["item_index"],
                        "item_type": map_item["item_type"],
                        "short_name": map_item["short_name"],
                        "title": map_item["title"],
                        "matched_queries": ", ".join(
                            map_item["matched_queries"]
                        ),
                    }
                )

        if map_rows:
            st.dataframe(
                pd.DataFrame(map_rows),
                use_container_width=True,
            )
        else:
            st.info(
                "No relevant map names were found in the selected XDF."
            )

    with tab_measurements:
        st.write(
            "Collect the following evidence before requesting exact "
            "map-value recommendations:"
        )

        for item in report["next_measurement_plan"]:
            st.write(f"- {item}")

        st.info(readiness["policy"])

    with tab_json:
        st.json(report)


elif mode == "Evidence-linked review":
    log_files = list_files(LOG_ROOT, ".csv")

    if not log_files:
        st.warning("No CSV logger files were found in the logs folder.")
        st.stop()

    selected_log = st.selectbox(
        "Logger file",
        options=log_files,
        key="evidence_log_file",
    )

    selected_evidence_bin = st.selectbox(
        "Calibration BIN",
        options=bin_files,
        key="evidence_bin_file",
    )

    selected_evidence_xdf = st.selectbox(
        "Calibration definition",
        options=xdf_files,
        key="evidence_xdf_file",
    )

    minimum_duration = st.number_input(
        "Minimum high-load segment duration (seconds)",
        min_value=0.5,
        max_value=20.0,
        value=1.0,
        step=0.5,
        key="evidence_minimum_duration",
    )

    maximum_maps = st.number_input(
        "Maximum maps per category",
        min_value=1,
        max_value=25,
        value=6,
        step=1,
    )

    run_evidence = st.button(
        "Build evidence-linked review",
        type="primary",
        use_container_width=True,
    )

    if run_evidence:
        try:
            with st.spinner(
                "Linking log evidence to map cells..."
            ):
                report = build_evidence_linked_recommendation_core(
                    log_name=selected_log,
                    xdf_name=selected_evidence_xdf,
                    bin_name=selected_evidence_bin,
                    minimum_segment_duration_s=float(
                        minimum_duration
                    ),
                    maximum_maps_per_category=int(maximum_maps),
                )
            st.session_state.evidence_linked_report = report
        except Exception as exc:
            st.error(
                f"Evidence-linked review failed: {exc}"
            )
            st.stop()

    report = st.session_state.get("evidence_linked_report")

    if (
        report is None
        or report.get("log_name") != selected_log
        or report.get("xdf_name") != selected_evidence_xdf
        or report.get("bin_name") != selected_evidence_bin
    ):
        st.info(
            "Select the log, BIN and XDF, then build the review."
        )
        st.stop()

    st.subheader("Evidence-linked calibration review")
    st.caption(
        "Every package links a diagnostic finding to a log region and "
        "the nearest current map cell. No value is changed."
    )

    summary = report["summary"]

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Packages", summary["package_count"])
    col2.metric(
        "Investigation only",
        summary["investigation_only"],
    )
    col3.metric(
        "Proposal eligible",
        summary["proposal_eligible"],
    )
    col4.metric("No change", summary["no_change"])

    for package in report["packages"]:
        decision = package["decision"]["decision"]

        with st.expander(
            f"{package['priority'].upper()} — "
            f"{package['category']} — {decision}",
            expanded=package["priority"] == "high",
        ):
            st.write(f"**Decision:** `{decision}`")
            st.write(package["decision"]["reason"])

            if package["segment_contexts"]:
                st.write("**Affected log regions**")
                st.dataframe(
                    pd.DataFrame(package["segment_contexts"]),
                    use_container_width=True,
                )

            if package["relevant_map_evidence"]:
                st.write("**Relevant current map cells**")

                map_rows = []

                for map_item in package["relevant_map_evidence"]:
                    selected_cell = (
                        map_item.get("selected_cell") or {}
                    )

                    map_rows.append(
                        {
                            "item_index": map_item["item_index"],
                            "short_name": map_item.get("short_name"),
                            "title": map_item.get("title"),
                            "decoded": map_item["decoded"],
                            "x_units": (
                                map_item.get("x_axis", {}).get("units")
                            ),
                            "x_target": (
                                map_item.get("x_axis", {}).get("target")
                            ),
                            "nearest_x": (
                                map_item.get("x_axis", {}).get(
                                    "nearest_value"
                                )
                            ),
                            "y_units": (
                                map_item.get("y_axis", {}).get("units")
                            ),
                            "y_target": (
                                map_item.get("y_axis", {}).get("target")
                            ),
                            "nearest_y": (
                                map_item.get("y_axis", {}).get(
                                    "nearest_value"
                                )
                            ),
                            "current_value": selected_cell.get(
                                "current_value"
                            ),
                            "z_units": map_item.get("z_units"),
                            "error": map_item.get("error"),
                        }
                    )

                st.dataframe(
                    pd.DataFrame(map_rows),
                    use_container_width=True,
                )

            st.write("**Hardware checks**")
            for item in package["hardware_checks"]:
                st.write(f"- {item}")

            st.write("**Calibration checks**")
            for item in package["calibration_checks"]:
                st.write(f"- {item}")

    with st.expander("Raw evidence-linked report"):
        st.json(report)



elif mode == "Knowledge library":
    st.subheader("Persistent Knowledge Library")
    st.caption(
        "Documents are indexed once and stored locally for later search "
        "and recommendation grounding."
    )

    upload_tab, search_tab, library_tab = st.tabs(
        ["Add document", "Search knowledge", "Indexed documents"]
    )

    with upload_tab:
        uploaded_file = st.file_uploader(
            "Technical document",
            type=["pdf", "docx", "txt", "md"],
            accept_multiple_files=False,
        )

        metadata_col1, metadata_col2 = st.columns(2)

        with metadata_col1:
            document_title = st.text_input(
                "Document title",
                value="",
            )
            source_name = st.text_input(
                "Source or publisher",
                value="",
            )

        with metadata_col2:
            authority_level = st.selectbox(
                "Authority level",
                options=sorted(AUTHORITY_LEVELS),
                format_func=lambda level: (
                    f"{level} — {AUTHORITY_LEVELS[level]}"
                ),
                index=2,
            )
            notes = st.text_area(
                "Notes",
                height=100,
            )

        if st.button(
            "Index document",
            type="primary",
            use_container_width=True,
        ):
            if uploaded_file is None:
                st.warning("Select a document first.")
            else:
                try:
                    KNOWLEDGE_FILES_ROOT.mkdir(
                        parents=True,
                        exist_ok=True,
                    )
                    temporary_path = (
                        KNOWLEDGE_FILES_ROOT
                        / f"_upload_{uploaded_file.name}"
                    )
                    temporary_path.write_bytes(
                        uploaded_file.getbuffer()
                    )

                    with st.spinner(
                        "Extracting and indexing document..."
                    ):
                        result = ingest_knowledge_document_core(
                            source_path=str(temporary_path),
                            title=(
                                document_title.strip()
                                or Path(uploaded_file.name).stem
                            ),
                            source_name=(
                                source_name.strip() or None
                            ),
                            authority_level=int(authority_level),
                            notes=notes.strip() or None,
                        )

                    temporary_path.unlink(
                        missing_ok=True
                    )

                    if result["status"] == "already_indexed":
                        st.info(
                            "This exact file is already indexed."
                        )
                    else:
                        document = result["document"]
                        st.success(
                            f"Indexed {document['section_count']} "
                            f"searchable sections."
                        )

                except Exception as exc:
                    try:
                        temporary_path.unlink(missing_ok=True)
                    except Exception:
                        pass
                    st.error(f"Document indexing failed: {exc}")

    with search_tab:
        search_query = st.text_input(
            "Search query",
            placeholder=(
                "Example: ME7 boost pressure control wastegate duty"
            ),
        )

        search_col1, search_col2 = st.columns(2)

        with search_col1:
            maximum_results = st.slider(
                "Maximum results",
                min_value=1,
                max_value=30,
                value=10,
            )

        with search_col2:
            maximum_authority = st.selectbox(
                "Include sources up to authority level",
                options=sorted(AUTHORITY_LEVELS),
                index=4,
                format_func=lambda level: (
                    f"{level} — {AUTHORITY_LEVELS[level]}"
                ),
            )

        if st.button(
            "Search indexed knowledge",
            use_container_width=True,
        ):
            if not search_query.strip():
                st.warning("Enter a search query.")
            else:
                try:
                    results = search_knowledge_core(
                        query=search_query,
                        maximum_results=int(maximum_results),
                        maximum_authority_level=int(
                            maximum_authority
                        ),
                    )
                    st.session_state.knowledge_search_results = (
                        results
                    )
                except Exception as exc:
                    st.error(f"Knowledge search failed: {exc}")

        results = st.session_state.get(
            "knowledge_search_results"
        )

        if results:
            st.write(
                f"Found {results['result_count']} relevant sections."
            )

            for item in results["results"]:
                page_text = (
                    f"page {item['page_number']}"
                    if item["page_number"] is not None
                    else (
                        item["section_title"]
                        or f"section {item['section_index']}"
                    )
                )

                with st.expander(
                    f"Authority {item['authority_level']} — "
                    f"{item['title']} — {page_text}"
                ):
                    st.markdown(item["snippet"])
                    st.caption(
                        f"File: {item['filename']} | "
                        f"Source: {item['source_name'] or 'Not specified'}"
                    )

                    if st.button(
                        "Open full indexed section",
                        key=f"open_section_{item['section_id']}",
                    ):
                        full_section = (
                            read_knowledge_section_core(
                                item["section_id"]
                            )
                        )
                        st.session_state.open_knowledge_section = (
                            full_section
                        )

            open_section = st.session_state.get(
                "open_knowledge_section"
            )

            if open_section:
                st.divider()
                st.write("### Full indexed section")
                st.write(open_section["text"])
                st.caption(
                    f"{open_section['filename']} | "
                    f"Page: "
                    f"{open_section['page_number'] or 'N/A'} | "
                    f"Authority: "
                    f"{open_section['authority_level']}"
                )

    with library_tab:
        try:
            library = list_knowledge_documents_core()
        except Exception as exc:
            st.error(f"Could not read knowledge library: {exc}")
            st.stop()

        st.metric(
            "Indexed documents",
            library["document_count"],
        )

        if library["documents"]:
            library_df = pd.DataFrame(library["documents"])
            display_columns = [
                "document_id",
                "title",
                "source_name",
                "filename",
                "authority_level",
                "section_count",
                "character_count",
                "updated_at",
            ]
            st.dataframe(
                library_df[display_columns],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No documents have been indexed yet.")

elif mode == "Diagnostic workspace":
    log_files = list_files(LOG_ROOT, ".csv")

    if not log_files:
        st.warning("No CSV logger files were found in the logs folder.")
        st.stop()

    st.subheader("Diagnostic Case Workspace")
    st.caption(
        "Select the source files once, choose a pull, and review the "
        "evidence, maps and next action in one place."
    )

    setup_col1, setup_col2, setup_col3 = st.columns(3)

    with setup_col1:
        selected_case_log = st.selectbox(
            "Logger file",
            options=log_files,
            key="case_log",
        )

    with setup_col2:
        selected_case_bin = st.selectbox(
            "Calibration BIN",
            options=bin_files,
            key="case_bin",
        )

    with setup_col3:
        selected_case_xdf = st.selectbox(
            "Calibration definition",
            options=xdf_files,
            key="case_xdf",
        )

    advanced = st.expander("Analysis settings")

    with advanced:
        settings_col1, settings_col2 = st.columns(2)

        with settings_col1:
            minimum_duration = st.number_input(
                "Minimum segment duration (seconds)",
                min_value=0.5,
                max_value=20.0,
                value=1.0,
                step=0.5,
                key="case_min_duration",
            )

        with settings_col2:
            maximum_maps = st.number_input(
                "Maximum maps per category",
                min_value=1,
                max_value=15,
                value=5,
                step=1,
                key="case_max_maps",
            )

    build_case = st.button(
        "Build Diagnostic Case",
        type="primary",
        use_container_width=True,
    )

    case_context = (
        selected_case_log,
        selected_case_bin,
        selected_case_xdf,
        float(minimum_duration),
        int(maximum_maps),
    )

    if build_case:
        try:
            with st.spinner("Building the diagnostic case..."):
                case = build_diagnostic_case_workspace_core(
                    log_name=selected_case_log,
                    xdf_name=selected_case_xdf,
                    bin_name=selected_case_bin,
                    minimum_segment_duration_s=float(
                        minimum_duration
                    ),
                    maximum_maps_per_category=int(maximum_maps),
                )
            st.session_state.diagnostic_case = case
            st.session_state.diagnostic_case_context = case_context
        except Exception as exc:
            st.error(f"Diagnostic case generation failed: {exc}")
            st.stop()

    case = st.session_state.get("diagnostic_case")
    stored_context = st.session_state.get(
        "diagnostic_case_context"
    )

    if case is None or stored_context != case_context:
        st.info("Select the files and click **Build Diagnostic Case**.")
        st.stop()

    summary = case["summary"]
    log_summary = case["log_summary"]

    metric1, metric2, metric3, metric4, metric5 = st.columns(5)
    metric1.metric("Samples", log_summary["sample_count"])
    metric2.metric("Duration", f"{log_summary['duration_s']:.1f} s")
    metric3.metric("Detected pulls", summary["segment_count"])
    metric4.metric(
        "Hardware/diagnostic first",
        summary["investigation_only"],
    )
    metric5.metric(
        "Proposal eligible",
        summary["proposal_eligible"],
    )

    if case["top_actions"]:
        st.subheader("Top actions")

        for action in case["top_actions"]:
            if action["decision"] == "investigation_only":
                st.warning(
                    f"**{action['category']} — "
                    f"{action['priority'].upper()}**: "
                    f"{action['action']}"
                )
            elif (
                action["decision"]
                == "conservative_proposal_eligible"
            ):
                st.success(
                    f"**{action['category']}**: {action['action']}"
                )
            else:
                st.info(
                    f"**{action['category']}**: {action['action']}"
                )

    segments = case["segments"]

    if not segments:
        st.warning(
            "No qualifying pull was detected. Use Log diagnostics to "
            "inspect thresholds or record a cleaner pull."
        )
        st.stop()

    segment_labels = [
        (
            f"Pull {segment['segment_id']} — "
            f"{segment['context']['rpm']['minimum']:.0f}–"
            f"{segment['context']['rpm']['maximum']:.0f} rpm — "
            f"{segment['overall_decision']}"
        )
        for segment in segments
    ]

    selected_segment_label = st.selectbox(
        "Selected pull",
        options=segment_labels,
    )
    selected_segment = segments[
        segment_labels.index(selected_segment_label)
    ]
    context = selected_segment["context"]

    decision = selected_segment["overall_decision"]

    if decision == "investigation_only":
        st.error("Decision: Hardware or diagnostic checks first")
    elif decision == "conservative_proposal_eligible":
        st.success("Decision: Eligible for a conservative proposal review")
    else:
        st.info("Decision: No calibration change currently justified")

    context_col1, context_col2, context_col3, context_col4 = st.columns(4)

    context_col1.metric(
        "RPM range",
        (
            f"{context['rpm']['minimum']:.0f}–"
            f"{context['rpm']['maximum']:.0f}"
        ),
    )
    context_col2.metric(
        "Actual load",
        (
            f"{context['load_actual_pct']['minimum']:.1f}–"
            f"{context['load_actual_pct']['maximum']:.1f}%"
            if context["load_actual_pct"]["minimum"] is not None
            else "—"
        ),
    )
    context_col3.metric(
        "Boost actual",
        (
            f"{context['boost_actual_mbar_abs']['maximum']:.0f} mbar abs"
            if context["boost_actual_mbar_abs"]["maximum"] is not None
            else "—"
        ),
    )
    context_col4.metric(
        "Lambda actual",
        (
            f"{context['lambda_actual']['minimum']:.3f}–"
            f"{context['lambda_actual']['maximum']:.3f}"
            if context["lambda_actual"]["minimum"] is not None
            else "—"
        ),
    )

    tab_overview, tab_findings, tab_maps, tab_actions, tab_advanced = st.tabs(
        [
            "Overview",
            "Findings",
            "Relevant maps",
            "Next actions",
            "Advanced",
        ]
    )

    with tab_overview:
        overview_rows = []

        for package in selected_segment["packages"]:
            overview_rows.append(
                {
                    "category": package["category"],
                    "priority": package["priority"],
                    "decision": package["decision"]["decision"],
                    "reason": package["decision"]["reason"],
                    "findings": len(package["findings"]),
                    "linked_maps": len(
                        package["relevant_map_evidence"]
                    ),
                }
            )

        st.dataframe(
            pd.DataFrame(overview_rows),
            use_container_width=True,
            hide_index=True,
        )

    with tab_findings:
        finding_rows = []

        for package in selected_segment["packages"]:
            for finding in package["findings"]:
                finding_rows.append(
                    {
                        "category": package["category"],
                        "priority": package["priority"],
                        "severity": finding.get("severity"),
                        "confidence": finding.get("confidence"),
                        "observation": finding.get("observation"),
                    }
                )

        if finding_rows:
            st.dataframe(
                pd.DataFrame(finding_rows),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("No findings are linked to this pull.")

    with tab_maps:
        map_rows = []

        for package in selected_segment["packages"]:
            for map_item in package["relevant_map_evidence"]:
                selected_cell = map_item.get("selected_cell") or {}

                map_rows.append(
                    {
                        "category": package["category"],
                        "priority": package["priority"],
                        "item_index": map_item["item_index"],
                        "map": (
                            map_item.get("short_name")
                            or map_item.get("title")
                        ),
                        "nearest_x": map_item.get(
                            "x_axis", {}
                        ).get("nearest_value"),
                        "x_units": map_item.get(
                            "x_axis", {}
                        ).get("units"),
                        "nearest_y": map_item.get(
                            "y_axis", {}
                        ).get("nearest_value"),
                        "y_units": map_item.get(
                            "y_axis", {}
                        ).get("units"),
                        "current_value": selected_cell.get(
                            "current_value"
                        ),
                        "z_units": map_item.get("z_units"),
                        "decoded": map_item.get("decoded"),
                    }
                )

        if map_rows:
            maps_df = pd.DataFrame(map_rows)
            st.dataframe(
                maps_df,
                use_container_width=True,
                hide_index=True,
            )

            selected_map_label = st.selectbox(
                "Inspect linked map",
                options=[
                    (
                        f"{row['item_index']} — "
                        f"{row['map']} — {row['category']}"
                    )
                    for row in map_rows
                ],
            )

            selected_map_row = map_rows[
                [
                    (
                        f"{row['item_index']} — "
                        f"{row['map']} — {row['category']}"
                    )
                    for row in map_rows
                ].index(selected_map_label)
            ]

            try:
                selected_map_data = read_xdf_table_core(
                    selected_case_xdf,
                    selected_case_bin,
                    int(selected_map_row["item_index"]),
                    item_type="all",
                )

                map_x = selected_map_data["x_axis"]["values"]
                map_y = selected_map_data["y_axis"]["values"]
                map_z = selected_map_data["z_matrix"]

                if len(map_y) == 1:
                    figure = px.line(
                        x=map_x,
                        y=map_z[0],
                        markers=True,
                        labels={
                            "x": (
                                selected_map_data["x_axis"][
                                    "metadata"
                                ].get("units")
                                or "X"
                            ),
                            "y": (
                                selected_map_data["z_axis"][
                                    "metadata"
                                ].get("units")
                                or "Value"
                            ),
                        },
                        title=selected_map_data.get("title"),
                    )

                    if selected_map_row["nearest_x"] is not None:
                        figure.add_vline(
                            x=selected_map_row["nearest_x"],
                            line_dash="dash",
                        )

                    st.plotly_chart(
                        figure,
                        use_container_width=True,
                    )
                else:
                    figure = px.imshow(
                        map_z,
                        x=map_x,
                        y=map_y,
                        aspect="auto",
                        text_auto=True,
                        title=selected_map_data.get("title"),
                    )
                    st.plotly_chart(
                        figure,
                        use_container_width=True,
                    )

            except Exception as exc:
                st.warning(f"Map preview unavailable: {exc}")
        else:
            st.info("No linked maps were decoded for this pull.")

    with tab_actions:
        action_rows = []

        for package in selected_segment["packages"]:
            for check in package["hardware_checks"]:
                action_rows.append(
                    {
                        "category": package["category"],
                        "type": "Hardware",
                        "action": check,
                    }
                )

            for check in package["calibration_checks"]:
                action_rows.append(
                    {
                        "category": package["category"],
                        "type": "Calibration",
                        "action": check,
                    }
                )

        if action_rows:
            st.dataframe(
                pd.DataFrame(action_rows),
                use_container_width=True,
                hide_index=True,
            )

    with tab_advanced:
        st.json(selected_segment)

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
