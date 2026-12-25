# PharmCare v2

Pharmacogenomic guideline lookup: upload a VCF, choose up to 24 medicines, and see
what the CPIC guidelines say for the genotype found in your data — quoted in
full, with a link to the source guideline.

This is a rewrite of an earlier group project. It keeps that project's idea
and its use of [PyPGx](https://pypgx.readthedocs.io/), and replaces the
implementation. The original repository is untouched.

> **Research and educational use only.** This is not a medical device, has
> not been clinically validated, and must not be used to make treatment
> decisions. It reports published guideline text for a genotype; it does not
> know your dose, your other medicines, your organ function, or why a drug
> was prescribed. Never start, stop or change a medicine based on it.

![PharmCare home](docs/screenshot-home.png)

![A result](docs/screenshot-result.png)

---

## Why a rewrite

Three defects in v1 were serious enough that fixing them in place would have
meant rewriting most of the code anyway.

### 1. The clinical verdict was inverted

v1 printed "Take it!" or "Leave it!" from a single heuristic:

```python
if phenotype.startswith("Normal Metabolizer") or phenotype.startswith("Rapid Metabolizer"):
    ph_result.append("Take it!")
else:
    ph_result.append("Leave it!")
```

Run against the CPIC table shipped in the same repository, that contradicts
the guideline text on the same row in both directions — 22 drug/phenotype
pairs get a false "Take it!" and 16 a false "Leave it!":

| Drug | Phenotype | v1 said | CPIC says |
|---|---|---|---|
| amitriptyline | Normal Metabolizer | Take it! | "Avoid amitriptyline use" |
| doxepin, imipramine, clomipramine, trimipramine | Normal Metabolizer | Take it! | "Avoid … use" |
| voriconazole | Rapid Metabolizer | Take it! | "Choose an alternative agent" |
| azathioprine, mercaptopurine, thioguanine | Normal Metabolizer | Take it! | "Start with reduced doses (30–80%)" |
| atorvastatin, simvastatin, pravastatin | Normal Function | Leave it! | "Prescribe desired starting dose" |
| ivacaftor | Favorable Response | Leave it! | "Use according to the product label" |

The heuristic recognises only metabolizer phenotypes, but the table carries
19 phenotype classes. `Normal Function`, `Favorable Response`,
`Increased Function` and the rest all fell through to "Leave it!".

**v2 emits no verdict of its own.** It classifies *CPIC's own recommendation
text* for that exact genotype into an action — Avoid, Consider an
alternative, Adjust dose or monitor, Standard dosing, or No recommendation —
and displays the phrase that triggered the classification next to the
verbatim text, so a reader can audit it rather than trust it. Because the
category is a summary of the source rather than an independent judgement, it
comes out right on every case above.

### 2. 17 of 59 drugs need two genes; v1 used one

For amitriptyline and four other tricyclics (CYP2C19 + CYP2D6), the
thiopurines (NUDT15 + TPMT), the volatile anaesthetics and succinylcholine
(CACNA1S + RYR1), and two statins, the recommendation is keyed on a *pair* of
phenotypes. v1 genotyped `Gene1` only, filtered the table on that single
phenotype — returning several rows with contradictory advice — and resolved
the ambiguity with `drop_duplicates(keep='first')`.

For azathioprine with NUDT15 Normal Metabolizer, six rows match and the
correct one depends entirely on TPMT:

| NUDT15 | TPMT | CPIC |
|---|---|---|
| Normal | Normal | Start with normal starting dose |
| Normal | Intermediate | Start with **reduced** doses (30–80%) |
| Normal | **Poor** | **Consider alternative non-thiopurine therapy** |

v1 returns the first row regardless — normal dosing for a TPMT-deficient
patient, in whom thiopurines cause severe myelosuppression.

v2 genotypes every required gene and matches on the full phenotype tuple. An
exact match is accepted **only when every required gene was actually
called**; otherwise the report shows the full range of possibilities and the
most restrictive one still open, clearly marked as unresolved. (That gate
matters: the CPIC table has amitriptyline rows with a null second phenotype
whose text is "Initiate therapy with recommended starting dose", so matching
an *uncalled* gene against them would launder a failed genotype into a
reassuring answer.)

### 3. Concurrency, security and cleanup

| Issue in v1 | Consequence |
|---|---|
| `os.chdir(id)` … `os.chdir("../")` inside the request handler | Mutates process-global state. Two concurrent requests read each other's results; any exception between the two calls leaves the worker in the wrong directory permanently |
| `os.system("rm -r /uploads/*.tbi")` | Absolute path — the filesystem root, not the app's upload directory |
| Cleanup placed after the `except` block returned | Failed requests leaked the VCF and the whole PyPGx output tree |
| Uploads saved to a shared directory under the user's own filename | Concurrent users overwrite each other |
| `app.secret_key = "pimadi"` committed to a public repo | Session forgery |
| `app.run(host="0.0.0.0", debug=True)` | Werkzeug debugger is remote code execution; the README advertised it on a public IP over plain HTTP |
| `return {"msg": str(e)}` | Raw internal tracebacks shown to users |
| 5 MB upload cap while the README asked for whole-genome VCFs | Could never accept its documented input |
| ~100 pinned dependencies incl. jupyter, notebook, qtconsole | Python 3.7-era stack that will not build today |

All addressed. Details in the module docstrings, which cite the specific v1
behaviour they replace.

---

## Hosting it for free

The perception that this needs heavy compute is mostly wrong, and the parts
that are true are fixable.

### Measured cost

Real runs, 1KGP sample HG00096, GRCh38, measured not estimated:

| Workload | Wall clock | Peak RSS |
|---|---|---|
| Single gene, already-phased input | 4 s | ~350 MB |
| Single gene, unphased (Beagle runs) | 45–205 s | ~850 MB |
| Two-gene drug, unphased | 250 s | ~850 MB |

No GPU, no ML training — the heavy step is Beagle, a Java statistical phaser,
run over one gene region. **Under 1 GB of RAM and a few minutes of CPU.**

The three things that actually constrain hosting:

1. **Java and htslib** must be installable, which rules out pure
   "pip install" PaaS and most serverless functions. A container solves it.
2. **Reference data.** The full `pypgx-bundle` covers 88 genes; the 59-drug
   CPIC list needs only 16. `scripts/fetch_bundle.sh` sparse-checkouts just
   those: **49 MB**, baked into the image.
3. **Request duration.** Minutes, not seconds. v1 ran the pipeline inline in
   the request handler, which exceeds the proxy timeout on every managed
   host. v2 returns a job id immediately and polls for status.

And the input problem: a whole-genome VCF is 1–10 GB. `tools/slice_vcf.py`
extracts just the pharmacogene regions using the tabix index, typically
producing a file **under 1 MB**. Run it locally and the only genomic data
that leaves your machine is the handful of genes needed to answer your
question.

### Where

**Cloudflare Pages, with no server at all.** The same analysis runs in the
visitor's browser, so it costs nothing, needs no card, and the DNA file never
leaves their device:

```bash
python cloudflare/build.py --zip
```

Then drop `dist/pharmcare-site` into a new Cloudflare Pages project. Steps,
limits and how it works are in `cloudflare/README.md`. Result pages are
identical to the server's (`pytest -m browser tests/test_site.py`).

**Google Cloud Run**, if a server is wanted, with one command:

```bash
./deploy/cloudrun/deploy.sh YOUR_PROJECT_ID
```

It scales to zero, so an idle deployment costs nothing and is not reclaimed
for being idle. The free tier covers roughly 250 separate visits a month.
It needs a billing account on file. The reasoning, the two flags this app
cannot run without, and the alternatives that were rejected (Oracle now
reclaims idle free instances; Hugging Face charges for Docker Spaces) are in
`deploy/cloudrun/README.md`.

---

## Data handling

Nothing uploaded is stored. This is enforced structurally, not by policy:

- No database of any kind.
- Each analysis gets its own temporary directory, deleted in a `finally`
  block on success, failure and error alike.
- A job's terminal state is published *after* cleanup, so whenever the UI
  says "Complete" the file is already gone.
- The uploaded file is written under a fixed internal name; your filename is
  discarded.
- Results live in memory only and expire on a TTL. Old result links return
  "expired" by design.
- Logs record gene names, timings and error types — never sample
  identifiers, filenames or variant data.
- No analytics, no trackers, no external fonts or scripts.
- Every response is served `Cache-Control: no-store`.

In `docker-compose.yml` the job directory is a `tmpfs` mount, so uploads
never touch a physical disk at all.

---

## Running it

### One command

```bash
./scripts/run_local.sh
```

Checks prerequisites, creates `.venv`, installs dependencies, fetches the
49 MB reference bundle, runs the test suite, and starts the server on
http://localhost:8080. Re-running reuses whatever already exists.

Use `./scripts/run_local.sh --check` to see what is missing without
installing anything.

### Docker

Needs no Python, Java or htslib on the host:

```bash
docker compose up --build     # http://localhost:8080
```

### Manually

`run_local.sh` does all of this. Requires Python 3.11+, a JRE (for Beagle)
and htslib (`bgzip`, `tabix`) — on macOS:
`brew install python@3.13 htslib && brew install --cask temurin`.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

export PYPGX_BUNDLE="$PWD/pypgx-bundle"
./scripts/fetch_bundle.sh          # ~49 MB, 16 genes

export SECRET_KEY="$(openssl rand -base64 32)"
gunicorn --bind 0.0.0.0:8080 --workers 1 --threads 8 --timeout 0 'app:create_app()'
```

`GET /healthz` reports readiness and names anything missing.

### Try it without a genome

`data/example/` holds four public 1000 Genomes samples, each covering all 16
pharmacogenes so any of the 59 medicines can be selected. Expected results
are documented and verified in `data/example/README.md`:

| File | Try | Expect |
|---|---|---|
| `example.vcf.gz` | clopidogrel | **Avoid** (CYP2C19 \*1/\*2) |
| `example-poor-metaboliser.vcf.gz` | codeine | **Avoid** (CYP2D6 \*4/\*4) |
| `example-dpyd.vcf.gz` | fluorouracil | **Adjust dose** (DPYD \*2A) |
| `example-unphased.vcf.gz` | amitriptyline | same answer, but Beagle runs |

### Preparing a real VCF

```bash
python tools/slice_vcf.py genome.vcf.gz -o pgx.vcf.gz --assembly GRCh38   # the build of YOUR file
python tools/slice_vcf.py genome.vcf.gz -o pgx.vcf.gz --drug codeine
```

---

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | random per process | Set in production |
| `APP_ENV` | `production` | `debug` is refused in production |
| `MAX_UPLOAD_MB` | `1024` | Some hosts cap a request lower, whatever this says |
| `MAX_CONCURRENT_JOBS` | `2` | ~1 GB each; this is the memory knob |
| `JOB_TTL_SECONDS` | `1800` | How long a result stays retrievable |
| `PYPGX_BUNDLE` | `~/pypgx-bundle` | Reference data location |
| `WORK_ROOT` | `/tmp/pharmcare-jobs` | Scratch space |

Run **one** gunicorn worker with multiple threads. The job store is
per-process, so extra workers scatter jobs and make status polls fail at
random. `Config.validate()` warns if it detects otherwise.

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest          # 100 tests; 7 need the reference bundle and skip without it
ruff check .
```

Seven of them run real genotyping against the files in `data/example/`, and
CI fetches the bundle so they run there too. The suite also asserts the v1
regressions by name and the invariant that matters most: no recommendation
whose text says to avoid a drug may ever be labelled as standard dosing.

---

## Known limits

- **Structural variants are invisible to a VCF.** Copy-number calling needs
  read depth. 17 of the 59 medicines depend on CYP2D6 or CYP2B6, where a
  duplication can turn a normal result into an ultrarapid one. Every result
  on those genes is marked provisional, in the verdict itself.
- **Sparse inputs.** Array-based and consumer genotyping exports usually
  lack the coverage for star-allele calling. v1's README advertised 23andMe
  support that its code never implemented; v2 does not claim it.
- **pandas must stay below 3.0.** PyPGx 0.27.0 installs against pandas 3.x
  but fails mid-run — `genotype.py` assigns a list into a Series element,
  which the new string dtype rejects. Pinned, with the reason recorded in
  `requirements.txt`.
- **Jobs do not survive a restart**, by design. No broker, no second
  process, no persistence.
- Genome builds: GRCh37/hg19 and GRCh38/hg38 are genotyped natively, with
  any contig naming (`chr1`, `1`, RefSeq `NC_000001.11`). The build is read
  from the variants themselves, compared with known reference sites, so a
  wrong or missing header does not matter. T2T-CHM13 and NCBI36/hg18 files
  are lifted to GRCh38 when the UCSC chain files are present
  (`scripts/fetch_bundle.sh` downloads them), and those results are always
  marked provisional. A file whose build cannot be established is refused.

---

## Layout

```
app/
  config.py            env-driven config; refuses unsafe production settings
  jobs.py              threaded job runner; cleanup-before-publish ordering
  pgx/
    catalog.py         drug/gene catalogue, two-gene lookup
    guidance.py        classifies CPIC text into an action (auditable rules)
    pipeline.py        PyPGx wrapper; isolated temp dirs, no chdir
    service.py         orchestration and report assembly
    vcf.py             validation, bgzip/tabix, region slicing
  web/                 routes, templates, styles
data/                  vendored CPIC snapshots + example VCF
deploy/                Cloud Run deploy script and guide
cloudflare/            Builds the copy that runs in the visitor's browser
scripts/fetch_bundle.sh   minimal 16-gene reference bundle
tools/slice_vcf.py     reduce a WGS VCF before upload
tests/                 65 tests
```

## Credits

Genotyping by [PyPGx](https://pypgx.readthedocs.io/) (Steven Lee).
Recommendation text from the
[CPIC guidelines](https://cpicpgx.org/guidelines/), as distributed with
PyPGx. Phasing by Beagle. Original PharmCare concept and v1 by the project
group; see the upstream repository.

MIT licensed.
