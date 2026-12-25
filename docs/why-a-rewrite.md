# Why v1 was rewritten

Three defects in v1 were serious enough that fixing them in place would have
meant rewriting most of the code anyway.

## 1. The clinical verdict was inverted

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

## 2. 17 of 59 drugs need two genes; v1 used one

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

## 3. Concurrency, security and cleanup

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
