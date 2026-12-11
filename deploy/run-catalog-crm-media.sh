#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
state="$HOME/Library/Application Support/Abhazbereg/catalog-crm-media/state.json"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

set -a
. "$HOME/.config/rental-ai/supabase-db.env"
. "$HOME/.config/rental-ai/yandex-s3.env"
set +a

exec "$HOME/dev/rental-ai/.venv/bin/python" "$root/scripts/catalog_crm_media.py" --state "$state" "$@"
