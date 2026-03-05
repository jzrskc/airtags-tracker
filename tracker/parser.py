"""Parser for Find My OCR output.

Takes JSON output from the Swift findmy-capture CLI (array of OCR text blocks
with bounding boxes) and extracts structured AirTag location data.

The Find My app sidebar shows items as:
    [emoji] Item Name
    Location text (e.g., "Erlangen, Bavaria")
    Time text (e.g., "5 minutes ago" or "Now")

We use the bounding box x-coordinate to filter sidebar text (left side of window)
and group by y-coordinate to cluster lines belonging to the same item.
"""

import json
import re
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional

from .config import SWIFT_SCRIPT, SIDEBAR_X_THRESHOLD, GROUP_Y_THRESHOLD


@dataclass
class OCRLine:
    """A single OCR text line with position."""
    text: str
    x: float
    y: float
    width: float
    height: float
    confidence: float


@dataclass
class AirTagReading:
    """Parsed AirTag location reading."""
    name: str
    location_text: str
    time_text: str
    emoji: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


# Known UI labels to filter out (not item data)
NOISE_PATTERNS = [
    r"^People$", r"^Devices$", r"^Items$",
    r"^Find My$", r"^File$", r"^Edit$", r"^View$", r"^Window$", r"^Help$",
    r"^Me$", r"^Legal$",
    r"^Items I Shared", r"^Shared with",  # section headers
    r"^\d+\s*km$",  # distance indicators (0 km, 8 km)
    r"^Mon\b", r"^Tue\b", r"^Wed\b", r"^Thu\b", r"^Fri\b", r"^Sat\b", r"^Sun\b",
    r"^\d{1,2}:\d{2}$",  # time in menubar
    r"^\d+%",  # battery percentage
    r"^[A-Z]{2}$",  # 2-letter codes (language indicators etc.)
    r"^[•\+\-\=\>\<\$\|\*\¿]",  # bullet points and symbols
    r"^3D$",  # map controls
]

# Street name patterns (from map, not sidebar)
MAP_PATTERNS = [
    r"STRASSE$", r"STRABE$", r"STRA[SB]E$", r"^AM\s", r"WEG$", r"RING$",
    r"DAMM$", r"KANAL$", r"^BAB\b",
]

# Time patterns that indicate a time_text field
TIME_PATTERNS = [
    r"\d+\s*(?:minute|hour|day|week|month)s?\s*ago",
    r"^Now$",
    r"^Just now$",
    r"^Today",
    r"^Yesterday",
    r"^\d+\s*(?:min|hr|h|d|w)",
    r"^about\s+\d+",
    r"^Updated",
    r"^Last seen",
    r"vor\s+\d+",  # German "vor 5 Minuten"
    r"^Gerade$",   # German "Now"
    r"prije\s+\d+",  # Croatian
]


def is_noise(text: str) -> bool:
    """Check if text is UI noise (menu items, tab labels, etc.)."""
    for pattern in NOISE_PATTERNS:
        if re.match(pattern, text.strip(), re.IGNORECASE):
            return True
    return False


def is_map_text(text: str) -> bool:
    """Check if text looks like a map street label."""
    upper = text.strip().upper()
    for pattern in MAP_PATTERNS:
        if re.search(pattern, upper):
            return True
    # All-caps multi-word text is likely a street name on the map
    if text.strip().isupper() and len(text.strip()) > 3:
        return True
    return False


def is_time_text(text: str) -> bool:
    """Check if text is a time indicator."""
    for pattern in TIME_PATTERNS:
        if re.search(pattern, text.strip(), re.IGNORECASE):
            return True
    return False


def run_capture(command: str = "capture") -> list[OCRLine]:
    """Run the Swift OCR script and return OCR lines."""
    script = str(SWIFT_SCRIPT)
    if not Path(script).exists():
        raise FileNotFoundError(
            f"Swift script not found at {script}."
        )

    result = subprocess.run(
        ["swift", script, command],
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"findmy-capture failed (exit {result.returncode}): {result.stderr}"
        )

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Invalid JSON from findmy-capture: {e}\nOutput: {result.stdout[:200]}")

    return [
        OCRLine(
            text=item["text"],
            x=item["x"],
            y=item["y"],
            width=item["width"],
            height=item["height"],
            confidence=item["confidence"],
        )
        for item in data
    ]


def filter_sidebar(lines: list[OCRLine]) -> list[OCRLine]:
    """Filter OCR lines to only sidebar content (left side of window)."""
    sidebar = []
    for line in lines:
        # Sidebar items are on the left side of the window
        if line.x < SIDEBAR_X_THRESHOLD:
            if not is_noise(line.text) and not is_map_text(line.text):
                sidebar.append(line)
    return sidebar


def group_lines(lines: list[OCRLine]) -> list[list[OCRLine]]:
    """Group sidebar lines into item blocks by y-proximity."""
    if not lines:
        return []

    # Sort by y position
    sorted_lines = sorted(lines, key=lambda l: l.y)

    groups: list[list[OCRLine]] = []
    current_group: list[OCRLine] = [sorted_lines[0]]

    for line in sorted_lines[1:]:
        prev = current_group[-1]
        # If this line is close to the previous one, it's part of the same item
        if abs(line.y - prev.y) < GROUP_Y_THRESHOLD:
            current_group.append(line)
        else:
            groups.append(current_group)
            current_group = [line]

    if current_group:
        groups.append(current_group)

    return groups


def split_location_time(text: str) -> tuple[str, str]:
    """Split 'Location • Time' format into (location, time).

    Examples:
        'Home • 3 min ago'       → ('Home', '3 min ago')
        'Home • Now'             → ('Home', 'Now')
        'Baiersdorf • 17 min ago' → ('Baiersdorf', '17 min ago')
        'Just a location'        → ('Just a location', '')
    """
    # Try splitting on bullet separator (• or ·)
    if '•' in text:
        parts = text.split('•', 1)
        return parts[0].strip(), parts[1].strip()
    if '·' in text:
        parts = text.split('·', 1)
        return parts[0].strip(), parts[1].strip()

    # No separator — check if the whole text is a time
    if is_time_text(text):
        return '', text

    return text, ''


def parse_item_group(group: list[OCRLine]) -> Optional[AirTagReading]:
    """Parse a group of OCR lines into an AirTag reading.

    Find My sidebar shows items as:
        Line 1: Item Name (e.g., "Auto")
        Line 2: Location • Time (e.g., "Home • 3 min ago")
        OR
        Line 2: Address line 1 (e.g., "Erwin-Moritz-Reiniger-Straße,")
        Line 3: City • Time (e.g., "Baiersdorf • 17 min ago")
    """
    if not group:
        return None

    texts = [line.text.strip() for line in group]

    # Filter out any remaining noise
    texts = [t for t in texts if t and len(t) > 1 and not is_noise(t)]

    if not texts:
        return None

    name = texts[0]

    # Skip if name looks like map text or noise
    if is_map_text(name) or is_noise(name):
        return None

    location_parts: list[str] = []
    time_text = ""

    for text in texts[1:]:
        loc, time = split_location_time(text)
        if loc:
            location_parts.append(loc)
        if time and not time_text:
            time_text = time

    # Join multi-line addresses: "Erwin-Moritz-Reiniger-Straße," + "Baiersdorf"
    location = ", ".join(location_parts) if location_parts else ""
    # Clean up double commas from trailing commas in OCR
    location = re.sub(r",\s*,", ",", location)
    # Remove trailing comma
    location = location.rstrip(",").strip()

    if not name:
        return None

    return AirTagReading(
        name=name,
        location_text=location,
        time_text=time_text,
    )


def parse_ocr_output(lines: list[OCRLine]) -> list[AirTagReading]:
    """Full parsing pipeline: filter sidebar → group → parse items."""
    sidebar = filter_sidebar(lines)
    groups = group_lines(sidebar)

    items = []
    for group in groups:
        item = parse_item_group(group)
        if item:
            items.append(item)

    return items


def capture_and_parse(command: str = "capture") -> list[AirTagReading]:
    """Run capture and parse in one call."""
    lines = run_capture(command)
    return parse_ocr_output(lines)
