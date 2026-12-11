#!/usr/bin/env bash
# Rebuild the committed stylesheet (no node needed).
#   1. Download the Tailwind v3.4.17 standalone CLI for your platform from
#      https://github.com/tailwindlabs/tailwindcss/releases/tag/v3.4.17
#      and verify it against sha256sums.txt from the same release.
#   2. TAILWIND_BIN=/path/to/tailwindcss tools/tailwind/build.sh
# Run it after adding utility classes to templates or JS modules.
set -euo pipefail
cd "$(dirname "$0")"
: "${TAILWIND_BIN:?set TAILWIND_BIN to the tailwindcss standalone binary}"
"$TAILWIND_BIN" -c tailwind.config.js -i input.css \
  -o ../../src/ai_web_scraper/web/static/css/tailwind.css --minify
