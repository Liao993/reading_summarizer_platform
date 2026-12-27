"""Schema changes, run with Alembic."""

from alembic import command
from alembic.config import Config


def migrate(database_url: str, revision: str = "head") -> None:
    """Move the schema to a revision. "base" removes every table again."""
    config = Config()
    config.set_main_option("script_location", "reading_summarizer:migrations")
    # Passed beside the config, which would read "%" in a password as syntax.
    config.attributes["database_url"] = database_url
    if revision == "base":
        command.downgrade(config, revision)
    else:
        command.upgrade(config, revision)
