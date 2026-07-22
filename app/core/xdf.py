from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

from .files import calculate_sha256, resolve_xdf_file


def clean_xml_tag(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def safe_text(value: str | None, maximum_length: int = 500) -> str | None:
    if value is None:
        return None

    cleaned = value.strip()
    if not cleaned:
        return None

    if len(cleaned) > maximum_length:
        return cleaned[:maximum_length] + "...[truncated]"

    return cleaned


def parse_xdf_root(path: Path) -> ET.Element:
    try:
        return ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ValueError(
            f"XDF XML parsing failed at line {exc.position[0]}, "
            f"column {exc.position[1]}: {exc}"
        ) from exc


def find_direct_child(
    element: ET.Element,
    tag_name: str,
) -> ET.Element | None:
    requested = tag_name.lower()

    for child in list(element):
        if clean_xml_tag(child.tag).lower() == requested:
            return child

    return None


def find_direct_child_text(
    element: ET.Element,
    tag_name: str,
) -> str | None:
    child = find_direct_child(element, tag_name)
    return safe_text(child.text) if child is not None else None


def parse_integer_value(value: str | None) -> int | None:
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


def summarise_category_memberships(
    element: ET.Element,
) -> list[dict[str, Any]]:
    memberships = []

    for child in list(element):
        if clean_xml_tag(child.tag).lower() == "categorymem":
            memberships.append(
                {
                    "attributes": dict(child.attrib),
                    "text": safe_text(child.text),
                }
            )

    return memberships


def summarise_xdf_axis(axis: ET.Element) -> dict[str, Any]:
    embedded_data = find_direct_child(axis, "EMBEDDEDDATA")
    math_element = find_direct_child(axis, "MATH")

    embedded_attributes = (
        dict(embedded_data.attrib) if embedded_data is not None else {}
    )

    address_raw = (
        embedded_attributes.get("mmedaddress")
        or embedded_attributes.get("address")
        or embedded_attributes.get("baseaddress")
    )
    address_decimal = parse_integer_value(address_raw)

    return {
        "axis_id": axis.attrib.get("id"),
        "unique_id": axis.attrib.get("uniqueid") or axis.attrib.get("uniqueID"),
        "address_raw": address_raw,
        "address_decimal": address_decimal,
        "address_hex": (
            f"0x{address_decimal:X}" if address_decimal is not None else None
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
        "equation": (
            math_element.attrib.get("equation")
            if math_element is not None
            else None
        ),
        "embedded_attributes": embedded_attributes,
    }


def summarise_xdf_item(
    element: ET.Element,
    item_index: int,
) -> dict[str, Any]:
    axes = [
        summarise_xdf_axis(child)
        for child in list(element)
        if clean_xml_tag(child.tag).lower() == "xdfaxis"
    ]

    return {
        "item_index": item_index,
        "item_type": clean_xml_tag(element.tag),
        "unique_id": (
            element.attrib.get("uniqueid") or element.attrib.get("uniqueID")
        ),
        "flags": element.attrib.get("flags"),
        "title": find_direct_child_text(element, "title"),
        "description": find_direct_child_text(element, "description"),
        "units": find_direct_child_text(element, "units"),
        "decimal_places_raw": find_direct_child_text(element, "decimalpl"),
        "category_memberships": summarise_category_memberships(element),
        "axes": axes,
    }


def iter_calibration_items(root: ET.Element) -> list[ET.Element]:
    accepted_tags = {"xdfconstant", "xdftable"}

    return [
        element
        for element in root.iter()
        if clean_xml_tag(element.tag).lower() in accepted_tags
    ]


def filter_items(
    items: list[ET.Element],
    item_type: str,
) -> list[ET.Element]:
    requested = item_type.strip().lower()

    if requested not in {
        "all", "constant", "constants", "table", "tables"
    }:
        raise ValueError(
            "item_type must be 'all', 'constant', or 'table'."
        )

    if requested in {"constant", "constants"}:
        return [
            item for item in items
            if clean_xml_tag(item.tag).lower() == "xdfconstant"
        ]

    if requested in {"table", "tables"}:
        return [
            item for item in items
            if clean_xml_tag(item.tag).lower() == "xdftable"
        ]

    return items


def get_xdf_metadata_core(xdf_name: str) -> dict[str, Any]:
    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    stat = path.stat()

    return {
        "xdf_name": path.name,
        "size_bytes": stat.st_size,
        "size_kib": round(stat.st_size / 1024, 2),
        "sha256": calculate_sha256(path),
        "root_tag": clean_xml_tag(root.tag),
        "root_attributes": dict(root.attrib),
        "direct_child_count": len(list(root)),
        "read_only_operation": True,
    }


def inspect_xdf_structure_core(
    xdf_name: str,
    maximum_example_paths: int = 100,
) -> dict[str, Any]:
    if not isinstance(maximum_example_paths, int):
        raise ValueError("maximum_example_paths must be an integer.")
    if not 1 <= maximum_example_paths <= 1000:
        raise ValueError(
            "maximum_example_paths must be between 1 and 1000."
        )

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)

    tag_counts: Counter[str] = Counter()
    example_paths: list[str] = []
    maximum_depth = 0
    total_elements = 0

    def walk(element: ET.Element, parent_path: str, depth: int) -> None:
        nonlocal maximum_depth, total_elements

        tag_name = clean_xml_tag(element.tag)
        current_path = (
            f"{parent_path}/{tag_name}" if parent_path else tag_name
        )

        tag_counts[tag_name] += 1
        total_elements += 1
        maximum_depth = max(maximum_depth, depth)

        if len(example_paths) < maximum_example_paths:
            example_paths.append(current_path)

        for child in list(element):
            walk(child, current_path, depth + 1)

    walk(root, "", 0)

    return {
        "xdf_name": path.name,
        "root_tag": clean_xml_tag(root.tag),
        "total_xml_elements": total_elements,
        "unique_tag_count": len(tag_counts),
        "maximum_nesting_depth": maximum_depth,
        "tag_counts": dict(
            sorted(
                tag_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ),
        "example_paths": example_paths,
        "example_paths_truncated": total_elements > maximum_example_paths,
        "read_only_operation": True,
    }


def list_xdf_top_level_elements_core(
    xdf_name: str,
    maximum_elements: int = 200,
) -> dict[str, Any]:
    if not isinstance(maximum_elements, int):
        raise ValueError("maximum_elements must be an integer.")
    if not 1 <= maximum_elements <= 2000:
        raise ValueError("maximum_elements must be between 1 and 2000.")

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    children = list(root)

    return {
        "xdf_name": path.name,
        "root_tag": clean_xml_tag(root.tag),
        "total_top_level_elements": len(children),
        "elements_truncated": len(children) > maximum_elements,
        "elements": [
            {
                "index": index,
                "tag": clean_xml_tag(child.tag),
                "attributes": dict(child.attrib),
                "text": safe_text(child.text),
                "child_count": len(list(child)),
            }
            for index, child in enumerate(children[:maximum_elements])
        ],
        "read_only_operation": True,
    }


def inspect_xdf_elements_by_tag_core(
    xdf_name: str,
    tag_name: str,
    maximum_results: int = 50,
) -> dict[str, Any]:
    if not isinstance(tag_name, str) or not tag_name.strip():
        raise ValueError("tag_name must be a non-empty string.")
    if not isinstance(maximum_results, int):
        raise ValueError("maximum_results must be an integer.")
    if not 1 <= maximum_results <= 500:
        raise ValueError("maximum_results must be between 1 and 500.")

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    requested = tag_name.strip().lower()

    matches = [
        element
        for element in root.iter()
        if clean_xml_tag(element.tag).lower() == requested
    ]

    results = []
    for element in matches[:maximum_results]:
        children = list(element)
        results.append(
            {
                "tag": clean_xml_tag(element.tag),
                "attributes": dict(element.attrib),
                "text": safe_text(element.text),
                "child_count": len(children),
                "children": [
                    {
                        "tag": clean_xml_tag(child.tag),
                        "attributes": dict(child.attrib),
                        "text": safe_text(child.text),
                        "child_count": len(list(child)),
                    }
                    for child in children[:50]
                ],
                "children_truncated": len(children) > 50,
            }
        )

    return {
        "xdf_name": path.name,
        "requested_tag": tag_name,
        "total_matches": len(matches),
        "results_truncated": len(matches) > maximum_results,
        "results": results,
        "read_only_operation": True,
    }


def get_xdf_item_counts_core(xdf_name: str) -> dict[str, Any]:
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


def list_xdf_items_core(
    xdf_name: str,
    item_type: str = "all",
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    if not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a non-negative integer.")
    if not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be an integer between 1 and 500.")

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    items = filter_items(iter_calibration_items(root), item_type)

    selected = items[offset:offset + limit]

    return {
        "xdf_name": path.name,
        "requested_item_type": item_type.strip().lower(),
        "total_matching_items": len(items),
        "offset": offset,
        "limit": limit,
        "returned_items": len(selected),
        "more_items_available": offset + limit < len(items),
        "items": [
            summarise_xdf_item(item, offset + local_index)
            for local_index, item in enumerate(selected)
        ],
        "read_only_operation": True,
    }


def search_xdf_items_core(
    xdf_name: str,
    query: str,
    item_type: str = "all",
    maximum_results: int = 100,
) -> dict[str, Any]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string.")
    if not isinstance(maximum_results, int) or not 1 <= maximum_results <= 500:
        raise ValueError(
            "maximum_results must be an integer between 1 and 500."
        )

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    items = filter_items(iter_calibration_items(root), item_type)
    query_lower = query.strip().lower()

    matches = []

    for item_index, item in enumerate(items):
        summary = summarise_xdf_item(item, item_index)

        searchable_values = [
            summary.get("title"),
            summary.get("description"),
            summary.get("units"),
            summary.get("unique_id"),
        ]

        for axis in summary.get("axes", []):
            searchable_values.extend(
                [axis.get("address_raw"), axis.get("address_hex")]
            )

        searchable_text = " ".join(
            str(value)
            for value in searchable_values
            if value is not None
        ).lower()

        if query_lower in searchable_text:
            matches.append(summary)

    return {
        "xdf_name": path.name,
        "query": query,
        "requested_item_type": item_type.strip().lower(),
        "total_matches": len(matches),
        "results_truncated": len(matches) > maximum_results,
        "results": matches[:maximum_results],
        "read_only_operation": True,
    }


def inspect_xdf_item_core(
    xdf_name: str,
    item_index: int,
    item_type: str = "all",
) -> dict[str, Any]:
    if not isinstance(item_index, int) or item_index < 0:
        raise ValueError("item_index must be a non-negative integer.")

    path = resolve_xdf_file(xdf_name)
    root = parse_xdf_root(path)
    items = filter_items(iter_calibration_items(root), item_type)

    if item_index >= len(items):
        raise ValueError(
            f"item_index {item_index} is outside the available range. "
            f"There are {len(items)} matching items."
        )

    element = items[item_index]
    children = []

    for child in list(element):
        grandchildren = []

        for grandchild in list(child):
            grandchildren.append(
                {
                    "tag": clean_xml_tag(grandchild.tag),
                    "attributes": dict(grandchild.attrib),
                    "text": safe_text(grandchild.text),
                    "children": [
                        {
                            "tag": clean_xml_tag(great.tag),
                            "attributes": dict(great.attrib),
                            "text": safe_text(great.text),
                        }
                        for great in list(grandchild)
                    ],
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
        "item_type_filter": item_type.strip().lower(),
        "summary": summarise_xdf_item(element, item_index),
        "root_attributes": dict(element.attrib),
        "children": children,
        "read_only_operation": True,
    }


def get_axis_from_table(
    table_element: ET.Element,
    axis_id: str,
) -> ET.Element:
    requested = axis_id.lower()

    for child in list(table_element):
        if (
            clean_xml_tag(child.tag).lower() == "xdfaxis"
            and child.attrib.get("id", "").lower() == requested
        ):
            return child

    raise ValueError(
        f"The XDF table does not contain an '{axis_id}' axis."
    )
