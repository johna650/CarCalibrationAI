from __future__ import annotations
import hashlib
from pathlib import Path
from typing import Any
from mcp.server.fastmcp import FastMCP
import xml.etree.ElementTree as ET
from collections import Counter
import re

# ---------------------------------------------------------------------------
# Project paths
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent

CALIBRATION_ROOT = PROJECT_ROOT / "calibrations"
DEFINITION_ROOT = PROJECT_ROOT / "definitions"
LOG_ROOT = PROJECT_ROOT / "logs"

APPROVED_BIN_FOLDERS: dict[str, Path] = {
    "original": CALIBRATION_ROOT / "original",
    "working": CALIBRATION_ROOT / "working",
    "candidates": CALIBRATION_ROOT / "candidates",
}

APPROVED_XDF_FOLDER = DEFINITION_ROOT


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

mcp = FastMCP("Audi S3 Calibration Assistant")


# ---------------------------------------------------------------------------
# Internal helper functions
# ---------------------------------------------------------------------------

def list_files(directory: Path, extension: str) -> list[str]:
    """
    Return files with the requested extension from an approved directory.
    """
    if not directory.exists():
        return []

    return sorted(
        file.name
        for file in directory.iterdir()
        if file.is_file() and file.suffix.lower() == extension.lower()
    )


def resolve_bin_file(bin_name: str) -> Path:
    """
    Resolve a BIN identifier such as:

        working/AMK_current.bin

    Only files inside the approved BIN directories are accepted.
    Absolute paths, nested paths and directory traversal are rejected.
    """
    if not isinstance(bin_name, str) or not bin_name.strip():
        raise ValueError("bin_name must be a non-empty string.")

    normalised_name = bin_name.strip().replace("\\", "/")
    parts = normalised_name.split("/")

    if len(parts) != 2:
        raise ValueError(
            "BIN name must use the form 'folder/filename.bin'. "
            "Example: working/AMK_current.bin"
        )

    folder_name, filename = parts

    if folder_name not in APPROVED_BIN_FOLDERS:
        approved_names = ", ".join(sorted(APPROVED_BIN_FOLDERS))
        raise ValueError(
            f"Folder '{folder_name}' is not approved. "
            f"Approved folders: {approved_names}"
        )

    if not filename:
        raise ValueError("The BIN filename cannot be empty.")

    if filename in {".", ".."}:
        raise ValueError("Invalid BIN filename.")

    if Path(filename).name != filename:
        raise ValueError("Nested paths are not permitted.")

    if not filename.lower().endswith(".bin"):
        raise ValueError("The requested file must have a .bin extension.")

    approved_root = APPROVED_BIN_FOLDERS[folder_name].resolve()
    resolved_path = (approved_root / filename).resolve()

    if resolved_path.parent != approved_root:
        raise ValueError(
            "The requested path is outside the approved calibration folder."
        )

    if not resolved_path.exists():
        raise FileNotFoundError(f"BIN file not found: {bin_name}")

    if not resolved_path.is_file():
        raise ValueError(f"The requested path is not a file: {bin_name}")

    return resolved_path


def calculate_sha256(path: Path) -> str:
    """
    Calculate the SHA-256 hash of a file without loading the whole file
    into memory at once.
    """
    digest = hashlib.sha256()

    with path.open("rb") as binary_file:
        for block in iter(lambda: binary_file.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def find_changed_regions(
    first_data: bytes,
    second_data: bytes,
) -> tuple[list[int], list[dict[str, int | str]]]:
    """
    Compare the common portion of two byte sequences and return:

    1. A list of every changed byte offset.
    2. A list of contiguous changed regions.
    """
    common_size = min(len(first_data), len(second_data))

    changed_offsets = [
        offset
        for offset in range(common_size)
        if first_data[offset] != second_data[offset]
    ]

    regions: list[dict[str, int | str]] = []

    if not changed_offsets:
        return changed_offsets, regions

    region_start = changed_offsets[0]
    previous_offset = changed_offsets[0]

    for offset in changed_offsets[1:]:
        if offset != previous_offset + 1:
            regions.append(
                {
                    "start_decimal": region_start,
                    "end_decimal": previous_offset,
                    "start_hex": f"0x{region_start:X}",
                    "end_hex": f"0x{previous_offset:X}",
                    "length_bytes": previous_offset - region_start + 1,
                }
            )

            region_start = offset

        previous_offset = offset

    regions.append(
        {
            "start_decimal": region_start,
            "end_decimal": previous_offset,
            "start_hex": f"0x{region_start:X}",
            "end_hex": f"0x{previous_offset:X}",
            "length_bytes": previous_offset - region_start + 1,
        }
    )

    return changed_offsets, regions

def parse_linear_xdf_equation(
    equation: str | None,
) -> tuple[float, float] | None:
    """
    Parse simple linear XDF equations involving X.

    Supported examples:
        X
        0.250000 * X
        X * 0.250000
        0.023438 * X
        2 * X + 5
        2 * X - 5

    Returns:
        (multiplier, offset)

    Unsupported equations return None rather than being evaluated.
    """
    if equation is None:
        return None

    expression = equation.strip().replace(" ", "")

    if expression.upper() == "X":
        return 1.0, 0.0

    patterns = [
        # multiplier * X, optionally followed by +/- offset
        r"^([+-]?\d+(?:\.\d+)?)\*X(?:([+-]\d+(?:\.\d+)?))?$",

        # X * multiplier, optionally followed by +/- offset
        r"^X\*([+-]?\d+(?:\.\d+)?)(?:([+-]\d+(?:\.\d+)?))?$",
    ]

    for pattern in patterns:
        match = re.fullmatch(pattern, expression, flags=re.IGNORECASE)

        if match is None:
            continue

        multiplier = float(match.group(1))
        offset = float(match.group(2) or 0.0)

        return multiplier, offset

    return None


def decode_unsigned_values(
    data: bytes,
    element_size_bits: int,
    byte_order: str,
) -> list[int]:
    """
    Decode unsigned integers from a byte sequence.

    Supported element sizes:
        8, 16 and 32 bits
    """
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


def apply_linear_conversion(
    raw_values: list[int],
    equation: str | None,
    decimal_places: int | None,
) -> dict[str, Any]:
    """
    Apply a supported linear XDF conversion equation.
    """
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

    converted = [
        raw_value * multiplier + offset
        for raw_value in raw_values
    ]

    if decimal_places is not None:
        converted = [
            round(value, decimal_places)
            for value in converted
        ]

    return {
        "equation_supported": True,
        "equation": equation,
        "multiplier": multiplier,
        "offset": offset,
        "values": converted,
    }


def get_axis_from_table(
    table_element: ET.Element,
    axis_id: str,
) -> ET.Element:
    """
    Return a specific XDFAXIS from an XDFTABLE.
    """
    requested_id = axis_id.lower()

    for child in list(table_element):
        if clean_xml_tag(child.tag).lower() != "xdfaxis":
            continue

        if child.attrib.get("id", "").lower() == requested_id:
            return child

    raise ValueError(
        f"The XDF table does not contain an '{axis_id}' axis."
    )


def get_axis_element_count(axis_summary: dict[str, Any]) -> int:
    """
    Determine the number of elements represented by an XDF axis.
    """
    index_count = axis_summary.get("index_count")

    if index_count is not None:
        return int(index_count)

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
    """
    Read the contiguous raw data associated with an XDF axis.
    """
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
    Determine byte order from the XDF axis metadata.

    For the current ME7 XDF, mmedtypeflags 0x02 has been verified
    against LDRXN as little-endian.

    Unknown 16-bit and 32-bit formats are rejected instead of guessed.
    """
    element_size_bits = axis_summary.get("element_size_bits")
    type_flags = axis_summary.get("type_flags")

    if element_size_bits == 8:
        return "little"

    if type_flags == "0x02":
        return "little"

    raise ValueError(
        f"Byte order has not been verified for axis "
        f"'{axis_summary.get('axis_id')}', "
        f"element size {element_size_bits}, "
        f"type flags {type_flags!r}."
    )


def decode_axis_values(
    bin_path: Path,
    axis_summary: dict[str, Any],
) -> dict[str, Any]:
    """
    Read and decode one addressed XDF axis.
    """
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
    axis: ET.Element,
    axis_summary: dict[str, Any],
) -> dict[str, Any]:
    """
    Decode an XDF axis that has no BIN address.

    This is commonly a dummy one-element axis containing LABEL entries.
    """
    labels: list[dict[str, Any]] = []

    for child in list(axis):
        if clean_xml_tag(child.tag).lower() != "label":
            continue

        label_index = parse_integer_value(
            child.attrib.get("index")
        )

        labels.append(
            {
                "index": label_index,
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
    """
    Reshape a flat Z-value sequence into rows and columns.
    """
    expected_count = row_count * column_count

    if len(values) != expected_count:
        raise ValueError(
            f"Z data contains {len(values)} values, but "
            f"{row_count} × {column_count} = "
            f"{expected_count} values were expected."
        )

    return [
        values[
            row_index * column_count:
            (row_index + 1) * column_count
        ]
        for row_index in range(row_count)
    ]

# ---------------------------------------------------------------------------
# XDF tools
# ---------------------------------------------------------------------------

def resolve_xdf_file(xdf_name: str) -> Path:
    """
    Resolve an XDF filename from the approved definitions directory.

    Absolute paths, nested paths and directory traversal are rejected.
    """
    if not isinstance(xdf_name, str) or not xdf_name.strip():
        raise ValueError("xdf_name must be a non-empty string.")

    filename = xdf_name.strip().replace("\\", "/")

    if "/" in filename:
        raise ValueError(
            "xdf_name must contain only the filename, not a folder path."
        )

    if Path(filename).name != filename:
        raise ValueError("Nested paths are not permitted.")

    if not filename.lower().endswith(".xdf"):
        raise ValueError("The requested file must have an .xdf extension.")

    approved_root = APPROVED_XDF_FOLDER.resolve()
    resolved_path = (approved_root / filename).resolve()

    if resolved_path.parent != approved_root:
        raise ValueError(
            "The requested path is outside the approved definitions folder."
        )

    if not resolved_path.exists():
        raise FileNotFoundError(f"XDF file not found: {xdf_name}")

    if not resolved_path.is_file():
        raise ValueError(f"The requested path is not a file: {xdf_name}")

    return resolved_path


def clean_xml_tag(tag: str) -> str:
    """
    Remove an XML namespace from a tag, if one is present.

    Example:
        {namespace}XDFTABLE -> XDFTABLE
    """
    if "}" in tag:
        return tag.split("}", 1)[1]

    return tag


def safe_text(value: str | None, maximum_length: int = 500) -> str | None:
    """
    Return trimmed XML text with a maximum output length.
    """
    if value is None:
        return None

    cleaned = value.strip()

    if not cleaned:
        return None

    if len(cleaned) > maximum_length:
        return cleaned[:maximum_length] + "...[truncated]"

    return cleaned


def parse_xdf_root(path: Path) -> ET.Element:
    """
    Parse an XDF XML document and return its root element.

    This is read-only and does not modify the source file.
    """
    try:
        tree = ET.parse(path)
    except ET.ParseError as exc:
        raise ValueError(
            f"XDF XML parsing failed at line {exc.position[0]}, "
            f"column {exc.position[1]}: {exc}"
        ) from exc

    return tree.getroot()

def find_direct_child(
    element: ET.Element,
    tag_name: str,
) -> ET.Element | None:
    """
    Return the first direct child having the requested tag name.

    Matching is case-insensitive and ignores XML namespaces.
    """
    requested = tag_name.lower()

    for child in list(element):
        if clean_xml_tag(child.tag).lower() == requested:
            return child

    return None


def find_direct_child_text(
    element: ET.Element,
    tag_name: str,
) -> str | None:
    """
    Return trimmed text from the first matching direct child.
    """
    child = find_direct_child(element, tag_name)

    if child is None:
        return None

    return safe_text(child.text)


def parse_integer_value(value: str | None) -> int | None:
    """
    Parse decimal or hexadecimal integer text.

    Supported examples:
        1234
        0x1234
        1234h
    """
    if value is None:
        return None

    cleaned = value.strip()

    if not cleaned:
        return None

    try:
        if cleaned.lower().startswith("0x"):
            return int(cleaned, 16)

        if cleaned.lower().endswith("h"):
            return int(cleaned[:-1], 16)

        return int(cleaned, 10)

    except ValueError:
        return None


def get_element_address(element: ET.Element) -> dict[str, Any]:
    """
    Extract the base address from an XDF item when available.

    Different XDF generators may store address information either in an
    EMBEDDEDDATA element or directly in attributes, so this function
    reports the raw values without assuming too much.
    """
    embedded_data = find_direct_child(element, "EMBEDDEDDATA")

    if embedded_data is None:
        return {
            "address_raw": None,
            "address_decimal": None,
            "address_hex": None,
            "embedded_attributes": {},
        }

    attributes = dict(embedded_data.attrib)

    address_raw = (
        attributes.get("mmedaddress")
        or attributes.get("address")
        or attributes.get("baseaddress")
    )

    parsed_address = parse_integer_value(address_raw)

    return {
        "address_raw": address_raw,
        "address_decimal": parsed_address,
        "address_hex": (
            f"0x{parsed_address:X}"
            if parsed_address is not None
            else None
        ),
        "embedded_attributes": attributes,
    }


def summarise_category_memberships(
    element: ET.Element,
) -> list[dict[str, Any]]:
    """
    Return the raw category memberships of an XDF item.
    """
    memberships: list[dict[str, Any]] = []

    for child in list(element):
        if clean_xml_tag(child.tag).lower() != "categorymem":
            continue

        memberships.append(
            {
                "attributes": dict(child.attrib),
                "text": safe_text(child.text),
            }
        )

    return memberships


def summarise_xdf_axis(axis: ET.Element) -> dict[str, Any]:
    """
    Summarise one XDFAXIS definition without decoding BIN values.
    """
    embedded_data = find_direct_child(axis, "EMBEDDEDDATA")
    math_element = find_direct_child(axis, "MATH")

    embedded_attributes = (
        dict(embedded_data.attrib)
        if embedded_data is not None
        else {}
    )

    address_raw = (
        embedded_attributes.get("mmedaddress")
        or embedded_attributes.get("address")
        or embedded_attributes.get("baseaddress")
    )

    address_decimal = parse_integer_value(address_raw)

    equation = None

    if math_element is not None:
        equation = math_element.attrib.get("equation")

    return {
        "axis_id": axis.attrib.get("id"),
        "unique_id": (
            axis.attrib.get("uniqueid")
            or axis.attrib.get("uniqueID")
        ),
        "address_raw": address_raw,
        "address_decimal": address_decimal,
        "address_hex": (
            f"0x{address_decimal:X}"
            if address_decimal is not None
            else None
        ),
        "element_size_bits": parse_integer_value(
            embedded_attributes.get("mmedelementsizebits")
        ),
        "row_count": parse_integer_value(
            embedded_attributes.get("mmedrowcount")
        ),
        "column_count": parse_integer_value(
            embedded_attributes.get("mmedcolcount")
        ),
        "major_stride_bits": parse_integer_value(
            embedded_attributes.get("mmedmajorstridebits")
        ),
        "minor_stride_bits": parse_integer_value(
            embedded_attributes.get("mmedminorstridebits")
        ),
        "type_flags": embedded_attributes.get("mmedtypeflags"),
        "index_count": parse_integer_value(
            find_direct_child_text(axis, "indexcount")
        ),
        "units": find_direct_child_text(axis, "units"),
        "decimal_places": parse_integer_value(
            find_direct_child_text(axis, "decimalpl")
        ),
        "output_type": parse_integer_value(
            find_direct_child_text(axis, "outputtype")
        ),
        "data_type": parse_integer_value(
            find_direct_child_text(axis, "datatype")
        ),
        "unit_type": parse_integer_value(
            find_direct_child_text(axis, "unittype")
        ),
        "minimum": find_direct_child_text(axis, "min"),
        "maximum": find_direct_child_text(axis, "max"),
        "equation": equation,
        "embedded_attributes": embedded_attributes,
    }


def summarise_xdf_item(
    element: ET.Element,
    item_index: int,
) -> dict[str, Any]:
    """
    Return a safe summary of an XDF constant or table definition.
    """
    item_type = clean_xml_tag(element.tag)

    axes = [
        summarise_xdf_axis(child)
        for child in list(element)
        if clean_xml_tag(child.tag).lower() == "xdfaxis"
    ]

    return {
        "item_index": item_index,
        "item_type": item_type,
        "unique_id": (
            element.attrib.get("uniqueid")
            or element.attrib.get("uniqueID")
        ),
        "flags": element.attrib.get("flags"),
        "title": find_direct_child_text(element, "title"),
        "description": find_direct_child_text(
            element,
            "description",
        ),
        "units": find_direct_child_text(element, "units"),
        "decimal_places_raw": find_direct_child_text(
            element,
            "decimalpl",
        ),
        "category_memberships": summarise_category_memberships(
            element
        ),
        "axes": axes,
    }

def iter_calibration_items(
    root: ET.Element,
) -> list[ET.Element]:
    """
    Return all XDF constants and tables in document order.
    """
    accepted_tags = {"xdfconstant", "xdftable"}

    return [
        element
        for element in root.iter()
        if clean_xml_tag(element.tag).lower() in accepted_tags
    ]

# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_xdf_metadata(xdf_name: str) -> dict[str, Any]:
    """
    Return basic metadata for an approved TunerPro XDF file.

    This does not interpret calibration maps yet.
    """
    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    file_stat = path.stat()

    return {
        "xdf_name": path.name,
        "size_bytes": file_stat.st_size,
        "size_kib": round(file_stat.st_size / 1024, 2),
        "sha256": calculate_sha256(path),
        "root_tag": clean_xml_tag(root.tag),
        "root_attributes": dict(root.attrib),
        "direct_child_count": len(list(root)),
        "read_only_operation": True,
    }


@mcp.tool()
def inspect_xdf_structure(
    xdf_name: str,
    maximum_example_paths: int = 100,
) -> dict[str, Any]:
    """
    Inspect the XML structure of an XDF file.

    Reports:
    - all XML tag names;
    - number of occurrences of each tag;
    - maximum XML nesting depth;
    - example XML element paths.

    No calibration values are interpreted.
    """
    if not isinstance(maximum_example_paths, int):
        raise ValueError("maximum_example_paths must be an integer.")

    if maximum_example_paths < 1:
        raise ValueError("maximum_example_paths must be at least 1.")

    if maximum_example_paths > 1000:
        raise ValueError(
            "maximum_example_paths cannot exceed 1000."
        )

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    tag_counts: Counter[str] = Counter()
    example_paths: list[str] = []
    maximum_depth = 0
    total_elements = 0

    def walk(
        element: ET.Element,
        parent_path: str,
        depth: int,
    ) -> None:
        nonlocal maximum_depth
        nonlocal total_elements

        tag_name = clean_xml_tag(element.tag)
        current_path = (
            f"{parent_path}/{tag_name}"
            if parent_path
            else tag_name
        )

        tag_counts[tag_name] += 1
        total_elements += 1
        maximum_depth = max(maximum_depth, depth)

        if len(example_paths) < maximum_example_paths:
            example_paths.append(current_path)

        for child in list(element):
            walk(child, current_path, depth + 1)

    walk(root, "", 0)

    sorted_counts = dict(
        sorted(
            tag_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    )

    return {
        "xdf_name": path.name,
        "root_tag": clean_xml_tag(root.tag),
        "total_xml_elements": total_elements,
        "unique_tag_count": len(tag_counts),
        "maximum_nesting_depth": maximum_depth,
        "tag_counts": sorted_counts,
        "example_paths": example_paths,
        "example_paths_truncated": (
            total_elements > maximum_example_paths
        ),
        "read_only_operation": True,
    }


@mcp.tool()
def list_xdf_top_level_elements(
    xdf_name: str,
    maximum_elements: int = 200,
) -> dict[str, Any]:
    """
    List the direct child elements beneath the XDF root.

    This helps identify the major sections in the specific XDF format.
    """
    if not isinstance(maximum_elements, int):
        raise ValueError("maximum_elements must be an integer.")

    if maximum_elements < 1:
        raise ValueError("maximum_elements must be at least 1.")

    if maximum_elements > 2000:
        raise ValueError("maximum_elements cannot exceed 2000.")

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    elements: list[dict[str, Any]] = []

    for index, child in enumerate(list(root)):
        if index >= maximum_elements:
            break

        elements.append(
            {
                "index": index,
                "tag": clean_xml_tag(child.tag),
                "attributes": dict(child.attrib),
                "text": safe_text(child.text),
                "child_count": len(list(child)),
            }
        )

    total_children = len(list(root))

    return {
        "xdf_name": path.name,
        "root_tag": clean_xml_tag(root.tag),
        "total_top_level_elements": total_children,
        "elements_truncated": total_children > maximum_elements,
        "elements": elements,
        "read_only_operation": True,
    }


@mcp.tool()
def inspect_xdf_elements_by_tag(
    xdf_name: str,
    tag_name: str,
    maximum_results: int = 50,
) -> dict[str, Any]:
    """
    Inspect XML elements having a specified tag name.

    Matching is case-insensitive and ignores XML namespaces.
    """
    if not isinstance(tag_name, str) or not tag_name.strip():
        raise ValueError("tag_name must be a non-empty string.")

    if not isinstance(maximum_results, int):
        raise ValueError("maximum_results must be an integer.")

    if maximum_results < 1:
        raise ValueError("maximum_results must be at least 1.")

    if maximum_results > 500:
        raise ValueError("maximum_results cannot exceed 500.")

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    requested_tag = tag_name.strip().lower()
    results: list[dict[str, Any]] = []
    total_matches = 0

    for element in root.iter():
        cleaned_tag = clean_xml_tag(element.tag)

        if cleaned_tag.lower() != requested_tag:
            continue

        total_matches += 1

        if len(results) >= maximum_results:
            continue

        child_summary: list[dict[str, Any]] = []

        for child in list(element)[:50]:
            child_summary.append(
                {
                    "tag": clean_xml_tag(child.tag),
                    "attributes": dict(child.attrib),
                    "text": safe_text(child.text),
                    "child_count": len(list(child)),
                }
            )

        results.append(
            {
                "tag": cleaned_tag,
                "attributes": dict(element.attrib),
                "text": safe_text(element.text),
                "child_count": len(list(element)),
                "children": child_summary,
                "children_truncated": len(list(element)) > 50,
            }
        )

    return {
        "xdf_name": path.name,
        "requested_tag": tag_name,
        "total_matches": total_matches,
        "results_truncated": total_matches > maximum_results,
        "results": results,
        "read_only_operation": True,
    }

@mcp.tool()
def server_status() -> dict[str, Any]:
    """
    Return the current MCP server status and safety restrictions.
    """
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
    """
    List BIN files available in the approved calibration directories.

    Returned names can be passed directly to get_bin_metadata and
    compare_bin_files.
    """
    results: list[str] = []

    for folder_name, folder_path in APPROVED_BIN_FOLDERS.items():
        for filename in list_files(folder_path, ".bin"):
            results.append(f"{folder_name}/{filename}")

    return sorted(results)


@mcp.tool()
def list_xdf_files() -> list[str]:
    """
    List TunerPro XDF definition files in the definitions directory.
    """
    return list_files(DEFINITION_ROOT, ".xdf")


@mcp.tool()
def list_log_files() -> list[str]:
    """
    List CSV logger files in the logs directory.
    """
    return list_files(LOG_ROOT, ".csv")


@mcp.tool()
def get_bin_metadata(bin_name: str) -> dict[str, Any]:
    """
    Return safe metadata for an approved BIN file.

    Example bin_name:

        working/AMK_current.bin

    This operation does not modify the file.
    """
    path = resolve_bin_file(bin_name)
    file_stat = path.stat()

    return {
        "bin_name": bin_name.replace("\\", "/"),
        "filename": path.name,
        "folder": path.parent.name,
        "size_bytes": file_stat.st_size,
        "size_kib": round(file_stat.st_size / 1024, 2),
        "size_mib": round(file_stat.st_size / (1024 * 1024), 4),
        "sha256": calculate_sha256(path),
        "read_only_operation": True,
    }


@mcp.tool()
def compare_bin_files(
    first_bin: str,
    second_bin: str,
    maximum_reported_regions: int = 100,
) -> dict[str, Any]:
    """
    Compare two approved BIN files byte by byte.

    The comparison reports:

    - file sizes;
    - SHA-256 hashes;
    - total changed bytes in the common file range;
    - extra bytes if file sizes differ;
    - contiguous changed regions.

    Neither file is modified.
    """
    if not isinstance(maximum_reported_regions, int):
        raise ValueError(
            "maximum_reported_regions must be an integer."
        )

    if maximum_reported_regions < 1:
        raise ValueError(
            "maximum_reported_regions must be at least 1."
        )

    if maximum_reported_regions > 1000:
        raise ValueError(
            "maximum_reported_regions cannot exceed 1000."
        )

    first_path = resolve_bin_file(first_bin)
    second_path = resolve_bin_file(second_bin)

    first_data = first_path.read_bytes()
    second_data = second_path.read_bytes()

    first_size = len(first_data)
    second_size = len(second_data)
    common_size = min(first_size, second_size)

    changed_offsets, changed_regions = find_changed_regions(
        first_data,
        second_data,
    )

    total_regions = len(changed_regions)
    extra_bytes = abs(first_size - second_size)

    files_identical = (
        first_size == second_size
        and len(changed_offsets) == 0
    )

    return {
        "first_bin": first_bin.replace("\\", "/"),
        "second_bin": second_bin.replace("\\", "/"),
        "first_size_bytes": first_size,
        "second_size_bytes": second_size,
        "common_range_bytes": common_size,
        "sizes_match": first_size == second_size,
        "first_sha256": calculate_sha256(first_path),
        "second_sha256": calculate_sha256(second_path),
        "files_identical": files_identical,
        "changed_bytes_in_common_range": len(changed_offsets),
        "extra_bytes_after_common_range": extra_bytes,
        "total_changed_regions": total_regions,
        "regions_truncated": (
            total_regions > maximum_reported_regions
        ),
        "reported_region_limit": maximum_reported_regions,
        "changed_regions": changed_regions[
            :maximum_reported_regions
        ],
        "read_only_operation": True,
    }


@mcp.tool()
def read_bin_bytes(
    bin_name: str,
    start_offset: int,
    length: int = 16,
) -> dict[str, Any]:
    """
    Read a limited range of raw bytes from an approved BIN file.

    This is intended for diagnostics and parser development.

    Safety limits:

    - start_offset cannot be negative;
    - length must be between 1 and 4096 bytes;
    - the selected range must remain inside the file.
    """
    if not isinstance(start_offset, int):
        raise ValueError("start_offset must be an integer.")

    if not isinstance(length, int):
        raise ValueError("length must be an integer.")

    if start_offset < 0:
        raise ValueError("start_offset cannot be negative.")

    if length < 1:
        raise ValueError("length must be at least 1.")

    if length > 4096:
        raise ValueError("length cannot exceed 4096 bytes.")

    path = resolve_bin_file(bin_name)
    file_size = path.stat().st_size

    end_offset = start_offset + length

    if start_offset >= file_size:
        raise ValueError(
            f"start_offset is outside the file. "
            f"File size is {file_size} bytes."
        )

    if end_offset > file_size:
        raise ValueError(
            f"Requested range ends outside the file. "
            f"Maximum valid end offset is {file_size}."
        )

    with path.open("rb") as binary_file:
        binary_file.seek(start_offset)
        data = binary_file.read(length)

    return {
        "bin_name": bin_name.replace("\\", "/"),
        "start_offset_decimal": start_offset,
        "end_offset_decimal_exclusive": end_offset,
        "start_offset_hex": f"0x{start_offset:X}",
        "end_offset_hex_exclusive": f"0x{end_offset:X}",
        "length": length,
        "hex_bytes": data.hex(" ").upper(),
        "byte_values_decimal": list(data),
        "read_only_operation": True,
    }

@mcp.tool()
def get_xdf_item_counts(xdf_name: str) -> dict[str, Any]:
    """
    Count constants, tables, axes and categories in an XDF file.
    """
    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    counts: Counter[str] = Counter(
        clean_xml_tag(element.tag)
        for element in root.iter()
    )

    return {
        "xdf_name": path.name,
        "constants": counts.get("XDFCONSTANT", 0),
        "tables": counts.get("XDFTABLE", 0),
        "axes": counts.get("XDFAXIS", 0),
        "categories": counts.get("CATEGORY", 0),
        "embedded_data_elements": counts.get("EMBEDDEDDATA", 0),
        "read_only_operation": True,
    }

@mcp.tool()
def list_xdf_items(
    xdf_name: str,
    item_type: str = "all",
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """
    List named XDF calibration items.

    item_type may be:
        all
        constant
        table

    Pagination is controlled by offset and limit.
    """
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a non-negative integer.")

    if not isinstance(limit, int):
        raise ValueError("limit must be an integer.")

    if limit < 1:
        raise ValueError("limit must be at least 1.")

    if limit > 500:
        raise ValueError("limit cannot exceed 500.")

    requested_type = item_type.strip().lower()

    allowed_types = {
        "all",
        "constant",
        "constants",
        "table",
        "tables",
    }

    if requested_type not in allowed_types:
        raise ValueError(
            "item_type must be 'all', 'constant', or 'table'."
        )

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    items = iter_calibration_items(root)

    if requested_type in {"constant", "constants"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdfconstant"
        ]

    elif requested_type in {"table", "tables"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]

    selected_items = items[offset:offset + limit]

    summaries = [
        summarise_xdf_item(
            element=item,
            item_index=offset + local_index,
        )
        for local_index, item in enumerate(selected_items)
    ]

    return {
        "xdf_name": path.name,
        "requested_item_type": requested_type,
        "total_matching_items": len(items),
        "offset": offset,
        "limit": limit,
        "returned_items": len(summaries),
        "more_items_available": offset + limit < len(items),
        "items": summaries,
        "read_only_operation": True,
    }

@mcp.tool()
def search_xdf_items(
    xdf_name: str,
    query: str,
    item_type: str = "all",
    maximum_results: int = 100,
) -> dict[str, Any]:
    """
    Search XDF constants and tables by title, description, units,
    unique ID or address.

    Matching is case-insensitive.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string.")

    if not isinstance(maximum_results, int):
        raise ValueError("maximum_results must be an integer.")

    if maximum_results < 1:
        raise ValueError("maximum_results must be at least 1.")

    if maximum_results > 500:
        raise ValueError("maximum_results cannot exceed 500.")

    requested_type = item_type.strip().lower()

    if requested_type not in {
        "all",
        "constant",
        "constants",
        "table",
        "tables",
    }:
        raise ValueError(
            "item_type must be 'all', 'constant', or 'table'."
        )

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    items = iter_calibration_items(root)

    if requested_type in {"constant", "constants"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdfconstant"
        ]

    elif requested_type in {"table", "tables"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]

    query_lower = query.strip().lower()

    matches: list[dict[str, Any]] = []
    total_matches = 0

    for item_index, item in enumerate(items):
        summary = summarise_xdf_item(item, item_index)

        searchable_values = [
            summary.get("title"),
            summary.get("description"),
            summary.get("units"),
            summary.get("unique_id"),
            summary.get("address_raw"),
            summary.get("address_hex"),
        ]

        searchable_text = " ".join(
            str(value)
            for value in searchable_values
            if value is not None
        ).lower()

        if query_lower not in searchable_text:
            continue

        total_matches += 1

        if len(matches) < maximum_results:
            matches.append(summary)

    return {
        "xdf_name": path.name,
        "query": query,
        "requested_item_type": requested_type,
        "total_matches": total_matches,
        "results_truncated": total_matches > maximum_results,
        "results": matches,
        "read_only_operation": True,
    }

@mcp.tool()
def inspect_xdf_item(
    xdf_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    """
    Inspect one XDF constant or table using its index from list_xdf_items
    or search_xdf_items.

    Returns the direct XML children and their attributes.
    """
    if not isinstance(item_index, int) or item_index < 0:
        raise ValueError(
            "item_index must be a non-negative integer."
        )

    requested_type = item_type.strip().lower()

    if requested_type not in {
        "all",
        "constant",
        "constants",
        "table",
        "tables",
    }:
        raise ValueError(
            "item_type must be 'all', 'constant', or 'table'."
        )

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    items = iter_calibration_items(root)

    if requested_type in {"constant", "constants"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdfconstant"
        ]

    elif requested_type in {"table", "tables"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]

    if item_index >= len(items):
        raise ValueError(
            f"item_index {item_index} is outside the available range. "
            f"There are {len(items)} matching items."
        )

    element = items[item_index]

    children: list[dict[str, Any]] = []

    for child in list(element):
        grandchildren: list[dict[str, Any]] = []

        for grandchild in list(child):
            great_grandchildren = [
                {
                    "tag": clean_xml_tag(great_grandchild.tag),
                    "attributes": dict(great_grandchild.attrib),
                    "text": safe_text(great_grandchild.text),
                }
                for great_grandchild in list(grandchild)
            ]

            grandchildren.append(
                {
                    "tag": clean_xml_tag(grandchild.tag),
                    "attributes": dict(grandchild.attrib),
                    "text": safe_text(grandchild.text),
                    "children": great_grandchildren,
                }
            )

        children.append(
            {
                "tag": clean_xml_tag(child.tag),
                "attributes": dict(child.attrib),
                "text": safe_text(child.text),
                "children": grandchildren,
            }
        )

    return {
        "xdf_name": path.name,
        "item_index": item_index,
        "item_type_filter": requested_type,
        "summary": summarise_xdf_item(element, item_index),
        "root_attributes": dict(element.attrib),
        "children": children,
        "read_only_operation": True,
    }

@mcp.tool()
def decode_xdf_table_preview(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    """
    Decode an XDFTABLE from a BIN using both little-endian and
    big-endian interpretations.

    This is a read-only preview. It does not automatically decide which
    byte order is correct and does not modify the BIN.
    """
    if not isinstance(item_index, int) or item_index < 0:
        raise ValueError(
            "item_index must be a non-negative integer."
        )

    requested_type = item_type.strip().lower()

    if requested_type not in {
        "all",
        "table",
        "tables",
    }:
        raise ValueError(
            "For table decoding, item_type must be 'all' or 'table'."
        )

    xdf_path = resolve_xdf_file(xdf_name)
    bin_path = resolve_bin_file(bin_name)

    root = parse_xdf_root(xdf_path)
    items = iter_calibration_items(root)

    if requested_type in {"table", "tables"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]

    if item_index >= len(items):
        raise ValueError(
            f"item_index {item_index} is outside the available range. "
            f"There are {len(items)} matching items."
        )

    table = items[item_index]

    if clean_xml_tag(table.tag).lower() != "xdftable":
        raise ValueError(
            f"Item {item_index} is a "
            f"{clean_xml_tag(table.tag)}, not an XDFTABLE."
        )

    x_axis = get_axis_from_table(table, "x")
    z_axis = get_axis_from_table(table, "z")

    x_summary = summarise_xdf_axis(x_axis)
    z_summary = summarise_xdf_axis(z_axis)

    x_data = read_axis_raw_bytes(bin_path, x_summary)
    z_data = read_axis_raw_bytes(bin_path, z_summary)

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

    for axis_name, axis_summary, raw_data in [
        ("x", x_summary, x_data),
        ("z", z_summary, z_data),
    ]:
        element_size_bits = axis_summary["element_size_bits"]

        little_raw = decode_unsigned_values(
            raw_data,
            element_size_bits,
            "little",
        )

        big_raw = decode_unsigned_values(
            raw_data,
            element_size_bits,
            "big",
        )

        output["axes"][axis_name] = {
            "metadata": axis_summary,
            "raw_hex": raw_data.hex(" ").upper(),
            "little_endian": {
                "raw_values": little_raw,
                "converted": apply_linear_conversion(
                    little_raw,
                    axis_summary.get("equation"),
                    axis_summary.get("decimal_places"),
                ),
            },
            "big_endian": {
                "raw_values": big_raw,
                "converted": apply_linear_conversion(
                    big_raw,
                    axis_summary.get("equation"),
                    axis_summary.get("decimal_places"),
                ),
            },
        }

    return output

@mcp.tool()
def read_xdf_table(
    xdf_name: str,
    bin_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    """
    Read and decode a verified XDF table from an approved BIN.

    This tool is read-only.

    The item_index must use the same item_type collection from which
    the index was obtained.
    """
    if not isinstance(item_index, int) or item_index < 0:
        raise ValueError(
            "item_index must be a non-negative integer."
        )

    requested_type = item_type.strip().lower()

    if requested_type not in {
        "all",
        "table",
        "tables",
    }:
        raise ValueError(
            "item_type must be 'all' or 'table'."
        )

    xdf_path = resolve_xdf_file(xdf_name)
    bin_path = resolve_bin_file(bin_name)

    root = parse_xdf_root(xdf_path)
    items = iter_calibration_items(root)

    if requested_type in {"table", "tables"}:
        items = [
            item
            for item in items
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]

    if item_index >= len(items):
        raise ValueError(
            f"item_index {item_index} is outside the available range. "
            f"There are {len(items)} matching items."
        )

    table = items[item_index]

    if clean_xml_tag(table.tag).lower() != "xdftable":
        raise ValueError(
            f"Item {item_index} is "
            f"{clean_xml_tag(table.tag)}, not XDFTABLE."
        )

    decoded_axes: dict[str, Any] = {}

    for axis_id in ("x", "y", "z"):
        axis = get_axis_from_table(table, axis_id)
        axis_summary = summarise_xdf_axis(axis)

        if axis_summary.get("address_decimal") is not None:
            decoded_axes[axis_id] = decode_axis_values(
                bin_path,
                axis_summary,
            )
        else:
            decoded_axes[axis_id] = decode_unaddressed_axis(
                axis,
                axis_summary,
            )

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

    dimension_consistency = {
        "x_count": len(x_values),
        "y_count": len(y_values),
        "z_rows": int(row_count),
        "z_columns": int(column_count),
        "x_matches_z_columns": (
            len(x_values) == int(column_count)
        ),
        "y_matches_z_rows": (
            len(y_values) == int(row_count)
        ),
    }

    return {
        "xdf_name": xdf_path.name,
        "bin_name": bin_name.replace("\\", "/"),
        "bin_sha256": calculate_sha256(bin_path),
        "item_index": item_index,
        "item_type_filter": requested_type,
        "item_type": clean_xml_tag(table.tag),
        "title": find_direct_child_text(table, "title"),
        "description": find_direct_child_text(
            table,
            "description",
        ),
        "x_axis": decoded_axes["x"],
        "y_axis": decoded_axes["y"],
        "z_axis": decoded_axes["z"],
        "z_matrix": z_matrix,
        "dimension_consistency": dimension_consistency,
        "read_only_operation": True,
        "verified_decoder_rules": {
            "type_flags_0x02": "little-endian",
            "verification_map": "LDRXN",
            "verification_bin_sha256": calculate_sha256(bin_path),
        },
    }

# ---------------------------------------------------------------------------
# Server entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()