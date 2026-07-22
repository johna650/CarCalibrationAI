from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from .paths import APPROVED_BIN_FOLDERS, APPROVED_XDF_FOLDER


def list_files(directory: Path, extension: str) -> list[str]:
    if not directory.exists():
        return []

    return sorted(
        file.name
        for file in directory.iterdir()
        if file.is_file() and file.suffix.lower() == extension.lower()
    )


def resolve_bin_file(bin_name: str) -> Path:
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

    if not filename or filename in {".", ".."}:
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

    if not resolved_path.is_file():
        raise FileNotFoundError(f"BIN file not found: {bin_name}")

    return resolved_path


def resolve_xdf_file(xdf_name: str) -> Path:
    if not isinstance(xdf_name, str) or not xdf_name.strip():
        raise ValueError("xdf_name must be a non-empty string.")

    filename = xdf_name.strip().replace("\\", "/")

    if "/" in filename or Path(filename).name != filename:
        raise ValueError(
            "xdf_name must contain only the filename, not a folder path."
        )

    if not filename.lower().endswith(".xdf"):
        raise ValueError("The requested file must have an .xdf extension.")

    approved_root = APPROVED_XDF_FOLDER.resolve()
    resolved_path = (approved_root / filename).resolve()

    if resolved_path.parent != approved_root:
        raise ValueError(
            "The requested path is outside the approved definitions folder."
        )

    if not resolved_path.is_file():
        raise FileNotFoundError(f"XDF file not found: {xdf_name}")

    return resolved_path


def calculate_sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as binary_file:
        for block in iter(lambda: binary_file.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def find_changed_regions(
    first_data: bytes,
    second_data: bytes,
) -> tuple[list[int], list[dict[str, int | str]]]:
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


def get_bin_metadata_core(bin_name: str) -> dict[str, Any]:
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


def compare_bin_files_core(
    first_bin: str,
    second_bin: str,
    maximum_reported_regions: int = 100,
) -> dict[str, Any]:
    if not isinstance(maximum_reported_regions, int):
        raise ValueError("maximum_reported_regions must be an integer.")
    if not 1 <= maximum_reported_regions <= 1000:
        raise ValueError(
            "maximum_reported_regions must be between 1 and 1000."
        )

    first_path = resolve_bin_file(first_bin)
    second_path = resolve_bin_file(second_bin)

    first_data = first_path.read_bytes()
    second_data = second_path.read_bytes()

    changed_offsets, changed_regions = find_changed_regions(
        first_data, second_data
    )

    first_size = len(first_data)
    second_size = len(second_data)
    total_regions = len(changed_regions)

    return {
        "first_bin": first_bin.replace("\\", "/"),
        "second_bin": second_bin.replace("\\", "/"),
        "first_size_bytes": first_size,
        "second_size_bytes": second_size,
        "common_range_bytes": min(first_size, second_size),
        "sizes_match": first_size == second_size,
        "first_sha256": calculate_sha256(first_path),
        "second_sha256": calculate_sha256(second_path),
        "files_identical": first_size == second_size and not changed_offsets,
        "changed_bytes_in_common_range": len(changed_offsets),
        "extra_bytes_after_common_range": abs(first_size - second_size),
        "total_changed_regions": total_regions,
        "regions_truncated": total_regions > maximum_reported_regions,
        "reported_region_limit": maximum_reported_regions,
        "changed_regions": changed_regions[:maximum_reported_regions],
        "read_only_operation": True,
    }


def read_bin_bytes_core(
    bin_name: str,
    start_offset: int,
    length: int = 16,
) -> dict[str, Any]:
    if not isinstance(start_offset, int):
        raise ValueError("start_offset must be an integer.")
    if not isinstance(length, int):
        raise ValueError("length must be an integer.")
    if start_offset < 0:
        raise ValueError("start_offset cannot be negative.")
    if not 1 <= length <= 4096:
        raise ValueError("length must be between 1 and 4096 bytes.")

    path = resolve_bin_file(bin_name)
    file_size = path.stat().st_size
    end_offset = start_offset + length

    if start_offset >= file_size:
        raise ValueError(
            f"start_offset is outside the file. File size is {file_size} bytes."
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
