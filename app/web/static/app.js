// PharmCare's pages. Served from this origin under a strict
// Content-Security-Policy: no inline script or style anywhere.
//
// Every page also works without this file: links are links, and the form posts
// itself. This adds the moving picture, checks a form before it is sent, and
// swaps pages without a reload so the picture carries on between them.
(() => {
  'use strict';

  const { three, pack, lenis, engine, results } = document.currentScript.dataset;
  const $ = (id) => document.getElementById(id);
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const body = document.body;
  const MODE = { home: 'pack', about: 'loose', analyse: 'tray' };

  // -- the picture --------------------------------------------------------

  let art = null;
  let loading = false;
  let page = null; // what the page in view wants from the picture

  const paint = (hop) => {
    if (!art) return;
    const view = page && page.view ? page.view() : {};
    art.set({ mode: MODE[body.dataset.page] || 'away', up: -1, peek: -1, slots: [], hop, ...view });
  };

  const load = (src) =>
    new Promise((done, fail) => {
      const s = document.createElement('script');
      s.src = src;
      s.onload = done;
      s.onerror = fail;
      document.head.append(s);
    });

  // Fetched only for pages that show it, and never waited for.
  const wantPicture = async () => {
    if (art || loading || !MODE[body.dataset.page]) return paint(false);
    loading = true;
    try {
      await load(three);
      await load(pack);
      art = window.PCPack($('pack'), {
        pick: (i) => page && page.pick && page.pick(i),
        over: (i) => page && page.over && page.over(i),
        box: () => {
          const el = document.querySelector('[data-box]');
          const r = el && el.getBoundingClientRect();
          return r && r.width ? { el, x: r.left, y: r.top, w: r.width, h: r.height } : null;
        },
      });
      addEventListener('scroll', () => art.wake(), { passive: true });
      paint(false);
    } catch (e) {
      // No WebGL, or a blocked download. Every page is complete without it.
      console.warn('The picture is off.', e);
      body.classList.add('no-picture');
    }
  };

  // -- home ---------------------------------------------------------------

  const home = () => {
    const uses = [...$('uses').children].map((li) => ({
      name: li.dataset.name,
      use: li.textContent,
    }));
    let bag = [];
    let up = -1;
    let peek = -1;
    let last = null;

    // Any medicine can come from any pill, and all of them show before one repeats.
    const draw = () => {
      if (!bag.length) {
        bag = uses.filter((m) => m !== last);
        for (let k = bag.length - 1; k > 0; k--) {
          const j = Math.floor(Math.random() * (k + 1));
          [bag[k], bag[j]] = [bag[j], bag[k]];
        }
      }
      return (last = bag.pop());
    };
    const line = (tag, text, cls) => {
      const el = document.createElement(tag);
      el.textContent = text;
      if (cls) el.className = cls;
      return el;
    };
    const pick = (i) => {
      const m = draw();
      up = i;
      const box = line('div', '', 'fall');
      box.append(line('h2', m.name), line('p', m.use));
      $('tell').replaceChildren(box);
      paint(true);
    };
    const look = (i) => {
      peek = i;
      paint(false);
    };
    $('pills').addEventListener(
      'click',
      (e) => e.target.dataset.pill && pick(+e.target.dataset.pill),
    );
    $('pills').addEventListener('focusin', (e) => look(+e.target.dataset.pill));
    $('pills').addEventListener('focusout', () => look(-1));
    return { pick, view: () => ({ up, peek }) };
  };

  // -- tool ---------------------------------------------------------------

  // Keep both ends of a long file name: the end is the part that tells files apart.
  const cut = (n) => (n.length > 32 ? n.slice(0, 14) + '…' + n.slice(-16) : n);
  const size = (b) =>
    b < 1048576 ? Math.max(1, Math.round(b / 1024)) + ' KB' : (b / 1048576).toFixed(1) + ' MB';

  const tool = () => {
    const form = $('tool');
    const file = $('file');
    const find = $('find');
    const agree = $('agree');
    const go = $('go');
    const build = $('build');
    const maxMb = +form.dataset.maxMb;
    const most = +form.dataset.maxMedicines;
    const chips = [...$('meds').children].map((el) => ({
      el,
      box: el.querySelector('input'),
      names: el.dataset.find.split('|'),
    }));
    const el = Object.fromEntries(
      [
        'drop',
        'has',
        'file-name',
        'file-size',
        'file-line',
        'build-line',
        'med-line',
        'go-line',
        'clear',
        'all',
        'count',
        'tray',
        'find-box',
        'strips',
      ].map((id) => [id, $(id)]),
    );
    const EACH = 12; // pockets in one strip
    let slots = Array(most).fill(null); // which medicine sits in which pocket
    let strip = 0; // the strip in view
    let order = chips.filter((c) => c.box.checked).map((c) => c.box.value);
    let undo = null;
    let hot = -1;
    let busy = false;
    let ready = null; // a result that arrived while another page was open

    form.noValidate = true; // the messages below say more than the browser's own

    const say = (id, text, bad) => {
      el[id].textContent = text;
      el[id].classList.toggle('bad', !!bad);
    };
    const person = () => form.querySelector('[name=example]:checked');
    const ownFile = () => form.elements.source.value === 'file';
    const show = (node) => {
      node.focus({ preventScroll: true });
      node.scrollIntoView({ block: 'center', behavior: calm() ? 'auto' : 'smooth' });
    };

    // DNA file
    const fileError = (text) => {
      el.drop.classList.toggle('bad', !!text);
      say(
        'file-line',
        text || (ownFile() ? '' : `${person().dataset.about} From the 1000 Genomes Project.`),
        text,
      );
    };
    const wrongFile = (f) => {
      if (!/\.vcf(\.gz)?$/i.test(f.name))
        return 'That is not a VCF. Choose a .vcf or .vcf.gz file.';
      if (f.size > maxMb * 1048576)
        return `That file is ${Math.ceil(f.size / 1048576)} MB. The limit is ${form.dataset.maxSize}.`;
      return f.size ? '' : 'That file is empty. Choose another one.';
    };
    const syncFile = () => {
      let f = file.files[0];
      const wrong = f ? wrongFile(f) : '';
      if (wrong) {
        file.value = '';
        f = null;
      }
      el.drop.hidden = !!f;
      el.has.hidden = !f;
      el['file-name'].textContent = f ? cut(f.name) : '';
      el['file-size'].textContent = f ? size(f.size) : '';
      fileError(ownFile() ? wrong : '');
    };
    const syncBuild = () => {
      const chosen = build.selectedOptions[0];
      const real = [...build.options].find((o) => o.value === person().dataset.build);
      say(
        'build-line',
        ownFile() || !real
          ? 'Your file has the final say.'
          : !chosen.value || chosen === real
            ? `This example is ${real.text}.`
            : `This example is ${real.text}, so ${real.text} is used.`,
      );
    };
    file.addEventListener('change', syncFile);
    ['dragenter', 'dragover'].forEach((t) =>
      el.drop.addEventListener(t, () => el.drop.classList.add('over')),
    );
    ['dragleave', 'drop'].forEach((t) =>
      el.drop.addEventListener(t, () => el.drop.classList.remove('over')),
    );
    $('file-remove').addEventListener('click', () => {
      file.value = '';
      syncFile();
      file.focus();
    });

    // Medicines
    const names = () => order.length;
    const seat = () => {
      slots = slots.map((d) => (order.includes(d) ? d : null));
      order.forEach((d) => {
        if (slots.includes(d)) return;
        const i = slots.indexOf(null);
        slots[i] = d;
        strip = Math.floor(i / EACH); // show the pill landing
      });
      const two = slots.slice(EACH).some(Boolean);
      if (!two) strip = 0;
      el.strips.hidden = !two;
      [...el.strips.children].forEach((b, i) => b.setAttribute('aria-pressed', i === strip));
    };
    const syncMeds = (error) => {
      order = order.filter((d) => chips.some((c) => c.box.value === d && c.box.checked));
      chips.forEach(
        (c) => c.box.checked && !order.includes(c.box.value) && order.push(c.box.value),
      );
      seat();
      const n = names();
      el['find-box'].classList.toggle('bad', !!error);
      el.count.classList.toggle('bad', !!error);
      el['med-line'].textContent =
        error ||
        (undo
          ? 'All removed.'
          : n
            ? `${n} medicine${n > 1 ? 's' : ''} chosen`
            : 'None chosen yet.');
      el.clear.hidden = !undo && n < 2;
      el.clear.textContent = undo ? 'Undo' : 'Remove all';
      tray();
      paint(false);
    };
    const tray = () => {
      const d = hot >= 0 && slots[strip * EACH + hot];
      el.tray.textContent = d
        ? `Remove ${d}`
        : names()
          ? 'Press a pill to remove it'
          : 'Choose a medicine';
    };
    el.strips.addEventListener('click', (e) => {
      if (!e.target.dataset.strip) return;
      strip = +e.target.dataset.strip;
      hot = -1;
      syncMeds();
    });
    const full = `The strips hold ${most}. Remove one to add another.`;
    const choose = (chip, on) => {
      if (chip.box.checked === on) return true;
      if (on && names() >= most) {
        syncMeds(full);
        return false;
      }
      chip.box.checked = on;
      undo = null;
      syncMeds();
      return true;
    };
    $('meds').addEventListener('change', (e) => {
      const over = e.target.checked && names() >= most;
      if (over) e.target.checked = false;
      else undo = null;
      syncMeds(over ? full : '');
    });

    // "Plavix" finds clopidogrel, and "I take Plavix and Zocor" finds both.
    const matches = () => {
      const w = find.value.trim().toLowerCase();
      if (!w) return null;
      const part = chips.filter((c) => c.names.some((n) => n.includes(w)));
      if (part.length) return { part, whole: false };
      const words = ` ${w.replace(/[^a-z0-9-]+/g, ' ')} `;
      return {
        part: chips.filter((c) => c.names.some((n) => words.includes(` ${n} `))),
        whole: true,
      };
    };
    const filter = () => {
      const m = matches();
      chips.forEach((c) => {
        const hit = m && m.part.includes(c);
        c.el.hidden = !!m && !hit;
        c.el.classList.toggle('hit', !!hit);
      });
      el.all.hidden = !!m;
      if (m && !m.part.length) {
        el['med-line'].textContent = 'No match. CPIC has no guideline for it here.';
        el.clear.hidden = true;
      } else syncMeds();
    };
    find.addEventListener('input', filter);
    find.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      const m = matches();
      if (!m || !m.part.length) return;
      const fits = (m.whole ? m.part : m.part.slice(0, 1)).every((c) => choose(c, true));
      find.value = '';
      filter();
      if (!fits) syncMeds(full);
    });
    el.all.addEventListener('click', () => {
      const open = $('meds').classList.toggle('all');
      el.all.setAttribute('aria-expanded', open);
      el.all.textContent = open ? 'Show fewer' : `Show all ${chips.length}`;
    });
    el.clear.addEventListener('click', () => {
      const back = undo;
      undo = back ? null : [...order];
      chips.forEach((c) => (c.box.checked = !!back && back.includes(c.box.value)));
      syncMeds();
    });

    // The hosted copy downloads its tool on the first choice, not on arrival,
    // so it is usually ready before "Check my medicines" is pressed.
    let warmed = !engine;
    const warm = () => {
      if (warmed) return;
      warmed = true;
      load(engine).then(
        () => window.PCCheck.warm(),
        () => {}, // tried again when the check starts
      );
    };

    form.addEventListener('change', (e) => {
      warm();
      if (['source', 'example', 'build'].includes(e.target.name)) {
        if (e.target.name !== 'build') fileError('');
        syncBuild();
      }
      if (e.target === agree && agree.checked) {
        agree.classList.remove('bad');
        if (!busy) say('go-line', '');
      }
    });

    // Sending it
    const working = (on) => {
      busy = on;
      go.setAttribute('aria-disabled', on);
      go.firstElementChild.textContent = on ? 'Reading your genes' : 'Check my medicines';
    };
    // On the hosted copy there is no server to send a file to: the same
    // analysis runs here, on this device (cloudflare/engine).
    const checkHere = async (data) => {
      warmed = true;
      if (!window.PCCheck) await load(engine).catch(() => {});
      if (!window.PCCheck) throw new Error('The tool could not be downloaded. Try again.');
      return window.PCCheck.check(
        {
          file: data.get('file'),
          example: ownFile() ? '' : `/examples/${data.get('example')}`,
          drugs: data.getAll('drug'),
          build: data.get('build'),
        },
        (step) => say('go-line', step),
      );
    };
    const finish = (url, html) => {
      if (body.dataset.page === 'analyse') visit(url, true, html);
      else ready = [url, html];
    };
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const follow = async (job) => {
      for (let miss = 0; ;) {
        await wait(700);
        let s;
        try {
          const r = await fetch(job.status_url, { headers: { Accept: 'application/json' } });
          if (r.status === 404)
            throw Object.assign(new Error('This check has expired. Start it again.'), {
              final: true,
            });
          s = await r.json();
          miss = 0;
        } catch (e) {
          if (e.final || ++miss > 8)
            throw e.final ? e : new Error('The connection was lost. Try again.');
          continue;
        }
        if (s.state === 'done') return;
        if (s.state === 'error') throw new Error(s.error || 'The check did not finish. Try again.');
        say('go-line', s.step);
      }
    };
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (busy) return;
      const noFile = ownFile() && !file.files.length;
      const noMeds = !names();
      if (noFile) fileError('Choose a file, or use an example.');
      if (noMeds) syncMeds('Choose at least one medicine.');
      agree.classList.toggle('bad', !agree.checked);
      say('go-line', agree.checked ? '' : 'Check “I understand” to continue.', true);
      if (noFile) return show(file);
      if (noMeds) return show(find);
      if (!agree.checked) return show(agree);

      const data = new FormData(form);
      if (!ownFile()) data.delete('file'); // a genome that is not needed never leaves this device
      working(true);
      say('go-line', engine ? 'Getting the tool ready' : 'Sending');
      try {
        if (engine) {
          const html = await checkHere(data);
          say('go-line', '');
          finish(results, html);
          return working(false);
        }
        let r;
        try {
          r = await fetch(form.action, {
            method: 'POST',
            body: data,
            headers: { Accept: 'application/json' },
          });
        } catch {
          throw new Error('The server could not be reached. Try again.');
        }
        const job = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(job.error || 'Something went wrong on the server. Try again.');
        await follow(job);
        say('go-line', '');
        finish(job.result_url);
      } catch (err) {
        say('go-line', err.message, true);
      }
      working(false);
    });

    syncFile();
    syncBuild();
    syncMeds();
    return {
      view: () => ({ slots: slots.slice(strip * EACH, (strip + 1) * EACH).map(Boolean) }),
      pick: (i) => {
        const chip = chips.find((c) => c.box.value === slots[strip * EACH + i]);
        if (chip) choose(chip, false);
      },
      over: (i) => {
        hot = i;
        tray();
      },
      back: () => {
        const [url, html] = ready || [];
        ready = null;
        if (url) visit(url, true, html);
      },
    };
  };

  // -- scrolling -----------------------------------------------------------

  // Lenis smooths a mouse wheel. Touch, the keyboard and "reduce motion" keep
  // the browser's own scrolling. It only runs while the page is moving.
  let glide = null;
  let tick = 0;
  const run = (t) => {
    glide.raf(t);
    tick = glide.isScrolling ? requestAnimationFrame(run) : 0;
  };
  const roll = () => {
    if (tick) return;
    glide.time = 0; // the pause since the last turn is not part of this one
    tick = requestAnimationFrame(run);
  };
  const toTop = (smooth) => {
    if (!glide) return scrollTo({ top: 0, behavior: smooth && !calm() ? 'smooth' : 'auto' });
    glide.resize();
    glide.scrollTo(0, { immediate: !smooth || calm(), force: true });
    roll();
  };
  if (matchMedia('(hover: hover) and (pointer: fine)').matches && !calm())
    load(lenis).then(
      () => {
        glide = new window.Lenis({ lerp: 0.13, autoRaf: false });
        addEventListener('wheel', roll, { passive: true });
      },
      () => {}, // the browser scrolls by itself
    );

  // -- moving between pages ------------------------------------------------

  const PAGES = { home, analyse: tool };
  const start = () => {
    const make = PAGES[body.dataset.page];
    page = make ? make() : null;
    wantPicture();
  };

  let kept = null; // the tool page, so that its file and choices survive a visit elsewhere
  let turn = 0;

  const visit = async (url, push = true, html = '') => {
    const mine = ++turn;
    const to = new URL(url, location.href);
    // Already here: fetching the page again would empty a half-filled form.
    if (push && !html && to.pathname === here && to.pathname === location.pathname) {
      toTop(true);
      return;
    }
    let next;
    if (kept && to.pathname === kept.path && body.dataset.page !== 'analyse') next = kept;
    else {
      try {
        const text = html || (await (await fetch(to, { headers: { Accept: 'text/html' } })).text());
        const doc = new DOMParser().parseFromString(text, 'text/html');
        if (!doc.getElementById('view') || doc.querySelector('meta[http-equiv=refresh]'))
          throw new Error('not a page');
        next = {
          node: document.adoptNode(doc.getElementById('view')),
          title: doc.title,
          name: doc.body.dataset.page,
        };
      } catch {
        if (push) location.assign(to);
        else location.reload();
        return;
      }
    }
    if (mine !== turn) return;
    const old = $('view');
    if (body.dataset.page === 'analyse')
      kept = { node: old, title: document.title, name: 'analyse', path: here, page };
    if (push) history.pushState(null, '', to);
    here = to.pathname;
    old.replaceWith(next.node);
    document.title = next.title;
    body.dataset.page = next.name;
    toTop(false);
    if (next.page) {
      page = next.page;
      wantPicture();
      page.back();
    } else start();
    const h = document.querySelector('h1');
    if (h) h.focus({ preventScroll: true });
  };
  let here = location.pathname;

  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-print]')) return print();
    const a = e.target.closest('a[href]');
    if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
      return;
    if (
      a.target ||
      a.hasAttribute('download') ||
      a.origin !== location.origin ||
      a.getAttribute('href')[0] === '#'
    )
      return;
    e.preventDefault();
    visit(a.href);
  });
  addEventListener('popstate', () => location.pathname !== here && visit(location.href, false));

  // A tiny buzz under a press, on phones that allow it.
  document.addEventListener('pointerdown', (e) => {
    if (
      e.pointerType === 'touch' &&
      navigator.vibrate &&
      e.target.closest('.key,.seg label,.ok,summary,select')
    )
      navigator.vibrate(8);
  });
  addEventListener('beforeprint', () =>
    document.querySelectorAll('details').forEach((d) => (d.open = true)),
  );

  start();
})();
