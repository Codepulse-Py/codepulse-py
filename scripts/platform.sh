#!/usr/bin/env bash
# The platform on this computer: http://localhost:5180 (docs/platform.md).
#
#   scripts/platform.sh          start
#   scripts/platform.sh demo     start, with a demo course and demo accounts
#   scripts/platform.sh stop     stop the local Supabase; the data stays
#
# Needs Docker, Node 24 and the Supabase CLI (https://supabase.com/docs/guides/local-development).
set -euo pipefail
cd "$(dirname "$0")/.."

supabase=.tools/bin/supabase
[ -x "$supabase" ] || supabase=$(command -v supabase) || {
  echo "The Supabase CLI is missing. Install it, for example: brew install supabase/tap/supabase" >&2
  exit 1
}

if [ "${1:-}" = stop ]; then
  exec "$supabase" stop
fi

"$supabase" status >/dev/null 2>&1 || "$supabase" start
"$supabase" migration up

value() { "$supabase" status -o env 2>/dev/null | sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}$/\1/p"; }
key=$(value PUBLISHABLE_KEY)
cat > frontend/platform/.env.local <<END
VITE_SUPABASE_URL=$(value API_URL)
VITE_SUPABASE_KEY=${key:-$(value ANON_KEY)}
END

if [ "${1:-}" = demo ]; then
  secret=$(value SECRET_KEY)
  python=.venv/bin/python
  [ -x "$python" ] || python=python3
  SUPABASE_URL=$(value API_URL) SUPABASE_KEY=${key:-$(value ANON_KEY)} \
    SUPABASE_SECRET=${secret:-$(value SERVICE_ROLE_KEY)} "$python" -m scripts.platform_demo
fi

cd frontend
[ -d node_modules/pyodide ] || npm ci
[ "${PLATFORM_START:-1}" = 0 ] || exec npm run dev:platform
