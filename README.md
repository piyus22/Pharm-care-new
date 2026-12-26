# PharmCare

**A free tool that reads your DNA file and shows how your genes may affect your medicines.**

### [Open PharmCare](https://pharm-care.piyus23-pm.workers.dev/)

![The PharmCare home page: a silver pack of pills beside the name](docs/screenshot-home.png)

Your genes can change how a medicine works for you. Give PharmCare a VCF file
from a DNA sequencing test and choose up to 24 medicines. It reads the genes
that matter and shows what the published
[CPIC guideline](https://cpicpgx.org/guidelines/) says for each one, in CPIC's
own words, with a link to the source.

- **59 medicines, 16 genes.** Search by medicine or brand name.
- **The conclusion comes first**, such as "Consider starting 25% lower". The
  amount is always CPIC's.
- **96.8% agreement** with published gene results, 602 of 622
  ([how it was tested](#accuracy)).
- **Your DNA stays with you.** The free hosted version runs inside your
  browser and never uploads the file.
- **No file? Try an example.** Four public samples run in one click.

> **For research and education only.** PharmCare is not a medical device and
> has not been clinically validated. Never start, stop or change a medicine
> because of it. Ask your doctor or pharmacist.

| Choose your medicines | Read the results |
|---|---|
| ![The tool page, with six medicines chosen and their pills in the pack](docs/screenshot-tool.png) | ![The results page, with "Avoid the usual dose" for clopidogrel at the top](docs/screenshot-result.png) |

## Accuracy

PharmCare's gene reading, done by PyPGx, was compared with published results for
143 people. It agreed in **602 of 622 cases, 96.8%** (95% confidence interval
about 95% to 98%).

<p align="center"><img src="docs/how-it-was-tested.png" width="640" alt="Flow chart. 143 people lead to published results and to DNA files read by PharmCare. One table turns both into a type. Of 707 results, 85 are left out and 622 compared: 602 match and 20 differ, an agreement of 96.8%."></p>

**Why 143 people?** The [1000 Genomes Project](https://pmc.ncbi.nlm.nih.gov/articles/PMC9439720/)
has published the genomes of 3,202 volunteers. Of those, 168 are also in the
results table of the CDC's [GeT-RM program](https://pubmed.ncbi.nlm.nih.gov/40122159/),
and 143 have a result for a gene PharmCare reads. All 143 were used.

| Gene | Agreed | |
|---|---|---|
| CYP2C9 | 100 of 100 | 100% |
| CYP2C19 | 99 of 99 | 100% |
| CYP3A5 | 88 of 88 | 100% |
| TPMT | 88 of 88 | 100% |
| UGT1A1 | 15 of 15 | 100% |
| NUDT15 | 6 of 6 | 100% |
| CYP2B6 | 72 of 73 | 98.6% |
| SLCO1B1 | 53 of 57 | 93.0% |
| CYP2D6 | 81 of 96 | 84.4% |

- CYP2D6 is lowest mainly because a VCF does not show extra or missing copies.
- The other seven genes have no results in that table for these people.
- This tests how genes are read, not whether the advice helps patients. It is
  our own test, not a peer-reviewed study.

## Run it on your computer

```bash
git clone https://github.com/piyus22/Pharm-care-new.git
cd Pharm-care-new
./scripts/run_local.sh
```

Then open http://localhost:8080. The script checks what is missing, installs
the Python packages, downloads the reference data and runs the tests. You need
Python 3.11 or newer, Java and htslib. On a Mac:

```bash
brew install python@3.13 htslib && brew install --cask temurin
```

With Docker, nothing else is needed: `docker compose up --build`

## Put it online for free

Connect this repository to a Cloudflare project named `pharm-care`. Leave the
build command empty and the deploy command as `npx wrangler deploy`. Every push
then updates the site.

There is no server: the same analysis runs in the visitor's browser, and the
tests check that its result pages match the server's. Steps, limits and a drag
and drop version are in [cloudflare/README.md](cloudflare/README.md).

To run it on a server instead, see
[deploy/cloudrun/README.md](deploy/cloudrun/README.md).

## How it works

1. **Find the genome build.** GRCh37 (hg19) and GRCh38 (hg38) are told apart by
   the variants themselves, so a wrong header does not matter. A file that
   cannot be identified is refused.
2. **Read the genes.** [PyPGx](https://pypgx.readthedocs.io/) works out the
   gene versions. Beagle runs first if the file is unphased.
3. **Look up the guideline.** 17 of the 59 medicines depend on two genes, and
   both must be read before a result counts as settled.
4. **Show CPIC's sentence.** The label comes from that sentence, never from a
   guess about the gene. For 27 of the 216 sentences there is also a
   plain-language version, written by AI in advance and marked as such.

## Privacy

| | Hosted version | On a server or your computer |
|---|---|---|
| Your file | Never leaves your device | Deleted when the check ends |
| Results | Gone when you close the page | Kept in memory for 30 minutes |
| Tracking | None | None |

The hosted version downloads its Java engine from CheerpJ's own address, and
only for unphased files. Nothing from your file is sent.

## What it can miss

- **Extra or missing copies of a gene.** A VCF cannot show them. Results that
  depend on CYP2D6 or CYP2B6, 17 of the 59 medicines, are marked Provisional.
- **Most consumer DNA tests.** Files such as 23andMe exports usually have too
  few positions.
- **Everything else about you.** It does not know your dose, your other
  medicines or your health.

## Settings

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | random each start | Set it in production |
| `APP_ENV` | `production` | |
| `MAX_UPLOAD_MB` | `1024` | Your host may allow less |
| `MAX_CONCURRENT_JOBS` | `2` | About 1 GB of memory each |
| `JOB_TTL_SECONDS` | `1800` | How long a result can be opened |
| `PYPGX_BUNDLE` | `~/pypgx-bundle` | Reference data |
| `WORK_ROOT` | `/tmp/pharmcare-jobs` | Scratch space |

Run one gunicorn worker with several threads, because jobs are kept in the
worker's memory. To make a whole-genome file smaller first:
`python tools/slice_vcf.py genome.vcf.gz -o small.vcf.gz --assembly GRCh38`

## Tests

```bash
pip install -r requirements-dev.txt
pytest                 # the analysis and the server
ruff check .

pip install -r requirements-browser.txt && playwright install chromium
pytest -m browser      # the whole app in a real browser
```

Tests that read real genes need the reference data
(`scripts/fetch_bundle.sh`) and skip without it. GitHub runs them on every push.

## In this repository

| Folder | Holds |
|---|---|
| `app/` | The website and the analysis |
| `cloudflare/` | Builds the version that runs in the browser |
| `data/` | CPIC tables, medicine names and the example files |
| `deploy/` | Cloud Run script and notes on other hosts |
| `tests/` | Everything above, checked |

Read [DEVLOG.md](DEVLOG.md) before changing code. It lists the rules that must
not be broken and why. [CHANGELOG.md](CHANGELOG.md) lists what changed, and
[docs/why-a-rewrite.md](docs/why-a-rewrite.md) compares this version with the
first one.

## Credits

Gene reading by [PyPGx](https://pypgx.readthedocs.io/) (Steven Lee). Guideline
text from [CPIC](https://cpicpgx.org/), as shipped with PyPGx. Phasing by
Beagle. Example files from the 1000 Genomes Project, one
test file from Genome in a Bottle. The hosted version is built with [CheerpJ](https://cheerpj.com) and [Pyodide](https://pyodide.org).

PharmCare began as a group project,
[docmab23/PharmCare](https://github.com/docmab23/PharmCare). This version is a
full rewrite.

[MIT License](LICENSE)
