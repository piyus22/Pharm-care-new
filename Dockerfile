# PharmCare v2
#
# v1 had no container at all: it ran Flask's development server with
# debug=True bound to 0.0.0.0 on a public IP. This image runs gunicorn as a
# non-root user with no debugger.
#
# Java is required because PyPGx performs statistical phasing with Beagle,
# which is a JAR. htslib provides bgzip and tabix. Those three system
# dependencies are why a plain "pip install" host is not enough and a
# container (or an apt-capable platform) is needed.

# Python 3.13 deliberately matches the interpreter requirements.lock.txt was
# resolved and verified on. A lock generated under one interpreter can fail
# under another: environment markers differ by version, and this stack has a
# live example -- formulaic declares "wrapt>=1.17.0rc1" only for
# python_version >= '3.13', which is why wrapt needs an explicit stable pin.
# Build and verify on the same interpreter.
FROM python:3.13-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYPGX_BUNDLE=/opt/pypgx-bundle \
    WORK_ROOT=/tmp/pharmcare-jobs

# default-jre-headless: Beagle. tabix: bgzip + tabix. git: fetching the bundle.
RUN apt-get update && apt-get install -y --no-install-recommends \
        default-jre-headless \
        tabix \
        git \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install from the verified lock, not the floating requirements file. The
# transitive set has broken this stack before in ways only an end-to-end
# genotyping run reveals (pandas 3.x), so deployments pin exactly what was
# tested. See requirements.lock.txt for the two load-bearing pins.
COPY requirements.txt requirements.lock.txt ./
# ncls and sorted_nearest publish no wheel for Python 3.13, so pip compiles
# them. The compiler is removed in the same layer and never ships.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && pip install --no-cache-dir -r requirements.lock.txt \
    && apt-get purge -y --auto-remove build-essential \
    && rm -rf /var/lib/apt/lists/*

# Fetch only the reference panels this application needs. The full bundle
# covers 88 genes; the CPIC drug list needs 16, so a sparse checkout keeps
# the image small enough for a free tier.
COPY scripts/fetch_bundle.sh /usr/local/bin/fetch_bundle.sh
RUN chmod +x /usr/local/bin/fetch_bundle.sh && /usr/local/bin/fetch_bundle.sh

COPY . .

# Run unprivileged, and leave the code owned by root: a break-in could not
# rewrite the app. /tmp is the only writable path it needs.
RUN useradd --create-home --uid 10001 pharmcare \
    && mkdir -p "$WORK_ROOT" \
    && chown pharmcare:pharmcare "$WORK_ROOT" \
    && chmod -R a+rX /app
USER pharmcare

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4).status==200 else 1)"

# One worker, several threads: the job store is per-process, so multiple
# workers would scatter jobs and make status polls fail at random.
# The access log leaves out addresses and paths: a job's path opens its result.
# --timeout 0 because genotyping legitimately runs for minutes.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --worker-class app.worker.PatientWorker --threads 32 --timeout 0 --access-logfile - --access-logformat '%(t)s %(m)s %(s)s %(L)s' 'app:create_app()'"]
