"""PreToolUse hook: block secret files, table drops and pushes to main.

Reads the tool call as JSON on stdin. Exit code 2 blocks it.
shortcut: matches the command text, so a harmless mention (a grep for "drop table")
is blocked too, and a command built at run time gets through. The real limit is
that the agent's own account has no rights on production.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

SECRET_PATH = re.compile(
    r"((^|/)\.env(\.(?!example)[\w.-]+)?$|\.pem$|(^|/)id_(rsa|ed25519)$)"
)

COMMAND_RULES = [
    (r"(^|[\s/='\"<])\.env(\.(?!example)\w+)?($|[\s'\";|&)])", "secret file"),
    (
        r"\b(drop\s+(table|schema|catalog|database|view|volume)|truncate\s+table)\b",
        "drop",
    ),
    (
        r"\bgit\b[^;&|\n]*\bpush\b[^;&|\n]*\s"
        r"(--force\S*|--mirror|--all|-[a-z]*f[a-z]*(?=\s|$)|[\"']?\+\S+)",
        "force push",
    ),
    (
        r"\bgit\b[^;&|\n]*\bpush\b[^;&|\n]*(\s|:)[\"']?\+?(refs/heads/)?main"
        r"($|[\s'\";|&)])",
        "push to main",
    ),
    (
        r"(^|[;&|(\n]|\bsudo\b|\bxargs\b)\s*rm\s+([^;&|\n]*\s)?"
        r"(-[a-z]*r[a-z]*|--recursive)\b",
        "bulk delete",
    ),
]


def current_branch(cwd: str) -> str:
    result = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip()


def reason_to_block(tool: str, tool_input: dict, branch: str) -> str | None:
    if tool == "Bash":
        # A backslash at the end of a line joins it to the next one.
        command = tool_input.get("command", "").replace("\\\n", " ")
        for pattern, reason in COMMAND_RULES:
            if re.search(pattern, command, re.IGNORECASE):
                return reason
        if branch == "main" and re.search(r"\bgit\b[^;&|\n]*\bpush\b", command):
            return "push to main"
        return None
    for key in ("file_path", "notebook_path", "path", "glob"):
        if SECRET_PATH.search(str(tool_input.get(key, ""))):
            return "secret file"
    return None


def main() -> None:
    try:
        call = json.load(sys.stdin)
        reason = reason_to_block(
            call.get("tool_name", ""),
            call.get("tool_input", {}),
            current_branch(call.get("cwd") or "."),
        )
    except Exception as error:
        # Only exit code 2 blocks a call, so a broken hook must not end another way.
        reason = f"the hook failed ({type(error).__name__})"
    if reason:
        print(f"Blocked by the project hook: {reason}.", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
