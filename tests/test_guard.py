"""The project hook blocks the things the agent must never do."""

import importlib.util
import json
import subprocess
import sys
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
        ("Bash", {"command": "git push -uf origin feature"}, "feature"),
        ("Bash", {"command": "git push origin +feature"}, "feature"),
        ("Bash", {"command": 'git push origin "main"'}, "feature"),
        ("Bash", {"command": "git push --all origin"}, "feature"),
        ("Bash", {"command": "git push --mirror"}, "feature"),
        ("Bash", {"command": "git push \\\n origin main"}, "feature"),
        ("Bash", {"command": "rm -Rf build"}, "feature"),
        ("Bash", {"command": "cd x && rm -r build"}, "feature"),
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
        ("Bash", {"command": "git push --follow-tags origin feature-f"}),
        ("Bash", {"command": "rm notes.txt"}),
        ("Read", {"file_path": "src/reading_summarizer/__init__.py"}),
    ],
)
def test_allows(tool: str, tool_input: dict[str, str]) -> None:
    assert guard.reason_to_block(tool, tool_input, "feature") is None


@pytest.mark.parametrize(
    "stdin", ["not json", '{"tool_name": "Bash", "tool_input": 1}']
)
def test_a_broken_hook_blocks(stdin: str) -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / ".claude/hooks/guard.py")],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2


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
