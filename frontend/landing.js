/* ==========================================================================
   Campus Connect - starting page behaviour: the living network (one fixed
   canvas behind the whole page), live counts, demo mounting and button
   labels. The sign-in flow itself lives in app.js (it calls window.CCLanding).

   The canvas only exists while the starting page is shown: hide() stops the
   animation loop, detaches every listener and frees the canvas, so nothing
   keeps running underneath the app.
   ========================================================================== */
(function () {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const root = document.getElementById('landing');
  const canvas = document.getElementById('ld-net');
  const nebula = document.getElementById('ld-nebula');
  if (!root || !canvas) return;
  const ctx = canvas.getContext('2d');

  // ---------- Network ----------
  // Illustration only: dots are made-up students at different depths. The
  // camera moves through them as you scroll; a breadth-first wave runs from a
  // node near each section heading (level 1 indigo, 2 sky, 3 purple).
  const F = 720;                                   // perspective focal length
  const LRGB = ['226,232,255', '129,140,255', '56,189,248', '192,132,252'];
  const SPR_COL = { idle: [150, 172, 255], l0: [226, 232, 255], l1: [129, 140, 255], l2: [56, 189, 248], l3: [192, 132, 252], near: [186, 230, 253] };
  const LNAMES = ['l0', 'l1', 'l2', 'l3'];
  const KS = [6, 7, 9];                            // sprite size by blur level
  // Where each section's wave starts: x as a share of the width, dy below the heading
  const ANCHORS = [
    { sel: '#ld-top h1', x: .82, dy: 0, theme: 0 },
    { sel: '#why h2', x: .2, dy: 150, theme: 1 },
    { sel: '#under-the-hood h2', x: .82, dy: 0, theme: 2 },
    { sel: '#how h2', x: .8, dy: 0, theme: 3 },
    { sel: '#team h2', x: .8, dy: 0, theme: 4 },
    { sel: '#faq h2', x: .2, dy: 130, theme: 5 },
    { sel: '#contact h2', x: .8, dy: 0, theme: 6 },
    { sel: '#close-title', x: .5, dy: -90, theme: 7 }
  ];
  const THEMES = [
    ['rgba(79,70,229,.42)', 'rgba(56,189,248,.18)', 'rgba(168,85,247,.30)'],
    ['rgba(14,165,233,.30)', 'rgba(79,70,229,.34)', 'rgba(45,212,191,.16)'],
    ['rgba(168,85,247,.40)', 'rgba(217,70,239,.18)', 'rgba(79,70,229,.30)'],
    ['rgba(56,189,248,.28)', 'rgba(99,102,241,.38)', 'rgba(14,165,233,.18)'],
    ['rgba(139,92,246,.40)', 'rgba(236,72,153,.18)', 'rgba(56,189,248,.18)'],
    ['rgba(79,70,229,.38)', 'rgba(45,212,191,.18)', 'rgba(168,85,247,.26)'],
    ['rgba(56,189,248,.30)', 'rgba(168,85,247,.32)', 'rgba(79,70,229,.30)'],
    ['rgba(217,70,239,.30)', 'rgba(79,70,229,.40)', 'rgba(56,189,248,.20)']
  ];

  const sprites = {};
  function makeSprite(c, level) {
    const k = document.createElement('canvas'); k.width = k.height = 128;
    const g = k.getContext('2d'), r = c.join(','), gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    if (level === 0) {
      gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(.1, 'rgba(' + r + ',1)'); gr.addColorStop(.2, 'rgba(' + r + ',.5)');
      gr.addColorStop(.5, 'rgba(' + r + ',.12)'); gr.addColorStop(1, 'rgba(' + r + ',0)');
    } else if (level === 1) {
      gr.addColorStop(0, 'rgba(' + r + ',.85)'); gr.addColorStop(.25, 'rgba(' + r + ',.5)'); gr.addColorStop(.55, 'rgba(' + r + ',.14)'); gr.addColorStop(1, 'rgba(' + r + ',0)');
    } else {
      gr.addColorStop(0, 'rgba(' + r + ',.42)'); gr.addColorStop(.4, 'rgba(' + r + ',.24)'); gr.addColorStop(.75, 'rgba(' + r + ',.06)'); gr.addColorStop(1, 'rgba(' + r + ',0)');
    }
    g.fillStyle = gr; g.fillRect(0, 0, 128, 128); return k;
  }
  function ensureSprites() {
    if (sprites.idle) return;
    Object.keys(SPR_COL).forEach(n => { sprites[n] = [0, 1, 2].map(l => makeSprite(SPR_COL[n], l)); });
  }
  function rng(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function clamp(v, a, b) { return v < a ? a : v > b ? b : v; }

  let vw = 0, vh = 0, gvh = 0, dpr = 1, docH = 0, sY = 0, now = 0;
  let nodes = [], edges = [], adj = [], anchors = [], waves = [];
  let mx = -999, my = -999, tmx = -999, tmy = -999, mActive = false, mnx = 0;
  let seen = {}, themeNow = -1, lastHeroWave = 0, t0perf = 0;
  let running = false, raf = 0, landingShown = false, io = null, ro = null, resizeT = 0, builtW = 0;

  function sizeCanvas() {
    vw = window.innerWidth; vh = window.innerHeight;
    dpr = Math.min(window.devicePixelRatio || 1, vw < 700 ? 1.25 : 1.5);   // keep phones cool
    canvas.width = Math.round(vw * dpr); canvas.height = Math.round(vh * dpr);
  }

  function build() {
    const small = vw < 700;
    gvh = Math.max(vh, 560); builtW = vw;
    docH = root.scrollHeight;
    const per = small ? 18 : vw < 1100 ? 36 : 56, cap = small ? 240 : 720, pitch = gvh * .8;
    nodes = []; edges = []; anchors = [];
    for (let k = 0; ; k++) {                       // one seeded tile per screenful: same layout on every rebuild
      const c = gvh / 2 + k * pitch; if (c > docH + gvh * .2) break;
      const R = rng(7331 + k * 977);
      for (let i = 0; i < per && nodes.length < cap; i++) {
        const zw = -230 + Math.pow(R(), 1.25) * 1100, sc = F / (F + zw), u = (R() - .5) * vw * 1.12, rr = (R() - .5) * gvh * 1.1;
        nodes.push({ wx: vw / 2 + u / sc, wy: c + rr / sc, gx: vw / 2 + u, gy: c + rr, zw, ph: R() * 6.28, r: 2.4 + R() * 2.4, lvl: -1, litAt: 1e9, anchor: false, sx: 0, sy: 0, sc: 1, vis: false, near: 0, d: 1e9 });
      }
    }
    const scrollTop = window.scrollY;
    ANCHORS.forEach(cfg => {
      const h = root.querySelector(cfg.sel); if (!h) return;
      const r = h.getBoundingClientRect(), sec = h.closest('section');
      const x = small ? vw * .86 : vw * cfg.x, y = r.top + scrollTop + r.height / 2 + (small ? Math.min(cfg.dy, 0) : cfg.dy);
      const n = { wx: x, wy: y, gx: x, gy: y, zw: 0, ph: 1, r: 5.2, lvl: -1, litAt: 1e9, anchor: true, sx: 0, sy: 0, sc: 1, vis: false, near: 0, d: 1e9 };
      nodes.push(n); anchors.push({ sec, h, node: n, idx: nodes.length - 1, theme: cfg.theme, last: -99 });
    });
    const N = nodes.length, maxd = Math.max(120, Math.min(240, vw * .2)), seenE = {};
    adj = []; for (let a = 0; a < N; a++) adj.push([]);
    for (let a = 0; a < N; a++) {
      const A = nodes[a], c3 = [];
      for (let b = 0; b < N; b++) {
        if (a === b) continue; const B = nodes[b], dx = A.gx - B.gx, dy = A.gy - B.gy, dz = (A.zw - B.zw) * .3, d2 = dx * dx + dy * dy + dz * dz;
        if (d2 < (A.anchor || B.anchor ? maxd * maxd * 2.2 : maxd * maxd)) c3.push([d2, b]);
      }
      c3.sort((p, q) => p[0] - q[0]);
      for (let j = 0; j < Math.min(A.anchor ? 7 : 3, c3.length); j++) {
        const bb = c3[j][1], key = a < bb ? a * 10000 + bb : bb * 10000 + a;
        if (seenE[key]) continue; seenE[key] = 1;
        edges.push({ a, b: bb, t0: -1, lvl: 0, from: a });
        adj[a].push(bb); adj[bb].push(a);
      }
    }
    waves = [];
    anchors.forEach((an, i) => { if (seen[i]) startWave(an.idx, reduceMotion.matches ? -100 : now - 5, true); });
  }

  function startWave(si, t0, quiet) {
    const N = nodes.length, lv = new Int8Array(N).fill(-1), q = [si]; lv[si] = 0;
    for (let h = 0; h < q.length; h++) {
      const u = q[h]; if (lv[u] >= 4) continue;
      for (let j = 0; j < adj[u].length; j++) { const w = adj[u][j]; if (lv[w] < 0) { lv[w] = lv[u] + 1; q.push(w); } }
    }
    const STEP = reduceMotion.matches ? 0 : .5;
    for (let i = 0; i < N; i++) if (lv[i] >= 0) { nodes[i].lvl = lv[i]; nodes[i].litAt = t0 + lv[i] * STEP; }
    edges.forEach(e => {
      const la = lv[e.a], lb = lv[e.b]; if (la < 0 || lb < 0) return;
      e.from = la <= lb ? e.a : e.b; e.t0 = t0 + Math.min(la, lb) * STEP + .05; e.lvl = Math.max(la, lb);
    });
    waves = waves.filter(w => now - w.t0 < 4);
    waves.push({ n: nodes[si], t0 });
    if (!quiet && !reduceMotion.matches) {
      const an = anchors.find(a => a.idx === si);
      if (an) { an.h.classList.remove('ld-ping'); void an.h.offsetWidth; an.h.classList.add('ld-ping'); }
    }
  }

  function draw(t) {
    now = t; sY += (window.scrollY - sY) * (reduceMotion.matches ? 1 : .1);
    mx += (tmx - mx) * .22; my += (tmy - my) * .22;
    const useMouse = mActive && !reduceMotion.matches, RM = reduceMotion.matches;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1; ctx.clearRect(0, 0, vw, vh);
    const camZ = Math.sin(sY / 1100) * 90, camX = Math.sin(sY / 1700) * 60, N = nodes.length, cand = [], R = 190;
    let i, n, k, e, A, B;
    for (i = 0; i < N; i++) {
      n = nodes[i]; const zc = n.zw - camZ + (RM ? 0 : Math.sin(t * .3 + n.ph) * 14), sc = F / (F + zc); n.sc = sc;
      const xc = n.wx - vw / 2 - camX + (RM ? 0 : Math.sin(t * .23 + n.ph * 2) * 10);
      n.sx = vw / 2 + xc * sc - mnx * (sc - .55) * 26; n.sy = vh / 2 + (n.wy - sY - vh / 2 + (RM ? 0 : Math.cos(t * .2 + n.ph) * 10)) * sc;
      n.vis = n.sy > -70 && n.sy < vh + 70 && n.sx > -90 && n.sx < vw + 90; n.near = 0;
      if (n.vis && useMouse) {
        const dx = mx - n.sx, dy = my - n.sy, d = Math.sqrt(dx * dx + dy * dy);
        if (d < R) { let f = 1 - d / R; f *= f * .2; n.sx += dx * f; n.sy += dy * f; n.near = 1 - d / R; n.d = d; cand.push(n); }
      }
    }
    ctx.lineCap = 'round';
    const P = [new Path2D(), new Path2D(), new Path2D()];
    for (k = 0; k < edges.length; k++) {
      e = edges[k]; A = nodes[e.a]; B = nodes[e.b]; if (!A.vis && !B.vis) continue;
      const av = (A.sc + B.sc) / 2, p = P[av < .62 ? 0 : av < .95 ? 1 : 2]; p.moveTo(A.sx, A.sy); p.lineTo(B.sx, B.sy);
    }
    ctx.strokeStyle = 'rgba(150,172,255,.10)'; ctx.lineWidth = .6; ctx.stroke(P[0]);
    ctx.strokeStyle = 'rgba(150,172,255,.17)'; ctx.lineWidth = .8; ctx.stroke(P[1]);
    ctx.strokeStyle = 'rgba(170,190,255,.27)'; ctx.lineWidth = 1.1; ctx.stroke(P[2]);
    ctx.globalCompositeOperation = 'lighter';
    for (k = 0; k < edges.length; k++) {
      e = edges[k]; if (e.t0 < 0 || t < e.t0) continue; A = nodes[e.from]; B = nodes[e.from === e.a ? e.b : e.a];
      if (!A.vis && !B.vis) continue;
      const age = t - e.t0, prog = Math.min(1, age / .45), br = .26 + .74 * Math.exp(-Math.max(0, age - .45) * .55);
      const rgb = LRGB[Math.min(e.lvl, 3)], dp = clamp((A.sc + B.sc) / 2 * .9, .3, 1);
      ctx.beginPath(); ctx.moveTo(A.sx, A.sy); ctx.lineTo(A.sx + (B.sx - A.sx) * prog, A.sy + (B.sy - A.sy) * prog);
      ctx.strokeStyle = 'rgba(' + rgb + ',' + (.18 * br * dp) + ')'; ctx.lineWidth = 5 * dp; ctx.stroke();
      ctx.strokeStyle = 'rgba(' + rgb + ',' + (.95 * br * dp) + ')'; ctx.lineWidth = 1.1 + .9 * dp; ctx.stroke();
    }
    if (useMouse && cand.length) {                 // the cursor is "You": nearby students reach toward it
      cand.sort((a, b) => a.d - b.d);
      for (i = 0; i < Math.min(6, cand.length); i++) {
        n = cand[i]; ctx.beginPath(); ctx.moveTo(n.sx, n.sy); ctx.lineTo(mx, my);
        ctx.strokeStyle = 'rgba(186,230,253,' + (.16 * n.near) + ')'; ctx.lineWidth = 5; ctx.stroke();
        ctx.strokeStyle = 'rgba(224,242,254,' + (.85 * n.near) + ')'; ctx.lineWidth = 1.2; ctx.stroke();
      }
    }
    for (i = 0; i < N; i++) {
      n = nodes[i]; if (!n.vis) continue;
      const sc2 = n.sc, dev = Math.abs(sc2 - 1), bl = dev > .34 ? 2 : dev > .16 ? 1 : 0, rp = n.r * sc2;   // depth of field
      const dA = clamp(sc2 * .95, .28, 1) * (bl === 2 ? .8 : 1);
      ctx.globalAlpha = (n.anchor ? .95 : .62 + .3 * (1 - dev)) * dA;
      let sz = rp * 2 * KS[bl]; ctx.drawImage(sprites.idle[bl], n.sx - sz / 2, n.sy - sz / 2, sz, sz);
      if (n.lvl >= 0 && t >= n.litAt) {
        const pu = Math.exp(-(t - n.litAt) * 1.5), a2 = Math.min(1, .38 + .9 * pu) * dA, s2 = rp * 2 * (5 + pu * 6);
        ctx.globalAlpha = a2; ctx.drawImage(sprites[LNAMES[Math.min(n.lvl, 3)]][bl > 0 ? 1 : 0], n.sx - s2 / 2, n.sy - s2 / 2, s2, s2);
      }
      if (n.near > 0) { const s3 = rp * 2 * (6 + n.near * 5); ctx.globalAlpha = n.near * .9; ctx.drawImage(sprites.near[0], n.sx - s3 / 2, n.sy - s3 / 2, s3, s3); }
      if (n.anchor) { const s4 = 60 + (RM ? 0 : (Math.sin(t * 2 + n.ph) + 1) / 2) * 26; ctx.globalAlpha = .55; ctx.drawImage(sprites.l0[1], n.sx - s4 / 2, n.sy - s4 / 2, s4, s4); }
    }
    ctx.globalAlpha = 1;
    for (i = 0; i < waves.length; i++) {
      const w = waves[i], ag = t - w.t0; if (ag < 0 || ag > 3.4 || !w.n.vis) continue;
      for (k = 0; k < 3; k++) {
        const a3 = ag - k * .5; if (a3 <= 0 || a3 > 2.6) continue;
        ctx.beginPath(); ctx.arc(w.n.sx, w.n.sy, 10 + a3 * 320 * w.n.sc, 0, 6.2832);
        ctx.strokeStyle = 'rgba(' + LRGB[k + 1] + ',' + (.38 * (1 - a3 / 2.6)) + ')'; ctx.lineWidth = 1.6; ctx.stroke();
      }
    }
    if (useMouse) {
      ctx.globalCompositeOperation = 'lighter'; const g = ctx.createRadialGradient(mx, my, 0, mx, my, 34);
      g.addColorStop(0, 'rgba(224,242,254,.55)'); g.addColorStop(1, 'rgba(56,189,248,0)'); ctx.fillStyle = g; ctx.fillRect(mx - 34, my - 34, 68, 68);
      ctx.globalCompositeOperation = 'source-over'; ctx.beginPath(); ctx.arc(mx, my, 4, 0, 6.2832); ctx.fillStyle = '#e0f2fe'; ctx.fill();
      ctx.font = '500 11px "Fira Code", monospace'; ctx.fillStyle = 'rgba(224,242,254,.85)'; ctx.fillText('You', mx + 12, my - 10);
    }
    ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
  }

  // ---------- Loop: runs only while the page is visible ----------
  function loop() {
    raf = 0;
    if (!running || document.hidden || reduceMotion.matches) return;
    const t = (performance.now() - t0perf) / 1000;
    if (anchors[0] && t - lastHeroWave > 7.5 && window.scrollY < vh * .6) { lastHeroWave = t; startWave(anchors[0].idx, t + .05, true); }
    draw(t);
    raf = requestAnimationFrame(loop);
  }
  function kick() {
    if (!running) return;
    if (reduceMotion.matches) { if (raf) { cancelAnimationFrame(raf); raf = 0; } draw(0); return; }
    if (!document.hidden && !raf) raf = requestAnimationFrame(loop);
  }
  function stopLoop() { if (raf) { cancelAnimationFrame(raf); raf = 0; } }

  function setTheme(i) {
    if (i === themeNow || !nebula) return; themeNow = i;
    const t = THEMES[i]; nebula.style.setProperty('--n1', t[0]); nebula.style.setProperty('--n2', t[1]); nebula.style.setProperty('--n3', t[2]);
  }
  function updateTheme() {
    const mid = window.innerHeight * .5; let best = 0;
    anchors.forEach(a => { if (!a.sec) return; const r = a.sec.getBoundingClientRect(); if (r.top <= mid && r.bottom > mid) best = a.theme; });
    setTheme(best);
  }

  function onScroll() { updateTheme(); if (reduceMotion.matches) requestAnimationFrame(() => { if (running) draw(0); }); }
  function onPointerMove(e) {
    if (e.pointerType === 'touch') return;
    mActive = true; tmx = e.clientX; tmy = e.clientY; mnx = e.clientX / vw - .5;
    if (mx < -900) { mx = tmx; my = tmy; }
  }
  function onPointerLeave() { mActive = false; }
  function onPointerDown(e) {                      // click the background: send a wave from the nearest student
    if (e.pointerType === 'touch' || e.target.closest('a,button,summary,input,.ld-panel,.ld-bar,.ld-demo')) return;
    let best = -1, bd = 1e9;
    nodes.forEach((n, i) => { if (!n.vis) return; const d = Math.hypot(n.sx - e.clientX, n.sy - e.clientY); if (d < bd) { bd = d; best = i; } });
    if (best >= 0) startWave(best, now, true);
  }
  function onVisibility() { if (document.hidden) stopLoop(); else kick(); }
  function onResize() {
    clearTimeout(resizeT);
    resizeT = setTimeout(() => {
      if (!running) return;
      const wChanged = window.innerWidth !== builtW;
      sizeCanvas();
      if (wChanged) build();
      kick(); if (reduceMotion.matches) draw(0);
    }, 200);
  }
  function onMotionChange() { if (running) { stopLoop(); kick(); } }

  function watchSections() {
    if (!('IntersectionObserver' in window)) return;
    io = new IntersectionObserver(es => {
      es.forEach(en => {
        if (!en.isIntersecting) return;
        const i = anchors.findIndex(a => a.sec === en.target); if (i < 0) return;
        const a = anchors[i]; if (now - a.last < 2.5 && !reduceMotion.matches) return;
        a.last = now; seen[i] = 1;
        startWave(a.idx, reduceMotion.matches ? -100 : now + .15);
      });
    }, { threshold: .3 });
    const done = new Set();
    anchors.forEach(a => { if (a.sec && !done.has(a.sec)) { done.add(a.sec); io.observe(a.sec); } });
  }

  let docTimer = 0;
  function watchHeight() {                         // demos mount and FAQ items open: re-place anchors, keep the same dots
    if (!('ResizeObserver' in window)) return;
    ro = new ResizeObserver(() => {
      clearTimeout(docTimer);
      docTimer = setTimeout(() => { if (running && Math.abs(root.scrollHeight - docH) > 30) { build(); watchSectionsAgain(); kick(); if (reduceMotion.matches) draw(0); } }, 300);
    });
    ro.observe(root);
  }
  function watchSectionsAgain() { if (io) io.disconnect(); watchSections(); }

  function start() {
    if (running) return;
    running = true; ensureSprites(); sizeCanvas(); t0perf = performance.now(); now = 0; lastHeroWave = 0; seen = {}; themeNow = -1;
    sY = window.scrollY; mActive = false; tmx = tmy = mx = my = -999;
    build(); watchSections(); watchHeight(); updateTheme();
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onResize);
    window.addEventListener('pointermove', onPointerMove, { passive: true });
    window.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('pointerleave', onPointerLeave);
    document.addEventListener('visibilitychange', onVisibility);
    if (reduceMotion.addEventListener) reduceMotion.addEventListener('change', onMotionChange);
    canvas.classList.add('is-on');
    if (!reduceMotion.matches && anchors[0] && window.scrollY < 50) { seen[0] = 1; lastHeroWave = 0; startWave(anchors[0].idx, now + .3); }
    kick();
  }
  function stop() {
    if (!running) return;
    running = false; stopLoop(); clearTimeout(resizeT); clearTimeout(docTimer);
    if (io) { io.disconnect(); io = null; }
    if (ro) { ro.disconnect(); ro = null; }
    window.removeEventListener('scroll', onScroll);
    window.removeEventListener('resize', onResize);
    window.removeEventListener('pointermove', onPointerMove);
    window.removeEventListener('pointerdown', onPointerDown);
    document.removeEventListener('pointerleave', onPointerLeave);
    document.removeEventListener('visibilitychange', onVisibility);
    if (reduceMotion.removeEventListener) reduceMotion.removeEventListener('change', onMotionChange);
    canvas.classList.remove('is-on');
    canvas.width = canvas.height = 0;              // frees the canvas backing store
    nodes = []; edges = []; adj = []; anchors = []; waves = [];
  }

  // Hero headline: words resolve one after another (the one entrance moment)
  (function splitHeadline() {
    const h = document.getElementById('hero-title'); if (!h || h.querySelector('.ld-w')) return;
    h.innerHTML = h.textContent.trim().split(/\s+/).map((w, i) => '<span class="ld-w" style="--i:' + i + '">' + w + '</span>').join(' ');
  })();

  // ---------- Live counts ----------
  const statsEl = document.getElementById('ld-stats');
  const KEYS = ['students', 'projects', 'groups', 'connections', 'posts'];
  function setStats(data) {
    const ok = data && KEYS.every(k => Number.isFinite(data[k]) && data[k] >= 0);
    if (!ok) { statsEl.hidden = true; return; }   // never show placeholder numbers
    statsEl.hidden = false;
    KEYS.forEach((k, i) => {
      const el = statsEl.querySelector('[data-count="' + k + '"]');
      const target = data[k];
      if (reduceMotion.matches || target === 0) { el.textContent = target.toLocaleString('en-IN'); return; }
      setTimeout(() => {
        el.parentNode.classList.add('is-hit');
        const t0 = performance.now(), dur = 1300;
        (function tick(now2) {
          const p = Math.min(1, (now2 - t0) / dur);
          el.textContent = Math.round(target * (1 - Math.pow(1 - p, 4))).toLocaleString('en-IN');
          if (p < 1) requestAnimationFrame(tick);
        })(t0);
      }, i * 260);
    });
  }

  // ---------- Buttons and notes ----------
  // inApp: the visitor already entered the app (signed in, or local demo)
  function setMode(m) {
    const label = m.inApp ? 'Back to the app' : 'Sign in with GEU Outlook';
    root.querySelectorAll('[data-cta-label]').forEach(el => { el.textContent = label; });
    root.querySelectorAll('.ld-ms').forEach(el => { el.style.display = m.inApp ? 'none' : ''; });
    document.getElementById('ld-demo-btn').hidden = !(m.demo && !m.inApp);
    const note = document.getElementById('ld-members-note');
    if (m.inApp) note.textContent = 'You are signed in. Your profile and teams are waiting in the app.';
    else if (m.demo) note.textContent = 'This is the local C++ server: sign-in is optional here, so you can also open the demo directly.';
    else note.textContent = 'Members only. Sign in with your @geu.ac.in or @graphicera.ac.in Microsoft account.';
    root.dataset.state = m.inApp ? 'in-app' : 'guest';
  }

  // ---------- Demos from landing-demos.js (optional) ----------
  let demosMounted = false;
  function mountDemos() {
    if (!window.LandingDemos) return;
    document.querySelectorAll('.dsa-demo').forEach(el => {
      try { window.LandingDemos.mount(el, el.dataset.demo); }
      catch (e) { console.warn('Demo failed to mount:', el.dataset.demo, e); }
    });
  }

  // ---------- Smooth in-page links ----------
  root.addEventListener('click', e => {
    const a = e.target.closest('a[href^="#"]');
    if (!a) return;
    const target = document.getElementById(a.getAttribute('href').slice(1));
    if (!target) return;
    e.preventDefault();
    target.scrollIntoView({ behavior: reduceMotion.matches ? 'auto' : 'smooth', block: 'start' });
    if (target.tabIndex < 0) target.tabIndex = -1;
    target.focus({ preventScroll: true });
  });

  window.CCLanding = {
    show() {
      landingShown = true;
      if (!demosMounted) { demosMounted = true; mountDemos(); }   // mount once the page is visible, so widgets can measure themselves
      start();
    },
    hide() { landingShown = false; stop(); },
    setStats, setMode
  };
})();
