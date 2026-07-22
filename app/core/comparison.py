from __future__ import annotations

from typing import Any

from .decoder import read_xdf_table_core


def _numbers_equal(
    first: Any,
    second: Any,
    tolerance: float = 1e-9,
) -> bool:
    if first is None or second is None:
        return first is second

    if isinstance(first, (int, float)) and isinstance(second, (int, float)):
        return abs(float(first) - float(second)) <= tolerance

    return first == second


def _sequences_match(
    first: list[Any],
    second: list[Any],
    tolerance: float = 1e-9,
) -> bool:
    if len(first) != len(second):
        return False

    return all(
        _numbers_equal(a, b, tolerance)
        for a, b in zip(first, second)
    )


def compare_xdf_table_core(
    xdf_name: str,
    reference_bin: str,
    comparison_bin: str,
    item_index: int,
    item_type: str = "all",
    change_tolerance: float = 1e-9,
) -> dict[str, Any]:
    """
    Compare the same XDFTABLE between two approved BIN files.

    This function is read-only. It checks map identity, axes and
    dimensions before calculating cell-by-cell differences.
    """
    if change_tolerance < 0:
        raise ValueError("change_tolerance cannot be negative.")

    reference = read_xdf_table_core(
        xdf_name=xdf_name,
        bin_name=reference_bin,
        item_index=item_index,
        item_type=item_type,
    )

    comparison = read_xdf_table_core(
        xdf_name=xdf_name,
        bin_name=comparison_bin,
        item_index=item_index,
        item_type=item_type,
    )

    if reference["item_type"] != comparison["item_type"]:
        raise ValueError("The decoded item types do not match.")

    if reference["title"] != comparison["title"]:
        raise ValueError("The decoded map titles do not match.")

    reference_x = reference["x_axis"]["values"]
    comparison_x = comparison["x_axis"]["values"]
    reference_y = reference["y_axis"]["values"]
    comparison_y = comparison["y_axis"]["values"]

    x_axes_match = _sequences_match(reference_x, comparison_x)
    y_axes_match = _sequences_match(reference_y, comparison_y)

    reference_matrix = reference["z_matrix"]
    comparison_matrix = comparison["z_matrix"]

    reference_rows = len(reference_matrix)
    comparison_rows = len(comparison_matrix)

    reference_columns = (
        len(reference_matrix[0]) if reference_matrix else 0
    )
    comparison_columns = (
        len(comparison_matrix[0]) if comparison_matrix else 0
    )

    dimensions_match = (
        reference_rows == comparison_rows
        and reference_columns == comparison_columns
    )

    if not dimensions_match:
        raise ValueError(
            "The map dimensions differ between the two BIN files."
        )

    if not x_axes_match or not y_axes_match:
        raise ValueError(
            "The map axes differ between the two BIN files. "
            "Comparison is stopped to avoid aligning unrelated cells."
        )

    absolute_difference: list[list[float]] = []
    percentage_difference: list[list[float | None]] = []
    changed_cells: list[dict[str, Any]] = []

    maximum_absolute_change = 0.0
    maximum_percentage_change: float | None = None

    for row_index in range(reference_rows):
        absolute_row: list[float] = []
        percentage_row: list[float | None] = []

        for column_index in range(reference_columns):
            old_value = float(reference_matrix[row_index][column_index])
            new_value = float(comparison_matrix[row_index][column_index])
            difference = new_value - old_value

            absolute_row.append(difference)
            maximum_absolute_change = max(
                maximum_absolute_change,
                abs(difference),
            )

            if old_value == 0:
                percentage = None if new_value == 0 else None
            else:
                percentage = (difference / abs(old_value)) * 100.0
                if maximum_percentage_change is None:
                    maximum_percentage_change = abs(percentage)
                else:
                    maximum_percentage_change = max(
                        maximum_percentage_change,
                        abs(percentage),
                    )

            percentage_row.append(percentage)

            if abs(difference) > change_tolerance:
                changed_cells.append(
                    {
                        "row_index": row_index,
                        "column_index": column_index,
                        "x": reference_x[column_index],
                        "y": reference_y[row_index],
                        "reference_value": old_value,
                        "comparison_value": new_value,
                        "absolute_difference": difference,
                        "percentage_difference": percentage,
                    }
                )

        absolute_difference.append(absolute_row)
        percentage_difference.append(percentage_row)

    total_cells = reference_rows * reference_columns
    changed_cell_count = len(changed_cells)

    return {
        "xdf_name": xdf_name,
        "item_index": item_index,
        "item_type_filter": item_type,
        "title": reference["title"],
        "description": reference.get("description"),
        "reference_bin": reference_bin,
        "comparison_bin": comparison_bin,
        "reference_bin_sha256": reference["bin_sha256"],
        "comparison_bin_sha256": comparison["bin_sha256"],
        "x_axis": reference["x_axis"],
        "y_axis": reference["y_axis"],
        "z_metadata": reference["z_axis"]["metadata"],
        "reference_matrix": reference_matrix,
        "comparison_matrix": comparison_matrix,
        "absolute_difference_matrix": absolute_difference,
        "percentage_difference_matrix": percentage_difference,
        "axes_match": {
            "x": x_axes_match,
            "y": y_axes_match,
        },
        "dimensions_match": dimensions_match,
        "summary": {
            "total_cells": total_cells,
            "changed_cells": changed_cell_count,
            "unchanged_cells": total_cells - changed_cell_count,
            "changed_percentage": (
                round(changed_cell_count / total_cells * 100.0, 4)
                if total_cells
                else 0.0
            ),
            "maximum_absolute_change": maximum_absolute_change,
            "maximum_percentage_change": maximum_percentage_change,
            "files_identical_for_this_map": changed_cell_count == 0,
        },
        "changed_cells": changed_cells,
        "change_tolerance": change_tolerance,
        "read_only_operation": True,
    }
