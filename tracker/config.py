"""Configuration and paths for AirTag Tracker."""

import os
from pathlib import Path

# App data directory
APP_DIR = Path.home() / ".airtag-tracker"
DB_PATH = APP_DIR / "history.db"
LOG_PATH = APP_DIR / "tracker.log"

# Find My app
FINDMY_PROCESS = "FindMy"
FINDMY_APP = "FindMy"

# Polling
DEFAULT_INTERVAL_MINUTES = 15

# OCR
SWIFT_SCRIPT = Path(__file__).parent.parent / "scripts" / "findmy_ocr.swift"
SWIFT_BINARY = Path(__file__).parent.parent / "bin" / "findmy-capture"  # legacy

# Sidebar detection: OCR text with x < this threshold is in sidebar
SIDEBAR_X_THRESHOLD = 0.22

# Vertical grouping: lines within this y-distance are grouped as one item
GROUP_Y_THRESHOLD = 0.05

# launchd
LAUNCHD_LABEL = "com.milan.airtag-tracker"
LAUNCHD_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"


def ensure_app_dir():
    """Create app data directory if it doesn't exist."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
