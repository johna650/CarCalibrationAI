from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

CALIBRATION_ROOT = PROJECT_ROOT / "calibrations"
DEFINITION_ROOT = PROJECT_ROOT / "definitions"
LOG_ROOT = PROJECT_ROOT / "logs"

APPROVED_BIN_FOLDERS: dict[str, Path] = {
    "original": CALIBRATION_ROOT / "original",
    "working": CALIBRATION_ROOT / "working",
    "candidates": CALIBRATION_ROOT / "candidates",
}

APPROVED_XDF_FOLDER = DEFINITION_ROOT
