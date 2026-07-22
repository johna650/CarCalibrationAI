from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .comparison import compare_xdf_table_core
from .files import calculate_sha256, resolve_bin_file, resolve_xdf_file
from .xdf import (
    clean_xml_tag,
    iter_calibration_items,
    parse_xdf_root,
    summarise_xdf_item,
)


def build_multi_map_report_core(
    xdf_name: str,
    reference_bin: str,
    comparison_bin: str,
    item_indices: list[int] | None = None,
    maximum_maps: int = 500,
    change_tolerance: float = 1e-9,
) -> dict[str, Any]:
    """Build a read-only comparison report across multiple XDF tables."""
    if not isinstance(maximum_maps, int):
        raise ValueError("maximum_maps must be an integer.")
    if not 1 <= maximum_maps <= 5000:
        raise ValueError("maximum_maps must be between 1 and 5000.")
    if change_tolerance < 0:
        raise ValueError("change_tolerance cannot be negative.")

    xdf_path = resolve_xdf_file(xdf_name)
    reference_path = resolve_bin_file(reference_bin)
    comparison_path = resolve_bin_file(comparison_bin)

    root = parse_xdf_root(xdf_path)
    all_items = iter_calibration_items(root)

    if item_indices is None:
        all_table_indices = [
            index
            for index, item in enumerate(all_items)
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]
        selected_indices = all_table_indices[:maximum_maps]
        selection_mode = "all_tables"
        truncated = len(selected_indices) < len(all_table_indices)
    else:
        if not isinstance(item_indices, list):
            raise ValueError("item_indices must be a list of integers or None.")

        cleaned_indices: list[int] = []
        for value in item_indices:
            if not isinstance(value, int) or value < 0:
                raise ValueError(
                    "Every item index must be a non-negative integer."
                )
            if value >= len(all_items):
                raise ValueError(
                    f"item_index {value} is outside the available range. "
                    f"There are {len(all_items)} calibration items."
                )
            if value not in cleaned_indices:
                cleaned_indices.append(value)

        selected_indices = cleaned_indices[:maximum_maps]
        selection_mode = "explicit_indices"
        truncated = len(cleaned_indices) > len(selected_indices)

    changed_maps: list[dict[str, Any]] = []
    unchanged_maps: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    total_cells_compared = 0
    total_changed_cells = 0

    for item_index in selected_indices:
        item = all_items[item_index]
        summary = summarise_xdf_item(item, item_index)

        if clean_xml_tag(item.tag).lower() != "xdftable":
            failures.append({
                "item_index": item_index,
                "title": summary.get("title"),
                "item_type": summary.get("item_type"),
                "error_type": "UnsupportedItemType",
                "error": "Selected item is not an XDFTABLE.",
            })
            continue

        try:
            comparison = compare_xdf_table_core(
                xdf_name=xdf_name,
                reference_bin=reference_bin,
                comparison_bin=comparison_bin,
                item_index=item_index,
                item_type="all",
                change_tolerance=change_tolerance,
            )
        except Exception as exc:
            failures.append({
                "item_index": item_index,
                "title": summary.get("title"),
                "item_type": summary.get("item_type"),
                "error_type": type(exc).__name__,
                "error": str(exc),
            })
            continue

        map_summary = comparison["summary"]
        total_cells_compared += int(map_summary["total_cells"])
        total_changed_cells += int(map_summary["changed_cells"])

        entry = {
            "item_index": item_index,
            "title": comparison.get("title"),
            "description": comparison.get("description"),
            "z_address": comparison["z_metadata"].get("address_hex"),
            "z_units": comparison["z_metadata"].get("units"),
            "rows": len(comparison["reference_matrix"]),
            "columns": (
                len(comparison["reference_matrix"][0])
                if comparison["reference_matrix"]
                else 0
            ),
            "total_cells": map_summary["total_cells"],
            "changed_cells": map_summary["changed_cells"],
            "changed_percentage": map_summary["changed_percentage"],
            "maximum_absolute_change": map_summary[
                "maximum_absolute_change"
            ],
            "maximum_percentage_change": map_summary[
                "maximum_percentage_change"
            ],
            "axes_match": comparison["axes_match"],
            "dimensions_match": comparison["dimensions_match"],
        }

        if map_summary["files_identical_for_this_map"]:
            unchanged_maps.append(entry)
        else:
            changed_maps.append(entry)

    changed_maps.sort(
        key=lambda item: (-int(item["changed_cells"]), str(item.get("title") or ""))
    )
    failures.sort(
        key=lambda item: (str(item.get("error_type") or ""), int(item["item_index"]))
    )

    attempted_maps = len(selected_indices)
    decoded_maps = len(changed_maps) + len(unchanged_maps)

    return {
        "report_type": "multi_map_bin_comparison",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "xdf_name": xdf_path.name,
        "xdf_sha256": calculate_sha256(xdf_path),
        "reference_bin": reference_bin.replace("\\", "/"),
        "comparison_bin": comparison_bin.replace("\\", "/"),
        "reference_bin_sha256": calculate_sha256(reference_path),
        "comparison_bin_sha256": calculate_sha256(comparison_path),
        "selection": {
            "mode": selection_mode,
            "requested_item_indices": item_indices,
            "maximum_maps": maximum_maps,
            "selected_item_count": attempted_maps,
            "truncated": truncated,
        },
        "summary": {
            "attempted_maps": attempted_maps,
            "decoded_maps": decoded_maps,
            "changed_maps": len(changed_maps),
            "unchanged_maps": len(unchanged_maps),
            "failed_maps": len(failures),
            "total_cells_compared": total_cells_compared,
            "total_changed_cells": total_changed_cells,
            "overall_changed_cell_percentage": (
                round(total_changed_cells / total_cells_compared * 100.0, 6)
                if total_cells_compared
                else 0.0
            ),
            "bins_identical_across_decoded_maps": (
                decoded_maps > 0 and len(changed_maps) == 0
            ),
        },
        "changed_maps": changed_maps,
        "unchanged_maps": unchanged_maps,
        "failures": failures,
        "change_tolerance": change_tolerance,
        "read_only_operation": True,
    }
