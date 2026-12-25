// Reads a DNA file on the visitor's own device.
//
// The page hands over a File, never its contents. This worker keeps only the
// lines around the 16 genes, then runs PharmCare's Python on them. Its own
// Content-Security-Policy lets it talk to this site and nowhere else.
/* global loadPyodide, importScripts */
'use strict';

const BASE = new URL('.', location.href).href;
importScripts(`${BASE}pyodide/pyodide.js`);

const PACKAGES = ['pandas', 'scikit-learn', 'pysam', 'biopython', 'jinja2'];
// The app itself keeps 200,000 bases either side of a gene. A little more here
// means this filter can never be the one that decides.
const MARGIN = 250000;
// Far above any real file. A small packed file can unpack without end.
const MAX_LINE = 8 * 1024 * 1024;
const MAX_KEPT = 400 * 1024 * 1024;

const say = (step) => postMessage({ step });
const get = async (path) => {
  const r = await fetch(BASE + path);
  if (!r.ok) throw new Error('Part of the tool could not be downloaded. Try again.');
  return new Uint8Array(await r.arrayBuffer());
};

let regions;
const setUp = async () => {
  const [py, app] = await Promise.all([
    loadPyodide({ indexURL: `${BASE}pyodide/`, stdout: () => {}, stderr: () => {} }).then(
      async (made) => {
        await made.loadPackage(PACKAGES, { messageCallback: () => {} });
        return made;
      },
    ),
    get('pharmcare.zip'),
  ]);
  py.unpackArchive(app, 'zip', { extractDir: '/pharmcare' });
  py.runPython('import sys; sys.path.insert(0, "/pharmcare"); import browser');
  const tool = py.pyimport('browser');
  regions = JSON.parse(tool.regions());
  return { py, tool };
};
let ready = null;
const start = () =>
  (ready ??= setUp().catch((e) => {
    ready = null; // a lost connection must not break every later try
    throw e;
  }));

// chr1, 1, CHR1 and NC_000001.11 are all "1". The same rule as the app's
// canonical_chrom, for the numbered chromosomes the genes are on.
const plain = (name) => {
  const low = name.trim().toLowerCase();
  const refseq = /^nc_0000(\d\d)\.\d+$/.exec(low);
  return refseq ? String(+refseq[1]) : low.replace(/^chr/, '');
};

/** Every header line, and the lines near a gene, from a file of any size. */
const near = (py, file) => {
  const { FS } = py;
  const mount = '/file';
  FS.mkdirTree(mount);
  FS.mount(FS.filesystems.WORKERFS, { blobs: [{ name: 'dna', data: file }] }, mount);
  const text = new TextDecoder('latin1');
  const kept = [];
  let wanted = null; // the spans on the chromosome being read
  let name = null;
  let first = true;
  const known = new Map();

  const keep = (b, from, to) => {
    if (b[from] === 35 /* # */) return true;
    let tab = from;
    while (tab < to && b[tab] !== 9) tab++;
    // Most lines share the chromosome of the line before.
    let same = name !== null && name.length === tab - from;
    for (let i = 0; same && i < name.length; i++) same = name[i] === b[from + i];
    if (!same) {
      name = b.slice(from, tab);
      const key = text.decode(name);
      if (!known.has(key)) known.set(key, regions[plain(key)] || null);
      wanted = known.get(key);
    }
    // One line always goes through, so that "no gene covered" and "no variants
    // at all" stay two different answers.
    if (first) {
      first = false;
      return true;
    }
    if (!wanted) return false;
    let pos = 0;
    for (let i = tab + 1; i < to && b[i] >= 48 && b[i] <= 57; i++) pos = pos * 10 + b[i] - 48;
    return wanted.some(([a, z]) => pos >= a - MARGIN && pos <= z + MARGIN);
  };

  let rest = new Uint8Array(0);
  let size = 0;
  const take = (line) => {
    size += line.length;
    kept.push(line);
  };
  const scan = (chunk, last) => {
    let b = chunk;
    if (rest.length) {
      b = new Uint8Array(rest.length + chunk.length);
      b.set(rest);
      b.set(chunk, rest.length);
    }
    let from = 0;
    for (let to; (to = b.indexOf(10, from)) !== -1; from = to + 1)
      if (keep(b, from, to)) take(b.slice(from, to + 1));
    rest = b.slice(from);
    if (rest.length > MAX_LINE || size > MAX_KEPT)
      throw new Error('That file unpacks to far more than a VCF should, so it was not read.');
    if (last && rest.length && keep(rest, 0, rest.length)) take(rest);
  };

  // Python's own gzip reader: it handles bgzip's many small parts, and it
  // checks every part, so a damaged or cut-off file is an error here too.
  const reader = py.runPython(`
import gzip
def _open(path):
    raw = open(path, "rb")
    packed = raw.read(2) == b"\\x1f\\x8b"
    raw.seek(0)
    unpacked = gzip.GzipFile(fileobj=raw) if packed else raw
    def read():
        return unpacked.read(4 << 20)
    def close():
        unpacked.close()
        raw.close()
    return read, raw.tell, close
_open("${mount}/dna")
`);
  const [read, tell, close] = reader.toJs({ depth: 1 });
  try {
    for (let shown = -1; ;) {
      const piece = read();
      const view = piece.getBuffer('u8');
      const size = view.data.length;
      if (size) scan(view.data, false);
      view.release();
      piece.destroy();
      if (!size) break;
      const done = Math.floor((tell() / file.size) * 100);
      if (done !== shown && file.size > 5e6) say(`Reading your file, ${(shown = done)}%`);
    }
    scan(new Uint8Array(0), true);
  } catch (e) {
    if (/EOFError|BadGzipFile|zlib\.error|OSError/.test(e.message))
      throw new Error('That file is damaged or incomplete. Download it again and retry.');
    throw e;
  } finally {
    close();
    [read, tell, close, reader].forEach((p) => p.destroy());
    FS.unmount(mount);
  }
  return new Blob(kept);
};

let replies = null; // Beagle's answer, on its way back from the page
const beagle = (ask) =>
  new Promise((done) => {
    replies = done;
    postMessage({ beagle: ask }, [ask.study.buffer]);
  });

const check = async ({ file, example, drugs, build }) => {
  say('Getting the tool ready');
  const { py, tool } = await start();
  const { FS } = py;
  const list = JSON.stringify(drugs);
  try {
    tool.forget();
    let dna = file;
    if (example) {
      const r = await fetch(example);
      if (!r.ok) throw new Error('The example could not be downloaded. Try again.');
      dna = await r.blob();
    }
    say('Reading your file');
    const small = await near(py, dna).arrayBuffer();
    FS.writeFile('/work/upload.vcf', new Uint8Array(small));

    say('Identifying the genome build');
    const plan = JSON.parse(tool.panels(list));
    if (plan.error) throw new Error(plan.error);
    await Promise.all(
      plan.panels.map(async (name) => {
        const path = `/bundle/1kgp/${name}`;
        if (FS.analyzePath(path).exists) return;
        const bytes = await get(`panels/${name}`);
        FS.mkdirTree(path.slice(0, path.lastIndexOf('/')));
        FS.writeFile(path, bytes);
      }),
    );

    // Each pass goes over the same steps again; the visitor hears of each once.
    const told = new Set();
    const tell = (step) => {
      if (!told.has(step)) say(step);
      told.add(step);
    };
    for (;;) {
      const out = JSON.parse(tool.check(list, build, tell));
      if (out.error) throw new Error(out.error);
      if (out.page) return out.page;
      const { key, panel, options } = out.beagle;
      const study = tool.study();
      const answer = await beagle({
        study: study.toJs(),
        panel: FS.readFile(panel),
        options,
      });
      study.destroy();
      tool.answer(key, answer.ok, answer.file, answer.log);
    }
  } finally {
    tool.forget(); // nothing from the file outlives the check
  }
};

onmessage = async ({ data }) => {
  if (data.answer) return replies(data.answer);
  if (data.warm) return start().catch(() => {});
  try {
    postMessage({ page: await check(data.check) });
  } catch (e) {
    // Python's errors arrive as whole tracebacks, which help nobody here.
    const known = e.name !== 'PythonError' && !(e instanceof RangeError);
    if (!known) console.error(e);
    postMessage({ error: known ? e.message : 'The check did not finish. Try again.' });
  }
};
