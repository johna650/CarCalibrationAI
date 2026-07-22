from __future__ import annotations

import json
import math
import os
import re
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .decoder import read_xdf_table_core
from .files import calculate_sha256, resolve_bin_file, resolve_xdf_file
from .paths import PROJECT_ROOT


PROPOSAL_ROOT = PROJECT_ROOT / "audit" / "proposals"

ALLOWED_STATUSES = {"draft", "approved", "rejected"}
ALLOWED_STATUS_TRANSITIONS = {
    "draft": {"approved", "rejected"},
    "approved": set(),
    "rejected": set(),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_slug(value: str, maximum_length: int = 60) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    cleaned = cleaned.strip("._-")
    return (cleaned or "proposal")[:maximum_length]


def _parse_optional_float(value: Any) -> float | None:
    if value is None:
        return None

    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None

    return parsed if math.isfinite(parsed) else None


def _numbers_match(
    first: Any,
    second: Any,
    tolerance: float,
) -> bool:
    try:
        return abs(float(first) - float(second)) <= tolerance
    except (TypeError, ValueError):
        return first == second


def _find_axis_index(
    values: list[Any],
    requested_value: Any,
    tolerance: float,
    axis_name: str,
) -> int:
    matches = [
        index
        for index, value in enumerate(values)
        if _numbers_match(value, requested_value, tolerance)
    ]

    if not matches:
        raise ValueError(
            f"No {axis_name}-axis value matches {requested_value!r}."
        )

    if len(matches) > 1:
        raise ValueError(
            f"The {axis_name}-axis value {requested_value!r} is ambiguous."
        )

    return matches[0]


def _resolve_change_location(
    change: dict[str, Any],
    x_values: list[Any],
    y_values: list[Any],
    axis_tolerance: float,
) -> tuple[int, int]:
    row_index = change.get("row_index")
    column_index = change.get("column_index")

    if row_index is not None or column_index is not None:
        if not isinstance(row_index, int) or not isinstance(column_index, int):
            raise ValueError(
                "row_index and column_index must both be integers."
            )
        return row_index, column_index

    if "x" not in change:
        raise ValueError(
            "Each change must provide row_index/column_index or an x value."
        )

    column_index = _find_axis_index(
        x_values,
        change["x"],
        axis_tolerance,
        "X",
    )

    if len(y_values) == 1 and change.get("y") is None:
        row_index = 0
    else:
        if "y" not in change:
            raise ValueError(
                "A y value is required for maps with multiple rows."
            )

        row_index = _find_axis_index(
            y_values,
            change["y"],
            axis_tolerance,
            "Y",
        )

    return row_index, column_index


def _adjacent_locations(
    row_index: int,
    column_index: int,
    rows: int,
    columns: int,
) -> list[tuple[int, int]]:
    locations = []

    for row_delta, column_delta in (
        (-1, 0),
        (1, 0),
        (0, -1),
        (0, 1),
    ):
        row = row_index + row_delta
        column = column_index + column_delta

        if 0 <= row < rows and 0 <= column < columns:
            locations.append((row, column))

    return locations


def build_map_proposal_core(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    changes: list[dict[str, Any]],
    item_type: str = "all",
    title: str | None = None,
    rationale: str = "",
    created_by: str = "user",
    value_tolerance: float = 1e-9,
    axis_tolerance: float = 1e-6,
    relative_change_warning_percent: float = 10.0,
    neighbour_jump_warning_percent: float = 20.0,
) -> dict[str, Any]:
    """
    Build and validate a structured calibration proposal in memory.

    No BIN data is modified. The proposal contains the original matrix,
    proposed matrix, validated changes and mechanical review warnings.
    """
    if not isinstance(changes, list) or not changes:
        raise ValueError("changes must be a non-empty list.")

    if value_tolerance < 0 or axis_tolerance < 0:
        raise ValueError("Tolerances cannot be negative.")

    if relative_change_warning_percent < 0:
        raise ValueError(
            "relative_change_warning_percent cannot be negative."
        )

    if neighbour_jump_warning_percent < 0:
        raise ValueError(
            "neighbour_jump_warning_percent cannot be negative."
        )

    decoded = read_xdf_table_core(
        xdf_name=xdf_name,
        bin_name=bin_name,
        item_index=item_index,
        item_type=item_type,
    )

    original_matrix = decoded["z_matrix"]
    proposed_matrix = deepcopy(original_matrix)
    x_values = decoded["x_axis"]["values"]
    y_values = decoded["y_axis"]["values"]

    rows = len(original_matrix)
    columns = len(original_matrix[0]) if original_matrix else 0

    if rows == 0 or columns == 0:
        raise ValueError("The decoded map has no cells.")

    z_metadata = decoded["z_axis"]["metadata"]
    defined_minimum = _parse_optional_float(z_metadata.get("minimum"))
    defined_maximum = _parse_optional_float(z_metadata.get("maximum"))

    validated_changes: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    used_locations: set[tuple[int, int]] = set()

    for change_number, change in enumerate(changes, start=1):
        if not isinstance(change, dict):
            raise ValueError(
                f"Change {change_number} must be an object/dictionary."
            )

        row_index, column_index = _resolve_change_location(
            change,
            x_values,
            y_values,
            axis_tolerance,
        )

        if not 0 <= row_index < rows:
            raise ValueError(
                f"Change {change_number}: row_index {row_index} "
                f"is outside 0..{rows - 1}."
            )

        if not 0 <= column_index < columns:
            raise ValueError(
                f"Change {change_number}: column_index {column_index} "
                f"is outside 0..{columns - 1}."
            )

        location = (row_index, column_index)

        if location in used_locations:
            raise ValueError(
                f"Cell row {row_index}, column {column_index} "
                f"is changed more than once."
            )

        used_locations.add(location)

        current_value = float(original_matrix[row_index][column_index])
        expected_current = change.get("current_value")

        if (
            expected_current is not None
            and not _numbers_match(
                current_value,
                expected_current,
                value_tolerance,
            )
        ):
            raise ValueError(
                f"Change {change_number}: expected current value "
                f"{expected_current!r}, but the selected BIN contains "
                f"{current_value!r}."
            )

        if "proposed_value" not in change:
            raise ValueError(
                f"Change {change_number} has no proposed_value."
            )

        try:
            proposed_value = float(change["proposed_value"])
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Change {change_number}: proposed_value must be numeric."
            ) from exc

        if not math.isfinite(proposed_value):
            raise ValueError(
                f"Change {change_number}: proposed_value must be finite."
            )

        absolute_difference = proposed_value - current_value
        percentage_difference = (
            absolute_difference / abs(current_value) * 100.0
            if current_value != 0
            else None
        )

        proposed_matrix[row_index][column_index] = proposed_value

        validated_change = {
            "change_number": change_number,
            "row_index": row_index,
            "column_index": column_index,
            "x": x_values[column_index],
            "y": y_values[row_index],
            "current_value": current_value,
            "proposed_value": proposed_value,
            "absolute_difference": absolute_difference,
            "percentage_difference": percentage_difference,
            "reason": str(change.get("reason") or "").strip(),
        }
        validated_changes.append(validated_change)

        if (
            percentage_difference is not None
            and abs(percentage_difference)
            > relative_change_warning_percent
        ):
            warnings.append(
                {
                    "severity": "warning",
                    "code": "large_relative_change",
                    "change_number": change_number,
                    "message": (
                        f"Relative change is "
                        f"{percentage_difference:.3f}%, exceeding the "
                        f"{relative_change_warning_percent:.3f}% "
                        f"review threshold."
                    ),
                }
            )

        if (
            defined_minimum is not None
            and proposed_value < defined_minimum
        ):
            warnings.append(
                {
                    "severity": "warning",
                    "code": "below_xdf_minimum",
                    "change_number": change_number,
                    "message": (
                        f"Proposed value {proposed_value} is below the "
                        f"XDF minimum {defined_minimum}."
                    ),
                }
            )

        if (
            defined_maximum is not None
            and proposed_value > defined_maximum
        ):
            warnings.append(
                {
                    "severity": "warning",
                    "code": "above_xdf_maximum",
                    "change_number": change_number,
                    "message": (
                        f"Proposed value {proposed_value} is above the "
                        f"XDF maximum {defined_maximum}."
                    ),
                }
            )

    # Evaluate local discontinuity only after all proposed cells are applied.
    for validated_change in validated_changes:
        row_index = validated_change["row_index"]
        column_index = validated_change["column_index"]
        change_number = validated_change["change_number"]

        for neighbour_row, neighbour_column in _adjacent_locations(
            row_index,
            column_index,
            rows,
            columns,
        ):
            original_jump = abs(
                float(original_matrix[row_index][column_index])
                - float(original_matrix[neighbour_row][neighbour_column])
            )
            proposed_jump = abs(
                float(proposed_matrix[row_index][column_index])
                - float(proposed_matrix[neighbour_row][neighbour_column])
            )

            local_scale = max(
                abs(float(original_matrix[row_index][column_index])),
                abs(float(original_matrix[neighbour_row][neighbour_column])),
                1e-12,
            )

            jump_increase_percent = (
                (proposed_jump - original_jump)
                / local_scale
                * 100.0
            )

            if jump_increase_percent > neighbour_jump_warning_percent:
                warnings.append(
                    {
                        "severity": "warning",
                        "code": "increased_neighbour_discontinuity",
                        "change_number": change_number,
                        "neighbour": {
                            "row_index": neighbour_row,
                            "column_index": neighbour_column,
                            "x": x_values[neighbour_column],
                            "y": y_values[neighbour_row],
                        },
                        "message": (
                            f"The local jump to an adjacent cell increased "
                            f"by {jump_increase_percent:.3f}% of the local "
                            f"value scale, exceeding the "
                            f"{neighbour_jump_warning_percent:.3f}% "
                            f"review threshold."
                        ),
                    }
                )

    bin_path = resolve_bin_file(bin_name)
    xdf_path = resolve_xdf_file(xdf_name)
    generated_at = _utc_now()
    proposal_id = (
        f"{datetime_compact(generated_at)}-"
        f"{_safe_slug(decoded.get('title') or 'map')}-"
        f"{uuid.uuid4().hex[:8]}"
    )

    return {
        "schema_version": "1.0",
        "proposal_id": proposal_id,
        "status": "draft",
        "generated_at_utc": generated_at,
        "updated_at_utc": generated_at,
        "created_by": created_by,
        "proposal_title": (
            title.strip()
            if isinstance(title, str) and title.strip()
            else f"Calibration proposal: {decoded.get('title') or item_index}"
        ),
        "rationale": rationale.strip(),
        "source": {
            "xdf_name": xdf_path.name,
            "xdf_sha256": calculate_sha256(xdf_path),
            "bin_name": bin_name.replace("\\", "/"),
            "bin_sha256": calculate_sha256(bin_path),
            "item_index": item_index,
            "item_type_filter": item_type,
            "map_title": decoded.get("title"),
            "map_description": decoded.get("description"),
        },
        "map": {
            "x_axis": decoded["x_axis"],
            "y_axis": decoded["y_axis"],
            "z_metadata": z_metadata,
            "original_matrix": original_matrix,
            "proposed_matrix": proposed_matrix,
            "dimensions": {
                "rows": rows,
                "columns": columns,
            },
        },
        "changes": validated_changes,
        "validation": {
            "valid": True,
            "change_count": len(validated_changes),
            "warning_count": len(warnings),
            "warnings": warnings,
            "thresholds": {
                "value_tolerance": value_tolerance,
                "axis_tolerance": axis_tolerance,
                "relative_change_warning_percent": (
                    relative_change_warning_percent
                ),
                "neighbour_jump_warning_percent": (
                    neighbour_jump_warning_percent
                ),
            },
            "bin_current_values_verified": True,
            "bin_write_performed": False,
        },
        "review_history": [
            {
                "timestamp_utc": generated_at,
                "action": "created",
                "actor": created_by,
                "note": "Proposal created and validated; no BIN write performed.",
            }
        ],
        "safety": {
            "read_only_calibration_operation": True,
            "bin_write_enabled": False,
            "candidate_bin_created": False,
            "ecu_flashing_enabled": False,
        },
    }


def datetime_compact(timestamp: str) -> str:
    return re.sub(r"[^0-9]", "", timestamp)[:14]


def _proposal_path(proposal_id: str) -> Path:
    if not isinstance(proposal_id, str) or not proposal_id.strip():
        raise ValueError("proposal_id must be a non-empty string.")

    cleaned = _safe_slug(proposal_id, maximum_length=120)

    if cleaned != proposal_id:
        raise ValueError("proposal_id contains unsupported characters.")

    root = PROPOSAL_ROOT.resolve()
    path = (root / f"{proposal_id}.json").resolve()

    if path.parent != root:
        raise ValueError("Invalid proposal path.")

    return path


def save_map_proposal_core(
    proposal: dict[str, Any],
) -> dict[str, Any]:
    """
    Save a validated proposal as a JSON audit record.

    This writes only under audit/proposals and never modifies a BIN.
    Existing proposal IDs cannot be overwritten.
    """
    if not isinstance(proposal, dict):
        raise ValueError("proposal must be a dictionary.")

    proposal_id = proposal.get("proposal_id")
    path = _proposal_path(proposal_id)

    if proposal.get("status") != "draft":
        raise ValueError("Only draft proposals can be saved initially.")

    if not proposal.get("validation", {}).get("valid"):
        raise ValueError("Only valid proposals can be saved.")

    if proposal.get("safety", {}).get("bin_write_enabled"):
        raise ValueError("Unsafe proposal: bin_write_enabled must be false.")

    PROPOSAL_ROOT.mkdir(parents=True, exist_ok=True)

    if path.exists():
        raise FileExistsError(
            f"A proposal with ID '{proposal_id}' already exists."
        )

    temporary_path = path.with_suffix(".json.tmp")

    with temporary_path.open("x", encoding="utf-8") as output_file:
        json.dump(
            proposal,
            output_file,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        output_file.flush()
        os.fsync(output_file.fileno())

    temporary_path.replace(path)

    return {
        "proposal_id": proposal_id,
        "status": proposal["status"],
        "saved_path": str(path),
        "saved_at_utc": _utc_now(),
        "bin_modified": False,
        "read_only_calibration_operation": True,
    }


def read_map_proposal_core(
    proposal_id: str,
) -> dict[str, Any]:
    path = _proposal_path(proposal_id)

    if not path.is_file():
        raise FileNotFoundError(
            f"Proposal not found: {proposal_id}"
        )

    with path.open("r", encoding="utf-8") as input_file:
        proposal = json.load(input_file)

    proposal["_audit_file"] = {
        "filename": path.name,
        "sha256": calculate_sha256(path),
    }

    return proposal


def list_map_proposals_core() -> list[dict[str, Any]]:
    if not PROPOSAL_ROOT.exists():
        return []

    results = []

    for path in sorted(
        PROPOSAL_ROOT.glob("*.json"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    ):
        try:
            with path.open("r", encoding="utf-8") as input_file:
                proposal = json.load(input_file)
        except (OSError, json.JSONDecodeError):
            continue

        results.append(
            {
                "proposal_id": proposal.get("proposal_id"),
                "status": proposal.get("status"),
                "proposal_title": proposal.get("proposal_title"),
                "map_title": proposal.get("source", {}).get("map_title"),
                "bin_name": proposal.get("source", {}).get("bin_name"),
                "item_index": proposal.get("source", {}).get("item_index"),
                "change_count": proposal.get(
                    "validation", {}
                ).get("change_count"),
                "warning_count": proposal.get(
                    "validation", {}
                ).get("warning_count"),
                "generated_at_utc": proposal.get("generated_at_utc"),
                "updated_at_utc": proposal.get("updated_at_utc"),
                "filename": path.name,
            }
        )

    return results


def set_map_proposal_status_core(
    proposal_id: str,
    new_status: str,
    actor: str = "user",
    note: str = "",
) -> dict[str, Any]:
    """
    Approve or reject a saved draft proposal.

    This changes only the JSON audit record. It does not create or modify
    a calibration BIN.
    """
    requested_status = new_status.strip().lower()

    if requested_status not in ALLOWED_STATUSES:
        raise ValueError(
            "new_status must be 'draft', 'approved', or 'rejected'."
        )

    path = _proposal_path(proposal_id)

    if not path.is_file():
        raise FileNotFoundError(
            f"Proposal not found: {proposal_id}"
        )

    with path.open("r", encoding="utf-8") as input_file:
        proposal = json.load(input_file)

    current_status = proposal.get("status")

    if requested_status == current_status:
        return {
            "proposal_id": proposal_id,
            "previous_status": current_status,
            "new_status": requested_status,
            "changed": False,
            "bin_modified": False,
        }

    allowed_targets = ALLOWED_STATUS_TRANSITIONS.get(current_status, set())

    if requested_status not in allowed_targets:
        raise ValueError(
            f"Status transition from {current_status!r} to "
            f"{requested_status!r} is not permitted."
        )

    timestamp = _utc_now()
    proposal["status"] = requested_status
    proposal["updated_at_utc"] = timestamp
    proposal.setdefault("review_history", []).append(
        {
            "timestamp_utc": timestamp,
            "action": requested_status,
            "actor": actor,
            "note": note.strip(),
        }
    )

    temporary_path = path.with_suffix(".json.tmp")

    with temporary_path.open("w", encoding="utf-8") as output_file:
        json.dump(
            proposal,
            output_file,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
        output_file.flush()
        os.fsync(output_file.fileno())

    temporary_path.replace(path)

    return {
        "proposal_id": proposal_id,
        "previous_status": current_status,
        "new_status": requested_status,
        "changed": True,
        "updated_at_utc": timestamp,
        "bin_modified": False,
        "candidate_bin_created": False,
    }
