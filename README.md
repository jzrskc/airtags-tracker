# AirTag Location History Tracker

A macOS CLI app for tracking the location history of your AirTags. Apple Find My only shows the **current** location — this application periodically reads that data and builds a **complete history** in an SQLite database.

## How It Works

```
┌──────────────┐     screencapture      ┌──────────────┐     Vision OCR     ┌────────────┐
│   Find My    │  ─────────────────▶    │  Screenshot  │  ──────────────▶   │  JSON text │
│  (macOS app) │   -R x,y,w,h (regija) │  (.png temp) │   Apple AI engine  │  + bounding │
└──────────────┘                        └──────────────┘                    │    boxes    │
                                                                           └──────┬─────┘
                                                                                  │
     ┌──────────┐      Python parser     ┌──────────────┐     filter + group      │
     │  SQLite  │  ◀────────────────     │  Structured  │  ◀──────────────────────┘
     │ history  │   save if changed      │   readings   │   sidebar text only
     │   .db    │                        │  name+loc+t  │
     └──────────┘                        └──────────────┘
```

### Step by Step

1. **Screenshot** — `screencapture -R x,y,w,h` captures only the Find My window (not the entire screen). Window coordinates are read automatically via AppleScript/Accessibility API.

2. **OCR** — Apple Vision framework (`VNRecognizeTextRequest`) reads all text from the screenshot. This is the same AI engine iOS uses for Live Text. It runs locally, doesn't send anything to a server. Returns JSON with text and position (bounding box) for each block.

3. **Parser** — Python filters the OCR output:
   - Uses **x-coordinate** to separate sidebar from map (sidebar is on the left, x < 0.22)
   - Groups text by **y-coordinate** (lines close together belong to the same AirTag)
   - Splits "Location • Time" format into separate fields
   - Filters out UI noise (menu bar, tab names, street names from the map, etc.)

4. **Dedup + Save** — Compares each reading with the last entry in the database. Saves only if location or time has changed. No duplicates.

### Why Screenshots Instead of Direct Data Access?

On macOS Tahoe (26), Apple has **encrypted** the `Items.data` cache file and locked down Keychain access. The only alternatives are:
- ~~Reading `Items.data`~~ → encrypted, requires SIP disable
- ~~AppleScript UI text reading~~ → SwiftUI doesn't expose the `value` attribute
- **Screenshot + Vision OCR** → works reliably, uses Apple's own OCR engine

Screenshots are **temporary** — they're created in `/tmp/`, OCR reads them, and they're deleted immediately. They're never saved permanently.

## Installation

### Requirements

- macOS 15+ (Sequoia/Tahoe)
- Python 3.9+ (already installed on macOS)
- Find My app (built into macOS)

### Permissions

Terminal/iTerm must have the following permissions in **System Settings → Privacy & Security**:
- **Accessibility** — to read the position of the Find My window
- **Screen Recording** — for the `screencapture` command

### Setup

```bash
cd /Users/milan/Documents/airtags-tracker

# Create virtualenv and install
make install

# Activate
source .venv/bin/activate
```

## Usage

### Basic

```bash
# One-time read (Find My must be open with Items tab)
airtag poll

# Full pipeline: open Find My → click Items → screenshot → OCR → save
airtag poll --full

# Show all tracked AirTags with last location
airtag list

# Location history for a specific tag
airtag history "Auto"
airtag history "Milan's Bike"

# History of all tags
airtag history --all

# More records (default: 50)
airtag history --all -n 200
```

### Continuous Tracking

```bash
# Foreground daemon — polls every 15 minutes (Ctrl+C to stop)
airtag daemon

# Customize interval (in minutes)
airtag daemon --interval 5

# With automatic Find My opening
airtag daemon --full --interval 10
```

### Background Service (launchd)

```bash
# Install as a background service — starts automatically every 15 min
airtag service install

# Check status
airtag service status

# Stop and remove service
airtag service uninstall
```

### Export Data

```bash
# JSON export to stdout
airtag export

# CSV export to file
airtag export --format csv -o ~/Desktop/airtag_history.csv

# JSON export to file
airtag export --format json -o ~/Desktop/airtag_history.json
```

### Debug and Info

```bash
# Show all paths and statistics
airtag info

# Show raw OCR output (for debugging)
airtag poll --raw

# Verbose mode (logging to stderr)
airtag -v poll
```

## Where Data Is Stored

| What | Path | Format |
|-----|------|--------|
| **Database** | `~/.airtag-tracker/history.db` | SQLite |
| **Log file** | `~/.airtag-tracker/tracker.log` | Plain text |
| **launchd config** | `~/Library/LaunchAgents/com.milan.airtag-tracker.plist` | XML plist |
| **Screenshots** | `/tmp/findmy_ocr_*.png` | PNG (temporary, deleted immediately) |

### Database Access

The database is a regular SQLite file. You can open it with any SQLite tool:

```bash
# From terminal
sqlite3 ~/.airtag-tracker/history.db

# SQL queries
sqlite3 ~/.airtag-tracker/history.db "SELECT * FROM readings ORDER BY timestamp_recorded DESC LIMIT 20;"
sqlite3 ~/.airtag-tracker/history.db "SELECT * FROM devices;"

# Export to CSV directly from SQLite
sqlite3 -header -csv ~/.airtag-tracker/history.db "SELECT * FROM readings;" > ~/Desktop/readings.csv
```

Or use a GUI tool like [DB Browser for SQLite](https://sqlitebrowser.org/).

### Database Schema

**`devices` table** — list of all AirTags
| Column | Type | Description |
|--------|------|-------------|
| id | INTEGER | Primary key |
| name | TEXT | AirTag name (e.g. "Auto") |
| emoji | TEXT | Emoji icon |
| first_seen | TEXT | When first seen (ISO 8601) |
| last_seen | TEXT | Last activity (ISO 8601) |

**`readings` table** — each location record
| Column | Type | Description |
|--------|------|-------------|
| id | INTEGER | Primary key |
| device_name | TEXT | AirTag name |
| location_text | TEXT | Location (e.g. "Erwin-Moritz-Reiniger-Straße, Baiersdorf") |
| time_text | TEXT | Time from Find My (e.g. "17 min ago") |
| timestamp_recorded | TEXT | When the record was created (ISO 8601) |

## Starting and Stopping Tracking

### Option A: Foreground (visible in terminal)

```bash
# Start
source .venv/bin/activate
airtag daemon --interval 15

# Stop: Ctrl+C
```

### Option B: Background Service (automatic)

```bash
source .venv/bin/activate

# Start (survives Mac restart)
airtag service install

# Check if it's running
airtag service status

# Stop
airtag service uninstall
```

### Option C: Manual with cron

```bash
# Add to crontab
crontab -e

# Add line (runs every 15 min):
*/15 * * * * cd /Users/milan/Documents/airtags-tracker && .venv/bin/airtag poll >> ~/.airtag-tracker/cron.log 2>&1
```

## Project Structure

```
airtags-tracker/
├── scripts/
│   ├── findmy_ocr.swift          # Swift script: screenshot + Vision OCR
│   └── prepare_findmy.sh         # AppleScript helper for opening Find My
├── tracker/
│   ├── __init__.py
│   ├── __main__.py               # python -m tracker.cli
│   ├── cli.py                    # Click CLI (airtag command)
│   ├── config.py                 # Paths and settings
│   ├── db.py                     # SQLite database
│   └── parser.py                 # OCR output → structured data
├── Makefile                      # Build and install commands
├── pyproject.toml                # Python package config
└── README.md
```

## Limitations

- **Find My must be open** with the Items tab visible on screen (not minimized)
- **Window must be on primary monitor** — `screencapture -R` only captures the primary display
- **Textual location** — we get address/city as text, not GPS coordinates (lat/lon)
- **~15 min precision** — Apple doesn't update AirTag locations more frequently than every 15 minutes
- **OCR accuracy** — rarely, but OCR errors are possible for unusual street names
- **macOS only** — script uses Apple Vision framework and macOS screencapture

## Troubleshooting

**"No AirTag items detected"**
- Check if Find My is open and the Items tab is active
- Try: `airtag poll --full` (automatically opens Find My and clicks Items)
- Check Accessibility permission for Terminal

**"Swift script not found"**
- Check that `scripts/findmy_ocr.swift` exists
- Run from the project directory: `cd /Users/milan/Documents/airtags-tracker`

**OCR returns wrong data**
- Use `airtag poll --raw` to see raw OCR output
- Check that the Find My window isn't covered by another window
- Enlarge the window for better readability

**"Screen recording permission"**
- System Settings → Privacy & Security → Screen Recording → add Terminal/iTerm
