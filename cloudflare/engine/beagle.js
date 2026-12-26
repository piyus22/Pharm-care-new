// Runs Beagle, the Java program that works out which variants sit on the same
// copy of a chromosome. Only files that do not already say so need it.
//
// CheerpJ provides Java. Its free license asks that it is loaded from its own
// address, so this worker, and only this one, may load code from there. One
// worker phases one gene (see engine.js).
/* global importScripts, cheerpjInit, cheerpjRunJar, cheerpOSAddStringFile, cjFileBlob */
'use strict';

const BASE = new URL('.', location.href).href;
const lines = [];
for (const kind of ['log', 'info', 'warn', 'error'])
  console[kind] = (...said) => {
    lines.push(said.join(' '));
    // All that is left now is to write the answer and close the files.
    if (/Phasing iteration 12\b/.test(lines.at(-1))) postMessage({ closing: true });
  };

const setUp = async () => {
  importScripts('https://cjrtnc.leaningtech.com/5.0/loader.js');
  const jar = await fetch(`${BASE}beagle.jar`);
  if (!jar.ok) throw new Error('beagle.jar');
  await cheerpjInit({ version: 8, status: 'none' });
  cheerpOSAddStringFile('/str/beagle.jar', new Uint8Array(await jar.arrayBuffer()));
};
const ready = setUp();
ready.catch(() => {}); // reported when a gene arrives

onmessage = async ({ data: { study, panel, options } }) => {
  try {
    await ready;
  } catch {
    return postMessage({ offline: true });
  }
  lines.length = 0;
  cheerpOSAddStringFile('/str/study.vcf', study);
  cheerpOSAddStringFile('/str/panel.vcf.gz', panel);
  const code = await cheerpjRunJar(
    '/str/beagle.jar',
    'gt=/str/study.vcf',
    'ref=/str/panel.vcf.gz',
    'out=/files/phased',
    'nthreads=1', // the answer is the same with any number
    ...options,
  );
  const blob = code === 0 ? await cjFileBlob('/files/phased.vcf.gz') : null;
  const file = new Uint8Array(blob ? await blob.arrayBuffer() : 0);
  postMessage({ ok: file.length > 0, file, log: lines.join('\n') }, [file.buffer]);
};
