#!/usr/bin/env bash
f=$(jq -r '.tool_input.file_path // ""')
[ -f "${CLAUDE_PROJECT_DIR:-.}/.frozen" ] || exit 0
case "$f" in
  */tests/contract/*|tests/contract/*|*/evals/cases/*|evals/cases/*|*/.frozen|.frozen)
    echo "Contrato congelado: no edites tests/contract, evals/cases ni .frozen. Detente y propón el cambio al humano." >&2
    exit 2 ;;
esac
exit 0
