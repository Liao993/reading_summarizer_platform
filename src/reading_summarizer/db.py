"""Schema changes, run with Alembic."""

import io

import psycopg
from alembic import command
from alembic.config import Config

TABLES = ("raw_items", "pipeline_runs")


def _config(database_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", "reading_summarizer:migrations")
    # Passed beside the config, which would read "%" in a password as syntax.
    config.attributes["database_url"] = database_url
    return config


def migration_sql() -> str:
    """The SQL that builds the schema from nothing. Needs no database."""
    config = _config("postgresql://preview@localhost/preview")
    config.output_buffer = io.StringIO()
    command.upgrade(config, "head", sql=True)
    return config.output_buffer.getvalue()


def missing_tables(database_url: str) -> list[str]:
    with psycopg.connect(database_url) as connection:
        return [
            table
            for table in TABLES
            if connection.execute(
                "SELECT to_regclass(%s) IS NULL", (f"public.{table}",)
            ).fetchone()
            == (True,)
        ]


def migrate(database_url: str, revision: str = "head") -> None:
    """Move the schema to a revision. "base" removes every table again."""
    config = _config(database_url)
    if revision == "base":
        command.downgrade(config, revision)
    else:
        command.upgrade(config, revision)
