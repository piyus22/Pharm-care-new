# Changelog

All notable changes to this project are recorded here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

See `DEVLOG.md` for the reasoning behind these changes and for the list of
invariants that must not regress.

## [Unreleased]

### Security
- A small packed file could unpack without end and take the server's memory
  (3 MB reached 3.5 GB). Files are now bounded as they are read, on the server
  and in the browser.
- Half-sent requests and stalled uploads could hold every thread. Both now have
  time limits, and one address may hold two uploads.
- Behind a proxy, a client could invent its address and skip the hourly limit.
- Error messages could name folders on the server. Only messages written for
  the reader are shown.
- Results leave memory when they expire, not at the next submission, and
  uploads left by a crash are removed at the next start.
- Other sites can no longer start a check from a visitor's browser.
- Flask 3.1.3, which fixes PYSEC-2026-2151.
- The builds accept only the reviewed reference data and Python runtime, CI has
  read-only access, and the image's code cannot be changed by the app.
- A line with an unreadable position refuses the file. It was skipped, which
  could lose the variant that decides a result.

### Fixed
- The hosted copy could stand still for 5 minutes on one gene. It now notices
  within seconds and carries on, and a long step says "Still working".
- A gene whose result hangs on signals too faint to trust, often reads from a
  similar gene, is no longer reported from them. The page says why.
- The Docker image builds again: `ncls` and `sorted_nearest` have no ready-made
  file for Python 3.13, so the image now compiles them.
- CI: the Docker check looked for a space the health page does not print, and
  Firefox had no graphics to draw the pack with.

### Documentation
- README: the live address, and an accuracy section with how it was measured.
- README rewritten for the current app, with new screenshots. The comparison
  with v1 moved to `docs/why-a-rewrite.md`.

### Added
- Cloudflare can build and publish the site straight from GitHub
  (`wrangler.jsonc`, `cloudflare/build.sh`).
- **A free copy for Cloudflare Pages** (`cloudflare/`). The analysis runs in the
  visitor's browser with no server, so the DNA file never leaves their device.
  Files up to 4 GB: only the lines near the 16 genes are kept.
- `tests/test_site.py`: whole result pages compared with the server's.
- **Results open with the conclusion**, such as "Consider starting 25% lower",
  with CPIC's own amount. Medicines at the usual dose are listed below.
- **A second strip** opens after 12 medicines, up to 24 in one run.
- Smooth wheel scrolling (Lenis, MIT). Touch, the keyboard and "reduce motion"
  keep the browser's own scrolling.

### Changed (interface refinements)
- The strip is drawn inside its own box on the page, so it can no longer lie
  over the text when the page is scrolled to its end.
- Home: a pressed pill is named in small, light type just below the strip.
- The menu is a switch, larger, with the current page filled in.
- Paragraphs are justified and hyphenated.
- Examples have plain names and a line on each ("Everyday mix, hg19" is now
  "Older file").
- The upload limit is 1 GB (was 64 MB).

### Added earlier in this version
- `tests/test_browser.py`: the whole app in a real browser (`pytest -m browser`).
- Browsers keep scripts and styles between visits, and fixed pages are compressed.
- **New interface**: a silver pack of pills on white, drawn in the browser.
  Pages: home, What is PharmCare?, the tool, results, and the medicine list.
- **Several medicines in one run**, up to 24. Each gene is read once.
- **Examples run in one click**, with nothing to download or upload.
- **Reference genome dropdown**, a cross-check that never overrules the file.
- Search by brand name, or type "I take Plavix and Zocor".
- Plain-language wording under CPIC's own words, drafted by AI ahead of time
  and labelled as such, for 27 of the 216 guideline sentences.
- The form works without JavaScript, and scripts are served compressed.
- `.claude/skills/`: the six design skills behind the portfolio site, for the
  coming interface rebuild. Development only; not part of the image.
- **Automatic genome build handling.** The build is identified from the
  variants (matched against 1000 Genomes reference sites in the 16 gene
  regions), not from the header and not from server configuration. GRCh37
  (hg19) and GRCh38 (hg38) are genotyped natively whatever the contig naming
  (`chr1`, `1`, `NC_000001.11`). T2T-CHM13 and NCBI36 (hg18) are lifted to
  GRCh38 with UCSC chains and always marked provisional. Unrecognisable
  coordinates are refused instead of guessed. Previously a GRCh37 file run as
  GRCh38 silently returned wrong genotypes (CYP2C19 \*38/\*38 Normal for a
  \*1/\*2 Intermediate metaboliser).
- The result page shows which build was detected and how, and any
  disagreement with the file header.
- `data/example/example-grch37.vcf.gz`; test VCFs can be downloaded from
  the predictor page (fixed allow-list, `/examples/<name>`).
- `/terms` page and a branded "not available" page for 404s.
- `scripts/fetch_bundle.sh` fetches both GRCh37 and GRCh38 panels and the
  UCSC chain files.
- Results on CYP2D6 and CYP2B6 are marked provisional inside the verdict,
  because a VCF cannot show the duplications and deletions that can change
  them. This affects 17 of the 59 medicines.
- "Print or save as PDF" on the result page, with a print stylesheet.
- Per-client rate limiting on job submission (`RATE_LIMIT_PER_HOUR`,
  `TRUST_PROXY`).
- A strict Content-Security-Policy. No inline script or style remains.
- Upload size is checked in the browser before sending.
- `tests/test_e2e.py`: seven real genotyping runs. CI fetches the reference
  bundle and fails if they are skipped.
- `deploy/cloudrun/deploy.sh`, a one-command deployment.
- `CHANGELOG.md`, `DEVLOG.md` and `CLAUDE.md`, so fixed defects are not
  reintroduced. `DEVLOG.md` carries the invariant list and the specific
  traps already hit; `CLAUDE.md` makes reading it a precondition of
  changing code.
- `pharmcare-dev` working copy, kept separate from `pharmcare-v2` until
  changes are proven.
- `tests/test_invariants.py` — makes the invariant list enforceable rather
  than advisory. Parses the AST to prove `os.chdir`, `os.system` and
  `shell=True` appear only in documentation (invariants I12/I13, previously
  "check by eye in review"), and parses the `DEVLOG.md` invariant table to
  assert every row names a test that actually exists. Adding an invariant
  without a guarding test now fails CI.

- `requirements.lock.txt` — the exact 45-package set verified by a real
  genotyping run on Python 3.13. The Dockerfile now installs from it;
  `requirements.txt` stays loose for development so drift surfaces early.

- `scripts/run_local.sh` — one-command local setup and run, with a
  `--check` preflight that reports missing prerequisites and the `brew`
  commands to fix them. Verified end to end, including the failure branch.

- `docs/screenshot-home.png` and `docs/screenshot-result.png`, shown in the
  README as v1's did.
- Four test VCFs in `data/example/`, each covering all 16 pharmacogenes so
  any of the 59 medicines can be selected: the default (HG00096), a
  poor-metaboliser case (HG02215), a DPYD \*2A carrier (NA19921), and an
  unphased copy that makes Beagle run. Expected results are documented and
  were produced by running them, not predicted. Replaces the previous
  two-gene example, on which most medicines failed.
- Invariants I16 and I17, with tests: no externally fetched subresource in
  any template or stylesheet (the privacy page promises no outbound
  requests, and nothing enforced it), and no bundled raster imagery, so the
  watermarked stock photo cannot reappear by accident.

### Changed
- **UI: the landing-page-design redesign was reverted** at the user's
  request, back to the unslop interface, which was then refined in a second
  unslop pass with Playwright screenshots at each step. Newsreader (served
  locally, OFL) for headlines only, Geist for the interface, Geist Mono for
  alleles and meta; a paper-and-ink neutral ramp; flat mint band with the
  capsule art kept clear of the copy at every width; the result set like a
  report, with the evidence row (gene, diplotype, phenotype) as the
  signature; caveats as tinted rows inside the verdict; a real two-gene
  specimen (HG00096, amitriptyline) on the home page rendered from the CPIC
  table; a two-column predictor with test-file downloads; ruled lists on the
  coverage, privacy and terms pages; custom select chevron (a static file,
  since the CSP blocks `data:` images). No scroll animations.
- Superseded: **UI redesign** following elayadesign's `landing-page-design` skill
  (github.com/elayadesign/ai-design-skills): Geist and Geist Mono served
  from this origin (`font-src 'self'` added to the CSP), named text styles on
  the Tailwind scale, fixed spacing and radius tokens, flat backgrounds, a
  floating dark navigation with a full-screen mobile menu, scroll reveals and
  a word-by-word tagline (both off under reduced motion and readable without
  JavaScript), a real example result rendered from the CPIC table, an FAQ,
  a skeleton loader in place of the progress bar, and field-level
  validation on the predictor form. Phosphor icons (MIT) inlined. Hero art
  no longer runs behind the heading and copy.
- Superseded: the unslop pass below. Interface refined with the unslop skill by Damir Sokolovsky (CC BY 4.0):
  sentence case, two font weights, one neutral ramp, a 4px grid, the
  headline on calm space beside the capsule art. Page copy cut to roughly a
  third of its length.
- Cloud Run configuration corrected to `--no-cpu-throttling` and
  `--max-instances 1`, which this app's background jobs require, and the
  free allowance restated for that billing mode (about 250 visits a month).
- Oracle Always Free removed as a hosting option; it reclaims idle instances.
- **Interface restored to the original 2022 identity**: dark fixed nav with
  uppercase letter-spaced links, full-bleed mint hero with a large white
  wordmark, the centred "Precise My Prescription" heading, bordered result
  tables and the magenta accent. The result page keeps v1's three-column
  shape, with "What CPIC advises" where the verdict column used to be.
- Replaced v1's hero image. `static/images/trial3.jpeg` is a **watermarked
  Shutterstock comp** (`shutterstock.com · 1226220355`), hidden in the old
  screenshots only because `background-size: cover` cropped the watermark
  off. Now original SVG artwork: no licence risk, crisp at any width, ~11 KB.
- Hero contrast fixed — white on light mint failed WCAG; a scrim now sits
  behind the wordmark. Float-based layout replaced with grid so the pages
  work at phone width. Visible focus rings; `prefers-reduced-motion` honoured.
- Did not restore the Google Fonts import, which would falsify the privacy
  page's "no outbound requests" claim; a system stack is used instead.
- Result page no longer prints the recommendation text twice.
- Bounded `wrapt>=2.5,<2.6` in `requirements.txt` as well as the lock, so
  local installs on Python 3.13 also avoid the `2.6.0.dev1` dev build.
- Verified the whole stack against current package versions rather than
  assuming. PyPGx 0.27.0 (2026-06-12) is already the newest release, so no
  library update was outstanding, but transitive dependencies had drifted
  substantially: Python 3.11 → 3.13, numpy 2.4.6 → 2.5.4, python-dateutil
  2.9 → 4.0, Java 11 → 21. All tests pass and end-to-end results are
  unchanged on the new stack.
- **Hosting target chosen: Google Cloud Run.** `deploy/cloudrun/README.md`
  rewritten with free-tier figures verified against Google's live docs, a
  complete deploy command, and the reasoning for each flag. Roughly 1,200
  two-gene analyses per month at no cost; a billing account is required.
- `deploy/huggingface/README.md` rewritten to record that Docker Spaces now
  require a paid plan, rather than leaving a stale recommendation.

### Fixed (this release)
- Result page: a long allele name (DPYD "Reference/c.1905+1G>A (*2A)") spilled
  over the Phenotype column. The gene, diplotype and phenotype columns now
  share one grid, so the headings line up and the diplotype column grows
  with its content.
- bgzip/tabix errors no longer reach the page verbatim (they exposed a
  server temp path); the user gets a message about the file instead.
- Regression test that VCFs out of coordinate order are accepted.

### Removed
- `ASSEMBLY` setting and `vcf.detect_assembly` (header-only build check);
  superseded by detection from the variants.

### Fixed
- The tool page no longer empties itself when its own link is pressed.
- The form works in Chrome with JavaScript off; it used to show raw JSON.
- Layout on tablets, small phones, phones on their side and short laptops.
- Labels that contradicted CPIC's own sentence, for atazanavir, tamoxifen,
  mercaptopurine, thioguanine, atorvastatin and rosuvastatin (14 of 724 rows).
  Tamoxifen's label now also says there are other medicines to avoid.
- Three `DEVLOG.md` invariant rows (I8, I12, I13) named no machine-readable
  guard. Caught by the new meta-test on its first run.
- Pinned `wrapt==2.5.2`. `formulaic` declares `wrapt>=1.17.0rc1` on
  Python ≥3.13, and a pre-release specifier opts that dependency into
  pre-releases, so unpinned installs were pulling the `2.6.0.dev1` dev build
  into the production image.
- Re-confirmed the `pandas<3.0` constraint is still required: PyPGx 0.27.0
  remains broken against pandas 3.1.1.
- Dockerfile built on Python 3.11 while `requirements.lock.txt` was resolved
  on 3.13. Verified this was a real break — the lock fails on 3.11 because
  `contourpy==1.4.0` requires Python >=3.12 — and moved the image to
  `python:3.13-slim-bookworm` so build and verification share an interpreter.
- The Python 3.11 floor was declared but never tested. CI now runs a matrix
  over 3.11 and 3.13; both were additionally verified locally with a real
  genotyping run.
- Converted `JobState` and `Action` to `StrEnum` (ruff UP042), after auditing
  every usage to confirm the `str()` behaviour change is inert. Declared
  floor raised to Python 3.11, which `StrEnum` requires.

---

## [2.0.0] — 2026-09-10

Complete rewrite of the v1 group project. The original forked repository is
untouched. Three defects in v1 were severe enough that fixing them in place
would have meant rewriting most of the code.

### Fixed — clinical correctness

- **The treatment verdict was inverted for 38 drug/phenotype pairs.** v1
  printed "Take it!" or "Leave it!" from a single heuristic
  (`phenotype.startswith("Normal Metabolizer")`), which contradicted the
  CPIC recommendation text on the same table row in both directions. 22
  pairs received a false "Take it!" — including amitriptyline, doxepin,
  imipramine, clomipramine and trimipramine at Normal Metabolizer, for all
  of which CPIC says "Avoid … use" — and 16 a false "Leave it!", including
  every statin at Normal Function. The heuristic recognised only
  metaboliser phenotypes, while the table carries 19 phenotype classes.
- **17 of 59 drugs were resolved on the wrong number of genes.** The
  tricyclics (CYP2C19 + CYP2D6), thiopurines (NUDT15 + TPMT), volatile
  anaesthetics and succinylcholine (CACNA1S + RYR1) and two statins are
  keyed on a *pair* of phenotypes. v1 genotyped `Gene1` only, filtered the
  table on that single phenotype — returning several rows with contradictory
  advice — and resolved the ambiguity with `drop_duplicates(keep='first')`.
  For azathioprine this returns normal-dose advice to a TPMT-poor-metaboliser
  patient, for whom CPIC advises a different drug entirely.
- **Phenotype strings were compared with `==`**, so any difference in case
  or whitespace between PyPGx output and the CPIC table produced a silent
  empty result page.
- **Two of the drug dropdown's options did not exist in the CPIC table.**
  Paracetamol and Acetaminophen were hardcoded as the first two entries, so
  the default submission always produced a blank page.

### Changed — how guidance is produced

- Recommendations are now classified from **CPIC's own recommendation text**
  for the exact genotype, into one of: Avoid, Consider an alternative,
  Adjust dose or monitor, Standard dosing, or No recommendation. The phrase
  that triggered the classification is displayed beside the verbatim text,
  so a reader can audit it rather than trust it.
- The app emits **no verdict of its own**, and the directive phrasing
  "Take it! / Leave it!" is gone.
- Where a phenotype combination cannot be resolved, the report says so and
  shows every remaining possibility plus the most restrictive one still
  open. It never selects a row to appear decisive.
- An exact match is accepted only when **every** required gene was
  successfully called.
- Absent or unrecognised guidance reports as "No recommendation", never as
  anything reassuring.
- A persistent disclaimer appears on every page and beside every result:
  research and educational use only, not a medical device, not a substitute
  for a prescriber.
- Reports now carry a caveat wherever a gene can harbour structural
  variants that a VCF cannot reveal — material for CYP2D6, where a
  duplication is the usual cause of an ultrarapid phenotype.

### Security

- `SECRET_KEY` now comes from the environment. v1 committed
  `app.secret_key = "pimadi"` to a public repository.
- `debug` is refused outright in production. v1 ran
  `app.run(host="0.0.0.0", debug=True)`; the Werkzeug debugger is remote
  code execution for anyone who can reach it, and the README advertised the
  instance on a public IP over plain HTTP.
- Replaced `os.system` with `subprocess.run` using argument lists. v1 built
  shell commands by interpolating user-supplied filenames, and ran
  `rm -r /uploads/*.tbi` — an absolute path at the filesystem root, not the
  application's upload directory.
- Internal exceptions no longer reach the user. v1 returned
  `{"msg": str(e)}` in place of the results page.
- Added `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer` and `Cache-Control: no-store` to every
  response.
- Container runs as a non-root user.

### Fixed — concurrency and resource handling

- **Removed `os.chdir` from the request path.** v1 called `os.chdir(id)` and
  `os.chdir("../")` inside its handler. That mutates state for the whole
  process: concurrent requests read each other's results, and any exception
  between the two calls left the worker permanently in the wrong directory.
  Each job now runs in its own temporary tree with absolute paths throughout.
- **Cleanup now always runs.** v1 placed it after the `except` block had
  already returned, so failed requests leaked the uploaded VCF, its index
  and the entire PyPGx output tree.
- Uploads no longer share a directory keyed by the user's own filename,
  which let concurrent users overwrite each other.
- Genotyping moved off the request thread. v1 ran the pipeline inline,
  which holds a worker for minutes and exceeds the proxy timeout on every
  managed host. Submission now returns a job id and the client polls for
  status.
- Results are read directly from PyPGx's archive via `sdk.Archive.from_file`,
  replacing an `unzip` subprocess and a glob for `tmp*` directories.
- Copy-number and allele-fraction plotting disabled: it cost CPU, memory and
  several seconds per request, and nothing ever read the images.

### Added

- `Dockerfile` (Java + htslib + gunicorn), `docker-compose.yml` with the job
  directory on `tmpfs` so uploads never touch a physical disk.
- `scripts/fetch_bundle.sh` — sparse-checkout of only the 16 reference
  panels this drug list needs, 49 MB instead of all 88 genes.
- `tools/slice_vcf.py` — reduces a whole-genome VCF to the pharmacogene
  regions, typically under 1 MB, so only the relevant genes leave the user's
  machine. v1 capped uploads at 5 MB while its README asked for
  whole-genome VCFs, so it could never accept its documented input.
- Deployment guides for Google Cloud Run, Oracle Cloud Always Free and
  Hugging Face Spaces, with measured compute figures.
- `/healthz` endpoint reporting readiness and naming anything missing.
- `/privacy` page documenting the zero-retention design.
- `data/example/` — 1KGP sample HG00096 (public data), so the app can be
  demonstrated without uploading a real genome.
- 65 tests and a ruff configuration; CI runs both plus a Docker smoke test.

### Changed — data handling

- Nothing uploaded is stored. No database. Each analysis gets a temporary
  directory removed in a `finally` block; the job's terminal state is
  published only *after* that cleanup, so "Complete" cannot be observed
  while the file still exists.
- The uploaded file is written under a fixed internal name; the user's
  filename is discarded.
- Results live in memory only and expire on a TTL.
- Logs record gene names, timings and error types — never sample
  identifiers, filenames or variant data.
- No analytics, trackers, external fonts or scripts.

### Changed — dependencies

- Reduced from roughly 100 pinned packages to 4 direct ones. v1 pinned
  jupyter, notebook, qtconsole, pytest and matplotlib-venn, none of which
  the web app used, against a Python 3.7-era stack (Flask 2.1.3,
  numpy 1.21, scikit-learn 0.22) that will not build on a current
  interpreter.
- Now verified on Python 3.11 with pypgx 0.27.0, pandas 2.3.3, numpy 2.4.6
  and scikit-learn 1.9.0.
- `pandas` pinned `<3.0`: PyPGx 0.27.0 installs against pandas 3.x but fails
  at runtime, and only an end-to-end genotyping run reveals it. Reason
  recorded in `requirements.txt`.
- Default genome assembly is GRCh38, rather than PyPGx's GRCh37 default
  which silently mismatches most current data.

### Verified

End to end on 1000 Genomes sample HG00096 (GRCh38), not unit tests alone:

| Path | Result |
|---|---|
| Single gene | CYP2C19 \*1/\*2 → Intermediate Metabolizer → clopidogrel **Avoid** |
| Two genes | CYP2C19 IM + CYP2D6 \*1/\*4 IM → amitriptyline **25% dose reduction** |
| Privacy | Zero files remaining in the job directory after completion |

[Unreleased]: https://github.com/piyus22/Pharm-care-new/commits/main
[2.0.0]: https://github.com/piyus22/Pharm-care-new/blob/main/CHANGELOG.md
