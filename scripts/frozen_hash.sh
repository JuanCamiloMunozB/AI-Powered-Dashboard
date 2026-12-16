#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
find tests/contract evals/cases -type f ! -name '.gitkeep' ! -path '*/__pycache__/*' -print0 \
  | sort -z | xargs -0 -r sha256sum | sha256sum | cut -d' ' -f1
