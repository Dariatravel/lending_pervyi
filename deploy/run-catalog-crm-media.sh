#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
state="$HOME/Library/Application Support/Abhazbereg/catalog-crm-media/state.json"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

set -a
. "$HOME/.config/rental-ai/supabase-db.env"
. "$HOME/.config/rental-ai/yandex-s3.env"
set +a

sitemap="$(mktemp)"
trap 'rm -f -- "$sitemap"' EXIT
/usr/bin/curl --fail --silent --show-error --max-time 20 \
    "https://xn--80aacbklan7f0b.xn--p1ai/sitemap.xml" --output "$sitemap"
"$HOME/dev/rental-ai/.venv/bin/python" "$root/scripts/catalog_crm_media.py" --state "$state" --sitemap "$sitemap" "$@"
