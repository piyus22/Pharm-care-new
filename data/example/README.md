# Test VCFs

Four files for exercising the application without anyone uploading a real
genome. Every one is built from **public 1000 Genomes Project samples**, taken
from the reference panels distributed with `pypgx-bundle`, so they contain no
private data and are safe to commit.

Each covers **all 16 pharmacogenes** the drug list needs, so any of the 59
medicines can be selected. (The older two-gene example only worked for
CYP2C19 and CYP2D6 drugs.)

Build: **GRCh38**, except `example-grch37.vcf.gz`, which is the same sample
(HG00096) on GRCh37 with `1`-style contig names. The server detects the build
from the variants, so no configuration is needed. Every file is also
served at `/examples/<name>`, and four of them run in
one click under Example on the tool page.

## Which file to use

| File | Sample | What it demonstrates | Run time |
|---|---|---|---|
| `example.vcf.gz` | HG00096 | The default. A moderate, realistic spread. | ~1 s |
| `example-poor-metaboliser.vcf.gz` | HG02215 | Several poor-metaboliser genotypes, so more medicines come back actionable. | ~1 s |
| `example-dpyd.vcf.gz` | NA19921 | Carries DPYD `c.1905+1G>A` (\*2A), the variant behind severe fluoropyrimidine toxicity. | ~1 s |
| `example-unphased.vcf.gz` | HG00096 | Same data as the default with phasing removed, so Beagle actually runs. | ~10 s |

The first three are **phased**, so PyPGx skips statistical phasing entirely
and each analysis finishes in about a second. Good for quick checks, but they
never exercise the phasing step. `example-unphased.vcf.gz` exists for that —
Beagle does run on it, taking it to roughly ten seconds.

Ten seconds is still far quicker than real data. These files carry only the
sites where this sample is non-reference across 16 gene regions, a few
thousand rows; a VCF sliced from an actual whole-genome callset carries many
more, and phasing it takes minutes rather than seconds. Measured on earlier,
denser fixtures: 45–205 s for one gene, around 250 s for a two-gene drug.
Treat the timings in this table as a floor, not as typical.

## Verified results

Produced by running these files through the application, not predicted.

### `example.vcf.gz` — HG00096

| Drug | Genotype | Result |
|---|---|---|
| clopidogrel | CYP2C19 \*1/\*2 (Intermediate) | **Avoid** — "Avoid standard dose (75 mg) clopidogrel if possible. Use prasugrel or ticagrelor…" |
| amitriptyline | CYP2C19 \*1/\*2 + CYP2D6 \*1/\*4 | **Adjust dose or monitor** — 25% reduction, with therapeutic drug monitoring |
| codeine | CYP2D6 \*1/\*4 (Intermediate) | **Standard dosing** — label-recommended dosing |

### `example-poor-metaboliser.vcf.gz` — HG02215

| Drug | Genotype | Result |
|---|---|---|
| codeine | CYP2D6 \*4/\*4 (Poor) | **Avoid** — "…possibility of diminished analgesia" |
| celecoxib | CYP2C9 \*2/\*3 (Poor) | **Adjust dose or monitor** — start at 25–50% of the lowest recommended dose |
| atorvastatin | SLCO1B1 \*1/\*20 | **Standard dosing** |

### `example.vcf.gz` — two-gene coverage

| Drug | Genotype | Result |
|---|---|---|
| azathioprine | NUDT15 \*1/\*1 + TPMT \*1/\*1 | **Standard dosing** — normal starting dose |

Worth running because azathioprine is keyed on a gene *pair*; v1 resolved it
on NUDT15 alone and could return normal-dose advice to a TPMT-deficient
patient.

### `example-dpyd.vcf.gz` — NA19921

| Drug | Genotype | Result |
|---|---|---|
| fluorouracil | DPYD Reference/c.1905+1G>A (\*2A) | **Adjust dose or monitor** — "Reduce starting dose by 50%…" |
| capecitabine | DPYD Reference/c.1905+1G>A (\*2A) | **Adjust dose or monitor** — same 50% reduction |
| codeine | CYP2D6 \*4/\*4 (Poor) | **Avoid** |

## Worth trying as well

- **The same drug on phased and unphased input** — amitriptyline on
  `example.vcf.gz` and on `example-unphased.vcf.gz` returns the identical
  diplotype (CYP2C19 \*1/\*2, CYP2D6 \*1/\*4). A useful check that the
  phasing step is not changing the answer.
- **A medicine with no finding** — most will return *Standard dosing* or
  *No recommendation*. "No recommendation" is not a statement that the drug
  is safe, and the page says so.
- **A different genome build** — submit `example-grch37.vcf.gz` with
  clopidogrel. It is detected as GRCh37 and returns the same answer as
  `example.vcf.gz`: CYP2C19 \*1/\*2, Avoid.

## How these were made

One sample's genotypes were extracted across all 16 gene regions from
`pypgx-bundle`'s 1KGP reference panels, merged, coordinate-sorted, bgzipped
and indexed. Homozygous-reference sites are omitted, which is standard VCF
practice — an absent site is reference by definition.
