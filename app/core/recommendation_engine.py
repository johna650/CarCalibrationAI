from __future__ import annotations

from collections import defaultdict
from typing import Any

from .log_analysis import build_log_diagnostic_report_core
from .xdf import search_xdf_items_core


CATEGORY_RULES: dict[str, dict[str, Any]] = {
    "boost_tracking": {
        "map_queries": [
            "LDRXN",
            "KFLDRL",
            "KFLDIMX",
            "KFLDRQ",
            "KFLDRX",
            "KFMIRL",
            "KFMIOP",
        ],
        "hardware_checks": [
            "Pressure-test the charge system and control hoses.",
            "Verify N75 plumbing, operation and electrical connection.",
            "Verify wastegate actuator preload and mechanical movement.",
            "Confirm requested and actual pressure use the same absolute-pressure basis.",
        ],
        "calibration_checks": [
            "Compare requested load, requested pressure and actual pressure over RPM.",
            "Review load limits before changing boost-control maps.",
            "Review base and maximum wastegate-duty maps only after hardware is verified.",
            "Check whether throttle closure or torque intervention coincides with the pressure error.",
        ],
        "required_evidence": [
            "A clean full-load pull in one gear with stable pedal input.",
            "Requested and actual absolute pressure.",
            "Requested and actual load.",
            "Wastegate duty, throttle angle, RPM and barometric pressure.",
        ],
    },
    "lambda_tracking": {
        "map_queries": [
            "LAMFA",
            "KFLBTS",
            "KFKHFM",
            "KRKTE",
            "TVUB",
            "KFLF",
        ],
        "hardware_checks": [
            "Verify fuel pressure under load.",
            "Verify pump voltage and delivery capacity.",
            "Check injector condition, injector headroom and wiring.",
            "Check for intake, boost and exhaust leaks affecting mixture measurement.",
            "Confirm the wideband reading against the ECU lambda signal.",
        ],
        "calibration_checks": [
            "Compare requested lambda from driver request and component protection.",
            "Check whether the ECU is requesting enrichment but actual lambda remains lean.",
            "Review MAF scaling and injector characterization only with supporting measurements.",
            "Do not increase boost or load while lean tracking remains unresolved.",
        ],
        "required_evidence": [
            "Requested and actual lambda during a clean pull.",
            "Fuel pressure and pump voltage under load when possible.",
            "MAF, injector time/duty, RPM, load and boost.",
            "Confirmation that lambda channels are correctly scaled.",
        ],
    },
    "throttle_intervention": {
        "map_queries": [
            "KFMIRL",
            "KFMIOP",
            "LDRXN",
            "KFPED",
            "KFMIZUOF",
            "KFMIZUFIL",
        ],
        "hardware_checks": [
            "Confirm the throttle body and pedal sensors operate smoothly.",
            "Check whether traction or stability control was active.",
        ],
        "calibration_checks": [
            "Determine whether closure follows boost overshoot or load-limit intervention.",
            "Review torque-model consistency between requested torque, load and indicated torque.",
            "Compare KFMIRL and KFMIOP consistency before altering either map.",
            "Check all relevant load and torque limiters before raising driver demand.",
        ],
        "required_evidence": [
            "Pedal position, throttle angle, requested and actual load.",
            "Requested and actual boost.",
            "Torque intervention flags if available.",
            "A pull without wheelspin or traction-control intervention.",
        ],
    },
    "ignition_correction": {
        "map_queries": [
            "KFZW",
            "KFZW2",
            "KFTARX",
            "KFTARXZK",
            "KFNW",
        ],
        "hardware_checks": [
            "Verify fuel quality and octane suitability.",
            "Inspect spark plugs, plug gap and coil performance.",
            "Check charge temperature and cooling-system behavior.",
            "Resolve mixture or boost-control faults before altering ignition.",
        ],
        "calibration_checks": [
            "Identify the RPM/load cells where correction occurs.",
            "Compare base ignition with intake-temperature and other correction maps.",
            "Avoid adding advance where correction is already present.",
            "Treat repeated cylinder-specific correction as a possible hardware issue.",
        ],
        "required_evidence": [
            "Cylinder-specific correction, base/overall ignition angle, RPM and load.",
            "Actual lambda and boost during the same event.",
            "Intake-air temperature and fuel information.",
            "Repeated pulls showing whether the event is reproducible.",
        ],
    },
    "data_quality": {
        "map_queries": [],
        "hardware_checks": [],
        "calibration_checks": [
            "Record a clean, continuous pull before drawing calibration conclusions.",
        ],
        "required_evidence": [
            "Stable high pedal input from low-to-high RPM in one gear.",
            "No manual throttle lift during the analysis interval.",
        ],
    },
}


def _map_short_name(title: str | None) -> str | None:
    if not title:
        return None

    if title.startswith("(") and ")" in title:
        return title[1:title.index(")")].strip()

    return title.split()[0] if title.split() else None


def _find_maps_for_queries(
    xdf_name: str,
    queries: list[str],
    maximum_per_query: int = 10,
) -> list[dict[str, Any]]:
    found: dict[tuple[int, str], dict[str, Any]] = {}

    for query in queries:
        result = search_xdf_items_core(
            xdf_name=xdf_name,
            query=query,
            item_type="all",
            maximum_results=maximum_per_query,
        )

        for item in result["results"]:
            key = (item["item_index"], item["item_type"])
            entry = found.setdefault(
                key,
                {
                    "item_index": item["item_index"],
                    "item_type": item["item_type"],
                    "title": item.get("title"),
                    "short_name": _map_short_name(item.get("title")),
                    "matched_queries": [],
                    "axes": item.get("axes", []),
                },
            )

            if query not in entry["matched_queries"]:
                entry["matched_queries"].append(query)

    return sorted(
        found.values(),
        key=lambda item: (
            item["item_index"],
            item.get("title") or "",
        ),
    )


def _priority_score(
    severity: str,
    confidence: str,
) -> int:
    severity_score = {
        "warning": 30,
        "notice": 15,
        "info": 5,
    }.get(severity, 0)

    confidence_score = {
        "high": 20,
        "medium": 10,
        "low": 5,
    }.get(confidence, 0)

    return severity_score + confidence_score


def build_calibration_recommendation_report_core(
    log_name: str,
    xdf_name: str,
    minimum_segment_duration_s: float = 1.0,
) -> dict[str, Any]:
    """
    Connect ME7 log findings to relevant calibration and hardware checks.

    This produces evidence-based investigation guidance. It does not
    calculate exact map values and does not create a proposal.
    """
    diagnostic = build_log_diagnostic_report_core(
        log_name=log_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
    )

    grouped_findings: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for finding in diagnostic["findings"]:
        grouped_findings[finding["category"]].append(finding)

    recommendation_groups: list[dict[str, Any]] = []

    for category, findings in grouped_findings.items():
        rule = CATEGORY_RULES.get(category)

        if rule is None:
            continue

        relevant_maps = _find_maps_for_queries(
            xdf_name=xdf_name,
            queries=rule["map_queries"],
        )

        highest_score = max(
            (
                _priority_score(
                    finding.get("severity", ""),
                    finding.get("confidence", ""),
                )
                for finding in findings
            ),
            default=0,
        )

        priority = (
            "high"
            if highest_score >= 45
            else "medium"
            if highest_score >= 25
            else "low"
        )

        recommendation_groups.append(
            {
                "category": category,
                "priority": priority,
                "findings": findings,
                "hardware_checks": rule["hardware_checks"],
                "calibration_checks": rule["calibration_checks"],
                "required_evidence_before_exact_values": (
                    rule["required_evidence"]
                ),
                "relevant_maps_found_in_xdf": relevant_maps,
                "exact_values_recommended": False,
                "automatic_proposal_created": False,
            }
        )

    recommendation_groups.sort(
        key=lambda item: {
            "high": 0,
            "medium": 1,
            "low": 2,
        }.get(item["priority"], 3)
    )

    readiness_reasons = []

    if not diagnostic["segments"]:
        readiness_reasons.append(
            "No qualifying high-load segment was detected."
        )

    warning_findings = [
        finding
        for finding in diagnostic["findings"]
        if finding.get("severity") == "warning"
    ]

    if warning_findings:
        readiness_reasons.append(
            "Safety-relevant findings must be resolved or explained."
        )

    if len(diagnostic["segments"]) < 2:
        readiness_reasons.append(
            "Repeatability has not been demonstrated across multiple clean segments."
        )

    exact_value_readiness = {
        "ready": len(readiness_reasons) == 0,
        "reasons_not_ready": readiness_reasons,
        "policy": (
            "Exact map values require repeatable clean data, verified "
            "signal scaling, hardware confidence, and an identified map "
            "mechanism. This report does not bypass those requirements."
        ),
    }

    return {
        "report_type": "guided_calibration_recommendation",
        "log_name": log_name,
        "xdf_name": xdf_name,
        "diagnostic_summary": diagnostic["log_summary"],
        "segment_count": len(diagnostic["segments"]),
        "recommendation_groups": recommendation_groups,
        "exact_value_readiness": exact_value_readiness,
        "next_measurement_plan": _build_measurement_plan(
            recommendation_groups
        ),
        "safety": {
            "exact_map_values_generated": False,
            "proposal_generated": False,
            "bin_write_performed": False,
            "candidate_bin_created": False,
        },
        "read_only_operation": True,
    }


def _build_measurement_plan(
    groups: list[dict[str, Any]],
) -> list[str]:
    ordered: list[str] = []

    for group in groups:
        for item in group["required_evidence_before_exact_values"]:
            if item not in ordered:
                ordered.append(item)

    if not ordered:
        ordered.append(
            "Record a clean high-load pull with RPM, pedal, throttle, "
            "requested/actual load, requested/actual boost, lambda, "
            "wastegate duty and ignition correction."
        )

    return ordered
