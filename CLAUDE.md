# Working agreement for this repository

## Before changing any code

1. **Read `DEVLOG.md` first** — specifically the "Invariants" table and
   "Traps already hit". Several defects in this codebase were fixed, then
   reintroduced by a later change. That list is how that stops happening.
2. **Read the relevant module docstring.** Each one cites the specific v1
   behaviour it replaces and why. If a change seems to simplify the code,
   check there first — the complexity is usually load-bearing.
3. If a change would violate an invariant, **the change is wrong, not the
   invariant.** Raise it rather than weakening the guarding test.

## After changing any code

1. Run `pytest` and `ruff check .`. Both must pass.
2. Update `CHANGELOG.md` under `## [Unreleased]`.
3. Append to the `DEVLOG.md` session log: what changed, what was rejected
   and why. If a new trap was hit, add it to "Traps already hit" with the
   mechanism, not just the symptom.
4. If a new invariant emerged, add it to the table **with a named test that
   guards it**. An invariant without a test is a comment.

## What this application must never do

This is pharmacogenomics software. A wrong answer here is not a cosmetic
bug — it is advice about someone's medication.

- Never derive a clinical verdict from a phenotype name. Classify CPIC's own
  recommendation text for the exact genotype. (See invariant I1.)
- Never let a reassuring label sit above text that says to avoid a drug.
  (I2.)
- Never default unknown, absent or unmatched guidance to anything
  reassuring. "No recommendation" is not "safe". (I3.)
- Never present a result as resolved when a required gene failed to call.
  (I5 — this is the one that was reintroduced.)
- Never resolve contradictory table rows by picking one. Report the
  ambiguity. (I6.)
- Never use the words "Take it" or "Leave it". (I15.)

## Environment facts that bite

- `pandas` must stay `<3.0`. PyPGx 0.27.0 installs against 3.x and fails
  mid-run; import-time checks do not catch it.
- Java (Beagle) and htslib (`bgzip`, `tabix`) are required at runtime.
- One gunicorn worker with threads. The job store is per-process.
- Verify changes to the pipeline **end to end** with
  `data/example/example.vcf.gz`, not with unit tests alone. Three of the
  five traps in `DEVLOG.md` were invisible to unit tests.
- This checkout sits on a bridge that cannot delete files: `git clone`
  fails on stale `.lock` files, so copy trees with `tar` and use
  `git init`. Put unwanted files in `_to_delete/` for the user to remove.

## Repository layout

`pharmcare-dev` is the working copy, published as `piyus22/Pharm-care-new`.
That repository is public: keep private notes, names and server addresses out
of it. `pharmcare-v2` is an earlier copy; do not change it. The original
forked `Pharm-Care` is historical and must stay untouched.
