from pathlib import Path

from mcp.server.fastmcp import FastMCP

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CALIBRATION_ROOT = PROJECT_ROOT / "calibrations"
DEFINITION_ROOT = PROJECT_ROOT / "definitions"
LOG_ROOT = PROJECT_ROOT / "logs"

mcp = FastMCP("Audi S3 Calibration Assistant")


def safe_files(directory: Path, extension: str) -> list[str]:
    """
    Return file names from an approved directory.

    Only names are returned. The MCP client is not given arbitrary
    filesystem access.
    """
    if not directory.exists():
        return []

    return sorted(
        file.name
        for file in directory.iterdir()
        if file.is_file() and file.suffix.lower() == extension.lower()
    )


@mcp.tool()
def server_status() -> dict:
    """Return the MCP server status and current safety mode."""
    return {
        "status": "running",
        "mode": "read-only",
        "project_root": str(PROJECT_ROOT),
        "bin_writing_enabled": False,
        "ecu_flashing_enabled": False,
    }


@mcp.tool()
def list_bin_files() -> list[str]:
    """List BIN files available in approved calibration folders."""
    results = []

    for folder_name in ("original", "working", "candidates"):
        folder = CALIBRATION_ROOT / folder_name

        for filename in safe_files(folder, ".bin"):
            results.append(f"{folder_name}/{filename}")

    return results


@mcp.tool()
def list_xdf_files() -> list[str]:
    """List available TunerPro XDF definition files."""
    return safe_files(DEFINITION_ROOT, ".xdf")


@mcp.tool()
def list_log_files() -> list[str]:
    """List available CSV logger files."""
    return safe_files(LOG_ROOT, ".csv")


if __name__ == "__main__":
    mcp.run()