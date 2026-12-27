"""Schema changes, run with Alembic."""

import io

import psycopg
from alembic import command
from alembic.config import Config

TABLES = ("raw_items", "pipeline_runs", "items", "summaries", "emails")

# The daily job's login: it reads, adds and changes rows. It never deletes, never
# changes a table and never edits a raw row. Run after every migration, so a login
# created later gets its rights at the next release.
JOB_GRANTS = """\
DO $$
BEGIN
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'reading_job') THEN
    GRANT USAGE ON SCHEMA public TO reading_job;
    GRANT SELECT, INSERT ON raw_items TO reading_job;
    GRANT SELECT, INSERT, UPDATE ON pipeline_runs, items, summaries, emails
      TO reading_job;
  END IF;
END
$$;
"""


_TOO_MUCH = """\
SELECT has_table_privilege('reading_job', 'raw_items', 'UPDATE, DELETE, TRUNCATE')
    OR has_table_privilege('reading_job', 'items', 'DELETE, TRUNCATE')
    OR has_schema_privilege('reading_job', 'public', 'CREATE')
FROM pg_roles WHERE rolname = 'reading_job'
"""


class UnsafeLogin(Exception):
    """The job's login can do more than it should. Safe to print."""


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
    return config.output_buffer.getvalue() + JOB_GRANTS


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
        if revision == "head":
            with psycopg.connect(database_url) as connection:
                connection.execute(JOB_GRANTS)
                # Neon gives a role made in its console admin rights, which no
                # grant here can take away. Only a role made with SQL is limited.
                if connection.execute(_TOO_MUCH).fetchone() == (True,):
                    raise UnsafeLogin(
                        "reading_job can change or delete data: "
                        "create it again with SQL"
                    )
