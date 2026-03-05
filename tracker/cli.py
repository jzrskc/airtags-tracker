"""CLI for AirTag Location History Tracker."""

import csv
import io
import json
import sys
import time
import logging
from datetime import datetime
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

from .config import (
    APP_DIR,
    DB_PATH,
    LOG_PATH,
    LAUNCHD_LABEL,
    LAUNCHD_PLIST,
    DEFAULT_INTERVAL_MINUTES,
    SWIFT_BINARY,
    ensure_app_dir,
)
from .db import get_connection, save_reading, get_devices, get_history, get_reading_count, export_all
from .parser import capture_and_parse, run_capture

console = Console()
error_console = Console(stderr=True)


def setup_logging(verbose: bool = False):
    """Configure logging."""
    ensure_app_dir()
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(LOG_PATH),
            logging.StreamHandler(sys.stderr) if verbose else logging.NullHandler(),
        ],
    )


@click.group()
@click.option("--verbose", "-v", is_flag=True, help="Enable verbose output")
def cli(verbose):
    """AirTag Location History Tracker for macOS.

    Captures Find My app data via screenshot + OCR and stores
    location history in a local SQLite database.
    """
    setup_logging(verbose)


@cli.command()
@click.option("--full", is_flag=True, help="Full pipeline: activate Find My → Items tab → capture")
@click.option("--raw", is_flag=True, help="Show raw OCR output instead of parsed items")
def poll(full, raw):
    """Capture current AirTag locations and save to database."""
    command = "full" if full else "capture"

    try:
        if raw:
            lines = run_capture(command)
            for line in lines:
                console.print(f"[dim]{line.x:.2f},{line.y:.2f}[/dim] {line.text}")
            return

        items = capture_and_parse(command)

        if not items:
            error_console.print("[yellow]No AirTag items detected in Find My sidebar.[/yellow]")
            error_console.print("[dim]Make sure Find My is open with the Items tab selected.[/dim]")
            return

        conn = get_connection()
        new_count = 0
        for item in items:
            is_new = save_reading(
                conn,
                device_name=item.name,
                location_text=item.location_text,
                time_text=item.time_text,
                emoji=item.emoji,
            )
            if is_new:
                new_count += 1

        table = Table(title="AirTag Poll Results", box=box.ROUNDED)
        table.add_column("Name", style="cyan bold")
        table.add_column("Location", style="green")
        table.add_column("Time", style="yellow")
        table.add_column("Status", style="dim")

        for item in items:
            table.add_row(
                item.name,
                item.location_text or "[dim]—[/dim]",
                item.time_text or "[dim]—[/dim]",
                "[green]NEW[/green]" if new_count > 0 else "[dim]unchanged[/dim]",
            )

        console.print(table)
        console.print(f"\n[dim]Saved {new_count} new reading(s) to {DB_PATH}[/dim]")
        conn.close()

    except FileNotFoundError as e:
        error_console.print(f"[red]Error:[/red] {e}")
        error_console.print("[dim]Check that scripts/findmy_ocr.swift exists.[/dim]")
        sys.exit(1)
    except RuntimeError as e:
        error_console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)


@cli.command(name="list")
def list_devices():
    """Show all tracked AirTags with last known location."""
    conn = get_connection()
    devices = get_devices(conn)

    if not devices:
        console.print("[yellow]No devices tracked yet. Run 'airtag poll' first.[/yellow]")
        return

    table = Table(title="Tracked AirTags", box=box.ROUNDED)
    table.add_column("Name", style="cyan bold")
    table.add_column("Last Location", style="green")
    table.add_column("Time Info", style="yellow")
    table.add_column("Last Recorded", style="dim")
    table.add_column("Readings", justify="right", style="magenta")

    for dev in devices:
        count = get_reading_count(conn, dev["name"])
        recorded = dev.get("timestamp_recorded", "")
        if recorded:
            try:
                dt = datetime.fromisoformat(recorded)
                recorded = dt.strftime("%Y-%m-%d %H:%M")
            except (ValueError, TypeError):
                pass

        table.add_row(
            f"{dev.get('emoji', '')} {dev['name']}".strip(),
            dev.get("location_text", "—") or "—",
            dev.get("time_text", "—") or "—",
            recorded or "—",
            str(count),
        )

    console.print(table)
    conn.close()


@cli.command()
@click.argument("name", required=False)
@click.option("--all", "show_all", is_flag=True, help="Show all devices")
@click.option("--limit", "-n", default=50, help="Number of records to show")
def history(name, show_all, limit):
    """Show location history for an AirTag.

    Usage:
      airtag history "Auto"        → history for specific tag
      airtag history --all         → all tags
    """
    if not name and not show_all:
        console.print("[yellow]Specify a device name or use --all[/yellow]")
        console.print("[dim]Use 'airtag list' to see available devices.[/dim]")
        return

    conn = get_connection()
    device_name = None if show_all else name
    records = get_history(conn, device_name=device_name, limit=limit)

    if not records:
        console.print("[yellow]No history found.[/yellow]")
        return

    title = "All Location History" if show_all else f"History: {name}"
    table = Table(title=title, box=box.ROUNDED)
    table.add_column("Device", style="cyan bold")
    table.add_column("Location", style="green")
    table.add_column("Time Info", style="yellow")
    table.add_column("Recorded At", style="dim")

    for rec in records:
        recorded = rec["timestamp_recorded"]
        try:
            dt = datetime.fromisoformat(recorded)
            recorded = dt.strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            pass

        table.add_row(
            rec["device_name"],
            rec["location_text"] or "—",
            rec["time_text"] or "—",
            recorded,
        )

    console.print(table)
    total = get_reading_count(conn, device_name=device_name)
    if total > limit:
        console.print(f"[dim]Showing {limit} of {total} records. Use -n to see more.[/dim]")
    conn.close()


@cli.command()
@click.option("--format", "fmt", type=click.Choice(["json", "csv"]), default="json", help="Export format")
@click.option("--output", "-o", type=click.Path(), help="Output file (default: stdout)")
def export(fmt, output):
    """Export all location history."""
    conn = get_connection()
    records = export_all(conn)
    conn.close()

    if not records:
        error_console.print("[yellow]No data to export.[/yellow]")
        return

    if fmt == "json":
        content = json.dumps(records, indent=2, ensure_ascii=False)
    else:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=["device_name", "location_text", "time_text", "timestamp_recorded"])
        writer.writeheader()
        writer.writerows(records)
        content = buf.getvalue()

    if output:
        Path(output).write_text(content, encoding="utf-8")
        console.print(f"[green]Exported {len(records)} records to {output}[/green]")
    else:
        click.echo(content)


@cli.command()
@click.option("--interval", "-i", default=DEFAULT_INTERVAL_MINUTES, help="Poll interval in minutes")
@click.option("--full", is_flag=True, help="Use full pipeline (activate + click Items tab)")
def daemon(interval, full):
    """Run continuous polling (foreground process)."""
    command = "full" if full else "capture"
    console.print(f"[cyan]AirTag Tracker daemon started[/cyan]")
    console.print(f"[dim]Polling every {interval} minutes. Press Ctrl+C to stop.[/dim]")

    try:
        while True:
            try:
                items = capture_and_parse(command)
                conn = get_connection()
                new_count = 0

                for item in items:
                    is_new = save_reading(
                        conn,
                        device_name=item.name,
                        location_text=item.location_text,
                        time_text=item.time_text,
                        emoji=item.emoji,
                    )
                    if is_new:
                        new_count += 1

                now = datetime.now().strftime("%H:%M:%S")
                if new_count > 0:
                    console.print(f"[green][{now}] {len(items)} items, {new_count} new readings[/green]")
                else:
                    console.print(f"[dim][{now}] {len(items)} items, no changes[/dim]")

                conn.close()
                logging.info(f"Poll: {len(items)} items, {new_count} new")

            except Exception as e:
                now = datetime.now().strftime("%H:%M:%S")
                error_console.print(f"[red][{now}] Error: {e}[/red]")
                logging.error(f"Poll error: {e}")

            time.sleep(interval * 60)

    except KeyboardInterrupt:
        console.print("\n[yellow]Daemon stopped.[/yellow]")


@cli.group()
def service():
    """Manage the background launchd service."""
    pass


@service.command()
def install():
    """Install launchd agent for automatic polling."""
    import subprocess

    ensure_app_dir()

    # Find the Python executable and script location
    python_path = sys.executable
    script_dir = Path(__file__).parent.parent.resolve()

    plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>{LAUNCHD_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>{python_path}</string>
        <string>-m</string>
        <string>tracker.cli</string>
        <string>poll</string>
    </array>
    <key>WorkingDirectory</key>
    <string>{script_dir}</string>
    <key>StartInterval</key>
    <integer>{DEFAULT_INTERVAL_MINUTES * 60}</integer>
    <key>StandardOutPath</key>
    <string>{LOG_PATH}</string>
    <key>StandardErrorPath</key>
    <string>{LOG_PATH}</string>
    <key>RunAtLoad</key>
    <true/>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>
</dict>
</plist>
"""
    LAUNCHD_PLIST.parent.mkdir(parents=True, exist_ok=True)
    LAUNCHD_PLIST.write_text(plist_content)

    # Load the agent
    subprocess.run(["launchctl", "unload", str(LAUNCHD_PLIST)], capture_output=True)
    result = subprocess.run(["launchctl", "load", str(LAUNCHD_PLIST)], capture_output=True, text=True)

    if result.returncode == 0:
        console.print(f"[green]Service installed and started.[/green]")
        console.print(f"[dim]Plist: {LAUNCHD_PLIST}[/dim]")
        console.print(f"[dim]Logs:  {LOG_PATH}[/dim]")
        console.print(f"[dim]Polling every {DEFAULT_INTERVAL_MINUTES} minutes.[/dim]")
    else:
        error_console.print(f"[red]Failed to load service: {result.stderr}[/red]")


@service.command()
def uninstall():
    """Remove the launchd agent."""
    import subprocess

    if LAUNCHD_PLIST.exists():
        subprocess.run(["launchctl", "unload", str(LAUNCHD_PLIST)], capture_output=True)
        LAUNCHD_PLIST.unlink()
        console.print("[green]Service uninstalled.[/green]")
    else:
        console.print("[yellow]Service not installed.[/yellow]")


@service.command()
def status():
    """Check if the background service is running."""
    import subprocess

    result = subprocess.run(
        ["launchctl", "list", LAUNCHD_LABEL],
        capture_output=True,
        text=True,
    )

    if result.returncode == 0:
        console.print(f"[green]Service is running.[/green]")
        console.print(f"[dim]{result.stdout}[/dim]")
    else:
        console.print("[yellow]Service is not running.[/yellow]")
        if LAUNCHD_PLIST.exists():
            console.print(f"[dim]Plist exists at {LAUNCHD_PLIST}. Try 'airtag service install'.[/dim]")


@cli.command()
def info():
    """Show app info and paths."""
    conn = get_connection()
    total_readings = get_reading_count(conn)
    total_devices = len(get_devices(conn))
    conn.close()

    info_text = f"""[cyan bold]AirTag Location History Tracker[/cyan bold]

[dim]Config directory:[/dim]  {APP_DIR}
[dim]Database:[/dim]          {DB_PATH}
[dim]Log file:[/dim]          {LOG_PATH}
[dim]Swift binary:[/dim]      {SWIFT_BINARY}
[dim]Binary exists:[/dim]     {"✓" if SWIFT_BINARY.exists() else "✗ (run 'make build')"}
[dim]Service plist:[/dim]     {LAUNCHD_PLIST}
[dim]Service active:[/dim]    {"✓" if LAUNCHD_PLIST.exists() else "✗"}

[dim]Tracked devices:[/dim]   {total_devices}
[dim]Total readings:[/dim]    {total_readings}
[dim]DB size:[/dim]           {_format_size(DB_PATH)}"""

    console.print(Panel(info_text, title="Info", box=box.ROUNDED))


def _format_size(path: Path) -> str:
    """Human-readable file size."""
    if not path.exists():
        return "—"
    size = path.stat().st_size
    for unit in ["B", "KB", "MB", "GB"]:
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def main():
    cli()


if __name__ == "__main__":
    main()
