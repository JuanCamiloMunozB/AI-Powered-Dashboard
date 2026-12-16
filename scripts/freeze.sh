#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/frozen_hash.sh > .frozen
echo "Contrato congelado: $(cat .frozen)"
