#!/usr/bin/env bash
# Fetch only the PyPGx reference panels this application actually uses.
#
# The full pypgx-bundle covers all 88 genes PyPGx supports, across two genome
# assemblies. The 59 drugs in the CPIC table need 16 genes. A sparse checkout
# of just those is dramatically smaller, which is what makes this fit a free
# tier's image size and disk budget.
#
# Layout PyPGx expects:
#   $PYPGX_BUNDLE/1kgp/<assembly>/<GENE>.vcf.gz    reference haplotype panel
#   $PYPGX_BUNDLE/cnv/<assembly>/<GENE>.zip        pre-trained CNV caller
set -euo pipefail

BUNDLE_DIR="${PYPGX_BUNDLE:-/opt/pypgx-bundle}"
# Both builds PyPGx supports natively. A VCF is genotyped on whichever build
# its own coordinates match (see app/pgx/reference.py), so both are needed.
ASSEMBLIES="${ASSEMBLIES:-GRCh37 GRCh38}"
REPO="https://github.com/sbslee/pypgx-bundle.git"

# Must match the installed pypgx version: the bundle is tagged per release.
PYPGX_VERSION="$(python -c 'import importlib.metadata as m; print(m.version("pypgx"))' 2>/dev/null || echo '')"
if [ -z "$PYPGX_VERSION" ]; then
  echo "error: pypgx is not installed; install it before fetching the bundle." >&2
  exit 1
fi

GENES="ABCG2 CACNA1S CFTR CYP2B6 CYP2C19 CYP2C9 CYP2D6 CYP3A5 DPYD F5 IFNL3 NUDT15 RYR1 SLCO1B1 TPMT UGT1A1"

echo "Fetching pypgx-bundle $PYPGX_VERSION for $ASSEMBLIES"
echo "Genes: $GENES"

rm -rf "$BUNDLE_DIR"
git clone --depth 1 --branch "$PYPGX_VERSION" --filter=blob:none --sparse \
    "$REPO" "$BUNDLE_DIR"

cd "$BUNDLE_DIR"
# A tag can be moved, and the bundle holds pickled models, which run code when
# they are loaded. So only the commit that was reviewed is accepted.
PINNED="0.27.0 e59b8a45a22ae13ed7fba6c690dd2affd517028d"
if [ "$PYPGX_VERSION $(git rev-parse HEAD)" != "$PINNED" ]; then
  echo "error: this is not the reviewed pypgx-bundle ($PINNED)" >&2
  cd / && rm -rf "$BUNDLE_DIR"
  exit 1
fi
# Leading slashes anchor each pattern to a single file; without them git
# treats them as loose matches and warns for every entry.
PATHS=""
for assembly in $ASSEMBLIES; do
  for gene in $GENES; do
    PATHS="$PATHS /1kgp/$assembly/$gene.vcf.gz /1kgp/$assembly/$gene.vcf.gz.tbi /cnv/$assembly/$gene.zip"
  done
done
# shellcheck disable=SC2086
git sparse-checkout set --no-cone $PATHS

# The .git directory dwarfs the checkout once blobs are fetched.
rm -rf "$BUNDLE_DIR/.git"

# Conversion data for builds PyPGx cannot genotype directly. GRCh37 and
# GRCh38 need none. Optional: without these files the app still runs, and
# refuses T2T-CHM13 and NCBI36 files with a clear message instead of
# converting them.
if [ -n "${SKIP_CHAINS:-}" ]; then
  echo "Bundle ready at $BUNDLE_DIR, without conversion data"
  exit 0
fi
CHAINS="$BUNDLE_DIR/chains"
mkdir -p "$CHAINS"
for spec in "hs1/liftOver/hs1ToHg38.over.chain.gz" "hg18/liftOver/hg18ToHg38.over.chain.gz"; do
  name="$(basename "$spec")"
  if curl -fsSL --retry 2 --max-time 300 -o "$CHAINS/$name.part" \
       "https://hgdownload.soe.ucsc.edu/goldenPath/$spec"; then
    mv "$CHAINS/$name.part" "$CHAINS/$name"
    echo "conversion data: $name"
  else
    rm -f "$CHAINS/$name.part"
    echo "warning: could not download $name; that build will be refused, not converted" >&2
  fi
done

echo
echo "Bundle ready at $BUNDLE_DIR"
du -sh "$BUNDLE_DIR"
find "$BUNDLE_DIR" -name '*.vcf.gz' | wc -l | xargs echo "reference panels:"
