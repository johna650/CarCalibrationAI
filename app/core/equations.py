from __future__ import annotations

import re
from typing import Any


def parse_linear_xdf_equation(
    equation: str | None,
) -> tuple[float, float] | None:
    """
    Parse a restricted linear XDF equation.

    Supported examples:
        X
        0.250000 * X
        X * 0.250000
        0.750000 * X+ -48.000000
        2 * X + 5
        2 * X - 5
    """
    if equation is None:
        return None

    expression = equation.strip().replace(" ", "")
    expression = (
        expression
        .replace("+-", "-")
        .replace("-+", "-")
        .replace("++", "+")
    )

    if expression.upper() == "X":
        return 1.0, 0.0

    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"

    patterns = [
        rf"^({number})\*X(?:({number}))?$",
        rf"^X\*({number})(?:({number}))?$",
    ]

    for pattern in patterns:
        match = re.fullmatch(pattern, expression, flags=re.IGNORECASE)
        if match is not None:
            return float(match.group(1)), float(match.group(2) or 0.0)

    return None


def apply_linear_conversion(
    raw_values: list[int],
    equation: str | None,
    decimal_places: int | None,
) -> dict[str, Any]:
    parsed_equation = parse_linear_xdf_equation(equation)

    if parsed_equation is None:
        return {
            "equation_supported": False,
            "equation": equation,
            "multiplier": None,
            "offset": None,
            "values": None,
        }

    multiplier, offset = parsed_equation
    converted = [raw * multiplier + offset for raw in raw_values]

    if decimal_places is not None:
        converted = [round(value, decimal_places) for value in converted]

    return {
        "equation_supported": True,
        "equation": equation,
        "multiplier": multiplier,
        "offset": offset,
        "values": converted,
    }
