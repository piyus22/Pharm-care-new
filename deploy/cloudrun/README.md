# Deploying to Google Cloud Run

The chosen host. One command:

```bash
./deploy/cloudrun/deploy.sh YOUR_PROJECT_ID
```

It enables the services, creates the session secret, builds the image with
Cloud Build, deploys, and prints the URL with a health check. Run it from the
repository root, in a terminal where `gcloud auth login` has been done, or in
Cloud Shell.

## What it costs

Nothing at this app's likely usage, but it needs a billing account. Google's
wording: "A Google Cloud billing account is required to access the Google
Cloud Free Tier."

The service scales to zero, so an idle deployment uses no quota and, unlike
Oracle's free VMs, is not reclaimed for being idle.

The free tier for the billing mode this app needs (instance-based) is
240,000 vCPU-seconds and 450,000 GiB-seconds a month. An instance stays up
for the analysis plus up to 15 idle minutes before scaling to zero, so one
isolated visit costs at most about 900 vCPU-seconds and 1,800 GiB-seconds.
That is roughly **250 separate visits a month free**, each of which can
include many analyses while the instance is warm.

## Why these flags

Two of them are not optional for this app.

- `--no-cpu-throttling`. By default Cloud Run gives a container CPU only
  while it is handling a request. This app returns a job id immediately and
  genotypes on a background thread, so under the default the work would
  stall between status polls. This flag keeps the CPU allocated.
- `--max-instances 1`. Jobs live in the memory of one process. With two
  instances, a status poll could land on the instance that does not have
  the job and report it missing. One instance also caps the bill.
- `--memory 2Gi`. Measured peak is about 850 MB; 1 GiB leaves the JVM no room.
- `--concurrency 40`. Page views and status polls are cheap; the app itself
  limits genotyping to `MAX_CONCURRENT_JOBS=2` and queues the rest.
- `TRUST_PROXY=true`. Cloud Run sets `X-Forwarded-For`, which the rate
  limiter needs to tell clients apart. Leave it off anywhere that header
  could be forged.
- `--region us-central1`. The free tier is quoted on us-central1 pricing.
  Latency does not matter for a job that runs for seconds to minutes.

## After deploying

Open `/healthz`. It should report `"status": "ok"` with no missing genes.
Then set a budget alert at a low figure in the billing console.

The first build is the first time this image has been built anywhere:
Docker Hub is unreachable from the environment the app was developed in. If
the build fails, the Cloud Build log names the step, and a failed build
never replaces a running service.

## Alternatives considered

| Option | Verdict |
|---|---|
| Oracle Cloud Always Free | Rejected. Its documentation says idle Always Free instances may be reclaimed, with idle defined as under 20% CPU, network and memory over 7 days. A demo with occasional visitors is idle by that definition almost all the time. The free ARM allowance is 2 OCPU and 12 GB. |
| Hetzner | About 6 EUR a month before VAT for the smallest plans, billed whether or not the server is used, and those plans were listed as unavailable when checked in November 2026. |
| Hugging Face Spaces | Docker Spaces need a paid plan for personal accounts. |
| Render free tier | 512 MB of memory, below the 850 MB peak. |
| Vercel, Netlify, Lambda | No Java runtime, and time limits far below a genotyping run. |

If a billing account is not acceptable, the honest alternative is not to
host it: run it with `./scripts/run_local.sh` and share the repository.
