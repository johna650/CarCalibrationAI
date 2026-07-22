from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mcp.server.fastmcp import FastMCP

from app.core.decoder import (
    decode_xdf_table_preview_core,
    read_xdf_table_core,
)
from app.core.comparison import compare_xdf_table_core
from app.core.report import build_multi_map_report_core
from app.core.knowledge import (
    ingest_knowledge_document_core,
    list_knowledge_documents_core,
    read_knowledge_document_core,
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
    detect_high_load_segments_core,
    inspect_me7_log_structure_core,
    read_me7_log_core,
)
from app.core.proposals import (
    build_map_proposal_core,
    list_map_proposals_core,
    read_map_proposal_core,
    save_map_proposal_core,
    set_map_proposal_status_core,
)

from app.core.files import (
    compare_bin_files_core,
    get_bin_metadata_core,
    list_files,
    read_bin_bytes_core,
)
from app.core.paths import (
    APPROVED_BIN_FOLDERS,
    CALIBRATION_ROOT,
    DEFINITION_ROOT,
    LOG_ROOT,
    PROJECT_ROOT,
)
from app.core.xdf import (
    get_xdf_item_counts_core,
    get_xdf_metadata_core,
    inspect_xdf_elements_by_tag_core,
    inspect_xdf_item_core,
    inspect_xdf_structure_core,
    list_xdf_items_core,
    list_xdf_top_level_elements_core,
    search_xdf_items_core,
)

mcp = FastMCP("Audi S3 Calibration Assistant")


@mcp.tool()
def server_status() -> dict[str, Any]:
    return {
        "status": "running",
        "server_name": "Audi S3 Calibration Assistant",
        "mode": "read-only",
        "project_root": str(PROJECT_ROOT),
        "bin_writing_enabled": False,
        "ecu_flashing_enabled": False,
        "arbitrary_filesystem_access": False,
        "approved_bin_folders": sorted(APPROVED_BIN_FOLDERS.keys()),
    }


@mcp.tool()
def list_bin_files() -> list[str]:
    results = []

    for folder_name, folder_path in APPROVED_BIN_FOLDERS.items():
        for filename in list_files(folder_path, ".bin"):
            results.append(f"{folder_name}/{filename}")

    return sorted(results)


@mcp.tool()
def list_xdf_files() -> list[str]:
    return list_files(DEFINITION_ROOT, ".xdf")


@mcp.tool()
def list_log_files() -> list[str]:
    return list_files(LOG_ROOT, ".csv")


@mcp.tool()
def get_bin_metadata(bin_name: str) -> dict[str, Any]:
    return get_bin_metadata_core(bin_name)


@mcp.tool()
def compare_bin_files(
    first_bin: str,
    second_bin: str,
    maximum_reported_regions: int = 100,
) -> dict[str, Any]:
    return compare_bin_files_core(
        first_bin, second_bin, maximum_reported_regions
    )


@mcp.tool()
def read_bin_bytes(
    bin_name: str,
    start_offset: int,
    length: int = 16,
) -> dict[str, Any]:
    return read_bin_bytes_core(bin_name, start_offset, length)


@mcp.tool()
def get_xdf_metadata(xdf_name: str) -> dict[str, Any]:
    return get_xdf_metadata_core(xdf_name)


@mcp.tool()
def inspect_xdf_structure(
    xdf_name: str,
    maximum_example_paths: int = 100,
) -> dict[str, Any]:
    return inspect_xdf_structure_core(
        xdf_name, maximum_example_paths
    )


@mcp.tool()
def list_xdf_top_level_elements(
    xdf_name: str,
    maximum_elements: int = 200,
) -> dict[str, Any]:
    return list_xdf_top_level_elements_core(
        xdf_name, maximum_elements
    )


@mcp.tool()
def inspect_xdf_elements_by_tag(
    xdf_name: str,
    tag_name: str,
    maximum_results: int = 50,
) -> dict[str, Any]:
    return inspect_xdf_elements_by_tag_core(
        xdf_name, tag_name, maximum_results
    )


@mcp.tool()
def get_xdf_item_counts(xdf_name: str) -> dict[str, Any]:
    return get_xdf_item_counts_core(xdf_name)


@mcp.tool()
def list_xdf_items(
    xdf_name: str,
    item_type: str = "all",
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    return list_xdf_items_core(xdf_name, item_type, offset, limit)


@mcp.tool()
def search_xdf_items(
    xdf_name: str,
    query: str,
    item_type: str = "all",
    maximum_results: int = 100,
) -> dict[str, Any]:
    return search_xdf_items_core(
        xdf_name, query, item_type, maximum_results
    )


@mcp.tool()
def inspect_xdf_item(
    xdf_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    return inspect_xdf_item_core(xdf_name, item_index, item_type)


@mcp.tool()
def decode_xdf_table_preview(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    return decode_xdf_table_preview_core(
        xdf_name, bin_name, item_index, item_type
    )


@mcp.tool()
def read_xdf_table(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    return read_xdf_table_core(
        xdf_name, bin_name, item_index, item_type
    )

@mcp.tool()
def compare_xdf_table(
    xdf_name: str,
    reference_bin: str,
    comparison_bin: str,
    item_index: int,
    item_type: str = "all",
    change_tolerance: float = 1e-9,
) -> dict[str, Any]:
    """
    Compare one XDF table across two approved BIN files.

    This operation is read-only.
    """
    return compare_xdf_table_core(
        xdf_name=xdf_name,
        reference_bin=reference_bin,
        comparison_bin=comparison_bin,
        item_index=item_index,
        item_type=item_type,
        change_tolerance=change_tolerance,
    )


@mcp.tool()
def build_multi_map_report(
    xdf_name: str,
    reference_bin: str,
    comparison_bin: str,
    item_indices: list[int] | None = None,
    maximum_maps: int = 500,
    change_tolerance: float = 1e-9,
) -> dict[str, Any]:
    """Build a read-only comparison report across multiple XDF tables."""
    return build_multi_map_report_core(
        xdf_name=xdf_name,
        reference_bin=reference_bin,
        comparison_bin=comparison_bin,
        item_indices=item_indices,
        maximum_maps=maximum_maps,
        change_tolerance=change_tolerance,
    )


@mcp.tool()
def build_map_proposal(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    changes: list[dict[str, Any]],
    item_type: str = "all",
    title: str | None = None,
    rationale: str = "",
    created_by: str = "user",
    relative_change_warning_percent: float = 10.0,
    neighbour_jump_warning_percent: float = 20.0,
) -> dict[str, Any]:
    """
    Build and validate a structured map-change proposal in memory.

    No BIN file is modified.
    """
    return build_map_proposal_core(
        xdf_name=xdf_name,
        bin_name=bin_name,
        item_index=item_index,
        changes=changes,
        item_type=item_type,
        title=title,
        rationale=rationale,
        created_by=created_by,
        relative_change_warning_percent=relative_change_warning_percent,
        neighbour_jump_warning_percent=neighbour_jump_warning_percent,
    )


@mcp.tool()
def save_map_proposal(
    proposal: dict[str, Any],
) -> dict[str, Any]:
    """
    Save a validated proposal under audit/proposals.

    No BIN file is modified.
    """
    return save_map_proposal_core(proposal)


@mcp.tool()
def list_map_proposals() -> list[dict[str, Any]]:
    """List saved calibration proposal audit records."""
    return list_map_proposals_core()


@mcp.tool()
def read_map_proposal(
    proposal_id: str,
) -> dict[str, Any]:
    """Read one saved calibration proposal."""
    return read_map_proposal_core(proposal_id)


@mcp.tool()
def set_map_proposal_status(
    proposal_id: str,
    new_status: str,
    actor: str = "user",
    note: str = "",
) -> dict[str, Any]:
    """
    Approve or reject a proposal record.

    This does not create or modify a BIN.
    """
    return set_map_proposal_status_core(
        proposal_id=proposal_id,
        new_status=new_status,
        actor=actor,
        note=note,
    )


@mcp.tool()
def inspect_me7_log_structure(
    log_name: str,
) -> dict[str, Any]:
    """Inspect VisualME7Logger headers and signal definitions."""
    return inspect_me7_log_structure_core(log_name)


@mcp.tool()
def read_me7_log(
    log_name: str,
) -> dict[str, Any]:
    """
    Parse a VisualME7Logger CSV into standardized internal signals.

    This operation is read-only.
    """
    return read_me7_log_core(log_name)


@mcp.tool()
def detect_high_load_segments(
    log_name: str,
    minimum_pedal_pct: float = 70.0,
    minimum_throttle_pct: float = 60.0,
    minimum_rpm: float = 1800.0,
    minimum_load_pct: float = 80.0,
    minimum_duration_s: float = 1.0,
) -> dict[str, Any]:
    """Detect high-load acceleration segments in a logger file."""
    return detect_high_load_segments_core(
        log_name=log_name,
        minimum_pedal_pct=minimum_pedal_pct,
        minimum_throttle_pct=minimum_throttle_pct,
        minimum_rpm=minimum_rpm,
        minimum_load_pct=minimum_load_pct,
        minimum_duration_s=minimum_duration_s,
    )


@mcp.tool()
def build_log_diagnostic_report(
    log_name: str,
    minimum_segment_duration_s: float = 1.0,
) -> dict[str, Any]:
    """
    Build an evidence-based ME7 logger diagnostic report.

    Recommendations are investigation steps only. No map values are
    proposed and no BIN is modified.
    """
    return build_log_diagnostic_report_core(
        log_name=log_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
    )


@mcp.tool()
def build_calibration_recommendation_report(
    log_name: str,
    xdf_name: str,
    minimum_segment_duration_s: float = 1.0,
) -> dict[str, Any]:
    """
    Connect logger findings to relevant hardware and calibration checks.

    No exact map values are calculated and no proposal or BIN is created.
    """
    return build_calibration_recommendation_report_core(
        log_name=log_name,
        xdf_name=xdf_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
    )


@mcp.tool()
def build_evidence_linked_recommendation(
    log_name: str,
    xdf_name: str,
    bin_name: str,
    minimum_segment_duration_s: float = 1.0,
    maximum_maps_per_category: int = 6,
) -> dict[str, Any]:
    """
    Link diagnostic findings to exact log regions and current map cells.

    No exact values, proposal or BIN are generated.
    """
    return build_evidence_linked_recommendation_core(
        log_name=log_name,
        xdf_name=xdf_name,
        bin_name=bin_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
        maximum_maps_per_category=maximum_maps_per_category,
    )


@mcp.tool()
def build_diagnostic_case_workspace(
    log_name: str,
    xdf_name: str,
    bin_name: str,
    minimum_segment_duration_s: float = 1.0,
    maximum_maps_per_category: int = 5,
) -> dict[str, Any]:
    """
    Build one unified read-only diagnostic case.

    No exact values, proposals or BIN writes are generated.
    """
    return build_diagnostic_case_workspace_core(
        log_name=log_name,
        xdf_name=xdf_name,
        bin_name=bin_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
        maximum_maps_per_category=maximum_maps_per_category,
    )


@mcp.tool()
def ingest_knowledge_document(
    source_path: str,
    title: str | None = None,
    source_name: str | None = None,
    authority_level: int = 3,
    notes: str | None = None,
) -> dict[str, Any]:
    """Extract and persistently index a local technical document."""
    return ingest_knowledge_document_core(
        source_path=source_path,
        title=title,
        source_name=source_name,
        authority_level=authority_level,
        notes=notes,
    )


@mcp.tool()
def list_knowledge_documents() -> dict[str, Any]:
    """List documents in the persistent local knowledge index."""
    return list_knowledge_documents_core()


@mcp.tool()
def read_knowledge_document(
    document_id: int,
    include_sections: bool = False,
) -> dict[str, Any]:
    """Read metadata and optionally all indexed sections."""
    return read_knowledge_document_core(
        document_id=document_id,
        include_sections=include_sections,
    )


@mcp.tool()
def search_knowledge(
    query: str,
    maximum_results: int = 10,
    maximum_authority_level: int = 5,
) -> dict[str, Any]:
    """Search indexed knowledge and return source citations."""
    return search_knowledge_core(
        query=query,
        maximum_results=maximum_results,
        maximum_authority_level=maximum_authority_level,
    )


@mcp.tool()
def read_knowledge_section(
    section_id: int,
) -> dict[str, Any]:
    """Read one indexed source section and its citation metadata."""
    return read_knowledge_section_core(section_id)


if __name__ == "__main__":
    mcp.run()
