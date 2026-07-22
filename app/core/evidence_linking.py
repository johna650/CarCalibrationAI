from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from .decoder import read_xdf_table_core
from .log_analysis import build_log_diagnostic_report_core, read_me7_log_core
from .recommendation_engine import (
    CATEGORY_RULES,
    build_calibration_recommendation_report_core,
)


def _nearest_index(values: list[Any], target: float) -> int | None:
    numeric = []

    for index, value in enumerate(values):
        try:
            numeric.append((index, float(value)))
        except (TypeError, ValueError):
            continue

    if not numeric:
        return None

    return min(
        numeric,
        key=lambda item: abs(item[1] - target),
    )[0]


def _segment_rows(
    rows: list[dict[str, float]],
    start_index: int,
    end_index: int,
) -> list[dict[str, float]]:
    return rows[start_index:end_index + 1]


def _range(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"minimum": None, "maximum": None, "mean": None}

    return {
        "minimum": min(values),
        "maximum": max(values),
        "mean": sum(values) / len(values),
    }


def _extract_segment_context(
    segment: dict[str, Any],
    rows: list[dict[str, float]],
) -> dict[str, Any]:
    selected = _segment_rows(
        rows,
        int(segment["start_index"]),
        int(segment["end_index"]),
    )

    def values(signal: str) -> list[float]:
        return [
            float(row[signal])
            for row in selected
            if signal in row and math.isfinite(float(row[signal]))
        ]

    return {
        "segment_id": segment["segment_id"],
        "start_time_s": segment["start_time_s"],
        "end_time_s": segment["end_time_s"],
        "duration_s": segment["duration_s"],
        "rpm": _range(values("rpm")),
        "load_actual_pct": _range(values("load_actual_pct")),
        "load_requested_pct": _range(values("load_requested_pct")),
        "boost_actual_mbar_abs": _range(
            values("boost_actual_mbar_abs")
        ),
        "boost_requested_mbar_abs": _range(
            values("boost_requested_mbar_abs")
        ),
        "lambda_actual": _range(values("lambda_actual")),
        "lambda_requested": _range(values("lambda_requested")),
        "wastegate_duty_pct": _range(
            values("wastegate_duty_pct")
        ),
        "throttle_pct": _range(values("throttle_pct")),
        "pedal_pct": _range(values("pedal_pct")),
        "iat_c": _range(values("iat_c")),
    }


def _candidate_axis_targets(
    map_data: dict[str, Any],
    context: dict[str, Any],
) -> tuple[float | None, float | None]:
    x_units = str(
        map_data["x_axis"]["metadata"].get("units") or ""
    ).lower()
    y_units = str(
        map_data["y_axis"]["metadata"].get("units") or ""
    ).lower()

    rpm_target = context["rpm"]["mean"]
    load_target = (
        context["load_actual_pct"]["mean"]
        or context["load_requested_pct"]["mean"]
    )

    def target_for_units(units: str) -> float | None:
        if "u/min" in units or "rpm" in units or "1/min" in units:
            return rpm_target
        if "%" in units or "load" in units:
            return load_target
        return None

    return target_for_units(x_units), target_for_units(y_units)


def _map_evidence(
    xdf_name: str,
    bin_name: str,
    map_item: dict[str, Any],
    segment_context: dict[str, Any],
) -> dict[str, Any]:
    item_index = int(map_item["item_index"])

    try:
        decoded = read_xdf_table_core(
            xdf_name=xdf_name,
            bin_name=bin_name,
            item_index=item_index,
            item_type="all",
        )
    except Exception as exc:
        return {
            "item_index": item_index,
            "title": map_item.get("title"),
            "short_name": map_item.get("short_name"),
            "decoded": False,
            "error": str(exc),
        }

    x_values = decoded["x_axis"]["values"]
    y_values = decoded["y_axis"]["values"]

    x_target, y_target = _candidate_axis_targets(
        decoded,
        segment_context,
    )

    x_index = (
        _nearest_index(x_values, x_target)
        if x_target is not None
        else None
    )

    if len(y_values) == 1:
        y_index = 0
    else:
        y_index = (
            _nearest_index(y_values, y_target)
            if y_target is not None
            else None
        )

    selected_cell = None

    if x_index is not None and y_index is not None:
        selected_cell = {
            "row_index": y_index,
            "column_index": x_index,
            "x": x_values[x_index],
            "y": y_values[y_index],
            "current_value": decoded["z_matrix"][y_index][x_index],
        }

    return {
        "item_index": item_index,
        "title": decoded.get("title"),
        "short_name": map_item.get("short_name"),
        "decoded": True,
        "x_axis": {
            "units": decoded["x_axis"]["metadata"].get("units"),
            "target": x_target,
            "nearest_index": x_index,
            "nearest_value": (
                x_values[x_index] if x_index is not None else None
            ),
        },
        "y_axis": {
            "units": decoded["y_axis"]["metadata"].get("units"),
            "target": y_target,
            "nearest_index": y_index,
            "nearest_value": (
                y_values[y_index] if y_index is not None else None
            ),
        },
        "selected_cell": selected_cell,
        "z_units": decoded["z_axis"]["metadata"].get("units"),
        "map_dimensions": decoded["dimension_consistency"],
    }


def _classify_action(
    category: str,
    findings: list[dict[str, Any]],
    segment_count: int,
) -> dict[str, Any]:
    warning_present = any(
        finding.get("severity") == "warning"
        for finding in findings
    )

    if category in {
        "boost_tracking",
        "lambda_tracking",
        "ignition_correction",
    } and warning_present:
        return {
            "decision": "investigation_only",
            "reason": (
                "Safety-relevant evidence is present. Resolve or explain "
                "the underlying cause before proposing calibration values."
            ),
        }

    if segment_count < 2:
        return {
            "decision": "investigation_only",
            "reason": (
                "The behavior has not been demonstrated across at least "
                "two qualifying segments."
            ),
        }

    if category == "throttle_intervention":
        return {
            "decision": "investigation_only",
            "reason": (
                "Throttle closure can be caused by torque intervention, "
                "boost control, traction control, or hardware behavior; "
                "the mechanism must be identified first."
            ),
        }

    if not findings:
        return {
            "decision": "no_calibration_change",
            "reason": "No supporting diagnostic finding is available.",
        }

    return {
        "decision": "conservative_proposal_eligible",
        "reason": (
            "The evidence is repeatable and no safety-blocking rule was "
            "triggered. A separate value-calculation step is still required."
        ),
    }


def build_evidence_linked_recommendation_core(
    log_name: str,
    xdf_name: str,
    bin_name: str,
    minimum_segment_duration_s: float = 1.0,
    maximum_maps_per_category: int = 6,
) -> dict[str, Any]:
    """
    Link diagnostic findings to exact log regions and current map cells.

    This is read-only. No exact values, proposals or BIN writes are made.
    """
    if not isinstance(maximum_maps_per_category, int):
        raise ValueError(
            "maximum_maps_per_category must be an integer."
        )

    if not 1 <= maximum_maps_per_category <= 25:
        raise ValueError(
            "maximum_maps_per_category must be between 1 and 25."
        )

    diagnostic = build_log_diagnostic_report_core(
        log_name=log_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
    )

    guided = build_calibration_recommendation_report_core(
        log_name=log_name,
        xdf_name=xdf_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
    )

    parsed_log = read_me7_log_core(log_name)
    rows = parsed_log["rows"]

    segments_by_id = {
        int(segment["segment_id"]): segment
        for segment in diagnostic["segments"]
    }

    findings_by_category: dict[str, list[dict[str, Any]]] = (
        defaultdict(list)
    )

    for finding in diagnostic["findings"]:
        findings_by_category[finding["category"]].append(finding)

    packages = []

    for group in guided["recommendation_groups"]:
        category = group["category"]
        findings = findings_by_category.get(category, [])

        segment_ids = sorted(
            {
                int(finding["segment_id"])
                for finding in findings
                if finding.get("segment_id") is not None
            }
        )

        contexts = [
            _extract_segment_context(
                segments_by_id[segment_id],
                rows,
            )
            for segment_id in segment_ids
            if segment_id in segments_by_id
        ]

        primary_context = contexts[0] if contexts else None

        maps = []

        if primary_context is not None:
            for map_item in group[
                "relevant_maps_found_in_xdf"
            ][:maximum_maps_per_category]:
                maps.append(
                    _map_evidence(
                        xdf_name=xdf_name,
                        bin_name=bin_name,
                        map_item=map_item,
                        segment_context=primary_context,
                    )
                )

        decision = _classify_action(
            category=category,
            findings=findings,
            segment_count=len(contexts),
        )

        packages.append(
            {
                "category": category,
                "priority": group["priority"],
                "findings": findings,
                "segment_contexts": contexts,
                "relevant_map_evidence": maps,
                "hardware_checks": group["hardware_checks"],
                "calibration_checks": group["calibration_checks"],
                "decision": decision,
                "exact_values_generated": False,
                "proposal_generated": False,
            }
        )

    return {
        "report_type": "evidence_linked_calibration_recommendation",
        "log_name": log_name,
        "xdf_name": xdf_name,
        "bin_name": bin_name,
        "packages": packages,
        "summary": {
            "package_count": len(packages),
            "investigation_only": sum(
                1
                for package in packages
                if package["decision"]["decision"]
                == "investigation_only"
            ),
            "proposal_eligible": sum(
                1
                for package in packages
                if package["decision"]["decision"]
                == "conservative_proposal_eligible"
            ),
            "no_change": sum(
                1
                for package in packages
                if package["decision"]["decision"]
                == "no_calibration_change"
            ),
        },
        "safety": {
            "exact_map_values_generated": False,
            "proposal_generated": False,
            "bin_write_performed": False,
            "candidate_bin_created": False,
        },
        "read_only_operation": True,
    }
