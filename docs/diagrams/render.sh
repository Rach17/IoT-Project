#!/usr/bin/env bash
# Render every D2 source in this folder to SVG next to it (needs `d2`, https://d2lang.com).
set -euo pipefail
cd "$(dirname "$0")"
for f in *.d2; do
  d2 --layout=elk --pad=20 "$f" "${f%.d2}.svg"
done
