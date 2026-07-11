#!/usr/bin/env python3
"""Migrate a local SQLite database to Turso.

Usage:
  export TURSO_DATABASE_URL=libsql://your-db-org.turso.io
  export TURSO_AUTH_TOKEN=...
  uv run python scripts/migrate_sqlite_to_turso.py ~/.ytsummariser/data.db

Dry-run (no writes):
  uv run python scripts/migrate_sqlite_to_turso.py --dry-run

Overwrite existing Turso data:
  uv run python scripts/migrate_sqlite_to_turso.py --force
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ytsummariser.adapters.migrate_to_turso import migrate  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate local SQLite data to Turso")
    parser.add_argument(
        "source",
        nargs="?",
        default=os.path.expanduser("~/.ytsummariser/data.db"),
        help="Path to the local SQLite file (default: ~/.ytsummariser/data.db)",
    )
    parser.add_argument(
        "--turso-url",
        default=os.environ.get("YTS_TURSO_URL", "") or os.environ.get("TURSO_DATABASE_URL", ""),
    )
    parser.add_argument(
        "--auth-token",
        default=os.environ.get("YTS_TURSO_AUTH_TOKEN", "") or os.environ.get("TURSO_AUTH_TOKEN", ""),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report row counts that would be copied without writing to Turso",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing data in the destination Turso database",
    )
    args = parser.parse_args()

    counts = migrate(
        Path(args.source).resolve(),
        args.turso_url,
        args.auth_token,
        dry_run=args.dry_run,
        force=args.force,
    )
    label = "Dry-run complete" if args.dry_run else "Migration complete"
    print(f"{label}:")
    for table, count in sorted(counts.items()):
        print(f"  {table}: {count} row(s)")


if __name__ == "__main__":
    main()
