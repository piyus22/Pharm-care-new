#!/usr/bin/env bash
# What Cloudflare runs before it uploads the site (see wrangler.jsonc).
# Installs whatever the machine is missing, then writes dist/pharmcare-site.
set -euo pipefail
cd "$(dirname "$0")/.."

python -c 'import pypgx, flask' 2>/dev/null || python -m pip install -r requirements.txt

export PYPGX_BUNDLE="${PYPGX_BUNDLE:-$PWD/pypgx-bundle}"
if [ ! -d "$PYPGX_BUNDLE/1kgp/GRCh37" ] || [ ! -d "$PYPGX_BUNDLE/1kgp/GRCh38" ]; then
  # The hosted copy refuses hg18 and T2T files, so it needs no conversion data.
  SKIP_CHAINS=1 bash scripts/fetch_bundle.sh
fi

python cloudflare/build.py
