// The page's side of a check that runs on the visitor's own device.
// Starts the two workers and passes messages between them.
(() => {
  'use strict';

  const BASE = new URL('.', document.currentScript.src).href;
  const SLOW = 5 * 60 * 1000; // Beagle takes seconds; past this it is stuck
  const CLOSING = 8 * 1000; // the least it gets to close its files
  const TRIES = 3;
  const QUIET = 20 * 1000; // a step longer than this says it is still working

  let reader = null;
  const getReader = () => (reader ??= new Worker(`${BASE}check.js`));

  let java = null;
  // CheerpJ keeps the files Java writes in the browser's own storage. They
  // hold part of the visitor's DNA, so they go as soon as the check ends.
  const stopJava = async () => {
    if (!java) return;
    java.terminate();
    java = null;
    await wipe();
  };
  const wipe = async () => {
    const all = indexedDB.databases ? await indexedDB.databases() : [{ name: 'cjFS_/files/' }];
    await Promise.all(
      all
        .filter(({ name }) => name && name.startsWith('cjFS_'))
        .map(
          ({ name }) =>
            new Promise((done) => {
              const r = indexedDB.deleteDatabase(name);
              r.onsuccess = r.onerror = r.onblocked = done;
            }),
        ),
    );
  };

  const once = (ask) =>
    new Promise((done) => {
      java ??= new Worker(`${BASE}beagle.js`);
      const began = performance.now();
      const give = (answer) => {
        clearTimeout(late);
        done(answer);
      };
      let late = setTimeout(give, SLOW, null);
      java.onmessage = ({ data }) => {
        if (!data.closing) return give(data);
        // Java sometimes hangs while it closes its files (about 1 gene in 20).
        // That part takes a fraction of the whole, so more than the whole again
        // is a hang, on a slow device too.
        clearTimeout(late);
        late = setTimeout(give, Math.max(CLOSING, performance.now() - began), null);
      };
      java.onerror = () => give(null);
      java.postMessage(ask, [ask.study.buffer, ask.panel.buffer]);
    });
  // Java never gives memory back, and sixteen genes in one worker took 3.8 GB.
  // So each gene gets a fresh one. It starts while Python reads the gene.
  const beagle = async (ask) => {
    let answer = null;
    for (let left = TRIES; left && !answer; left--) {
      answer = await once({ ...ask, study: ask.study.slice(), panel: ask.panel.slice() });
      await stopJava();
    }
    java = new Worker(`${BASE}beagle.js`);
    return answer || { ok: false, file: new Uint8Array(0), log: 'java did not finish' };
  };

  /** Resolves to the results page as HTML. */
  const check = (ask, step) => {
    let quiet;
    const tell = (words) => {
      clearTimeout(quiet);
      step(words);
      quiet = setTimeout(step, QUIET, `${words}. Still working`);
    };
    return run(ask, tell).finally(() => clearTimeout(quiet));
  };
  const run = (ask, tell) =>
    new Promise((done, fail) => {
      const worker = getReader();
      worker.onmessage = async ({ data }) => {
        if (data.step) return tell(data.step);
        if (data.beagle) {
          const answer = await beagle(data.beagle);
          if (!answer.offline) return worker.postMessage({ answer });
          // The reader is left waiting for an answer, so it starts afresh.
          worker.terminate();
          reader = null;
          data.error = 'Part of the tool could not be downloaded. Try again.';
        }
        await stopJava();
        if (data.page) done(data.page);
        else fail(new Error(data.error));
      };
      worker.onerror = async () => {
        worker.terminate();
        reader = null;
        await stopJava();
        fail(new Error('This browser could not run the check. Try a newer one.'));
      };
      worker.postMessage({ check: ask });
    });

  // A tab closed in the middle of a check leaves its files behind.
  wipe();

  window.PCCheck = { check, warm: () => getReader().postMessage({ warm: true }) };
})();
