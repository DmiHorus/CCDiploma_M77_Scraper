#!/usr/bin/env bash
# Pre-flight checks for ai-web-scraper: environment, lint, tests, secrets, README.
# Usage: .claude/skills/ai-web-scraper/scripts/preflight.sh [--quick]
#   --quick  skips the Playwright browser tests (pytest -m "not browser")
# Exit code is non-zero if any check fails. Read-only: it changes no files.
set -u
cd "$(git rev-parse --show-toplevel)" || exit 2
export DYLD_FALLBACK_LIBRARY_PATH="${DYLD_FALLBACK_LIBRARY_PATH:-/opt/homebrew/lib}"
fail=0
ok()   { printf '  ok    %s\n' "$1"; }
bad()  { printf '  FAIL  %s\n' "$1"; fail=1; }
warn() { printf '  warn  %s\n' "$1"; }

echo "1. Environment"
if uv run ai-scraper --help >/dev/null 2>&1; then ok "ai-scraper entry point runs"
elif PYTHONPATH=src uv run ai-scraper --help >/dev/null 2>&1; then
  warn "ai-scraper runs only with PYTHONPATH=src (macOS skips the hidden editable .pth in iCloud folders); use: PYTHONPATH=src uv run ai-scraper ..."
else bad "ai-scraper does not start even with PYTHONPATH=src"; fi

echo "2. Lint (pyflakes rules)"
if out=$(uvx ruff check --select F src tests scripts 2>&1); then ok "ruff F clean"; else bad "ruff findings"; echo "$out" | head -15; fi

echo "3. Tests"
if [ "${1:-}" = "--quick" ]; then args=(-q -m "not browser"); else args=(-q); fi
if out=$(uv run pytest "${args[@]}" 2>&1); then ok "$(echo "$out" | tail -1)"
else bad "pytest"; echo "$out" | grep -E "^(FAILED|ERROR)|passed|failed" | head -15; fi

echo "4. Secrets and local files must not be tracked"
leaks=$(git ls-files | grep -Ei '(^|/)(\.env[^/]*|config\.yaml|urls\.txt|[^/]*state\.json)$' | grep -v '\.example$' || true)
if [ -z "$leaks" ]; then ok "no env/config/state/urls files in git"; else bad "tracked local files:"; echo "$leaks"; fi
if git grep -nIE '(password|passwd|api[_-]?key|secret|token)[[:space:]]*[:=][[:space:]]*["'"'"'][^"'"'"' ]{6,}["'"'"']' -- . ':!tests' ':!uv.lock' ':!*.md' >/tmp/preflight_secrets.$$ 2>/dev/null; then
  bad "possible hard-coded secret:"; head -5 /tmp/preflight_secrets.$$
else ok "no hard-coded secrets in tracked source"; fi
rm -f /tmp/preflight_secrets.$$

echo "5. README references"
missing=0
for path in $(grep -oE '`[A-Za-z0-9_./-]+\.(example|yaml|yml|toml|sh|py|md|css|js|html)`' README.md | tr -d '`' | sort -u); do
  case "$path" in MD/*|PDF/*|HTML/*|JSON/*|assets/*) continue ;; esac  # paths inside a scrape result
  case "$path" in */*|*.example|*.sh|*.toml) ;; *) continue ;; esac
  if [ ! -e "$path" ] && [ -z "$(git ls-files "*$path" | head -1)" ]; then warn "README mentions missing file: $path"; missing=1; fi
done
[ $missing -eq 0 ] && ok "files mentioned in README exist"

echo "6. Publication basics"
[ -f LICENSE ] || [ -f LICENSE.md ] && ok "LICENSE present" || warn "no LICENSE file (choose one before making the repo public)"
git diff --quiet && git diff --cached --quiet && ok "working tree clean" || warn "uncommitted changes"

[ $fail -eq 0 ] && echo "RESULT: all blocking checks passed" || echo "RESULT: FAILED"
exit $fail
