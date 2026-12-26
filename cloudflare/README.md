# PharmCare on Cloudflare, for free

There is no server. Cloudflare hands out files, and the analysis runs in the
visitor's browser, so a DNA file never leaves their device.

```bash
python cloudflare/build.py --zip     # dist/pharmcare-site and .zip, about 86 MB
```

## Putting it online from GitHub

1. Sign in at https://dash.cloudflare.com with the account the site should
   live in. A free one is enough, and no card is needed.
2. Open **Workers & Pages**, then **Create application**, and connect this
   repository. Name the project `pharm-care`, as in `wrangler.jsonc`.
3. Leave the build command empty and the deploy command as
   `npx wrangler deploy`. `wrangler.jsonc` does the rest: it runs
   `cloudflare/build.sh`, which gets the reference data and builds the site.

It takes about three minutes. Every push to `main` puts the new version online.

## Or by drag and drop

1. Run `python cloudflare/build.py --zip`.
2. In **Workers & Pages**, choose **Create application**, **Get started**,
   **Drag and drop your files**. This makes a Pages project, whose address does
   not show the account's name.
3. Name it, drop in `dist/pharmcare-site.zip`, then **Deploy site**.

To update, build again and choose **Create a new deployment** in the project.

## How it works

| File | Does |
|---|---|
| `build.sh` | What Cloudflare runs: installs, gets the reference data, builds |
| `build.py` | Writes the app's pages as files and packs the engine |
| `engine/engine.js` | Runs on the page; starts the two workers |
| `engine/check.js` | Reads the file in pieces, keeps the lines near the 16 genes, runs Python |
| `engine/browser.py` | Runs `app.pgx` unchanged; replaces bgzip, tabix and Java calls |
| `engine/beagle.js` | Runs Beagle (Java) through CheerpJ, for unphased files only |
| `beagle-patch/` | One-class change that works around a CheerpJ file bug |

Python is Pyodide 0.29.3, which has the same Python (3.13) and pandas (2.3) as
the server. Newer Pyodide has pandas 3, which PyPGx does not work with.

Beagle must run on Java 8 in CheerpJ. On 17 and 21 it sometimes never ends. On 8
it still hangs about 1 time in 20 while closing its files, so `engine.js` starts
it again.

After changing `AppendStream.java`, compile it again:

```bash
javac --release 8 -d cloudflare/beagle-patch cloudflare/beagle-patch/pharmcare/AppendStream.java
mv cloudflare/beagle-patch/pharmcare/AppendStream.class cloudflare/beagle-patch/
```

## Limits

- The first check downloads about 45 MB, then the browser keeps it.
- Unphased files take about 5 seconds more per gene, DPYD about 30.
- T2T-CHM13 and hg18 files are refused, with advice to convert them first.
- CheerpJ's free license covers individuals and non-commercial open source. It
  asks for the "Built with CheerpJ" credit (on the About page) and for loading
  from its own address. A company would need a paid license.
