# Hugging Face Spaces — not recommended

Retained for the record. **Cloud Run is the chosen target**; see
`../cloudrun/`.

As of 2026-11-09, **Docker Spaces require a paid plan for personal
accounts**, so the `Dockerfile` in this repository cannot be deployed to a
free Space. This was a change from earlier terms and prompted a public
community complaint thread on the Hugging Face forums.

The free Gradio SDK remains available and *could* host this application:
free CPU hardware is 2 vCPU / 16 GB RAM, far above the ~851 MB this
workload peaks at, and a Gradio Space can install system packages through
`packages.txt`, which covers the JRE and htslib:

```
default-jre-headless
tabix
```

The whole `app/pgx` package would be reusable unchanged; only `app/web`
would be replaced by a Gradio interface. The 49 MB reference bundle would
have to be fetched at startup, since a Gradio Space has no build step to
run `scripts/fetch_bundle.sh` in, adding a few seconds to cold starts.

That is real work to avoid a billing account, and Cloud Run runs the
existing image untouched. Revisit only if Hugging Face restores free Docker
Spaces, or if attaching a payment method to Google Cloud is impossible.

One further consideration: a public Space runs on shared infrastructure you
do not control. The application stores nothing regardless, but if the threat
model includes the host, self-host with `docker compose` instead.
