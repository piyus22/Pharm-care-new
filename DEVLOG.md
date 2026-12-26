# Development log

> **Read this file before changing any code in this repository.**
> The "Invariants" section below lists behaviours that were wrong once and
> have been fixed. Several were reintroduced by accident after being fixed,
> which is why this file exists. If a change would violate an invariant,
> the change is wrong — not the invariant.

Companion to `CHANGELOG.md`. The changelog records *what* shipped; this
records *why*, what was tried and abandoned, and what must not come back.

---

## Invariants — do not regress

Each is guarded by a named test. If you change behaviour here, the test
should fail first. A test that needs weakening to accommodate a change is a
signal to stop and re-read the rationale.

**This table is machine-checked.** `test_every_devlog_invariant_names_a_real_test`
parses the rows below and fails if any names a test that does not exist, or
names no guard at all. Adding an invariant without a test will fail CI.

| # | Invariant | Why it exists | Guarded by |
|---|---|---|---|
| I1 | The app never derives a clinical verdict from a **phenotype name** | v1's `startswith("Normal Metabolizer")` heuristic contradicted CPIC's own text for 38 drug/phenotype pairs | `test_v1_regressions` |
| I2 | Text that says to avoid the drug is **never** labelled reassuringly, and advice to avoid *other* medicines is always shown with the label | A "Standard dosing" badge over "Avoid amitriptyline use" is the worst output this app can produce | `test_no_reassuring_label_over_avoidance_language`, `test_a_real_avoid_survives_the_exceptions`, `test_medicines_to_avoid_show_in_the_row_and_the_verdict` |
| I3 | Absent or unmatched guidance classifies as `NONE`, never `STANDARD` | Defaulting unknowns to reassuring is how I2 gets violated indirectly | `test_empty_text_is_not_reassuring`, `test_unmatched_text_falls_to_none_not_standard` |
| I4 | Every required gene is genotyped, and lookup matches the **full phenotype tuple** | 17 of 59 drugs are keyed on a gene pair; v1 used `Gene1` only | `test_seventeen_drugs_need_two_genes`, `test_azathioprine_depends_on_both_genes` |
| I5 | An exact match is accepted **only when every required gene was called** | See Trap T1 — this is the one that got reintroduced | `test_uncalled_gene_never_produces_a_resolved_answer` |
| I6 | Ambiguity is reported, never resolved by picking a row | v1 used `drop_duplicates(keep='first')` on contradictory rows | `test_lookup_returns_none_for_unmatched_combination` |
| I7 | A job's scratch directory is removed on success, failure and error alike | v1's cleanup sat after its `except` returned, so it never ran on failure | `test_workdir_removed_after_success`, `test_workdir_removed_after_failure` |
| I8 | A job's terminal state is published **after** cleanup completes | See Trap T2 — "Complete" must never mean "your genome is still on disk" | `test_workdir_removed_after_success`, `test_workdir_removed_after_failure` |
| I9 | No hardcoded secret; `debug` refused in production | v1 committed `secret_key = "pimadi"` and ran `debug=True` on `0.0.0.0` | `test_secret_key_is_not_hardcoded`, `test_debug_refused_in_production` |
| I10 | The drug list is generated from the CPIC table, never hardcoded | v1 hardcoded 61 options; Paracetamol and Acetaminophen aren't in CPIC and were the *defaults* | `test_drug_list_is_generated_not_hardcoded`, `test_submit_rejects_unknown_drug` |
| I11 | Phenotype comparison is normalised for case and whitespace | v1 used `==`, so any drift produced a silent blank page | `test_phenotype_matching_tolerates_case_and_whitespace` |
| I12 | No `os.chdir` anywhere in a request or job path | Process-global; races between concurrent jobs and strands the worker on exception | `test_no_os_chdir_or_os_system_calls` |
| I13 | No `os.system`; subprocess with argument lists only, never `shell=True` | v1 built shell commands from user filenames, and ran `rm -r /uploads/*.tbi` against the filesystem root | `test_no_os_chdir_or_os_system_calls`, `test_subprocess_calls_never_use_shell` |
| I14 | Internal exceptions never reach the user verbatim | v1 returned `{"msg": str(e)}` in place of results | `app/pgx/pipeline.py::_explain`, `test_tool_failures_never_show_raw_stderr` |
| I15 | The words "Take it" / "Leave it" never appear in output | Directive phrasing this app cannot stand behind | `test_old_verdict_language_is_gone`, `test_every_action_has_label_and_detail` |
| I16 | No externally fetched subresource in any template or stylesheet | `/privacy` promises the page makes no outbound requests; that is a claim about genomic data, not a style preference | `test_no_externally_fetched_subresources` |
| I17 | No bundled raster imagery; the pack of pills is drawn in code | v1 shipped a watermarked Shutterstock comp, invisible only because `cover` cropped the watermark off | `test_hero_artwork_is_local_and_original` |
| I18 | The genome build is read from the variants and the file is genotyped on that build; a file whose build cannot be established is refused | A GRCh37 file genotyped as GRCh38 returned CYP2C19 *38/*38 Normal for a person who is *1/*2 Intermediate, with no error | `test_same_person_same_answer_on_every_build`, `test_variants_overrule_a_wrong_header`, `test_unrecognised_coordinates_are_refused_not_guessed`, `test_file_outside_every_gene_region_is_refused` |
| I19 | A result on a gene with structural variants is marked provisional inside the verdict | 17 of 59 medicines depend on CYP2D6 or CYP2B6; a missed duplication can overturn a reassuring answer, and a note below the verdict is not enough | `test_sv_gene_result_is_provisional`, `test_provisional_warning_sits_in_the_verdict` |
| I20 | Job submission is rate limited per client, and `X-Forwarded-For` is ignored unless the proxy is trusted | Each analysis costs ~850 MB and CPU minutes; an open endpoint lets anyone spend the free tier | `test_submit_is_rate_limited`, `test_forwarded_header_ignored_unless_proxy_is_trusted` |
| I21 | Strict Content-Security-Policy on every response, and no inline script or style in any template | Makes "no outbound requests" something the browser enforces | `test_csp_forbids_inline_and_third_party`, `test_no_inline_script_in_any_template` |
| I22 | A result from a converted build is always provisional, even when no variant was dropped | Reference bases differ between builds at allele-defining sites; a reference genotype on the old build has no record to convert. With a real chain, CYP2C19 came back *2/*38 instead of *1/*2 | `test_every_converted_result_is_provisional`, `test_converted_build_matches_native_result` |
| I23 | AI wording is keyed to CPIC's exact sentence, shown below it, labelled as AI, and never chooses the label | An explanation that outlived its sentence, or softened "avoid", would be a reassuring lie with a friendly voice | `test_ai_wording_never_softens_cpic`, `test_ai_wording_sits_below_cpic_and_is_labelled` |
| I24 | The genome dropdown never overrules the variants; a disagreement is stated on the result | It is I18 by another route: a wrong pick would genotype on the wrong build with no error | `test_dropdown_never_overrules_the_variants` |
| I25 | A result's headline repeats only amounts found in CPIC's sentence, is never kinder than the label, and only an exact, unconditional "usual dose" joins the usual-dose list | The headline is what gets read. A dose worked out here, or an unsettled result filed under "usual", would be v1's verdict again | `test_conclusions_never_say_more_than_cpic`, `test_an_unsettled_result_is_never_filed_under_the_usual_dose` |
| I26 | The hosted copy writes the same result page as the server, and sends no part of the file anywhere | Two versions that disagree would mean one is wrong, and the site's promise is that DNA stays on the device | `test_same_page_as_the_server`, `test_same_page_when_beagle_runs_in_the_browser`, `test_nothing_of_the_file_is_left_or_sent` |
| I27 | A file from a stranger is read within bounds (unpacked size, line length, people), and an unplanned error never shows its own text | 3 MB of gzip took 3.5 GB of memory; PyPGx errors named the upload folder | `test_endless_line_is_refused`, `test_zip_bomb_is_refused`, `test_errors_never_name_the_exception`, `test_a_hostile_file_cannot_run_script_or_fill_memory` |
| I28 | A gene whose faint signals change its phenotype is not answered, and the page says why. The reading without them is never shown as a result | NA12878's CYP2D6 came out \*20/\*86 instead of \*3/\*4 from one caller; the reverse mistake is as possible | `test_a_gene_read_two_ways_is_not_answered`, `test_faint_signals_are_found_and_explained` |

---

## Traps already hit

Subtle failures that cost real debugging time. Mechanism recorded so the
next person doesn't rediscover them.

### T1 — A failed genotype laundered into a reassuring answer
**Introduced while fixing I4. The same class of bug as v1's.**

The CPIC table has rows whose secondary phenotype is literally `None`, and
it means two different things:

- *azathioprine*: a deliberate fallback — "Based on NUDT15 … TPMT genotype
  is not available". A real, safe answer when only one gene is known.
- *amitriptyline*: the plain single-gene recommendation — "Initiate therapy
  with recommended starting dose" — which tacitly assumes CYP2D6 is normal.

So looking up `(CYP2C19=Normal, CYP2D6=<uncalled>)` matched the second kind
and reported **Standard dosing**, when the unmeasured CYP2D6 could be
Ultrarapid or Poor — for both of which CPIC says *avoid*.

**Fix:** don't try to distinguish the two meanings. Gate on the call
succeeding (`all_genes_called` in `app/pgx/service.py::_build_report`).
Any uncalled gene forces the non-conclusive path, which surfaces the most
restrictive still-possible outcome.

### T2 — Job reported "Complete" before its files were deleted
`JobStore._run` set `job.state = DONE` and *then* ran cleanup in `finally`.
A status poll landing in that window saw "Complete" while the uploaded VCF
was still on disk. Ordering is now: run → cleanup → publish terminal state,
last. This is a privacy guarantee, not a cosmetic detail. See `app/jobs.py`.

### T3 — Regex backtracking defeated a negative lookahead
`adjust\s+(?:the\s+)?doses?(?!…based on disease…)` was meant to exclude the
statins' generic "adjust doses based on disease-specific guidelines". It
didn't: the engine backtracked to match `dose` *inside* `doses`, the
lookahead then inspected `"s based on…"`, found no match, and succeeded.
Every statin classified as "Adjust dose" instead of "Standard dosing".

**Fix:** `doses?\b` — the word boundary forbids the partial match. If you
add a lookahead to any rule in `guidance.py`, anchor it with `\b`.

### T4 — Upload stream closed by the time the worker ran
`upload.save()` was called inside the job closure. Werkzeug closes the
request stream when the request context ends, so every submission failed
with `read of closed file`. The upload must be written to disk
**synchronously in the request handler**; only the path crosses into the
thread. See `app/web/routes.py::submit`.

### T5 — PyPGx needs its output directory's parent to exist
`run_ngs_pipeline` calls `os.mkdir(output)` — single level, and it fails if
the target already exists. Per-gene subdirectories therefore need
`mkdir(parents=True, exist_ok=True)` on the parent first.

### T6 — Cloud Run gives no CPU to background work by default
Outside a request, a Cloud Run container is throttled to almost nothing
unless deployed with `--no-cpu-throttling`. This app does its genotyping on
a thread after the upload request has returned, so it depends on that flag.
It also depends on `--max-instances 1`, because the job store is one
process's memory. Both are set in `deploy/cloudrun/deploy.sh`; do not drop
them when changing the deployment.

### T7 — A build conversion loses variants that no drop count can see
Validated liftover with a real GATK b37ToHg38 chain on HG00096: CYP2C19 came
back \*2/\*38 instead of \*1/\*2, with identical drug actions, so nothing
looked wrong. Mechanism: 48 panel SNVs have REF and ALT swapped between
GRCh37 and GRCh38. A person who is reference on the old build has no record
at that site, yet is non-reference on the new one, and a record that was
never written cannot be converted. That is why every converted result is
provisional (I22) and why GRCh37 is genotyped natively rather than lifted.
Second trap in the same work: the REF check first stored one REF per panel
position, and dropped valid variants (6 of 553) at multi-allelic sites where
the file used a different representation. It now accepts prefix agreement
with any REF known at the position (`reference.ref_agrees`).

### T8 — An opaque box over part of the canvas made the whole canvas vanish
On phone widths the text panels sit over the lower part of the fixed WebGL
canvas. With a fully opaque background on them, Chrome stopped compositing the
canvas at all: `canvas.toDataURL()` held a correct picture while the page
showed none. No error, and only a screenshot reveals it. Panels over the
picture use `--veil`, which is 99% opaque. Seen in headless Chrome with
software rendering; not confirmed on a real GPU, but the fix costs nothing.

---

## Environment constraints

Discovered empirically. Changing any of these needs re-verification, not
assumption.

- **pandas must stay `<3.0`.** PyPGx 0.27.0 installs cleanly against
  pandas 3.x and then fails *mid-run*: `pypgx/api/genotype.py` assigns a
  list into a Series element (`r.Haplotype1 = ….split(';')`), which the new
  string dtype rejects with "setting an array element with a sequence".
  Import-time checks will not catch this — only an end-to-end genotyping run
  does. **Re-confirmed still broken against pandas 3.1.1 on 2026-11-09.**
- **`wrapt` must be pinned to a stable release.** `formulaic` declares
  `wrapt>=1.17.0rc1` on Python >=3.13. A specifier containing a pre-release
  makes pip allow pre-releases for that dependency, so an unpinned install
  pulls `wrapt 2.6.0.dev1` — a dev build — into the production image.
  `wrapt==2.5.2` is the newest stable and works.
- **Deployments install from `requirements.lock.txt`, not
  `requirements.txt`.** The transitive set floats, and a floated version has
  already broken this stack once in a way no import check catches. The lock
  records a set verified by a real genotyping run.
- **The lock is interpreter-specific: Python 3.12+ only.** It fails on 3.11
  because `contourpy==1.4.0` requires >=3.12. The Dockerfile therefore pins
  `python:3.13-slim-bookworm`, matching the interpreter the lock was resolved
  and verified on. Build and verify on the same version; a lock resolved
  under one interpreter can fail under another because environment markers
  differ by version.
- **The source floor is Python 3.11** (`StrEnum`), verified with floating
  dependencies on both 3.11 and 3.13 via a CI matrix, each with a real
  genotyping run — not asserted from `requires-python` alone.
- **The Docker image has never been built in this environment.** Docker Hub
  is blocked by the sandbox proxy (403 on CONNECT to
  `registry-1.docker.io`), so `docker build` cannot pull a base image here.
  The Dockerfile has been reviewed statically and its install step verified
  by running the same lock natively. First real build happens either in CI
  (`docker` job) or in Cloud Build on the first `gcloud run deploy --source`.
  **Treat the image build as unverified until one of those passes.**
- **Java and htslib are hard requirements.** Beagle (phasing) is a JAR;
  `bgzip`/`tabix` come from htslib. This rules out pip-only PaaS.
- **Only 16 of PyPGx's 88 genes are needed** for the 59-drug CPIC list.
  `scripts/fetch_bundle.sh` sparse-checkouts just those: 49 MB.
- **One gunicorn worker, multiple threads.** The job store is per-process;
  extra workers scatter jobs and make status polls 404 at random.
  `Config.validate()` warns if it detects otherwise.
- **Measured cost** (1KGP HG00096, GRCh38): single gene already-phased 4 s;
  single gene with Beagle 45–205 s; two-gene drug 250 s. Peak RSS ~850 MB.
- **CYP2D6 structural variants are invisible to a VCF.** No read depth means
  no copy-number calling, and a duplication is the usual cause of an
  ultrarapid phenotype. The report says so wherever it applies.
- **This repo lives on a bridge that cannot delete files.** `git clone`
  fails on stale `.lock` files; `git init` + `add` + `commit` work. Copy
  trees with `tar`, not `git clone`. Unwanted files go to `_to_delete/`.

---

## Session log

### 2026-12-26 — Java's freeze, and signals from a similar gene
Both came from a test of the live site with two public files of NA12878.

- **The freeze.** On Java 8 Beagle hung in 7 of 145 runs of one gene, always
  after its last phasing step and before its closing lines. The result file was
  then complete but for gzip's 28-byte end marker, so Java hangs closing its
  files. The page now gives that part as long as the whole run took (8 s at
  least), then starts Java again, three times at most. It used to wait 5
  minutes. The entry below that says Java 8 never hangs (31 of 31) was luck.
- Rejected: using the file a hung run left (nothing proves it is whole), and a
  second Java beside the first (both write to the same browser storage).
- **Faint signals.** In the GATK4 file 138 of 257 mixed CYP2D6 calls had under
  22% of the reads, most likely from the \*68 hybrid. `app/pgx/balance.py` finds
  such calls. If one sits where PyPGx names an allele, the gene is read again
  without them, and two different phenotypes mean no answer (I28).
- **The second reading is not used as the answer.** It was right for NA12878,
  but among 110 people of the 1000 Genomes Project with published CYP2D6
  results no other file needed it, so one person is all the evidence there is.
  A first rule without `CHANCE` flagged one of the 110, NA07056, and there the
  second reading was the wrong one (4 of 24 reads, which chance explains).
- The check needs read counts (`AD`). Files without them are read as before.

### 2026-12-25 (security) — the app attacked, and hardened
- Attacks that worked on a local copy: an endless line in a small gzip, 40
  half-sent requests, a forged `X-Forwarded-For` behind a trusted proxy (the
  first hop is the client's own text; the last is the proxy's), and errors that
  named the upload folder. Results stayed in memory until the next submission.
- Attacks that did not: script and paths in the sample name, path traversal,
  shell characters, unknown medicines or examples, reading another job.
- `app/worker.py` exists because gunicorn's threaded worker waits without limit
  for a request's first lines. Hosts that buffer requests do not need it.
- Rejected: HSTS `preload` and `includeSubDomains`, which would bind other
  sites on the same domain. Rejected: loading CheerpJ from here, which its free
  license does not allow. It stays the one outside party whose code runs next
  to a visitor's DNA, in its own worker that can reach only its own address.
- Known and left: Pillow 13.0.0 has CVE-2026-137940 with no fixed version. It
  arrives with matplotlib, and the app never opens or draws an image.

### 2026-12-25 (published) — README, Docker image, public repository
- First push to `piyus22/Pharm-care-new`, public. Names and an old server
  address were taken out of this file first.
- CI showed the Docker image had never built on 3.13-slim: `ncls` and
  `sorted_nearest` publish no cp313 wheel, and the slim image has no compiler.
  The CI test jobs passed only because GitHub's runners have one. The image
  now installs a compiler, builds them and removes it in one layer. Rejected:
  Python 3.12, because the lock was resolved and verified on 3.13.
- Cloudflare's GitHub build failed: it ran `npx wrangler deploy` with nothing
  telling it what to deploy. `wrangler.jsonc` now names the site folder and
  builds it first. Tried from a clean copy on Python 3.14, Cloudflare's
  default, and served with Cloudflare's own runtime: pages, headers and an
  example check all worked.
- README rewritten; the v1 comparison moved to `docs/why-a-rewrite.md`.

### 2026-12-25 (hosting) — a copy with no server, for Cloudflare's free plan
Asked for free hosting on Cloudflare. Its free plan cannot run this app
(10 ms of CPU and 128 MB a request; containers are paid), so the analysis moved
into the visitor's browser instead. `cloudflare/README.md` explains the parts.

- `app/pgx` runs unchanged on Pyodide. `engine/browser.py` replaces only
  bgzip, tabix and the call to Java.
- Python cannot wait for Java in a browser. When PyPGx asks for Beagle, the
  pass stops (`Need`), Beagle runs in a worker, and the pass starts again with
  the answer. Genes already read are remembered.
- **CheerpJ opens an appending `FileOutputStream` at byte 0**, which cut the
  header off Beagle's output. Found by comparing files byte by byte. Fixed with
  a one-class patch; Beagle's output is then identical for all 16 genes.
- **Beagle hangs now and then on CheerpJ's Java 17 and 21**, never seen on
  Java 8 (31 of 31 runs). One worker per gene, because Java never gives memory
  back: all 16 genes in one worker reached 3.8 GB.
- Java's files land in the browser's IndexedDB, so they are deleted after each
  gene, and again when the page next opens in case a tab was closed midway.
- Pyodide stays at 0.29.3: later versions ship pandas 3, which breaks PyPGx.
- Rejected: DecompressionStream for reading files. It stops at the first of
  bgzip's many parts. Python's gzip reads them all and checks each one.

### 2026-12-25 — interface refinements
Ten refinements asked for by the owner, built from the previews they picked.

- **Trap: the strip slid over the disclaimer.** The canvas is fixed to the
  window, while the column it belongs to moves at the end of a page. The pack
  is now placed from the rectangle of `[data-box]` on every frame.
- Headlines come from `guidance._conclude`: a table of literal phrases, first
  match wins, numbers copied from the text (I25). A sentence with no match
  keeps its category's plain wording. **Rejected:** AI-written headlines, and
  headlines worked out from the phenotype (I1).
- Azathioprine with one gene unknown keeps its STANDARD label, but CPIC's
  "monitor closely" is now in the headline and it is not in the usual list.
- **Rejected:** GSAP. The chosen designs have no scroll-linked motion, so it
  would have been 118 KB for nothing. Lenis is 25 KB and only runs while the
  page moves.
- The limit is 1 GB. Tried with a 919 MB file: right answer, 50 seconds,
  234 MB of memory. In Docker the spool file now also goes to the tmpfs, which
  has grown to 4 GB of RAM for it.

### 2026-12-25 (browser tests) — the whole app driven with Playwright

`tests/test_browser.py` drives every page at six screen sizes, the tool from
start to finish, and the failures (offline, busy server, expired result). It is
marked `browser` and left out of a plain `pytest`, so `run_local.sh` stays
quick. Run it with `pytest -m browser` after any change to a template, the
stylesheet or a script. Found and fixed:

- Pressing "Tool" while on the tool fetched the page again and emptied the form.
- Without JavaScript, Chrome landed on raw JSON after sending the form.
  `accept_mimetypes.best` ranks Chrome's `application/signed-exchange;v=b3`
  above `text/html`; use `best_match` with the types on offer.
- On a phone on its side the home page was taller than the screen and could not
  scroll, so its button was out of reach. The page may now scroll.
- The picture covered text on upright tablets, short laptops and small phones.
  `pack.js` now works out the strip the text leaves free. It and `style.css`
  must ask the same media query for "stacked"; change both together.
- Advice about VCF files appeared under errors that had nothing to do with one.
- The first visit after a start took about 5 s on a Mac, and visitors arriving
  together each loaded the tables. `create_app` now loads them first.
- Checked in Chrome's, Safari's and Firefox's engines. In Safari on a Mac a
  plain Tab skips buttons, a system setting; Option+Tab reaches them.
- Speed: static files carry a fingerprint (`?v=`) and are kept by the browser
  for good, and the six fixed pages are compressed. Results never are.

### 2026-12-25 (last) — labels that contradicted CPIC, fixed with approval

The owner approved the fix. 14 of 724 rows changed label, compared row by row
before and after; no other medicine moved.

- atazanavir Normal, Intermediate: Avoid -> Standard dosing ("no need to
  avoid").
- tamoxifen Normal, Ultrarapid: Avoid -> Standard dosing, with medicines to
  avoid. Intermediate: Avoid -> Consider an alternative. "Avoid" there is about
  CYP2D6 inhibitors, and "contraindicated" about aromatase inhibitors. I2 was
  reworded, not relaxed: that advice is carried as `Guidance.caution` and
  shown in both the row and the verdict.
- mercaptopurine, thioguanine, both genes Normal: Adjust -> Standard. With one
  gene Indeterminate they stay Adjust, because CPIC adds "monitor closely".
- atorvastatin (3 rows), rosuvastatin (4 rows) with a capped starting dose:
  No recommendation -> Adjust dose or monitor.
- Not changed, outside what was approved: azathioprine with one gene
  Indeterminate reads "Standard dosing" although CPIC adds "monitor closely
  for toxicity".

### 2026-12-25 (later) — interface rebuilt: the silver pack

The owner chose the design from previews: a silver pack of pills on white, very
little text, a tactile tool page called "Fill the pack".

- Every template, `style.css` and `app.js` replaced. `pack.js` draws the pack
  with three.js r128 (MIT, vendored, 152 KB gzipped). Fonts: Gilda Display and
  Hanken Grotesk, self-hosted. The old files are in `_to_delete/web/`.
- One run now answers up to 12 medicines (`MAX_MEDICINES`, one per pocket of
  the pack, which also caps the cost of a submission). Each gene is genotyped
  once. A failed gene leaves only its own medicines unresolved (I5).
- Examples run on the server from the existing allow-list, with no upload.
- Genome dropdown added as a cross-check only (I24).
- AI wording ships as a file, `data/plain_words.json`, looked up by CPIC's
  exact text (I23). 27 of the 216 sentences have wording; the rest show none.
  Rejected: calling a model per visit, which costs money or sends out
  genotype-derived text.
- The home page no longer shows an example result, so its test was removed.
  What it protected, CPIC's text verbatim, is now checked on the result page.
- Pill shapes and colours carry no meaning. A pressed pill names a random
  medicine, and the page says so.
- Links swap `#view` instead of reloading, so the picture carries on and the
  chosen file survives a visit to another page. Without JavaScript every page
  and the form still work.

### 2026-12-25 — design skills added ahead of the interface rebuild

- Copied the six skills listed as used in `portfolio-skills/README.md` into
  `.claude/skills/`. No application code changed.
- `lenis-smooth-scroll` is git-ignored: its source has no license file, and
  its own README says not to republish it.
- `.claude/` is excluded from the Docker image.

### 2026-11-26 — landing-page-design UI reverted; unslop interface refined

User: the new UI "does not look good"; revert, render it with Playwright
first, improve it with the skills in the session, keep it classy.

- Restored templates, `style.css`, `app.js` and `hero.svg` from the
  2026-11-15 build (`pharmcare-dev-refined.tar.gz`), keeping every backend
  change since (build detection, `/terms`, `/examples/<name>`, 404 page).
- Rendered it before editing. Audit: hue gradient behind the hero, capsules
  running behind the subheading, a full-width white disclaimer strip,
  three equal "Why / How / What" columns (template), terminal-green mono
  meta, a lone text link for the main follow-up action, and `assembly .`
  in the footer (the variable no longer exists).
- Direction (unslop): exact, unhurried, humane; a printed pharmacogenomics
  report; moments are the capsule art and the result; signature is the
  evidence row. Rejected: the floating pill nav, scroll reveals and word
  tagline from the reverted design, as decoration the product does not need.
- Trap found in screenshots, not tests: with `background-size: auto 100%`
  the capsule curve scales with hero height and crosses the copy below
  about 1180px. Below that width the art now sits under the copy.
- **Trap (layout, invisible to unit tests):** the evidence rows were
  separate grids with a fixed 128px diplotype column, so DPYD's
  "Reference/c.1905+1G>A (*2A)" overflowed into the phenotype. First fix
  (`fit-content`) sized each row on its own and misaligned the headings;
  the rows now use `subgrid` on one parent grid. Found by running every
  example VCF through a browser, not by the test suite; allele names of
  this length exist for DPYD and any rare star allele.
- Browser test matrix, 12 cases through the real form (Playwright): all
  five example files, GRCh37 and GRCh38 of the same person, shuffled
  record order, chr-less contigs, a non-VCF, and a VCF with no gene
  regions. GRCh37 and GRCh38 give identical answers; both bad files give a
  plain-language error.
- Home specimen switched to amitriptyline (two genes, provisional), so it
  shows the case most people misread; values pinned by the e2e test.

### 2026-11-21 (later) — raw tabix error on the page

User saw `tabix failed (exit 1): [E::hts_idx_push] Unsorted positions on
sequence #1: 103468336 followed by 10689942 ... /var/folders/.../input.vcf.gz`
in the UI. Two defects:

- **Unsorted input.** 103468336 before 10689942 is text order, typical of a
  hand-made or `sort`-ed VCF. The current pipeline already re-sorts
  numerically in `reference.normalise` (a shuffled copy of example.vcf.gz
  gives CYP2C19 *1/*2, Avoid), so the user's server was most likely still
  running the code from before the update: gunicorn does not reload. Added
  `test_unsorted_input_is_accepted` so the re-sort cannot be removed.
- **I14 breach.** `vcf._run` put the tool's stderr, including a server
  temp path, straight into the user-facing error. It now logs the detail
  and raises a plain message about the file. Guarded by
  `test_tool_failures_never_show_raw_stderr`.

### 2026-11-21 — genome builds detected from the variants; UI redesign

User report: a VCF on a different reference than the server "creates
problems"; it should work with hg38, hg19 and others automatically.

- **Reproduced first.** HG00096 on GRCh37 run as GRCh38 returned CYP2C19
  \*38/\*38 Normal (truth \*1/\*2 Intermediate), CYP2D6 \*1/\*1 (truth
  \*1/\*4) and SLCO1B1 \*1/\*1 (truth \*1/\*5), with no error. The old
  header check only caught files that declared their build.
- **`app/pgx/reference.py`.** Counts how many of the file's variants in the
  16 gene regions are known 1KGP panel sites (chrom, pos, ref, alt) on each
  build. The right build matches ~100%, the wrong one 0-3. Header is a hint
  only; a file with 50% private variants and a lying GRCh38 header is still
  detected as GRCh37, and the disagreement is shown. Both GRCh37 and GRCh38
  panels are now in the bundle, so both are genotyped natively.
- **Rejected: lifting GRCh37 to GRCh38.** See T7. Liftover is used only for
  T2T-CHM13 and hg18, where there is no native panel, and those results are
  always provisional (I22).
- **Rejected: trusting the header or the server setting.** Both are what
  produced the silent wrong answer. `ASSEMBLY` is removed.
- **UI** rebuilt with elayadesign's landing-page-design skill (named text
  styles, spacing tokens, Geist served locally under `font-src 'self'`, no
  gradients except the hero heading text, floating nav, reveals, tagline,
  skeleton loader, FAQ, example card rendered from the CPIC table so its
  text cannot drift). Two bugs found in screenshots, not tests: the mobile
  menu panel was trapped inside the nav (a `backdrop-filter` ancestor is
  the containing block for `position: fixed` children), and the hero
  capsules ran behind the subheading. Both fixed.
- New tests: `test_example_download_is_allow_listed`,
  `test_home_example_card_is_cpic_text`, `test_terms_page_and_branded_404`,
  `test_fonts_are_same_origin_only`, and `tests/test_reference.py`.

### 2026-11-15 — refinements from the critical review, UI pass, deploy script

Acted on the review that scored the app 7/10 overall, 5/10 on security and
product completeness.

- **Copy-number blind spot (I19).** Results on CYP2D6 and CYP2B6 now carry a
  "Provisional" line inside the verdict block. Previously the caveat sat in a
  callout further down, under a verdict that looked final.
- **Result export.** A print stylesheet and a "Print or save as PDF" button.
  The page told people to take the result to their doctor and gave them
  nothing to take; the link also expires.
- **Assembly check (I18).** `vcf.detect_assembly` reads contig lengths and
  `##reference` from the header and refuses a declared mismatch before any
  genotyping. A header that says nothing is allowed through: only positive
  evidence blocks a file.
- **Rate limiting (I20)**, in memory, 20 analyses per client per hour by
  default. `TRUST_PROXY` must be set for `X-Forwarded-For` to be believed.
- **CSP (I21).** Inline scripts moved to `static/app.js`; the pending page
  uses a meta refresh. Policy is `default-src 'none'` with same-origin
  script, style, image and fetch.
- **Client-side size check** before upload.
- **CI now genotypes.** `tests/test_e2e.py` runs seven real analyses against
  `data/example/`; CI fetches and caches the bundle and fails if those tests
  are skipped. Until now CI never executed the pipeline.
- **UI pass using the unslop skill** (Damir Sokolovsky, CC BY 4.0), in its
  polish mode: the mint band, dark nav and magenta stay. Changed: sentence
  case in place of uppercase tracked labels, weights 400 and 500 only, one
  neutral ramp with three text roles, a 4px spacing grid, the headline moved
  onto calm space with the capsules to its right, dark ink on mint instead
  of white text over a scrim, star alleles as mono chips. Copy cut hard:
  the home page went from five sections to a headline and three sentences,
  and the disclaimer from three sentences to two.
- Not taken from the skill: its suggested webfonts. A font request to
  another origin would break I16.
- **Trap worth recording (T6): Cloud Run throttles CPU outside requests.**
  This app answers the upload at once and genotypes on a background thread,
  so on Cloud Run's default billing the work would stall between status
  polls. It needs `--no-cpu-throttling`. And because jobs live in one
  process, it needs `--max-instances 1`, or a poll can reach an instance
  that has never heard of the job. The earlier guide had neither flag and
  quoted a free allowance (about 1,200 analyses) for the wrong billing mode.
  Corrected to roughly 250 separate visits a month. Not verified against a
  live deployment: nothing has been deployed yet.
- Oracle Always Free dropped as the fallback: its documentation says idle
  free instances may be reclaimed, and this app is idle almost always.
- Added `deploy/cloudrun/deploy.sh`.

### 2026-11-09 (later) — dependency re-verification and hosting decision

Asked whether the 2022-era codebase could be brought up to the 2026 PyPGx
release, and to pick a free host.

- **PyPGx was already current.** v1 pinned `0.19.0` (2022); v2 has run
  `0.27.0` since the rewrite, and `0.27.0` (released 2026-06-12) is still
  the newest on PyPI. No library update was outstanding.
- **The real exposure was floating transitive dependencies**, which is how
  the pandas 3.x breakage arrived in the first place. Rebuilt from scratch
  and found substantial drift since September: Python 3.11 → **3.13**,
  numpy 2.4.6 → 2.5.4, scikit-learn 1.9.0 → 1.9.1, scipy 1.17 → 1.18,
  pyranges 0.1.4 → 0.1.7, python-dateutil 2.9 → **4.0** (major bump), and
  Java 11 → **21**.
- **Re-verified end to end on that stack**, not just installed: all tests
  pass on Python 3.13, and real genotyping runs reproduce the known-correct
  results — clopidogrel 122 s → CYP2C19 \*1/\*2 Intermediate Metabolizer →
  Avoid; amitriptyline 150 s → CYP2C19 IM + CYP2D6 \*1/\*4 IM → 25% dose
  reduction. Peak RSS ~851 MB, unchanged. Faster than September's 250 s.
- **Re-tested the pandas constraint rather than trusting the note.** Still
  broken on pandas 3.1.1. Pin stays, with the re-confirmation date recorded.
- **Found a new supply-chain issue:** pip was installing `wrapt 2.6.0.dev1`,
  a dev build, because `formulaic`'s `wrapt>=1.17.0rc1` marker opts that
  dependency into pre-releases. Pinned to stable 2.5.2; suite re-run and
  end-to-end re-verified afterwards.
- **Added `requirements.lock.txt`** (45 packages) and pointed the Dockerfile
  at it. `requirements.txt` stays loose for development, so drift surfaces
  early rather than at deploy time.
- Confirmed the vendored CPIC snapshots still match pypgx 0.27.0's tables
  exactly (724 and 518 rows). No data refresh needed.
- **Hosting decision: Google Cloud Run.** Verified the free tier against
  Google's live docs — 180,000 vCPU-s, 360,000 GiB-s, 2M requests/month,
  perpetual, not region-restricted, 30 days' notice before any change. At
  2 GiB that is ~1,200 two-gene analyses a month free. Billing account is
  required (Google states this explicitly), which is the only real catch;
  `--max-instances 3` guards against overrun. Oracle Always Free is
  documented as the fallback if a payment method is a dealbreaker.
- **Hugging Face Spaces removed as an option:** Docker Spaces now require a
  paid plan for personal accounts. The guide was rewritten to say so rather
  than left as a stale recommendation.
- Converted `JobState` and `Action` from `(str, Enum)` to `StrEnum` to clear
  new ruff UP042 rules. Audited every usage first: all are explicit
  (`.value`, `.label`, `.detail`) or identity comparisons, with no bare
  interpolation anywhere, so the `str()` behaviour change is inert here.
  Re-verified end to end afterwards. Raised the declared floor to 3.11,
  which `StrEnum` requires.

#### Test fixtures covering all 16 genes

Asked for a dummy file to test with. The repository already shipped one, but
it covered only CYP2C19 and CYP2D6, so 40-odd of the 59 medicines failed on
it &mdash; a poor test surface.

- Built four single-sample VCFs from the 1KGP reference panels in
  `pypgx-bundle`, each covering **all 16 genes**, so any medicine can be
  selected. Public data, safe to commit.
- Chose the samples by evidence rather than at random: genotyped eight
  candidates across all 16 genes in one pass (29 s, since panel data is
  phased), then scored each by how varied its drug outcomes were.
  HG02215 gives many actionable results (CYP2D6 \*4/\*4, CYP2C9 \*2/\*3),
  NA19921 carries DPYD c.1905+1G>A (\*2A), the fluoropyrimidine toxicity
  variant, and HG00096 stays the default for continuity with existing docs.
- Replaced `example.vcf.gz` in place with the 16-gene HG00096 rather than
  adding a differently-named file, so `run_local.sh`, the README and the
  existing docs keep working. The CYP2C19 \*1/\*2 and CYP2D6 \*1/\*4 calls
  they document are unchanged.
- **Caught a wrong claim in my own documentation before shipping it.** The
  README said the unphased fixture takes 2-3 minutes; measured, it takes 8.
  The old two-gene example was slow because it retained every panel site
  including homozygous-reference rows; these omit them, so Beagle has far
  less to phase. Corrected to ~10 s, with a note that real sliced
  whole-genome input is denser and takes minutes &mdash; the table is a
  floor, not a typical figure.
- Kept `example-unphased.vcf.gz` even so, because the phased fixtures skip
  Beagle entirely and would never exercise that path. It returns the
  identical diplotype to the phased file, which is a useful check that
  phasing is not changing the answer.
- Every documented result was produced by running the file through the
  application, not predicted from the genotype.

#### UI restored to the original identity

Asked to go back to v1's interface and improve it.

- Rebuilt the dark fixed nav with small uppercase letter-spaced links, the
  full-bleed mint hero with a large white wordmark, the centred "Precise My
  Prescription" heading between rules, the bordered result table and the
  magenta accent (#e00966).
- **Found that v1's hero image is a watermarked Shutterstock comp.**
  `static/images/trial3.jpeg` carries `shutterstock.com · 1226220355` along
  the bottom; so does `trial3 .jpg`. It is invisible in the old screenshots
  only because `background-size: cover` crops the bottom off a 390x280 image
  in a 300px band. Survivable in a private student project, not in a public
  repo under the user's name. Replaced with original SVG artwork of the same
  concept: no licence risk, crisp at any width, ~11 KB, no external request.
- **Did not restore two things, deliberately.** The Google Fonts `@import`
  would falsify the privacy page's "no outbound requests" claim, so a system
  stack is used instead. The "Take it! / Leave it!" column is invariant I15;
  the table keeps its original three-column shape with "What CPIC advises"
  in that position.
- Accessibility fixes over the original: white-on-light-mint failed contrast,
  so the hero carries a radial scrim concentrated behind the wordmark;
  float-based thirds replaced with grid so it works on a phone; visible
  focus rings; `prefers-reduced-motion` honoured.
- **Iterated on the artwork against actual screenshots** rather than
  shipping the first attempt. v1 of the SVG rendered as small scattered
  confetti; v2 was bold but hazy and desaturated because a full-area scrim
  plus foreground blur washed it out; v3 added a three-layer depth of field
  and concentrated the scrim behind the text. Also slimmed the capsules,
  which read as blobs at a 110x42 ratio.
- Removed a duplication the screenshot exposed: the recommendation text
  appeared both in the summary table and in a "quoted in full" block. The
  table carries it, as v1's did, with the audit line underneath.
- Verified at 1280px and 390px, on Python 3.11 and 3.13, with a real
  genotyping run behind the result screenshot.
- **Added invariants I16 and I17.** A post-delivery grep for `googleapis`
  flagged the stylesheet, which turned out to be the header comment
  documenting that the import was deliberately *not* used &mdash; the same
  false positive shape as the `os.chdir` docstrings under I12. But it
  exposed a real gap: the privacy page promises "no outbound requests" and
  nothing guarded it. `test_no_externally_fetched_subresources` strips
  comments, then fails on any fetched subresource or CSS `@import`, while
  still allowing ordinary `<a href>` links to CPIC and PyPGx, which fetch
  nothing. `test_hero_artwork_is_local_and_original` fails if any raster
  image reappears under `static/`, so the Shutterstock comp cannot return by
  accident.

#### Local run path

Asked to run it locally for testing. Established first that the device-bridge
shell is **not** the user's macOS shell but an isolated ARM Linux VM with
Python 3.10 (below this project's 3.11 floor) and no htslib — and a server
started there would not be reachable from the user's browser. So local
testing has to happen in the user's own shell.

- Added `scripts/run_local.sh`: preflight checks with actionable `brew`
  hints, venv creation, dependency install, bundle fetch, test run, then
  gunicorn. Idempotent — re-running reuses an existing `.venv` and bundle.
  `--check` reports prerequisites without installing anything.
- It installs `requirements.txt`, not the lock, because the lock is
  Python 3.13-only and a local interpreter may be 3.11 or 3.12.
- **Verified the script rather than shipping it unread:** exercised the
  failure branch under an isolated PATH (correctly reports missing Java and
  htslib, exits 1 with brew commands), then ran the happy path to completion
  — setup in ~30 s, 16 panels fetched, suite passed, `/healthz` reporting
  `ok`, and a full submission through HTTP returning CYP2C19 \*1/\*2
  Intermediate Metabolizer -> Avoid in 145 s with zero job directories left
  behind.
- Fixed two defects found while testing it: the Java version line picked up
  `JAVA_TOOL_OPTIONS` noise instead of the version, and the first
  missing-prerequisite test was invalid because `/bin` symlinks to
  `/usr/bin`, so nothing was actually hidden.
- **Bounded `wrapt>=2.5,<2.6` in `requirements.txt`**, not just the lock.
  Otherwise a local install on Python 3.13 pulls the `2.6.0.dev1` dev build
  through formulaic's pre-release marker — the lock protected the image but
  left local development exposed.

#### Review pass before deployment

Asked to re-review everything for deployment readiness. Found and fixed two
real inconsistencies that static reading alone would not have caught:

- **The Dockerfile built on Python 3.11 while the lock was resolved on
  3.13.** Proved this was a genuine break, not a theoretical one: installing
  `requirements.lock.txt` on 3.11 fails outright on
  `contourpy==1.4.0 requires Python >=3.12`. Dockerfile moved to
  `python:3.13-slim-bookworm`.
- **The 3.11 floor was asserted, not tested.** Added a CI matrix over 3.11
  and 3.13, and verified both locally with floating dependencies plus a real
  genotyping run. Both return the correct result; 3.11 is slower (197 s vs
  121 s). Incidentally this confirmed the `wrapt` diagnosis — on 3.11,
  `formulaic`'s marker is plain `wrapt>=1.0`, so pip picks stable 2.5.2 with
  no pin needed; only 3.13 opts into pre-releases.
- Confirmed the working tree on disk is byte-identical to what was tested
  (matching content hash across both machines), so the verification is
  representative rather than of a stale copy.
- No application behaviour changed. Dependency pinning, base image, CI
  matrix and documentation only.

### 2026-11-09 — development folder and logging discipline
- Split `pharmcare-dev` off from `pharmcare-v2` so production stays
  untouched until dev is proven. Working trees verified identical
  (`diff -rq`, excluding `.git`).
- `git clone` would not work over the device bridge (see Environment
  constraints); copied the tree with `tar` and re-initialised git instead.
- Added `CHANGELOG.md`, this file, and `CLAUDE.md` so the invariants above
  are read before changes rather than rediscovered. `CLAUDE.md` is read
  automatically at session start, which is what makes the "read before
  changing" rule enforced rather than remembered.
- Added `tests/test_invariants.py`. Two invariants (I12, I13) had been
  recorded as "grep for it in review", which is not a guard. They are now
  checked by parsing the AST, which correctly ignores the module docstrings
  that quote v1's `os.chdir` and `os.system` for documentation. Also added
  `test_every_devlog_invariant_names_a_real_test`, which parses the table
  above and fails if a row names a nonexistent test or no test at all.
- That meta-test earned its place immediately: on first run it flagged I8,
  I12 and I13 as unguarded. Rows corrected; all 15 invariants now name a
  test that exists.
- No application code changed. The suite could not be executed on this
  machine (no pytest installed locally); `test_invariants.py` is
  stdlib-only and its assertion logic was verified directly, and CI runs
  the full suite on push.

**Open for next session:** run the full suite once dependencies are
available, then promote to `pharmcare-v2` and push to GitHub. The old v1
server should still be taken down.

### 2026-09-10 — v2 rewrite
Full rewrite of the v1 group project. Decisions worth recording:

- **Dropped the binary verdict entirely.** The alternative considered was
  fixing the heuristic's phenotype list, but any rule keyed on the
  *phenotype* rather than the *guideline text* fails for the tricyclics,
  where a Normal Metabolizer is still told to avoid the drug. Classifying
  CPIC's own sentence makes the output a checkable summary of a source
  rather than an independent clinical claim.
- **Rejected** adding a derived "risk score" or numeric confidence. Nothing
  in the data supports one and it would invite exactly the over-reading the
  disclaimer warns against.
- **Chose threads over Celery/RQ.** A broker means a second always-on
  process, which breaks the single-free-container deployment. Accepted
  trade-off: jobs don't survive a restart. For this app that's acceptable,
  and it aligns with storing nothing anyway.
- **Chose GRCh38 as the default** over PyPGx's own GRCh37 default, which
  silently mismatches most current data.
- **Verified end to end**, not just unit tested: 1KGP HG00096 →
  CYP2C19 \*1/\*2 → Intermediate Metabolizer → clopidogrel **Avoid**, which
  is the known-correct result. Two-gene path verified on amitriptyline
  (CYP2C19 IM + CYP2D6 IM → 25% dose reduction).
- Classifier coverage: 3.3% of 724 CPIC rows classify as "No
  recommendation" with non-empty text. All were inspected; each is
  genuinely unclassifiable (prognostic statements, "phenotype could not be
  assigned"). `test_most_rows_classify` fails above 6%.
