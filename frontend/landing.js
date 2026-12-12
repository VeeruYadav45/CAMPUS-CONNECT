/* ==========================================================================
   Campus Connect - starting page behaviour: ambient network, live counts,
   demo mounting and button labels. The sign-in flow itself lives in app.js
   (it calls window.CCLanding.* below).
   ========================================================================== */
(function () {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const root = document.getElementById('landing');
  const canvas = document.getElementById('ld-net');
  const hero = document.getElementById('ld-top');
  if (!root || !canvas || !hero) return;
  const ctx = canvas.getContext('2d');

  // ---------- Ambient network ----------
  // Illustration only: each dot is a made-up student holding one or two skill
  // tags. A line fades in between two nearby dots that share a tag.
  const TAGS = ['C++', 'Python', 'DSA', 'Web', 'ML', 'SQL', 'IoT', 'UI', 'Java', 'Cloud'];
  const COLORS = ['#6366f1', '#38bdf8', '#a855f7'];
  let nodes = [], W = 0, H = 0, dpr = 1;
  const pointer = { x: -999, y: -999 };
  let raf = 0, last = 0;
  let landingShown = false, heroInView = true;

  function rand(a, b) { return a + Math.random() * (b - a); }

  function build() {
    const rect = hero.getBoundingClientRect();
    W = Math.max(1, rect.width); H = Math.max(1, rect.height);
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const count = Math.round(Math.min(78, Math.max(26, (W * H) / 11000)));
    nodes = [];
    for (let i = 0; i < count; i++) {
      const t1 = Math.floor(Math.random() * TAGS.length);
      const tags = [TAGS[t1]];
      if (Math.random() < 0.6) tags.push(TAGS[(t1 + 1 + Math.floor(Math.random() * (TAGS.length - 1))) % TAGS.length]);
      nodes.push({
        x: rand(0, W), y: rand(0, H),
        vx: rand(-14, 14), vy: rand(-14, 14),
        r: rand(1.8, 3.6), tags, c: COLORS[t1 % COLORS.length], ph: rand(0, 6.28)
      });
    }
  }

  function shared(a, b) { return a.tags.find(t => b.tags.indexOf(t) !== -1); }

  function step(dt) {
    for (const n of nodes) {
      n.x += n.vx * dt; n.y += n.vy * dt;
      if (n.x < -20) n.x = W + 20; else if (n.x > W + 20) n.x = -20;
      if (n.y < -20) n.y = H + 20; else if (n.y > H + 20) n.y = -20;
    }
  }

  function draw(time) {
    ctx.clearRect(0, 0, W, H);
    const maxD = Math.min(190, Math.max(120, W / 7));
    ctx.font = '500 11px "Fira Code", monospace';
    ctx.textAlign = 'center';
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy;
        if (d2 > maxD * maxD) continue;
        const tag = shared(a, b);
        if (!tag) continue;
        const k = 1 - Math.sqrt(d2) / maxD;
        const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        const near = Math.hypot(mx - pointer.x, my - pointer.y) < 150;
        const g = ctx.createLinearGradient(a.x, a.y, b.x, b.y);
        g.addColorStop(0, a.c); g.addColorStop(1, b.c);
        ctx.globalAlpha = (near ? 0.9 : 0.62) * k;
        ctx.strokeStyle = g; ctx.lineWidth = near ? 1.6 : 1;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        if (near && k > 0.25) {
          ctx.globalAlpha = Math.min(1, k * 2);
          ctx.fillStyle = '#e2e8f0';
          ctx.fillText(tag, mx, my - 6);
        }
      }
    }
    for (const n of nodes) {
      const near = Math.hypot(n.x - pointer.x, n.y - pointer.y) < 120;
      const pulse = 1 + 0.18 * Math.sin(time / 900 + n.ph);
      ctx.globalAlpha = near ? 1 : 0.95;
      ctx.fillStyle = n.c;
      ctx.beginPath(); ctx.arc(n.x, n.y, n.r * pulse * (near ? 1.6 : 1), 0, 6.283); ctx.fill();
      if (near) {
        ctx.globalAlpha = 0.18;
        ctx.beginPath(); ctx.arc(n.x, n.y, n.r * 5, 0, 6.283); ctx.fill();
      }
    }
    ctx.globalAlpha = 1;
  }

  function frame(now) {
    raf = 0;
    if (!shouldRun()) return;
    const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
    last = now;
    step(dt); draw(now);
    raf = requestAnimationFrame(frame);
  }
  function shouldRun() { return landingShown && heroInView && !document.hidden && !reduceMotion.matches; }
  function sync() {
    if (shouldRun()) { if (!raf) { last = performance.now(); raf = requestAnimationFrame(frame); } }
    else { if (raf) { cancelAnimationFrame(raf); raf = 0; } if (landingShown && reduceMotion.matches) draw(0); }
  }

  hero.addEventListener('pointermove', e => {
    const r = hero.getBoundingClientRect();
    pointer.x = e.clientX - r.left; pointer.y = e.clientY - r.top;
  });
  hero.addEventListener('pointerleave', () => { pointer.x = pointer.y = -999; });
  document.addEventListener('visibilitychange', sync);
  reduceMotion.addEventListener && reduceMotion.addEventListener('change', sync);
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(es => { heroInView = es[0].isIntersecting; sync(); }).observe(hero);
  }
  let resizeT = 0;
  window.addEventListener('resize', () => {
    clearTimeout(resizeT);
    resizeT = setTimeout(() => { if (landingShown) { build(); sync(); } }, 150);
  });

  // ---------- Live counts ----------
  const statsEl = document.getElementById('ld-stats');
  const KEYS = ['students', 'projects', 'groups', 'connections', 'posts'];
  function setStats(data) {
    const ok = data && KEYS.every(k => Number.isFinite(data[k]) && data[k] >= 0);
    if (!ok) { statsEl.hidden = true; return; }   // never show placeholder numbers
    statsEl.hidden = false;
    KEYS.forEach(k => {
      const el = statsEl.querySelector('[data-count="' + k + '"]');
      const target = data[k];
      if (reduceMotion.matches || target === 0) { el.textContent = target.toLocaleString('en-IN'); return; }
      const t0 = performance.now(), dur = 1300;
      (function tick(now) {
        const p = Math.min(1, (now - t0) / dur);
        el.textContent = Math.round(target * (1 - Math.pow(1 - p, 3))).toLocaleString('en-IN');
        if (p < 1) requestAnimationFrame(tick);
      })(t0);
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
      landingShown = true; build(); sync();
      if (!demosMounted) { demosMounted = true; mountDemos(); }   // mount once the page is visible, so widgets can measure themselves
    },
    hide() { landingShown = false; sync(); },
    setStats, setMode
  };

})();
