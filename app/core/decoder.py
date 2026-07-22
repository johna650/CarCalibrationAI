from __future__ import annotations

from pathlib import Path
from typing import Any

from .equations import apply_linear_conversion
from .files import calculate_sha256, resolve_bin_file, resolve_xdf_file
from .xdf import (
    clean_xml_tag,
    filter_items,
    find_direct_child_text,
    get_axis_from_table,
    iter_calibration_items,
    parse_integer_value,
    parse_xdf_root,
    summarise_xdf_axis,
)


def decode_unsigned_values(
    data: bytes,
    element_size_bits: int,
    byte_order: str,
) -> list[int]:
    if element_size_bits not in {8, 16, 32}:
        raise ValueError(
            "Only 8-bit, 16-bit and 32-bit elements are currently supported."
        )
    if byte_order not in {"little", "big"}:
        raise ValueError("byte_order must be 'little' or 'big'.")

    bytes_per_element = element_size_bits // 8

    if len(data) % bytes_per_element != 0:
        raise ValueError(
            "Byte sequence length is not divisible by the element size."
        )

    return [
        int.from_bytes(
            data[offset:offset + bytes_per_element],
            byteorder=byte_order,
            signed=False,
        )
        for offset in range(0, len(data), bytes_per_element)
    ]


def get_axis_element_count(axis_summary: dict[str, Any]) -> int:
    if axis_summary.get("index_count") is not None:
        return int(axis_summary["index_count"])

    row_count = axis_summary.get("row_count")
    column_count = axis_summary.get("column_count")

    if row_count is not None and column_count is not None:
        return int(row_count) * int(column_count)

    raise ValueError(
        f"Could not determine element count for axis "
        f"'{axis_summary.get('axis_id')}'."
    )


def read_axis_raw_bytes(
    bin_path: Path,
    axis_summary: dict[str, Any],
) -> bytes:
    address = axis_summary.get("address_decimal")
    element_size_bits = axis_summary.get("element_size_bits")

    if address is None:
        raise ValueError(
            f"Axis '{axis_summary.get('axis_id')}' has no BIN address."
        )
    if element_size_bits not in {8, 16, 32}:
        raise ValueError(
            f"Unsupported element size for axis "
            f"'{axis_summary.get('axis_id')}': {element_size_bits}"
        )

    element_count = get_axis_element_count(axis_summary)
    bytes_per_element = element_size_bits // 8
    byte_count = element_count * bytes_per_element
    bin_size = bin_path.stat().st_size

    if address < 0 or address + byte_count > bin_size:
        raise ValueError(
            f"Axis '{axis_summary.get('axis_id')}' points outside "
            f"the selected BIN file."
        )

    with bin_path.open("rb") as binary_file:
        binary_file.seek(address)
        return binary_file.read(byte_count)


def determine_axis_byte_order(
    axis_summary: dict[str, Any],
) -> str:
    """
    Determine byte order from verified ME7/XDF storage rules.

    Verified rules:
    - 8-bit values are byte-order independent.
    - mmedtypeflags 0x02 uses little-endian storage.
    - Addressed, unflagged 16-bit axes in this ME7 XDF are decoded
      as little-endian after verification against TunerPro.

    Unknown formats are rejected rather than guessed.
    """
    element_size_bits = axis_summary.get("element_size_bits")
    type_flags = axis_summary.get("type_flags")
    address = axis_summary.get("address_decimal")
    major_stride_bits = axis_summary.get("major_stride_bits")

    if element_size_bits == 8:
        return "little"

    if type_flags == "0x02":
        return "little"

    if (
        element_size_bits == 16
        and type_flags is None
        and address is not None
        and major_stride_bits in {16, -16, 0}
    ):
        return "little"

    raise ValueError(
        f"Byte order has not been verified for axis "
        f"'{axis_summary.get('axis_id')}', "
        f"element size {element_size_bits}, "
        f"type flags {type_flags!r}, "
        f"address {address!r}, "
        f"major stride {major_stride_bits!r}."
    )


def decode_axis_values(
    bin_path: Path,
    axis_summary: dict[str, Any],
) -> dict[str, Any]:
    raw_data = read_axis_raw_bytes(bin_path, axis_summary)
    byte_order = determine_axis_byte_order(axis_summary)

    raw_values = decode_unsigned_values(
        raw_data,
        axis_summary["element_size_bits"],
        byte_order,
    )

    converted = apply_linear_conversion(
        raw_values,
        axis_summary.get("equation"),
        axis_summary.get("decimal_places"),
    )

    if not converted["equation_supported"]:
        raise ValueError(
            f"Unsupported conversion equation for axis "
            f"'{axis_summary.get('axis_id')}': "
            f"{axis_summary.get('equation')!r}"
        )

    return {
        "metadata": axis_summary,
        "byte_order": byte_order,
        "raw_hex": raw_data.hex(" ").upper(),
        "raw_values": raw_values,
        "values": converted["values"],
        "conversion": {
            "equation": converted["equation"],
            "multiplier": converted["multiplier"],
            "offset": converted["offset"],
        },
    }


def decode_unaddressed_axis(
    axis,
    axis_summary: dict[str, Any],
) -> dict[str, Any]:
    labels = []

    for child in list(axis):
        if clean_xml_tag(child.tag).lower() == "label":
            labels.append(
                {
                    "index": parse_integer_value(child.attrib.get("index")),
                    "value": child.attrib.get("value", ""),
                }
            )

    labels.sort(
        key=lambda item: (
            item["index"] is None,
            item["index"] if item["index"] is not None else 0,
        )
    )

    element_count = get_axis_element_count(axis_summary)

    if labels:
        values = [label["value"] for label in labels]
    elif element_count == 1:
        values = [None]
    else:
        raise ValueError(
            f"Axis '{axis_summary.get('axis_id')}' has no address "
            f"and cannot currently be decoded."
        )

    return {
        "metadata": axis_summary,
        "byte_order": None,
        "raw_hex": None,
        "raw_values": None,
        "values": values,
        "labels": labels,
    }


def reshape_z_values(
    values: list[Any],
    row_count: int,
    column_count: int,
) -> list[list[Any]]:
    expected_count = row_count * column_count

    if len(values) != expected_count:
        raise ValueError(
            f"Z data contains {len(values)} values, but "
            f"{row_count} × {column_count} = {expected_count} "
            f"values were expected."
        )

    return [
        values[
            row_index * column_count:
            (row_index + 1) * column_count
        ]
        for row_index in range(row_count)
    ]


def get_table_element(
    xdf_name: str,
    item_index: int,
    item_type: str,
):
    if not isinstance(item_index, int) or item_index < 0:
        raise ValueError("item_index must be a non-negative integer.")

    xdf_path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(xdf_path)
    items = filter_items(iter_calibration_items(root), item_type)

    if item_index >= len(items):
        raise ValueError(
            f"item_index {item_index} is outside the available range. "
            f"There are {len(items)} matching items."
        )

    table = items[item_index]

    if clean_xml_tag(table.tag).lower() != "xdftable":
        raise ValueError(
            f"Item {item_index} is {clean_xml_tag(table.tag)}, "
            f"not XDFTABLE."
        )

    return xdf_path, table


def decode_xdf_table_preview_core(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    requested_type = item_type.strip().lower()
    if requested_type not in {"all", "table", "tables"}:
        raise ValueError(
            "For table decoding, item_type must be 'all' or 'table'."
        )

    xdf_path, table = get_table_element(
        xdf_name, item_index, requested_type
    )
    bin_path = resolve_bin_file(bin_name)

    output: dict[str, Any] = {
        "xdf_name": xdf_path.name,
        "bin_name": bin_name.replace("\\", "/"),
        "bin_sha256": calculate_sha256(bin_path),
        "item_index": item_index,
        "item_type_filter": requested_type,
        "title": find_direct_child_text(table, "title"),
        "item_type": clean_xml_tag(table.tag),
        "axes": {},
        "read_only_operation": True,
        "warning": (
            "Both byte orders are shown. Verify the correct result "
            "against TunerPro before using decoded values."
        ),
    }

    for axis_name in ("x", "z"):
        axis = get_axis_from_table(table, axis_name)
        summary = summarise_xdf_axis(axis)
        raw_data = read_axis_raw_bytes(bin_path, summary)
        element_size_bits = summary["element_size_bits"]

        little_raw = decode_unsigned_values(
            raw_data, element_size_bits, "little"
        )
        big_raw = decode_unsigned_values(
            raw_data, element_size_bits, "big"
        )

        output["axes"][axis_name] = {
            "metadata": summary,
            "raw_hex": raw_data.hex(" ").upper(),
            "little_endian": {
                "raw_values": little_raw,
                "converted": apply_linear_conversion(
                    little_raw,
                    summary.get("equation"),
                    summary.get("decimal_places"),
                ),
            },
            "big_endian": {
                "raw_values": big_raw,
                "converted": apply_linear_conversion(
                    big_raw,
                    summary.get("equation"),
                    summary.get("decimal_places"),
                ),
            },
        }

    return output


def read_xdf_table_core(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    requested_type = item_type.strip().lower()
    if requested_type not in {"all", "table", "tables"}:
        raise ValueError("item_type must be 'all' or 'table'.")

    xdf_path, table = get_table_element(
        xdf_name, item_index, requested_type
    )
    bin_path = resolve_bin_file(bin_name)

    decoded_axes: dict[str, Any] = {}

    for axis_id in ("x", "y", "z"):
        axis = get_axis_from_table(table, axis_id)
        summary = summarise_xdf_axis(axis)

        if summary.get("address_decimal") is not None:
            decoded_axes[axis_id] = decode_axis_values(bin_path, summary)
        else:
            decoded_axes[axis_id] = decode_unaddressed_axis(axis, summary)

    z_metadata = decoded_axes["z"]["metadata"]
    row_count = z_metadata.get("row_count")
    column_count = z_metadata.get("column_count")

    if row_count is None or column_count is None:
        raise ValueError(
            "The Z axis does not define row and column counts."
        )

    z_matrix = reshape_z_values(
        decoded_axes["z"]["values"],
        int(row_count),
        int(column_count),
    )

    x_values = decoded_axes["x"]["values"]
    y_values = decoded_axes["y"]["values"]

    return {
        "xdf_name": xdf_path.name,
        "bin_name": bin_name.replace("\\", "/"),
        "bin_sha256": calculate_sha256(bin_path),
        "item_index": item_index,
        "item_type_filter": requested_type,
        "item_type": clean_xml_tag(table.tag),
        "title": find_direct_child_text(table, "title"),
        "description": find_direct_child_text(table, "description"),
        "x_axis": decoded_axes["x"],
        "y_axis": decoded_axes["y"],
        "z_axis": decoded_axes["z"],
        "z_matrix": z_matrix,
        "dimension_consistency": {
            "x_count": len(x_values),
            "y_count": len(y_values),
            "z_rows": int(row_count),
            "z_columns": int(column_count),
            "x_matches_z_columns": len(x_values) == int(column_count),
            "y_matches_z_rows": len(y_values) == int(row_count),
        },
        "read_only_operation": True,
        "verified_decoder_rules": {
            "type_flags_0x02": "little-endian",
            "verification_map": "LDRXN",
            "verification_bin_sha256": calculate_sha256(bin_path),
        },
    }
