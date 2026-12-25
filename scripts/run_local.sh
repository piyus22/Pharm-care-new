#!/usr/bin/env bash
# Run PharmCare locally.
#
#   ./scripts/run_local.sh --check    preflight only: report what is missing
#   ./scripts/run_local.sh            set up if needed, then start the server
#
# Everything it creates lives inside this repository (.venv/, pypgx-bundle/),
# both of which are gitignored. Nothing is installed system-wide and nothing
# outside this directory is touched.
#
# If you have Docker, `docker compose up --build` is simpler and needs none of
# the system dependencies checked below.
set -uo pipefail

cd "$(dirname "$0")/.." || exit 1
REPO="$PWD"
VENV="$REPO/.venv"
BUNDLE="$REPO/pypgx-bundle"
PORT="${PORT:-8080}"
CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

bold() { printf "\033[1m%s\033[0m\n" "$1"; }
ok()   { printf "  \033[32mok\033[0m    %s\n" "$1"; }
bad()  { printf "  \033[31mmissing\033[0m  %s\n" "$1"; }
warn() { printf "  \033[33mnote\033[0m  %s\n" "$1"; }

PROBLEMS=0

bold "Checking prerequisites"

# --- Python 3.11+ (StrEnum). macOS system python is usually too old. ---
PY=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3,11) else 1)' 2>/dev/null; then
      PY="$candidate"; break
    fi
  fi
done
if [ -n "$PY" ]; then
  ok "Python $("$PY" -c 'import sys;print(".".join(map(str,sys.version_info[:3])))') ($PY)"
else
  bad "Python 3.11 or newer"
  echo "          macOS ships an older python3. Install one with:"
  echo "            brew install python@3.13"
  PROBLEMS=$((PROBLEMS+1))
fi

# --- Java: Beagle, the statistical phaser, is a JAR ---
if command -v java >/dev/null 2>&1; then
  # grep for the version line: some environments prepend JAVA_TOOL_OPTIONS noise.
  JV="$(java -version 2>&1 | grep -m1 -i version | tr -d '\r' | sed 's/^[[:space:]]*//')"
  ok "Java — ${JV:-version unknown}"
else
  bad "Java runtime (required: PyPGx phases with Beagle, a JAR)"
  echo "            brew install --cask temurin"
  PROBLEMS=$((PROBLEMS+1))
fi

# --- htslib: bgzip + tabix ---
MISSING_HTS=""
for t in bgzip tabix; do
  command -v "$t" >/dev/null 2>&1 || MISSING_HTS="$MISSING_HTS $t"
done
if [ -z "$MISSING_HTS" ]; then
  ok "htslib (bgzip, tabix)"
else
  bad "htslib —$MISSING_HTS"
  echo "            brew install htslib"
  PROBLEMS=$((PROBLEMS+1))
fi

command -v git >/dev/null 2>&1 && ok "git" || { bad "git"; PROBLEMS=$((PROBLEMS+1)); }

if [ "$PROBLEMS" -gt 0 ]; then
  echo
  bold "$PROBLEMS prerequisite(s) missing — install the above and re-run."
  echo "Alternatively, if you have Docker Desktop:  docker compose up --build"
  exit 1
fi

if [ "$CHECK_ONLY" -eq 1 ]; then
  echo; bold "All prerequisites present."
  [ -d "$VENV" ]   && ok "virtualenv exists"        || warn "virtualenv not created yet"
  [ -d "$BUNDLE" ] && ok "reference bundle present" || warn "reference bundle not fetched yet"
  exit 0
fi

# --- virtualenv ---
echo
bold "Python environment"
if [ ! -x "$VENV/bin/python" ]; then
  echo "  creating $VENV"
  "$PY" -m venv "$VENV" || exit 1
else
  ok "reusing existing .venv"
fi
"$VENV/bin/python" -m pip install --quiet --upgrade pip

# requirements.txt, not the lock: the lock is resolved for Python 3.13 only
# (contourpy requires >=3.12), and your local interpreter may differ.
echo "  installing dependencies (first run compiles a few wheels; a few minutes)"
if ! "$VENV/bin/python" -m pip install --quiet -r requirements.txt; then
  echo; bold "Dependency install failed."
  echo "On Apple Silicon, pysam occasionally needs htslib headers:"
  echo "  brew install htslib && export HTSLIB_CONFIGURE_OPTIONS=--disable-libcurl"
  exit 1
fi
ok "dependencies installed"

# --- reference bundle (49 MB, 16 genes) ---
echo
bold "Reference data"
export PYPGX_BUNDLE="$BUNDLE"
NEED_BUNDLE=0
"$VENV/bin/python" - <<'PYCHECK' || NEED_BUNDLE=1
import os, sys
from pathlib import Path
root = Path(os.environ["PYPGX_BUNDLE"]) / "1kgp"
genes = ["ABCG2","CACNA1S","CFTR","CYP2B6","CYP2C19","CYP2C9","CYP2D6","CYP3A5",
         "DPYD","F5","IFNL3","NUDT15","RYR1","SLCO1B1","TPMT","UGT1A1"]
missing = [g for b in ("GRCh37", "GRCh38") for g in genes if not (root / b / f"{g}.vcf.gz").exists()]
sys.exit(1 if missing else 0)
PYCHECK

if [ "$NEED_BUNDLE" -eq 1 ]; then
  echo "  fetching reference panels for GRCh37 and GRCh38 (~80 MB)"
  PATH="$VENV/bin:$PATH" PYPGX_BUNDLE="$BUNDLE" bash scripts/fetch_bundle.sh || {
    echo; bold "Bundle fetch failed."; echo "Check network access to github.com, then re-run."; exit 1; }
else
  ok "reference bundle already present"
fi

# --- quick confidence check ---
echo
bold "Test suite"
if "$VENV/bin/python" -m pip show pytest >/dev/null 2>&1 || "$VENV/bin/python" -m pip install --quiet pytest; then
  if PYTHONPATH="$REPO" "$VENV/bin/python" -m pytest tests/ -q 2>&1 | tail -3; then
    ok "tests pass"
  else
    warn "tests reported a failure — the server will still start, but see above"
  fi
fi

# --- serve ---
echo
bold "Starting PharmCare"
cat <<EOF

  Open:  http://localhost:$PORT

  Try it without a genome — data/example/ has public 1000 Genomes samples
  covering all 16 genes (see data/example/README.md for expected results):

    example.vcf.gz                   clopidogrel   -> Avoid
                                     amitriptyline -> Adjust dose or monitor
    example-poor-metaboliser.vcf.gz  codeine       -> Avoid  (CYP2D6 *4/*4)
    example-dpyd.vcf.gz              fluorouracil  -> Adjust dose (DPYD *2A)
    example-unphased.vcf.gz          runs Beagle, ~10 s instead of ~1 s

  These are phased, so they finish in seconds. Real sliced whole-genome data
  takes minutes. Keep the browser tab open. Ctrl-C to stop.

EOF

export APP_ENV=development
export SECRET_KEY="${SECRET_KEY:-$("$VENV/bin/python" -c 'import secrets;print(secrets.token_urlsafe(32))')}"
export WORK_ROOT="${WORK_ROOT:-${TMPDIR:-/tmp}/pharmcare-jobs}"

# One worker, several threads: the job store is per-process.
exec "$VENV/bin/python" -m gunicorn \
  --bind "127.0.0.1:$PORT" \
  --workers 1 --worker-class app.worker.PatientWorker --threads 32 --timeout 0 \
  --access-logfile - --access-logformat '%(t)s %(m)s %(s)s %(L)s' \
  'app:create_app()'
