"""Command line. It prints counts and ids only, because the logs are public."""

import argparse
import os
import sys

from psycopg.conninfo import conninfo_to_dict

from reading_summarizer import __version__
from reading_summarizer.collect import collect
from reading_summarizer.db import migrate, migration_sql, missing_tables
from reading_summarizer.load import load
from reading_summarizer.notion import NotionClient
from reading_summarizer.sample_data import SAMPLE_ITEMS

# Where invented articles may go: this computer, or the database in compose.yaml.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "db"}


def _is_local(database_url: str) -> bool:
    # Ask the driver where it will connect: "?host=" overrides the URL, and
    # "hostaddr" or PGHOSTADDR overrides the host.
    conninfo = conninfo_to_dict(database_url)
    if "hostaddr" in conninfo or os.environ.get("PGHOSTADDR"):
        return False
    return conninfo.get("host") in LOCAL_HOSTS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reading_summarizer")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "command",
        choices=[
            "migrate",
            "collect",
            "sample-load",
            "check-tables",
            "migration-sql",
        ],
        help="migrate: update the tables. "
        "collect: copy new and changed Reading List pages into the database. "
        "check-tables: fail if a table is missing. "
        "migration-sql: print the SQL, without a database. "
        "sample-load: migrate, then load invented articles (development only).",
    )
    command = parser.parse_args(argv).command

    if command == "migration-sql":
        print(migration_sql())
        return 0

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("Set DATABASE_URL first.", file=sys.stderr)
        return 2
    if command == "collect":
        missing_settings = [
            name
            for name in ("NOTION_TOKEN", "NOTION_READING_LIST_ID")
            if not os.environ.get(name)
        ]
        if missing_settings:
            print(f"Set {', '.join(missing_settings)} first.", file=sys.stderr)
            return 2
    try:
        if command == "sample-load" and not _is_local(database_url):
            print("sample-load is for development databases.", file=sys.stderr)
            return 2
        if command == "check-tables":
            missing = missing_tables(database_url)
            print(
                f"missing tables: {', '.join(missing)}" if missing else "tables exist"
            )
            return 1 if missing else 0
        if command == "collect":
            notion = NotionClient(os.environ["NOTION_TOKEN"])
            result = collect(database_url, notion, os.environ["NOTION_READING_LIST_ID"])
            print(
                f"run {result.run_id}: read {result.rows_read}, "
                f"added {result.rows_added}"
            )
            if notion.truncated:
                print(f"pages cut short by Notion: {notion.truncated}")
            return 0
        migrate(database_url)
        print("schema is up to date")
        if command == "sample-load":
            result = load(database_url, SAMPLE_ITEMS)
            print(
                f"run {result.run_id}: read {result.rows_read}, "
                f"added {result.rows_added}"
            )
    except Exception as error:
        # An error message can quote data or a connection string. Print its type
        # only, or our own errors, which are built to be safe.
        name = type(error).__name__
        safe = name in ("LoadError", "UnsafeLogin")
        print(error if safe else f"failed: {name}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
