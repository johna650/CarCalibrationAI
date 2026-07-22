from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from statistics import mean
from typing import Any

from .files import calculate_sha256
from .paths import LOG_ROOT


STANDARD_SIGNAL_ALIASES: dict[str, tuple[str, ...]] = {
    "time_s": ("TIME", "TimeStamp"),
    "rpm": ("EngineSpeed", "nmot"),
    "boost_requested_mbar_abs": ("pssol_w", "BoostPressureRequested"),
    "boost_actual_mbar_abs": ("BoostPressureActual", "pvdks_w"),
    "baro_mbar": ("BaroPressure", "pus_w"),
    "load_actual_pct": ("EngineLoad", "rl_w"),
    "load_requested_pct": ("EngineLoadRequested", "rlsol_w"),
    "wastegate_duty_pct": ("WastegateDutyCycle", "ldtvm"),
    "throttle_pct": ("ThrottlePlateAngle", "wdkba"),
    "pedal_pct": ("AccelPedalPosition", "wped"),
    "lambda_requested": ("AirFuelRatioDesired", "lamsbg_w"),
    "lambda_actual": ("AirFuelRatioCurrent", "lamsoni_w"),
    "lambda_driver_request": ("TargetAFRDriverRequest", "lamfa_w"),
    "lambda_component_protection": ("LambdaPartProtection", "lambts_w"),
    "maf_g_s": ("MassAirFlow", "mshfm_w"),
    "ignition_angle_deg": ("IgnitionTimingAngleOverall", "zwout"),
    "ignition_retard_cyl1_deg": ("IgnitionRetardCyl1", "dwkrz_0"),
    "ignition_retard_cyl2_deg": ("IgnitionRetardCyl2", "dwkrz_2"),
    "ignition_retard_cyl3_deg": ("IgnitionRetardCyl3", "dwkrz_3"),
    "ignition_retard_cyl4_deg": ("IgnitionRetardCyl4", "dwkrz_1"),
    "iat_c": ("IntakeAirTemperature", "tans"),
    "coolant_c": ("CoolantTemperature", "tmot"),
    "battery_v": ("BatteryVoltage", "ub"),
}


def resolve_log_file(log_name: str) -> Path:
    if not isinstance(log_name, str) or not log_name.strip():
        raise ValueError("log_name must be a non-empty string.")

    filename = log_name.strip().replace("\\", "/")

    if "/" in filename or Path(filename).name != filename:
        raise ValueError("log_name must contain only the filename.")

    if not filename.lower().endswith(".csv"):
        raise ValueError("The requested file must have a .csv extension.")

    approved_root = LOG_ROOT.resolve()
    path = (approved_root / filename).resolve()

    if path.parent != approved_root:
        raise ValueError("The requested path is outside the logs folder.")

    if not path.is_file():
        raise FileNotFoundError(f"Log file not found: {log_name}")

    return path


def _split_csv_line(line: str) -> list[str]:
    return [item.strip().strip('"') for item in next(csv.reader([line]))]


def _unique_column_names(values: list[str]) -> list[str]:
    output: list[str] = []
    counts: dict[str, int] = {}

    for index, value in enumerate(values):
        name = value.strip() or f"unnamed_{index}"
        count = counts.get(name, 0)
        counts[name] = count + 1
        output.append(name if count == 0 else f"{name}_{count + 1}")

    return output


def inspect_me7_log_structure_core(log_name: str) -> dict[str, Any]:
    path = resolve_log_file(log_name)

    with path.open("r", encoding="utf-8", errors="replace") as source:
        lines = source.readlines()

    variable_line_index = None
    unit_line_index = None
    display_line_index = None

    for index, line in enumerate(lines):
        stripped = line.strip()

        if stripped.startswith("TimeStamp,"):
            variable_line_index = index
            unit_line_index = index + 1
        elif stripped.startswith('"TIME"'):
            display_line_index = index
            break

    if variable_line_index is None or display_line_index is None:
        raise ValueError(
            "Could not find the expected VisualME7Logger header rows."
        )

    variables = _unique_column_names(
        _split_csv_line(lines[variable_line_index])
    )
    units = _split_csv_line(lines[unit_line_index])
    display_names = _unique_column_names(
        _split_csv_line(lines[display_line_index])
    )

    column_count = max(len(variables), len(units), len(display_names))

    variables += [""] * (column_count - len(variables))
    units += [""] * (column_count - len(units))
    display_names += [""] * (column_count - len(display_names))

    columns = []

    for index in range(column_count):
        columns.append(
            {
                "index": index,
                "variable": variables[index],
                "display_name": display_names[index],
                "unit": units[index],
            }
        )

    metadata = {}

    for line in lines[:display_line_index]:
        if ":" in line:
            key, value = line.split(":", 1)
            metadata[key.strip()] = value.strip()
        elif "=" in line:
            key, value = line.split("=", 1)
            metadata[key.strip()] = value.strip()

    return {
        "log_name": path.name,
        "sha256": calculate_sha256(path),
        "metadata": metadata,
        "header": {
            "variable_line_index": variable_line_index,
            "unit_line_index": unit_line_index,
            "display_line_index": display_line_index,
            "data_line_index": display_line_index + 1,
        },
        "columns": columns,
        "read_only_operation": True,
    }


def _standard_name_for_column(
    variable: str,
    display_name: str,
) -> str | None:
    candidates = {
        variable.strip().lower(),
        display_name.strip().lower(),
    }

    for standard_name, aliases in STANDARD_SIGNAL_ALIASES.items():
        if any(alias.lower() in candidates for alias in aliases):
            return standard_name

    # The user's logger has an empty descriptive name for pssol_w.
    if variable.strip().lower() == "pssol_w":
        return "boost_requested_mbar_abs"

    return None


def read_me7_log_core(log_name: str) -> dict[str, Any]:
    structure = inspect_me7_log_structure_core(log_name)
    path = resolve_log_file(log_name)

    columns = structure["columns"]
    data_line_index = structure["header"]["data_line_index"]

    standardized_columns: dict[int, str] = {}
    signal_sources: dict[str, dict[str, Any]] = {}

    for column in columns:
        standard_name = _standard_name_for_column(
            column["variable"],
            column["display_name"],
        )

        if standard_name is None:
            continue

        standardized_columns[column["index"]] = standard_name
        signal_sources[standard_name] = column

    rows: list[dict[str, float]] = []

    with path.open("r", encoding="utf-8", errors="replace") as source:
        lines = source.readlines()[data_line_index:]

    for line in lines:
        if not line.strip():
            continue

        values = _split_csv_line(line)
        row: dict[str, float] = {}

        for column_index, standard_name in standardized_columns.items():
            if column_index >= len(values):
                continue

            raw_value = values[column_index].strip()

            try:
                numeric_value = float(raw_value)
            except ValueError:
                continue

            if math.isfinite(numeric_value):
                row[standard_name] = numeric_value

        if "time_s" in row:
            rows.append(row)

    if not rows:
        raise ValueError("No numeric log rows could be decoded.")

    times = [row["time_s"] for row in rows]
    time_deltas = [
        second - first
        for first, second in zip(times, times[1:])
        if second > first
    ]

    sample_period = mean(time_deltas) if time_deltas else None
    sample_rate = 1.0 / sample_period if sample_period else None

    return {
        "log_name": path.name,
        "sha256": structure["sha256"],
        "metadata": structure["metadata"],
        "signal_sources": signal_sources,
        "available_signals": sorted(signal_sources),
        "sample_count": len(rows),
        "start_time_s": times[0],
        "end_time_s": times[-1],
        "duration_s": times[-1] - times[0],
        "estimated_sample_period_s": sample_period,
        "estimated_sample_rate_hz": sample_rate,
        "rows": rows,
        "read_only_operation": True,
    }


def _get(row: dict[str, float], key: str) -> float | None:
    value = row.get(key)
    return float(value) if value is not None else None


def _continuous_segments(
    qualifying_indices: list[int],
    rows: list[dict[str, float]],
    maximum_gap_s: float,
) -> list[tuple[int, int]]:
    if not qualifying_indices:
        return []

    segments = []
    start = qualifying_indices[0]
    previous = qualifying_indices[0]

    for index in qualifying_indices[1:]:
        time_gap = rows[index]["time_s"] - rows[previous]["time_s"]

        if index != previous + 1 or time_gap > maximum_gap_s:
            segments.append((start, previous))
            start = index

        previous = index

    segments.append((start, previous))
    return segments


def detect_high_load_segments_core(
    log_name: str,
    minimum_pedal_pct: float = 70.0,
    minimum_throttle_pct: float = 60.0,
    minimum_rpm: float = 1800.0,
    minimum_load_pct: float = 80.0,
    minimum_duration_s: float = 1.0,
    maximum_sample_gap_s: float = 0.2,
) -> dict[str, Any]:
    log = read_me7_log_core(log_name)
    rows = log["rows"]

    qualifying = []

    for index, row in enumerate(rows):
        pedal = _get(row, "pedal_pct")
        throttle = _get(row, "throttle_pct")
        rpm = _get(row, "rpm")
        load = _get(row, "load_actual_pct")

        if None in {pedal, throttle, rpm, load}:
            continue

        if (
            pedal >= minimum_pedal_pct
            and throttle >= minimum_throttle_pct
            and rpm >= minimum_rpm
            and load >= minimum_load_pct
        ):
            qualifying.append(index)

    raw_segments = _continuous_segments(
        qualifying,
        rows,
        maximum_sample_gap_s,
    )

    segments = []

    for segment_number, (start, end) in enumerate(raw_segments, start=1):
        segment_rows = rows[start:end + 1]
        duration = (
            segment_rows[-1]["time_s"] - segment_rows[0]["time_s"]
        )

        if duration < minimum_duration_s:
            continue

        rpms = [
            row["rpm"] for row in segment_rows if "rpm" in row
        ]
        loads = [
            row["load_actual_pct"]
            for row in segment_rows
            if "load_actual_pct" in row
        ]

        segments.append(
            {
                "segment_id": len(segments) + 1,
                "start_index": start,
                "end_index": end,
                "start_time_s": segment_rows[0]["time_s"],
                "end_time_s": segment_rows[-1]["time_s"],
                "duration_s": duration,
                "sample_count": len(segment_rows),
                "start_rpm": rpms[0] if rpms else None,
                "end_rpm": rpms[-1] if rpms else None,
                "minimum_rpm": min(rpms) if rpms else None,
                "maximum_rpm": max(rpms) if rpms else None,
                "maximum_load_pct": max(loads) if loads else None,
            }
        )

    return {
        "log_name": log_name,
        "sample_count": log["sample_count"],
        "thresholds": {
            "minimum_pedal_pct": minimum_pedal_pct,
            "minimum_throttle_pct": minimum_throttle_pct,
            "minimum_rpm": minimum_rpm,
            "minimum_load_pct": minimum_load_pct,
            "minimum_duration_s": minimum_duration_s,
            "maximum_sample_gap_s": maximum_sample_gap_s,
        },
        "segments": segments,
        "read_only_operation": True,
    }


def _numeric_values(
    rows: list[dict[str, float]],
    signal: str,
) -> list[float]:
    return [
        float(row[signal])
        for row in rows
        if signal in row and math.isfinite(float(row[signal]))
    ]


def _mean_or_none(values: list[float]) -> float | None:
    return mean(values) if values else None


def _max_or_none(values: list[float]) -> float | None:
    return max(values) if values else None


def analyse_segment(
    segment: dict[str, Any],
    rows: list[dict[str, float]],
) -> dict[str, Any]:
    segment_rows = rows[
        segment["start_index"]:segment["end_index"] + 1
    ]

    boost_errors = []
    load_errors = []
    lambda_errors = []
    throttle_intervention_samples = 0

    for row in segment_rows:
        if (
            "boost_actual_mbar_abs" in row
            and "boost_requested_mbar_abs" in row
        ):
            boost_errors.append(
                row["boost_actual_mbar_abs"]
                - row["boost_requested_mbar_abs"]
            )

        if "load_actual_pct" in row and "load_requested_pct" in row:
            load_errors.append(
                row["load_actual_pct"] - row["load_requested_pct"]
            )

        if "lambda_actual" in row and "lambda_requested" in row:
            lambda_errors.append(
                row["lambda_actual"] - row["lambda_requested"]
            )

        pedal = row.get("pedal_pct")
        throttle = row.get("throttle_pct")

        if (
            pedal is not None
            and throttle is not None
            and pedal >= 90.0
            and throttle < 75.0
        ):
            throttle_intervention_samples += 1

    retard_signals = [
        "ignition_retard_cyl1_deg",
        "ignition_retard_cyl2_deg",
        "ignition_retard_cyl3_deg",
        "ignition_retard_cyl4_deg",
    ]

    retard_summary = {
        signal: {
            "minimum_deg": (
                min(_numeric_values(segment_rows, signal))
                if _numeric_values(segment_rows, signal)
                else None
            ),
            "maximum_absolute_deg": (
                max(abs(value) for value in _numeric_values(
                    segment_rows, signal
                ))
                if _numeric_values(segment_rows, signal)
                else None
            ),
        }
        for signal in retard_signals
    }

    return {
        **segment,
        "metrics": {
            "boost_error_mean_mbar": _mean_or_none(boost_errors),
            "boost_error_max_mbar": _max_or_none(boost_errors),
            "boost_error_min_mbar": (
                min(boost_errors) if boost_errors else None
            ),
            "load_error_mean_pct": _mean_or_none(load_errors),
            "load_error_max_pct": _max_or_none(load_errors),
            "lambda_error_mean": _mean_or_none(lambda_errors),
            "lambda_error_max": _max_or_none(lambda_errors),
            "maximum_wastegate_duty_pct": _max_or_none(
                _numeric_values(segment_rows, "wastegate_duty_pct")
            ),
            "minimum_throttle_pct": (
                min(_numeric_values(segment_rows, "throttle_pct"))
                if _numeric_values(segment_rows, "throttle_pct")
                else None
            ),
            "maximum_maf_g_s": _max_or_none(
                _numeric_values(segment_rows, "maf_g_s")
            ),
            "maximum_iat_c": _max_or_none(
                _numeric_values(segment_rows, "iat_c")
            ),
            "throttle_intervention_samples": (
                throttle_intervention_samples
            ),
            "throttle_intervention_fraction": (
                throttle_intervention_samples / len(segment_rows)
                if segment_rows
                else 0.0
            ),
            "ignition_retard": retard_summary,
        },
    }


def build_log_diagnostic_report_core(
    log_name: str,
    minimum_segment_duration_s: float = 1.0,
) -> dict[str, Any]:
    log = read_me7_log_core(log_name)
    detected = detect_high_load_segments_core(
        log_name,
        minimum_duration_s=minimum_segment_duration_s,
    )

    analysed_segments = [
        analyse_segment(segment, log["rows"])
        for segment in detected["segments"]
    ]

    findings: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []

    for segment in analysed_segments:
        metrics = segment["metrics"]
        segment_id = segment["segment_id"]

        boost_max = metrics["boost_error_max_mbar"]
        boost_mean = metrics["boost_error_mean_mbar"]
        wg_max = metrics["maximum_wastegate_duty_pct"]
        lambda_max = metrics["lambda_error_max"]
        throttle_fraction = metrics["throttle_intervention_fraction"]

        if boost_max is not None and boost_max > 150:
            findings.append(
                {
                    "segment_id": segment_id,
                    "severity": "warning",
                    "category": "boost_tracking",
                    "confidence": "high",
                    "observation": (
                        f"Actual absolute boost exceeded requested boost "
                        f"by up to {boost_max:.1f} mbar."
                    ),
                    "evidence": {
                        "mean_error_mbar": boost_mean,
                        "maximum_error_mbar": boost_max,
                        "maximum_wastegate_duty_pct": wg_max,
                    },
                }
            )
            recommendations.append(
                {
                    "segment_id": segment_id,
                    "priority": "high",
                    "action": (
                        "Inspect boost-control consistency before changing "
                        "load targets: requested pressure, actual pressure, "
                        "wastegate duty, N75 plumbing, wastegate preload, "
                        "and relevant boost-control maps."
                    ),
                    "exact_map_values_recommended": False,
                }
            )

        if boost_mean is not None and boost_mean < -150:
            findings.append(
                {
                    "segment_id": segment_id,
                    "severity": "notice",
                    "category": "boost_tracking",
                    "confidence": "medium",
                    "observation": (
                        f"Actual absolute boost remained below request by "
                        f"{abs(boost_mean):.1f} mbar on average."
                    ),
                    "evidence": {
                        "mean_error_mbar": boost_mean,
                        "maximum_wastegate_duty_pct": wg_max,
                    },
                }
            )

        if lambda_max is not None and lambda_max > 0.05:
            findings.append(
                {
                    "segment_id": segment_id,
                    "severity": "warning",
                    "category": "lambda_tracking",
                    "confidence": "high",
                    "observation": (
                        f"Measured lambda was leaner than requested by up "
                        f"to {lambda_max:.3f}."
                    ),
                    "evidence": {
                        "maximum_lambda_error": lambda_max,
                        "mean_lambda_error": metrics[
                            "lambda_error_mean"
                        ],
                    },
                }
            )
            recommendations.append(
                {
                    "segment_id": segment_id,
                    "priority": "high",
                    "action": (
                        "Investigate fuel delivery and lambda-control "
                        "tracking before increasing boost or load. Review "
                        "fuel pressure, injector headroom, pump voltage, "
                        "MAF scaling, lambda request, and relevant "
                        "correction maps."
                    ),
                    "exact_map_values_recommended": False,
                }
            )

        if throttle_fraction > 0.10:
            findings.append(
                {
                    "segment_id": segment_id,
                    "severity": "notice",
                    "category": "throttle_intervention",
                    "confidence": "medium",
                    "observation": (
                        f"Throttle angle fell below 75% while pedal was "
                        f"at least 90% for "
                        f"{throttle_fraction * 100:.1f}% of the segment."
                    ),
                    "evidence": {
                        "minimum_throttle_pct": metrics[
                            "minimum_throttle_pct"
                        ],
                        "intervention_fraction": throttle_fraction,
                    },
                }
            )
            recommendations.append(
                {
                    "segment_id": segment_id,
                    "priority": "medium",
                    "action": (
                        "Check whether torque intervention, boost "
                        "overshoot, load limiting, traction control, or "
                        "another protection strategy caused throttle "
                        "closure."
                    ),
                    "exact_map_values_recommended": False,
                }
            )

        retard_values = [
            data["maximum_absolute_deg"]
            for data in metrics["ignition_retard"].values()
            if data["maximum_absolute_deg"] is not None
        ]

        maximum_retard = max(retard_values) if retard_values else None

        if maximum_retard is not None and maximum_retard >= 6.0:
            findings.append(
                {
                    "segment_id": segment_id,
                    "severity": "warning",
                    "category": "ignition_correction",
                    "confidence": "medium",
                    "observation": (
                        f"At least one cylinder showed ignition "
                        f"correction reaching {maximum_retard:.2f}°."
                    ),
                    "evidence": metrics["ignition_retard"],
                }
            )
            recommendations.append(
                {
                    "segment_id": segment_id,
                    "priority": "high",
                    "action": (
                        "Review fuel quality, charge temperature, plugs, "
                        "coils, mixture, and base ignition calibration. "
                        "Do not add ignition advance based on this log."
                    ),
                    "exact_map_values_recommended": False,
                }
            )

    if not analysed_segments:
        findings.append(
            {
                "segment_id": None,
                "severity": "notice",
                "category": "data_quality",
                "confidence": "high",
                "observation": (
                    "No segment satisfied the current high-load detection "
                    "thresholds."
                ),
                "evidence": detected["thresholds"],
            }
        )

    return {
        "report_type": "me7_log_diagnostic",
        "log_name": log["log_name"],
        "log_sha256": log["sha256"],
        "log_summary": {
            "sample_count": log["sample_count"],
            "duration_s": log["duration_s"],
            "estimated_sample_rate_hz": (
                log["estimated_sample_rate_hz"]
            ),
            "available_signals": log["available_signals"],
        },
        "segment_detection": detected["thresholds"],
        "segments": analysed_segments,
        "findings": findings,
        "recommendations": recommendations,
        "recommendation_scope": (
            "Investigation recommendations only. No exact map values "
            "or calibration proposals are generated."
        ),
        "read_only_operation": True,
        "bin_write_performed": False,
    }
