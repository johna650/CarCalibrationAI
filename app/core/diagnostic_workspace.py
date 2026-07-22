from __future__ import annotations

from typing import Any

from .evidence_linking import build_evidence_linked_recommendation_core
from .log_analysis import read_me7_log_core


def build_diagnostic_case_workspace_core(
    log_name: str,
    xdf_name: str,
    bin_name: str,
    minimum_segment_duration_s: float = 1.0,
    maximum_maps_per_category: int = 5,
) -> dict[str, Any]:
    """
    Build one unified read-only diagnostic case.

    The result combines:
    - parsed log metadata;
    - detected segments;
    - findings;
    - evidence-linked maps/cells;
    - action decisions.

    No exact values, proposals or BIN writes are generated.
    """
    evidence = build_evidence_linked_recommendation_core(
        log_name=log_name,
        xdf_name=xdf_name,
        bin_name=bin_name,
        minimum_segment_duration_s=minimum_segment_duration_s,
        maximum_maps_per_category=maximum_maps_per_category,
    )

    parsed_log = read_me7_log_core(log_name)

    segment_lookup: dict[int, dict[str, Any]] = {}

    for package in evidence["packages"]:
        for context in package["segment_contexts"]:
            segment_id = int(context["segment_id"])
            segment = segment_lookup.setdefault(
                segment_id,
                {
                    "segment_id": segment_id,
                    "context": context,
                    "packages": [],
                    "finding_count": 0,
                    "highest_priority": "low",
                    "decisions": [],
                },
            )

            segment["packages"].append(
                {
                    "category": package["category"],
                    "priority": package["priority"],
                    "findings": package["findings"],
                    "decision": package["decision"],
                    "relevant_map_evidence": package[
                        "relevant_map_evidence"
                    ],
                    "hardware_checks": package["hardware_checks"],
                    "calibration_checks": package["calibration_checks"],
                }
            )
            segment["finding_count"] += len(package["findings"])
            segment["decisions"].append(
                package["decision"]["decision"]
            )

            priority_rank = {"high": 3, "medium": 2, "low": 1}
            if priority_rank.get(package["priority"], 0) > priority_rank.get(
                segment["highest_priority"], 0
            ):
                segment["highest_priority"] = package["priority"]

    segments = sorted(
        segment_lookup.values(),
        key=lambda item: item["segment_id"],
    )

    for segment in segments:
        if "investigation_only" in segment["decisions"]:
            segment["overall_decision"] = "investigation_only"
        elif "conservative_proposal_eligible" in segment["decisions"]:
            segment["overall_decision"] = (
                "conservative_proposal_eligible"
            )
        else:
            segment["overall_decision"] = "no_calibration_change"

    top_actions = []

    for package in evidence["packages"]:
        decision = package["decision"]["decision"]
        category = package["category"]

        if decision == "investigation_only":
            action = (
                package["hardware_checks"][0]
                if package["hardware_checks"]
                else package["calibration_checks"][0]
                if package["calibration_checks"]
                else package["decision"]["reason"]
            )
        elif decision == "conservative_proposal_eligible":
            action = (
                "Review the linked map cells and prepare a separate "
                "conservative proposal."
            )
        else:
            action = "No calibration change is currently justified."

        top_actions.append(
            {
                "priority": package["priority"],
                "category": category,
                "decision": decision,
                "action": action,
            }
        )

    priority_order = {"high": 0, "medium": 1, "low": 2}
    top_actions.sort(
        key=lambda item: (
            priority_order.get(item["priority"], 3),
            item["category"],
        )
    )

    return {
        "case_type": "diagnostic_case_workspace",
        "log_name": log_name,
        "xdf_name": xdf_name,
        "bin_name": bin_name,
        "log_summary": {
            "sample_count": parsed_log["sample_count"],
            "duration_s": parsed_log["duration_s"],
            "estimated_sample_rate_hz": (
                parsed_log["estimated_sample_rate_hz"]
            ),
            "available_signals": parsed_log["available_signals"],
        },
        "segments": segments,
        "packages_without_segment": [
            package
            for package in evidence["packages"]
            if not package["segment_contexts"]
        ],
        "top_actions": top_actions[:5],
        "summary": {
            "segment_count": len(segments),
            "package_count": len(evidence["packages"]),
            "investigation_only": evidence["summary"][
                "investigation_only"
            ],
            "proposal_eligible": evidence["summary"][
                "proposal_eligible"
            ],
            "no_change": evidence["summary"]["no_change"],
        },
        "safety": evidence["safety"],
        "read_only_operation": True,
    }
