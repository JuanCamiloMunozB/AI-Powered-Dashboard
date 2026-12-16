#!/usr/bin/env bash
f=$(jq -r '.tool_input.file_path // ""')
case "$f" in
  *.py) cd "${CLAUDE_PROJECT_DIR:-.}" && uv run --quiet ruff format "$f" >/dev/null 2>&1 ;;
esac
exit 0
