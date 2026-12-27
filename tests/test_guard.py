"""The project hook blocks the things the agent must never do."""

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).parents[1]


def load_guard() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "guard", ROOT / ".claude/hooks/guard.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_guard()


@pytest.mark.parametrize(
    ("tool", "tool_input", "branch"),
    [
        ("Bash", {"command": "cat .env"}, "feature"),
        ("Bash", {"command": "git push origin main"}, "feature"),
        ("Bash", {"command": "git -C . push origin HEAD:main"}, "feature"),
        ("Bash", {"command": "git push"}, "main"),
        ("Bash", {"command": "git push --force origin feature"}, "feature"),
        ("Bash", {"command": "psql -c 'DROP TABLE raw_items'"}, "feature"),
        ("Read", {"file_path": "config/.env.production"}, "feature"),
        ("Read", {"file_path": "keys/server.pem"}, "feature"),
    ],
)
def test_blocks(tool: str, tool_input: dict[str, str], branch: str) -> None:
    assert guard.reason_to_block(tool, tool_input, branch) is not None


@pytest.mark.parametrize(
    ("tool", "tool_input"),
    [
        ("Bash", {"command": "git push -u origin feature"}),
        ("Bash", {"command": "uv run pytest -q"}),
        ("Read", {"file_path": "src/reading_summarizer/__init__.py"}),
    ],
)
def test_allows(tool: str, tool_input: dict[str, str]) -> None:
    assert guard.reason_to_block(tool, tool_input, "feature") is None


def test_settings_keep_the_main_protections() -> None:
    settings = json.loads((ROOT / ".claude/settings.json").read_text())
    permissions = settings["permissions"]

    assert permissions["disableBypassPermissionsMode"] == "disable"
    assert permissions["disableAutoMode"] == "disable"
    assert permissions["blockReadsOutsideWorkingDirectories"] is True
    assert settings["sandbox"]["enabled"] is True
    assert {"mcp__*", "Read(.env)", "Bash(git push *--force*)"} <= set(
        permissions["deny"]
    )
    # The repo is public, so no rule may name a folder on someone's computer.
    assert "/Users/" not in json.dumps(settings)
    assert "/Volumes/" not in json.dumps(settings)
