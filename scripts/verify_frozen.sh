#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .frozen ] || { echo "Contrato aún no congelado (sin .frozen)"; exit 0; }
if [ "$(bash scripts/frozen_hash.sh)" != "$(cat .frozen)" ]; then
  echo "ERROR: tests/contract o evals/cases cambiaron tras el congelamiento" >&2
  exit 1
fi
echo "Contrato congelado: OK"
