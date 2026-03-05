"""SQLite database for AirTag location history."""

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import DB_PATH, ensure_app_dir


def get_connection() -> sqlite3.Connection:
    """Get a database connection, creating tables if needed."""
    ensure_app_dir()
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _create_tables(conn)
    return conn


def _create_tables(conn: sqlite3.Connection):
    """Create tables if they don't exist."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS devices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            emoji TEXT DEFAULT '',
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_name TEXT NOT NULL,
            location_text TEXT NOT NULL,
            time_text TEXT DEFAULT '',
            timestamp_recorded TEXT NOT NULL,
            FOREIGN KEY (device_name) REFERENCES devices(name)
        );

        CREATE INDEX IF NOT EXISTS idx_readings_device
            ON readings(device_name, timestamp_recorded DESC);

        CREATE INDEX IF NOT EXISTS idx_readings_time
            ON readings(timestamp_recorded DESC);
    """)
    conn.commit()


def save_reading(
    conn: sqlite3.Connection,
    device_name: str,
    location_text: str,
    time_text: str = "",
    emoji: str = "",
) -> bool:
    """Save a location reading. Returns True if new record was inserted (not a duplicate)."""
    now = datetime.now().isoformat()

    # Upsert device
    conn.execute(
        """
        INSERT INTO devices (name, emoji, first_seen, last_seen)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            last_seen = excluded.last_seen,
            emoji = CASE WHEN excluded.emoji != '' THEN excluded.emoji ELSE devices.emoji END
        """,
        (device_name, emoji, now, now),
    )

    # Check for duplicate: same device, same location, same time_text as last reading
    last = conn.execute(
        """
        SELECT location_text, time_text FROM readings
        WHERE device_name = ?
        ORDER BY timestamp_recorded DESC
        LIMIT 1
        """,
        (device_name,),
    ).fetchone()

    if last and last["location_text"] == location_text and last["time_text"] == time_text:
        # No change — skip
        return False

    # Insert new reading
    conn.execute(
        """
        INSERT INTO readings (device_name, location_text, time_text, timestamp_recorded)
        VALUES (?, ?, ?, ?)
        """,
        (device_name, location_text, time_text, now),
    )
    conn.commit()
    return True


def get_devices(conn: sqlite3.Connection) -> list[dict]:
    """Get all tracked devices with their last known location."""
    rows = conn.execute(
        """
        SELECT d.name, d.emoji, d.first_seen, d.last_seen,
               r.location_text, r.time_text, r.timestamp_recorded
        FROM devices d
        LEFT JOIN readings r ON r.device_name = d.name
            AND r.id = (
                SELECT id FROM readings
                WHERE device_name = d.name
                ORDER BY timestamp_recorded DESC
                LIMIT 1
            )
        ORDER BY d.name
        """
    ).fetchall()
    return [dict(row) for row in rows]


def get_history(
    conn: sqlite3.Connection,
    device_name: Optional[str] = None,
    limit: int = 50,
) -> list[dict]:
    """Get location history, optionally filtered by device name."""
    if device_name:
        rows = conn.execute(
            """
            SELECT device_name, location_text, time_text, timestamp_recorded
            FROM readings
            WHERE device_name = ?
            ORDER BY timestamp_recorded DESC
            LIMIT ?
            """,
            (device_name, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT device_name, location_text, time_text, timestamp_recorded
            FROM readings
            ORDER BY timestamp_recorded DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_reading_count(conn: sqlite3.Connection, device_name: Optional[str] = None) -> int:
    """Get total number of readings."""
    if device_name:
        row = conn.execute(
            "SELECT COUNT(*) as cnt FROM readings WHERE device_name = ?",
            (device_name,),
        ).fetchone()
    else:
        row = conn.execute("SELECT COUNT(*) as cnt FROM readings").fetchone()
    return row["cnt"] if row else 0


def export_all(conn: sqlite3.Connection) -> list[dict]:
    """Export all readings for backup/export."""
    rows = conn.execute(
        """
        SELECT device_name, location_text, time_text, timestamp_recorded
        FROM readings
        ORDER BY timestamp_recorded ASC
        """
    ).fetchall()
    return [dict(row) for row in rows]
