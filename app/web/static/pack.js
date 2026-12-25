// PharmCare's moving picture: a silver pack of twelve pills in seven shapes.
//
// Home ('pack'): a pressed pill rises out and turns.
// What is PharmCare? ('loose'): the pills leave the pack and drift.
// Tool ('tray'): the pack starts empty, and each chosen medicine drops a pill
// into a pocket. Results ('away'): the pack slides off and drawing stops.
//
// A pill's shape and colour mean nothing. They are not a real medicine's, and
// they never carry a result. Sharpness drops by itself on a slow device.
//
// Use: const p = window.PCPack(canvas, { pick(i), over(i), box() }); p.set({ mode, up, peek, hop, slots }); p.wake(); p.stop()
(() => {
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const mix = (a, b, k) => a + (b - a) * k,
    clamp = (x, a, b) => Math.max(a, Math.min(b, x)),
    TAU = Math.PI * 2;
  const rnd = (i, k) => {
    const x = Math.sin(i * 127.1 + k * 311.7) * 43758.5453;
    return x - Math.floor(x);
  };

  const THEME = {
    bg: '#f3f4f6',
    foil: '#c3c9d2',
    lip: '#dfe4ea',
    well: '#858e9c',
    room: '#8b93a1',
    shade: '20,33,61',
    env: 0.55,
    key: 0.42,
    dark: 0.42,
    light: 1,
    ink: {
      white: '#f4f3ef',
      navy: '#132a58',
      gold: '#c98412',
      red: '#9c0d1e',
      sky: '#7ba3cc',
      slate: '#5c6677',
    },
  };

  // Frame loop. It sleeps when the picture is off screen or the tab is hidden.
  const loop = (cv, draw, slow) => {
    let id = 0,
      seen = true,
      last = 0,
      t = 0,
      n = 0,
      sum = 0;
    const step = (now) => {
      const gap = now - last,
        dt = clamp(gap / 1000 || 0.016, 0, 0.05);
      last = now;
      t += dt;
      const rest = draw(t, dt, false);
      if (gap < 250 && t > 1) {
        sum += gap;
        if (++n === 30) {
          if (sum / n > 24) slow();
          n = sum = 0;
        }
      }
      id = seen && !rest ? requestAnimationFrame(step) : 0;
    };
    const now = () => {
      if (still()) {
        draw(3, 1, true);
        return;
      }
      if (!id && seen) {
        last = performance.now();
        id = requestAnimationFrame(step);
      }
    };
    const io = new IntersectionObserver(([e]) => {
      seen = e.isIntersecting;
      if (seen) now();
    });
    io.observe(cv);
    const ro = new ResizeObserver(() => now());
    ro.observe(cv);
    now();
    return {
      now,
      stop() {
        seen = false;
        cancelAnimationFrame(id);
        io.disconnect();
        ro.disconnect();
      },
    };
  };

  // One hand: a press that hardly moves is a tap, anything else is a drag.
  const hand = (cv, on) => {
    let id = null,
      x0 = 0,
      y0 = 0,
      far = 0,
      when = 0;
    const at = (e) => {
      const r = cv.getBoundingClientRect(),
        k = cv.clientWidth / r.width || 1;
      return [(e.clientX - r.left) * k, (e.clientY - r.top) * k];
    };
    const down = (e) => {
      if (id !== null) return;
      id = e.pointerId;
      [x0, y0] = at(e);
      far = 0;
      when = e.timeStamp;
      try {
        cv.setPointerCapture(id);
      } catch (_) {}
      on.down && on.down(x0, y0);
    };
    const move = (e) => {
      const [x, y] = at(e);
      if (id === null) {
        cv.style.cursor = on.over && on.over(x, y) ? 'pointer' : 'grab';
        return;
      }
      if (e.pointerId !== id) return;
      far = Math.max(far, Math.hypot(x - x0, y - y0));
      cv.style.cursor = 'grabbing';
      on.drag && on.drag(x, y);
    };
    const up = (e) => {
      if (e.pointerId !== id) return;
      id = null;
      const [x, y] = at(e);
      cv.style.cursor = '';
      on.up && on.up();
      if (e.type === 'pointerup' && far < 7 && e.timeStamp - when < 600) on.tap(x, y);
    };
    const out = () => on.away && on.away();
    const all = {
      pointerdown: down,
      pointermove: move,
      pointerup: up,
      pointercancel: up,
      pointerleave: out,
    };
    for (const k in all) cv.addEventListener(k, all[k]);
    return () => {
      for (const k in all) cv.removeEventListener(k, all[k]);
    };
  };

  const lin = (h) => new window.THREE.Color(h).convertSRGBToLinear();
  const studio = (cv, Q) => {
    const T = window.THREE,
      ren = new T.WebGLRenderer({
        canvas: cv,
        antialias: true,
        // Not opaque: Chrome can drop an opaque canvas that sits behind a scrolling page.
        alpha: true,
        powerPreference: 'high-performance',
      });
    ren.setClearColor(Q.bg, 1);
    ren.outputEncoding = T.sRGBEncoding;
    ren.toneMapping = T.ACESFilmicToneMapping;
    ren.toneMappingExposure = Q.light || 1.1;
    const scene = new T.Scene(),
      cam = new T.PerspectiveCamera(28, 1, 1, 60),
      room = new T.Scene();
    room.background = new T.Color(Q.room || '#8f949e');
    (
      Q.panels || [
        [0, 7, 0, 9, 0.2, 9, 3.2],
        [-7, 1, 2, 0.2, 8, 5, 2.6],
        [7, 2, -1, 0.2, 9, 2, 3.6],
        [0, -6, 0, 12, 0.2, 12, 0.55],
        [1, 2, 8, 3, 6, 0.2, 1.5],
      ]
    ).forEach(([x, y, z, a, b, c, i]) => {
      const m = new T.Mesh(
        new T.BoxGeometry(a, b, c),
        new T.MeshBasicMaterial({ color: new T.Color(i, i, i) }),
      );
      m.position.set(x, y, z);
      room.add(m);
    });
    const pm = new T.PMREMGenerator(ren);
    scene.environment = pm.fromScene(room, 0.03).texture;
    pm.dispose();
    let q = 1.5,
      W = 0,
      H = 0,
      D = 0;
    const size = () => {
      const w = cv.clientWidth,
        h = cv.clientHeight;
      if (!w || !h) return null;
      const d = Math.min(devicePixelRatio || 1, q);
      if (w !== W || h !== H || d !== D) {
        W = w;
        H = h;
        D = d;
        ren.setPixelRatio(d);
        ren.setSize(w, h, false);
      }
      cam.aspect = w / h;
      return [w, h];
    };
    return {
      T,
      ren,
      scene,
      cam,
      size,
      slow() {
        q = q > 1.25 ? 1.2 : q > 1 ? 1 : q > 0.8 ? 0.75 : q;
      },
      end() {
        scene.traverse((m) => {
          m.geometry && m.geometry.dispose();
          m.material && [].concat(m.material).forEach((x) => x.dispose());
        });
        ren.dispose();
      },
    };
  };
  const blob = (T, rgb, a) => {
    const c = document.createElement('canvas');
    c.width = c.height = 64;
    const g = c.getContext('2d'),
      q = g.createRadialGradient(32, 32, 2, 32, 32, 31);
    q.addColorStop(0, `rgba(${rgb},${a})`);
    q.addColorStop(0.5, `rgba(${rgb},${a * 0.34})`);
    q.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = q;
    g.fillRect(0, 0, 64, 64);
    return new T.CanvasTexture(c);
  };

  const OUT = {
    round: (T, r) => {
      const s = new T.Shape();
      s.absarc(0, 0, r, 0, TAU);
      return s;
    },
    oval: (T, a, b) => {
      const s = new T.Shape();
      s.absellipse(0, 0, a, b, 0, TAU);
      return s;
    },
    bar: (T, r, h) => {
      const s = new T.Shape();
      s.absarc(0, h, r, 0, Math.PI);
      s.absarc(0, -h, r, Math.PI, TAU);
      s.closePath();
      return s;
    },
    poly: (T, n, r, turn, soft, sy = 1) => {
      const s = new T.Shape(),
        v = [...Array(n)].map((_, i) => [
          Math.cos(turn + (i / n) * TAU) * r,
          Math.sin(turn + (i / n) * TAU) * r * sy,
        ]);
      v.forEach((p, i) => {
        const a = v[(i + n - 1) % n],
          b = v[(i + 1) % n],
          q = (u) => [mix(p[0], u[0], soft), mix(p[1], u[1], soft)],
          A = q(a),
          B = q(b);
        i ? s.lineTo(...A) : s.moveTo(...A);
        s.bezierCurveTo(
          mix(A[0], p[0], 0.62),
          mix(A[1], p[1], 0.62),
          mix(B[0], p[0], 0.62),
          mix(B[1], p[1], 0.62),
          B[0],
          B[1],
        );
      });
      s.closePath();
      return s;
    },
  };
  const SEG = 48;
  const ring = (shape, grow) => {
    const p = shape.getSpacedPoints(SEG).slice(0, SEG);
    return p.map((v, i) => {
      const a = p[(i + SEG - 1) % SEG],
        b = p[(i + 1) % SEG],
        x = b.y - a.y,
        y = a.x - b.x,
        l = Math.hypot(x, y) || 1;
      return [v.x + (x / l) * grow, v.y + (y / l) * grow];
    });
  };
  // A pressed tablet: the outline shrinks to the middle (for a long one, to its spine) while the face swells. n=2 is a soft gel, higher is flatter with a rounder edge.
  const press = (T, pts, D, n, rows, top, spine = 0) => {
    const pos = [],
      uv = [],
      ix = [],
      ext = Math.max(...pts.map((p) => Math.max(Math.abs(p[0]), Math.abs(p[1])))),
      put = (x, y, z) => {
        pos.push(x, y, z);
        uv.push(x / ext / 2 + 0.5, y / ext / 2 + 0.5);
      };
    put(0, 0, D);
    const end = top ? Math.PI / 2 : Math.PI,
      last = top ? rows : rows - 1;
    for (let j = 1; j <= last; j++) {
      const a = (j / rows) * end,
        s = Math.pow(Math.max(0, Math.sin(a)), 2 / n),
        c = Math.cos(a),
        z = Math.sign(c) * Math.pow(Math.abs(c), 2 / n) * D;
      pts.forEach(([x, y]) => {
        const m = clamp(y, -spine, spine);
        put(x * s, m + (y - m) * s, Math.abs(c) < 1e-6 ? 0 : z);
      });
    }
    for (let i = 0; i < SEG; i++) ix.push(0, 1 + i, 1 + ((i + 1) % SEG));
    for (let j = 0; j < last - 1; j++)
      for (let i = 0; i < SEG; i++) {
        const a = 1 + j * SEG + i,
          b = 1 + j * SEG + ((i + 1) % SEG);
        ix.push(a, a + SEG, b, b, a + SEG, b + SEG);
      }
    if (!top) {
      put(0, 0, -D);
      const c = pos.length / 3 - 1,
        o = 1 + (last - 1) * SEG;
      for (let i = 0; i < SEG; i++) ix.push(c, o + ((i + 1) % SEG), o + i);
    }
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    g.setAttribute('uv', new T.Float32BufferAttribute(uv, 2));
    g.setIndex(ix);
    g.computeVertexNormals();
    return g;
  };
  const turned = (T, prof) =>
    new T.LatheGeometry(
      prof.map(([x, y]) => new T.Vector2(Math.max(0.0001, x), y)),
      32,
    );
  const shell = (T, R, L, H) => {
    // a real two-part capsule: the cap is a touch wider and slides over the body
    const arc = (r, y0, up) =>
        [...Array(9)].map((_, i) => {
          const a = ((i / 8) * Math.PI) / 2;
          return up
            ? [Math.cos(a) * r, y0 + Math.sin(a) * r]
            : [Math.sin(a) * r, y0 - Math.cos(a) * r];
        }),
      c = R * 1.055;
    return [
      turned(T, [...arc(R, -H, false), [R, L + 0.06]]),
      turned(T, [
        [R * 0.985, L],
        [c - 0.012, L],
        [c - 0.003, L + 0.006],
        [c, L + 0.02],
        ...arc(c, H - 0.02, true),
      ]),
    ];
  };
  const merge = (T, list) => {
    const p = [],
      n = [];
    list.forEach((g) => {
      const q = g.index ? g.toNonIndexed() : g;
      p.push(...q.attributes.position.array);
      n.push(...q.attributes.normal.array);
    });
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(p, 3));
    g.setAttribute('normal', new T.Float32BufferAttribute(n, 3));
    return g;
  };
  const stamp = (T, kind) => {
    const c = document.createElement('canvas');
    c.width = c.height = 256;
    const g = c.getContext('2d');
    g.fillStyle = '#fff';
    g.fillRect(0, 0, 256, 256);
    g.filter = 'blur(1.6px)';
    g.strokeStyle = g.fillStyle = '#000';
    g.lineWidth = 9;
    if (kind !== 'mark') {
      g.beginPath();
      g.moveTo(0, 128);
      g.lineTo(256, 128);
      g.stroke();
    }
    if (kind !== 'line') {
      g.font = '600 62px Georgia,serif';
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      if (kind === 'mark') g.fillText('PC', 128, 132);
      else {
        g.fillText('P', 128, 78);
        g.fillText('C', 128, 182);
      }
    }
    const t = new T.CanvasTexture(c);
    t.anisotropy = 4;
    return t;
  };

  const pack = (cv, on = {}) => {
    // The same question style.css asks before it stacks the page under the picture.
    const tall = matchMedia('(max-width:600px),(max-aspect-ratio:9/10)');
    const Q = THEME,
      S = studio(cv, {
        panels: [
          [0, 8, 2, 7, 0.2, 5, 4],
          [-7, 2, 3, 0.2, 6, 3, 4],
          [7, 1, 1, 0.2, 8, 1.5, 5],
          [0, -6, 0, 12, 0.2, 12, 0.4],
          [-2, 3, 9, 4, 3, 0.2, 2.2],
        ],
        ...Q,
      }),
      { T, scene, cam, ren } = S,
      PX = 1.5,
      PY = 1.86,
      C = 4,
      RW = 3,
      f = Math.tan((14 * Math.PI) / 180);
    const key = new T.DirectionalLight('#ffffff', Q.key);
    key.position.set(-3, 5, 7);
    scene.add(key);
    const card = new T.Group();
    scene.add(card);
    const bump = (() => {
      const c = document.createElement('canvas');
      c.width = c.height = 64;
      const g = c.getContext('2d');
      g.fillStyle = '#808080';
      g.fillRect(0, 0, 64, 64);
      for (let y = 0; y < 8; y++)
        for (let x = 0; x < 8; x++) {
          const q = g.createRadialGradient(x * 8 + 4, y * 8 + 4, 0, x * 8 + 4, y * 8 + 4, 4);
          q.addColorStop(0, '#b4b4b4');
          q.addColorStop(1, '#808080');
          g.fillStyle = q;
          g.fillRect(x * 8, y * 8, 8, 8);
        }
      const t = new T.CanvasTexture(c);
      t.wrapS = t.wrapT = T.RepeatWrapping;
      t.repeat.set(1.8, 1.8);
      return t;
    })();
    const metal = (c, r, e, o) =>
        new T.MeshStandardMaterial({
          color: lin(c),
          metalness: 1,
          roughness: r,
          envMapIntensity: e,
          ...o,
        }),
      edge = metal(Q.lip, 0.22, 0.9);
    const coat = (c, o) =>
        new T.MeshPhysicalMaterial({
          color: lin(c),
          roughness: 0.3,
          clearcoat: 0.85,
          clearcoatRoughness: 0.14,
          envMapIntensity: 0.72,
          ...o,
        }),
      chalk = (c, k) =>
        new T.MeshStandardMaterial({
          color: lin(c),
          roughness: 0.55,
          envMapIntensity: 0.72,
          bumpMap: stamp(T, k),
          bumpScale: 0.02,
        });
    const K = Q.ink,
      gel = (c) =>
        coat(c, {
          roughness: 0.06,
          clearcoat: 1,
          clearcoatRoughness: 0.03,
          envMapIntensity: 1.15,
          emissive: lin(c),
          emissiveIntensity: 0.22,
          transparent: true,
          opacity: 0.9,
        });
    const O = OUT,
      capsule = (a, b, R = 0.35, H = 0.37) => ({
        s: O.bar(T, R * 1.055, H),
        d: R,
        cap: [a, b, R, H],
        sp: H,
      }),
      tab = (s, d, n, m, sp) => ({ s, d, n, m, sp });
    const KIND = [
      capsule(K.white, K.navy),
      tab(O.round(T, 0.5), 0.2, 3.4, () => chalk(K.white, 'both')),
      tab(O.oval(T, 0.4, 0.66), 0.36, 2, () => gel(K.gold)),
      tab(O.bar(T, 0.31, 0.39), 0.25, 2.9, () => coat(K.red), 0.39),
      tab(O.poly(T, 4, 0.7, Math.PI / 2, 0.3, 1.02), 0.21, 3, () => coat(K.sky)),
      capsule(K.red, K.white, 0.31, 0.34),
      tab(O.round(T, 0.4), 0.24, 2.5, () => coat(K.navy)),
      tab(O.oval(T, 0.4, 0.63), 0.22, 3.2, () => chalk(K.white, 'line')),
      tab(O.round(T, 0.45), 0.43, 2, () => gel(K.red)),
      tab(O.poly(T, 3, 0.68, Math.PI / 2, 0.34), 0.21, 3, () => coat(K.gold)),
      tab(O.bar(T, 0.3, 0.42), 0.23, 3, () => chalk(K.slate, 'line'), 0.42),
      capsule(K.gold, K.navy, 0.33, 0.36),
    ];
    const clear = new T.MeshStandardMaterial({
        color: '#ffffff',
        roughness: 0.04,
        transparent: true,
        opacity: 0.15,
        envMapIntensity: 1.6,
        depthWrite: false,
      }),
      shT = blob(T, Q.shade, Q.dark),
      shM = new T.MeshBasicMaterial({ map: shT, transparent: true, depthWrite: false }),
      shG = new T.PlaneGeometry(1, 1);
    const wells = [],
      lips = [];
    const P = KIND.map((q, i) => {
      const x = ((i % C) - (C - 1) / 2) * PX,
        y = ((RW - 1) / 2 - Math.floor(i / C)) * PY,
        g = new T.Group(),
        out = ring(q.s, 0.09),
        rim = ring(q.s, 0.15);
      if (q.cap) {
        const [a, b, R, H] = q.cap,
          [body, cap] = shell(T, R, -0.04, H);
        g.add(new T.Mesh(body, coat(b, { side: T.DoubleSide })), new T.Mesh(cap, coat(a)));
      } else g.add(new T.Mesh(press(T, ring(q.s, 0), q.d, q.n, 14, false, q.sp), q.m()));
      const flat = (pts) => pts.map((p) => new T.Vector2(p[0], p[1])),
        wg = new T.ShapeGeometry(new T.Shape(flat(out)));
      wg.translate(x, y, 0.004);
      wells.push(wg);
      const ls = new T.Shape(flat(rim));
      ls.holes.push(new T.Path(flat(ring(q.s, 0.075)).reverse()));
      const lg = new T.ExtrudeGeometry(ls, {
        depth: 0.03,
        bevelEnabled: true,
        bevelSize: 0.02,
        bevelThickness: 0.02,
        bevelSegments: 1,
        curveSegments: 1,
      });
      lg.translate(x, y, -0.012);
      lips.push(lg);
      const dome = new T.Mesh(press(T, out, q.d * 2 + 0.12, 2.7, 5, true, q.sp), clear);
      dome.position.set(x, y, 0.01);
      dome.renderOrder = 3;
      const sh = new T.Mesh(shG, shM);
      sh.renderOrder = 1;
      card.add(dome, sh);
      scene.add(g);
      const b = new T.Box2().setFromPoints(flat(out)),
        sz = b.getSize(new T.Vector2());
      return {
        i,
        g,
        x,
        y,
        d: q.d,
        w: sz.x,
        h: sz.y,
        dome,
        sh,
        out: 0,
        free: 0,
        sc: 0.3,
        tw: 0,
        here: 1,
        jx: 0,
        jv: 0,
        r: [rnd(i, 1), rnd(i, 2), rnd(i, 3)],
        hit: new T.Vector3(),
        rad: 1,
      };
    });
    card.add(
      new T.Mesh(merge(T, wells), metal(Q.well, 0.5, 0.5)),
      new T.Mesh(merge(T, lips), edge),
    );
    {
      const w = (C * PX) / 2 + 0.2,
        h = (RW * PY) / 2 + 0.16,
        q = 0.34,
        s = new T.Shape();
      s.moveTo(-w + q, -h);
      s.lineTo(w - q, -h);
      s.absarc(w - q, -h + q, q, -Math.PI / 2, 0);
      s.lineTo(w, h - q);
      s.absarc(w - q, h - q, q, 0, Math.PI / 2);
      s.lineTo(-w + q, h);
      s.absarc(-w + q, h - q, q, Math.PI / 2, Math.PI);
      s.lineTo(-w, -h + q);
      s.absarc(-w + q, -h + q, q, Math.PI, Math.PI * 1.5);
      const m = new T.Mesh(
        new T.ExtrudeGeometry(s, {
          depth: 0.05,
          bevelEnabled: true,
          bevelSize: 0.02,
          bevelThickness: 0.02,
          bevelSegments: 2,
        }),
        [metal(Q.foil, 0.36, Q.env, { bumpMap: bump, bumpScale: 0.006, metalness: 0.62 }), edge],
      );
      m.position.z = -0.08;
      card.add(m);
    }
    // Where the loose pills drift: across, up (both -1 to 1 of the view), size, for a wide and a tall screen.
    const WIDE = [
        [0.62, 0.5, 1.5],
        [0.3, 0.66, 0.95],
        [0.84, 0.02, 1.25],
        [0.42, 0.12, 1.7],
        [0.92, 0.52, 0.8],
        [0.66, -0.34, 1.3],
        [0.24, -0.2, 0.8],
        [0.93, -0.52, 1],
        [0.5, -0.68, 1.15],
        [0.16, 0.3, 0.62],
        [0.77, -0.82, 0.8],
        [0.3, -0.86, 0.7],
      ],
      TALL = [
        [-0.6, 0.66, 0.95],
        [-0.14, 0.74, 0.75],
        [0.32, 0.62, 1.1],
        [-0.3, 0.55, 0.8],
        [0.76, 0.72, 0.8],
        [0.76, 0.53, 0.75],
        [0.04, 0.52, 0.55],
        [-0.86, 0.52, 0.55],
        [0.52, 0.79, 0.45],
        [-0.4, 0.8, 0.45],
        [-0.88, 0.79, 0.4],
        [0.95, 0.63, 0.4],
      ];
    const m4 = new T.Matrix4(),
      p1 = new T.Vector3(),
      p2 = new T.Vector3(),
      q1 = new T.Quaternion(),
      q2 = new T.Quaternion(),
      e1 = new T.Euler();
    let mode = 'pack',
      up = -1,
      over = -1,
      peek = -1,
      auto = -1,
      turnAt = 2.2,
      seed = 3,
      ax = 0,
      ay = 0,
      vx = 0,
      vy = 0,
      held = false,
      mx = 0,
      my = 0,
      gone = 0,
      idle = false,
      first = true,
      hop = 0,
      slots = [],
      KS = 1,
      boxed = null, // the page's box the pack sits in, where it came from, and how far along
      from = null,
      spot = null,
      trip = 1,
      cy = 0;
    const L = loop(
      cv,
      (t, dt, end) => {
        const z = S.size();
        if (!z) return;
        const phone = tall.matches,
          tray = mode === 'tray',
          h = z[1],
          // The strip of screen, in pixels, that the text leaves free for the pack.
          low = phone ? h - (h < 620 ? 330 : 410) : h - 282,
          strip = Math.max(150, low - 64),
          part = phone
            ? Math.min(0.46, strip / h)
            : mix(0.58, 0.72, clamp((h - 480) / 340, 0, 1)),
          trayPart = Math.min(0.55, strip / 1.12 / h),
          mid = phone
            ? Math.min(0.29, (64 + strip / 2) / h)
            : 0.5 - mix(0.02, 0.07, clamp((h - 480) / 340, 0, 1));
          k = end || first ? 1 : 1 - Math.exp(-dt * 4.4);
        const W = C * PX + 0.4,
          H = RW * PY + 0.3,
          fit = Math.max(
            (H + 0.6) / (2 * f * part),
            (W + 0.5) / (2 * f * cam.aspect * (phone ? 0.94 : 0.48)),
          ),
          hh = fit * f,
          hw = hh * cam.aspect;
        cam.position.set(0, 0, fit);
        cam.lookAt(0, 0, 0);
        cam.updateProjectionMatrix();
        // The pack leaves to the right when another page opens.
        KS = mix(KS, tray ? (phone ? 0.285 : trayPart) / part : 1, k);
        cy = mix(cy, tray ? 1 : 0, k);
        gone = mix(
          gone,
          mode === 'pack' || tray ? 0 : 1,
          end || first ? 1 : 1 - Math.exp(-dt * 3.2),
        );
        if (mode === 'away' && gone > 0.995 && idle) return true;
        idle = mode === 'away' && gone > 0.995;
        first = false;
        if (!end && mode === 'pack' && up < 0 && over < 0 && peek < 0 && !held && t > turnAt) {
          if (auto >= 0) {
            auto = -1;
            turnAt = t + 0.7;
          } else {
            auto = Math.floor(rnd(seed++, 5) * P.length);
            turnAt = t + 2.1;
          }
        }
        if (!held) {
          vx += (mx * 0.3 - ay) * dt * 22;
          vy += (my * 0.2 - ax) * dt * 22;
        }
        const dmp = Math.exp(-dt * 4.2);
        vx *= dmp;
        vy *= dmp;
        if (!held && !end) {
          ay += vx * dt;
          ax += vy * dt;
        }
        card.rotation.set(
          -0.2 + ax + (end ? 0 : Math.sin(t * 0.5) * 0.025),
          (phone ? -0.1 : -0.26) + ay + (end ? 0 : Math.sin(t * 0.37) * 0.04) - gone * 0.5,
          phone ? 0.04 : 0.08,
        );
        card.scale.setScalar(KS);
        card.position.set(
          (phone ? 0 : 0.43 + 0.05 * cy) * hw + gone * hw * 2.3,
          (1 - 2 * mix(mid, phone ? 0.205 : (72 + strip / 2) / h, cy)) * hh,
          0,
        );
        // The page keeps a box free for the pack, and the pack stays inside it,
        // also while the page scrolls. Going from one page's box to the next
        // page's box is the only time it travels.
        const box = on.box && on.box();
        if (box && gone < 0.995) {
          const at = {
            s: (Math.min(box.w / (C * PX + 0.75), box.h / (RW * PY + 0.75)) * 2 * hh) / h,
            x: (((box.x + box.w / 2) / z[0]) * 2 - 1) * hw,
            y: (1 - ((box.y + box.h / 2) / h) * 2) * hh,
          };
          if (box.el !== boxed) {
            from = boxed && spot && !end && gone < 0.5 ? spot : null;
            boxed = box.el;
            trip = from ? 0 : 1;
          }
          trip = Math.min(1, trip + dt / 0.7);
          const e = trip * trip * (3 - 2 * trip);
          spot = trip < 1 ? { s: mix(from.s, at.s, e), x: mix(from.x, at.x, e), y: mix(from.y, at.y, e) } : at;
          KS = spot.s;
          card.scale.setScalar(KS);
          card.position.set(spot.x + gone * hw * 2.3, spot.y, 0);
        }
        card.visible = gone < 0.995;
        card.updateMatrixWorld(true);
        hop *= Math.exp(-dt * 5);
        P.forEach((p) => {
          const active = mode === 'pack' || tray,
            was = p.here;
          p.here = mix(p.here, tray && !slots[p.i] ? 0 : 1, end ? 1 : 1 - Math.exp(-dt * 7.5));
          if (tray && was < 0.9 && p.here >= 0.9 && slots[p.i] && !end) {
            vx += p.x * 0.32;
            vy -= p.y * 0.26;
          }
          const up2 = 1 - p.here,
            want = !active
              ? 0
              : p.i === up
                ? 1
                : p.i === auto
                  ? 0.8
                  : p.i === over || p.i === peek
                    ? 0.35
                    : 0;
          p.out = mix(p.out, want, end ? 1 : 1 - Math.exp(-dt * (p.i === up ? 8 : 5)));
          p.sc = mix(p.sc, 1, k);
          const near = 1 - clamp(up2 * 3, 0, 1);
          p.free = mix(
            p.free,
            mode === 'loose' ? 1 : 0,
            end ? 1 : 1 - Math.exp(-dt * (2.2 + p.r[0] * 2.2)),
          );
          p.jv += (-p.jx * 70 - p.jv * 2.6 + vx * 0.9) * Math.min(dt, 0.03);
          p.jx = end ? 0 : clamp(p.jx + p.jv * Math.min(dt, 0.03), -0.06, 0.06);
          const e = p.out,
            big = p.i === up ? 1 : 0.6;
          p.tw = end
            ? p.i === up
              ? 0.5
              : 0
            : e > 0.45
              ? p.tw + dt * (1 + hop * 9)
              : mix(p.tw, Math.round(p.tw / TAU) * TAU, k);
          p1.set(
            p.x - p.x * 0.24 * e * big + p.jx * (1 - e),
            p.y - p.y * 0.3 * e * big,
            p.d + 0.06 + e * 1.9 * big + Math.sin(e * Math.PI) * 0.3 + up2 * 2.4,
          ).applyMatrix4(card.matrixWorld);
          q1.setFromEuler(e1.set(e * 0.4, p.tw, p.jx * 1.4 + e * 0.42)).premultiply(
            card.quaternion,
          );
          const l = (phone ? TALL : WIDE)[p.i],
            b = end ? 0 : 1,
            s = (1 + 0.42 * e * big) * p.sc * KS;
          p2.set(
            (l[0] + mx * 0.03 * l[2]) * hw,
            (l[1] - my * 0.04 * l[2]) * hh + Math.sin(t * (0.35 + p.r[1] * 0.3) + p.i) * 0.14 * b,
            0.6,
          );
          q2.setFromEuler(
            e1.set(
              p.r[0] * 1.1 - 0.55 + Math.sin(t * 0.4 + p.i) * 0.12 * b,
              p.r[1] * 1.2 - 0.6 + (end ? 0 : t * (0.12 + p.r[2] * 0.16)),
              (p.r[2] - 0.5) * 2.6,
            ),
          );
          p.g.position.lerpVectors(p1, p2, p.free);
          p.g.quaternion.slerpQuaternions
            ? p.g.quaternion.slerpQuaternions(q1, q2, p.free)
            : p.g.quaternion.copy(q1).slerp(q2, p.free);
          p.g.scale.setScalar(
            mix(s, (l[2] * (phone ? 0.62 : 1) * hh) / 4.2, p.free) * Math.min(1, p.here * 1.6),
          );
          p.g.visible = p.here > 0.02 && !(mode === 'away' && gone > 0.995);
          const stay = 1 - clamp(p.free * 3, 0, 1);
          p.dome.scale.set(
            1,
            1,
            Math.max(0.02, (1 - clamp(e * 2.4 - 0.5, 0, 1)) * stay * (up2 > 0.97 ? 1 : near)),
          );
          p.dome.visible = p.dome.scale.z > 0.06;
          p.sh.visible = stay > 0.02 && p.here > 0.05;
          p.sh.position.set(
            p.x - p.x * 0.24 * e * big + 0.1 + e * 0.5,
            p.y - p.y * 0.3 * e * big - 0.08 - e * 0.7,
            0.03 + e * 0.035,
          );
          p.sh.scale.set(p.w * 1.75 * (1 + e * 0.4) * stay, p.h * 1.5 * (1 + e * 0.4) * stay, 1);
          p.sh.scale.multiplyScalar(p.here);
        });
        ren.render(scene, cam);
      },
      () => S.slow(),
    );
    const ray = new T.Raycaster(),
      inv = new T.Matrix4(),
      o = new T.Vector3(),
      d = new T.Vector3(),
      ball = new T.Sphere();
    const at = (x, y) => {
      if (mode !== 'pack' && mode !== 'tray') return -1;
      const live = (i) => (mode === 'pack' || slots[i] ? i : -1);
      ray.setFromCamera({ x: (x / cv.clientWidth) * 2 - 1, y: 1 - (y / cv.clientHeight) * 2 }, cam);
      const hi = P.find(
        (p) => p.out > 0.45 && ray.ray.intersectsSphere(ball.set(p.g.position, 0.62)),
      );
      if (hi) return hi.i;
      inv.copy(card.matrixWorld).invert();
      o.copy(ray.ray.origin).applyMatrix4(inv);
      d.copy(ray.ray.direction).transformDirection(inv);
      const q = (0.3 - o.z) / d.z,
        i = Math.round((o.x + d.x * q) / PX + (C - 1) / 2),
        j = Math.round((RW - 1) / 2 - (o.y + d.y * q) / PY);
      return i < 0 || i >= C || j < 0 || j >= RW ? -1 : live(j * C + i);
    };
    let lx = 0,
      ly = 0,
      lt = 0;
    const off = hand(cv, {
      down(x, y) {
        held = true;
        lx = x;
        ly = y;
        lt = performance.now();
      },
      drag(x, y) {
        const n = performance.now(),
          q = Math.max(8, n - lt) / 1000,
          u = (x - lx) * 0.0055,
          v = (y - ly) * 0.004;
        auto = -1;
        ay = clamp(ay + u, -0.9, 0.9);
        ax = clamp(ax + v, -0.6, 0.6);
        vx = mix(vx, clamp(u / q, -9, 9), 0.5);
        vy = mix(vy, clamp(v / q, -9, 9), 0.5);
        lx = x;
        ly = y;
        lt = n;
        if (still()) L.now();
      },
      up() {
        held = false;
      },
      over(x, y) {
        mx = x / cv.clientWidth - 0.5;
        my = y / cv.clientHeight - 0.5;
        {
          const o0 = over;
          over = at(x, y);
          if (o0 !== over && on.over) on.over(over);
        }
        if (over >= 0) auto = -1;
        return over >= 0;
      },
      away() {
        mx = my = 0;
        if (over >= 0 && on.over) on.over(-1);
        over = -1;
      },
      tap(x, y) {
        const i = at(x, y);
        if (i >= 0) {
          auto = over = -1;
          on.pick && on.pick(i);
        }
      },
    });
    return {
      set(s) {
        if (s.up !== up || s.hop) {
          hop = 1;
        }
        mode = s.mode;
        slots = s.slots || [];
        up = s.up;
        peek = s.peek;
        if (up >= 0) auto = -1;
        idle = false;
        L.now();
      },
      wake: () => L.now(),
      stop() {
        L.stop();
        off();
        S.end();
      },
    };
  };
  window.PCPack = pack;
})();
