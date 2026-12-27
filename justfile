# The one check that you, the agent and GitHub all run.
check:
    uv run ruff format --check .
    uv run ruff check .
    uv run mypy
    uv run pytest -q

# Apply formatting and the safe lint fixes.
fix:
    uv run ruff format .
    uv run ruff check --fix .
