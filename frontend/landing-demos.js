/*
 * Campus Connect - "Under the hood" interactive explainers.
 *
 *   window.LandingDemos.mount(el, name)
 *   name: 'graph' | 'trie' | 'heap' | 'jaccard' | 'hash'
 *
 * Every widget replays the same algorithm that the C++ core runs
 * (Graph.cpp, trie1.cpp, TopKRanker.cpp, JaccardMatching.cpp, DataStore.cpp)
 * on small, clearly invented sample data. No network access, no libraries
 * required (plain DOM + SVG).
 */
(function () {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var uid = 0;
  var LOOP_PAUSE = 4200;

  /* ---------------------------------------------------------------- helpers */

  function h(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function sv(tag, attrs, parent) {
    var e = document.createElementNS(NS, tag);
    if (attrs) for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }

  function tog(e, name, on) {
    if (e.classList) e.classList.toggle(name, !!on);
  }

  function clear(e) {
    while (e.firstChild) e.removeChild(e.firstChild);
  }

  function plural(n, one, many) {
    return n + ' ' + (n === 1 ? one : many);
  }

  /* ------------------------------------------------------------------ shell
   * Builds the card (badge, controls, stage, status line, caption) and the
   * player that walks through demo.steps() with a gentle loop. The demo
   * object supplies: reset(), steps() -> [{dur, run(instant)}], intro.
   */
  function mountDemo(root, spec) {
    if (root.__dsaDemo) root.__dsaDemo.destroy();

    var id = 'dsa' + (++uid);
    var mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
    var reduced = !!(mq && mq.matches);

    root.textContent = '';
    root.classList.add('dsa-demo');
    root.setAttribute('role', 'group');
    root.setAttribute('aria-label', spec.label);

    var head = h('div', 'dsa-head');
    head.appendChild(h('span', 'dsa-badge', spec.badge));
    var ctrl = h('div', 'dsa-ctrl');
    var btnReplay = h('button', 'dsa-btn', 'Replay');
    var btnPlay = h('button', 'dsa-btn', 'Pause');
    var btnStep = h('button', 'dsa-btn', 'Step');
    [btnReplay, btnPlay, btnStep].forEach(function (b) { b.type = 'button'; });
    btnReplay.setAttribute('aria-label', 'Replay the ' + spec.label + ' animation from the start');
    btnStep.setAttribute('aria-label', 'Advance the ' + spec.label + ' animation by one step');
    ctrl.appendChild(btnReplay);
    ctrl.appendChild(btnPlay);
    ctrl.appendChild(btnStep);
    head.appendChild(ctrl);

    var body = h('div', 'dsa-body');
    var status = h('p', 'dsa-status');
    status.id = id + '-status';
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', reduced ? 'polite' : 'off');
    var caption = h('p', 'dsa-caption', spec.caption);

    root.appendChild(head);
    root.appendChild(body);
    root.appendChild(status);
    root.appendChild(caption);

    var timers = [];
    var api = {
      status: function (t) { status.textContent = t; },
      later: function (fn, ms) { var t = setTimeout(fn, ms); timers.push(t); return t; },
      every: function (fn, ms) { var t = setInterval(fn, ms); timers.push(t); return t; },
      clearTimers: function () {
        timers.forEach(function (t) { clearTimeout(t); clearInterval(t); });
        timers = [];
      },
      reduced: function () { return reduced; },
      id: id,
      replay: function () { userPaused = false; syncPlay(); begin(); if (reduced) renderTo(steps.length); else sync(); },
      takeover: function () { userPaused = true; syncPlay(); cancel(); }
    };

    var demo = spec.build(body, api);

    /* Keep SVG labels readable on narrow screens: the viewBox shrinks with the
       container, so publish a counter-scale (--dsa-s) that CSS applies to
       font sizes and node radii. 1 on wide layouts, up to 1.6 on phones. */
    var svgs = body.querySelectorAll('svg');
    var sizeRo = null;
    function fitSvgs() {
      for (var i = 0; i < svgs.length; i++) {
        var w = svgs[i].getBoundingClientRect().width;
        if (w > 0) svgs[i].style.setProperty('--dsa-s', Math.min(1.6, Math.max(1, 372 / w)).toFixed(3));
      }
    }
    if (typeof ResizeObserver !== 'undefined') {
      sizeRo = new ResizeObserver(fitSvgs);
      sizeRo.observe(root);
    } else {
      window.addEventListener('resize', fitSvgs);
    }
    fitSvgs();
    var steps = [];
    var idx = 0;
    var timer = null;
    var userPaused = false;
    var visible = typeof IntersectionObserver === 'undefined';
    var io = null;

    function active() { return visible && !document.hidden && !reduced && !userPaused; }

    function cancel() {
      if (timer) clearTimeout(timer);
      timer = null;
      api.clearTimers();
    }

    function begin() {
      cancel();
      demo.reset();
      steps = demo.steps();
      idx = 0;
      api.status(demo.intro || '');
    }

    function renderTo(n) {
      cancel();
      demo.reset();
      steps = demo.steps();
      for (var i = 0; i < n && i < steps.length; i++) steps[i].run(true);
      idx = Math.min(n, steps.length);
    }

    function tick() {
      timer = null;
      if (!active()) return;
      if (idx >= steps.length) {
        timer = setTimeout(function () {
          timer = null;
          if (!active()) return;
          begin();
          timer = setTimeout(tick, 700);
        }, LOOP_PAUSE);
        return;
      }
      var st = steps[idx++];
      st.run(false);
      timer = setTimeout(tick, st.dur || 900);
    }

    function settle() {
      /* stop mid-step cleanly: rebuild the exact state reached so far */
      var had = !!timer;
      cancel();
      if (had && idx > 0) renderTo(idx);
    }

    function sync() {
      if (active()) { if (!timer) timer = setTimeout(tick, 400); }
      else if (timer) settle();
    }

    function syncPlay() {
      btnPlay.textContent = userPaused ? 'Play' : 'Pause';
      btnPlay.setAttribute('aria-label', (userPaused ? 'Play' : 'Pause') + ' the ' + spec.label + ' animation');
      btnPlay.style.display = reduced ? 'none' : '';
    }

    btnReplay.addEventListener('click', function () {
      userPaused = false;
      syncPlay();
      begin();
      if (!reduced) sync();
    });
    btnPlay.addEventListener('click', function () {
      userPaused = !userPaused;
      syncPlay();
      if (userPaused) settle(); else sync();
    });
    btnStep.addEventListener('click', function () {
      if (!userPaused && !reduced) { userPaused = true; syncPlay(); }
      settle();
      if (idx >= steps.length) begin();
      var st = steps[idx++];
      if (st) st.run(false);
    });

    function onVis() { sync(); }
    function onMq() {
      reduced = !!(mq && mq.matches);
      status.setAttribute('aria-live', reduced ? 'polite' : 'off');
      syncPlay();
      if (reduced) { cancel(); renderTo(steps.length); } else { begin(); sync(); }
    }
    document.addEventListener('visibilitychange', onVis);
    if (mq) { if (mq.addEventListener) mq.addEventListener('change', onMq); else if (mq.addListener) mq.addListener(onMq); }

    if (typeof IntersectionObserver !== 'undefined') {
      io = new IntersectionObserver(function (entries) {
        visible = entries[entries.length - 1].isIntersecting;
        sync();
      }, { threshold: 0.25 });
      io.observe(root);
    }

    syncPlay();
    steps = demo.steps();
    if (reduced) renderTo(steps.length); else begin();
    if (!reduced) sync();

    root.__dsaDemo = {
      destroy: function () {
        cancel();
        if (io) io.disconnect();
        if (sizeRo) sizeRo.disconnect(); else window.removeEventListener('resize', fitSvgs);
        document.removeEventListener('visibilitychange', onVis);
        if (mq) { if (mq.removeEventListener) mq.removeEventListener('change', onMq); else if (mq.removeListener) mq.removeListener(onMq); }
        if (demo.destroy) demo.destroy();
        root.__dsaDemo = null;
        root.textContent = '';
      }
    };
  }

  /* ============================================================== 1. GRAPH */

  var G_NODES = [
    { id: 1, x: 52, y: 150 }, { id: 2, x: 125, y: 72 }, { id: 3, x: 125, y: 150 },
    { id: 4, x: 125, y: 228 }, { id: 5, x: 212, y: 32 }, { id: 6, x: 215, y: 108 },
    { id: 7, x: 215, y: 188 }, { id: 8, x: 210, y: 258 }, { id: 9, x: 312, y: 58 },
    { id: 10, x: 312, y: 150 }, { id: 11, x: 306, y: 240 }, { id: 12, x: 46, y: 50 }
  ];
  var G_EDGES = [[1, 2], [1, 3], [1, 4], [2, 5], [2, 6], [3, 6], [3, 7], [4, 7], [4, 8],
    [2, 12], [6, 10], [7, 10], [5, 9], [9, 10], [8, 11], [10, 11]];

  /* port of Graph::suggestFriends: level-1 friends, level-2 candidates,
     mutual list per candidate, rank by mutual count desc then smaller ID */
  function suggestFriends(adj, me) {
    var out = [];
    if (!adj[me]) return out;
    var friends = {};
    adj[me].forEach(function (f) { friends[f] = true; });
    var indexOf = {};
    adj[me].forEach(function (f) {
      adj[f].forEach(function (c) {
        if (c === me || friends[c]) return;
        if (indexOf[c] === undefined) {
          indexOf[c] = out.length;
          out.push({ id: c, mutual: [f] });
        } else {
          out[indexOf[c]].mutual.push(f);
        }
      });
    });
    out.forEach(function (s) { s.mutual.sort(function (a, b) { return a - b; }); });
    out.sort(function (a, b) { return (b.mutual.length - a.mutual.length) || (a.id - b.id); });
    return out;
  }

  function buildGraph(body, api) {
    var adj = {};
    G_NODES.forEach(function (n) { adj[n.id] = []; });
    G_EDGES.forEach(function (e) { adj[e[0]].push(e[1]); adj[e[1]].push(e[0]); });
    var pos = {};
    G_NODES.forEach(function (n) { pos[n.id] = n; });
    var you = 1;

    var svg = sv('svg', {
      'class': 'dsa-svg dsa-graph-svg', viewBox: '0 0 360 288', role: 'group',
      'aria-label': 'Sample campus friendship network of twelve students'
    }, body);
    var gEdges = sv('g', null, svg), gRip = sv('g', null, svg), gBadge, gNodes = sv('g', null, svg);
    gBadge = sv('g', null, svg);

    var edgeEl = {};
    G_EDGES.forEach(function (e) {
      var a = pos[e[0]], b = pos[e[1]];
      edgeEl[Math.min(e[0], e[1]) + '-' + Math.max(e[0], e[1])] =
        sv('line', { x1: a.x, y1: a.y, x2: b.x, y2: b.y, 'class': 'dsa-edge' }, gEdges);
    });
    function ek(a, b) { return edgeEl[Math.min(a, b) + '-' + Math.max(a, b)]; }

    var nodeEl = {};
    G_NODES.forEach(function (n) {
      var g = sv('g', {
        'class': 'dsa-node', transform: 'translate(' + n.x + ',' + n.y + ')',
        tabindex: '0', role: 'button'
      }, gNodes);
      sv('circle', { r: 16, 'class': 'dsa-node-c' }, g);
      var t = sv('text', { 'class': 'dsa-node-t', 'text-anchor': 'middle', y: 3.5 }, g);
      t.textContent = 'S' + n.id;
      nodeEl[n.id] = { g: g, t: t };
      function choose() {
        if (you === n.id) return;
        you = n.id;
        api.replay();
      }
      g.addEventListener('click', choose);
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); choose(); }
      });
    });

    var list = h('ol', 'dsa-rank');
    list.setAttribute('aria-label', 'Suggested students ranked by mutual friends');
    body.appendChild(list);
    var hint = h('p', 'dsa-hint', 'Tip: click any student to make them "You" and replay.');
    body.appendChild(hint);

    function ripple(cx, cy, r, instant) {
      if (instant || !gRip.ownerDocument.createElementNS) return;
      var c = sv('circle', { cx: cx, cy: cy, r: r, 'class': 'dsa-ripple' }, gRip);
      if (c.animate) {
        var a = c.animate([{ transform: 'scale(0.05)', opacity: 0.85 }, { transform: 'scale(1)', opacity: 0 }],
          { duration: 1100, easing: 'cubic-bezier(.2,.7,.3,1)' });
        a.onfinish = function () { if (c.parentNode) c.parentNode.removeChild(c); };
      } else if (c.parentNode) { c.parentNode.removeChild(c); }
    }

    function reach(ids) {
      var m = 0;
      ids.forEach(function (i) {
        m = Math.max(m, Math.hypot(pos[i].x - pos[you].x, pos[i].y - pos[you].y));
      });
      return m + 20;
    }

    function reset() {
      clear(gRip); clear(gBadge); clear(list);
      G_NODES.forEach(function (n) {
        var g = nodeEl[n.id].g;
        g.setAttribute('class', 'dsa-node' + (n.id === you ? ' is-you' : ''));
        nodeEl[n.id].t.textContent = n.id === you ? 'You' : 'S' + n.id;
        g.setAttribute('aria-label', n.id === you ? 'S' + n.id + ', currently You' : 'Make S' + n.id + ' the You node and replay');
        g.setAttribute('aria-pressed', n.id === you ? 'true' : 'false');
      });
      Object.keys(edgeEl).forEach(function (k) { edgeEl[k].setAttribute('class', 'dsa-edge'); });
    }

    function steps() {
      var l1 = adj[you].slice();
      var sug = suggestFriends(adj, you);
      var l2 = sug.map(function (s) { return s.id; });
      var seq = [];
      var name = function (i) { return 'S' + i; };

      seq.push({ dur: 1200, run: function () {
        nodeEl[you].g.classList.add('is-pulse');
        api.status('Level 0: start BFS at ' + name(you) + '. Friends go into a hash set so "already friends?" is O(1).');
      } });

      seq.push({ dur: 1700, run: function (instant) {
        ripple(pos[you].x, pos[you].y, reach(l1), instant);
        l1.forEach(function (f) {
          nodeEl[f].g.classList.add('is-l1');
          ek(you, f).classList.add('on');
        });
        api.status('Level 1: ' + name(you) + "'s friends - " + l1.map(name).join(', ') + '.');
      } });

      seq.push({ dur: 1900, run: function (instant) {
        if (l2.length) ripple(pos[you].x, pos[you].y, reach(l1.concat(l2)), instant);
        l2.forEach(function (c) { nodeEl[c].g.classList.add('is-l2'); });
        l1.forEach(function (f) {
          l2.forEach(function (c) {
            var e = ek(f, c);
            if (e) e.classList.add('on2');
          });
        });
        G_NODES.forEach(function (n) {
          if (n.id !== you && l1.indexOf(n.id) < 0 && l2.indexOf(n.id) < 0) nodeEl[n.id].g.classList.add('is-far');
        });
        api.status(l2.length
          ? 'Level 2: friends of friends who are not already friends - ' + l2.map(name).join(', ') + '. BFS stops here.'
          : 'Level 2: nobody new beyond ' + name(you) + "'s circle, so there is nothing to suggest.");
      } });

      if (!l2.length) {
        seq.push({ dur: 1000, run: function () {
          list.appendChild(h('li', 'dsa-rank-empty', 'No suggestions for this student yet.'));
        } });
        return seq;
      }

      seq.push({ dur: 1500, run: function () {
        sug.forEach(function (s) {
          var p = pos[s.id];
          var b = sv('g', { 'class': 'dsa-badge-g', transform: 'translate(' + (p.x + 13) + ',' + (p.y - 13) + ')' }, gBadge);
          sv('circle', { r: 9, 'class': 'dsa-badge-c' }, b);
          var t = sv('text', { 'class': 'dsa-badge-t', 'text-anchor': 'middle', y: 3.2 }, b);
          t.textContent = s.mutual.length;
        });
        api.status('Count mutual friends: for each candidate, how many of your friends link to them.');
      } });

      sug.forEach(function (s, i) {
        seq.push({ dur: 1200, run: function () {
          Object.keys(edgeEl).forEach(function (k) { edgeEl[k].classList.remove('mut'); });
          Array.prototype.forEach.call(list.children, function (li) { li.classList.remove('is-new'); });
          s.mutual.forEach(function (f) { var e = ek(f, s.id); if (e) e.classList.add('mut'); });
          nodeEl[s.id].g.classList.add('is-pulse');
          var li = h('li', 'is-new');
          li.appendChild(h('span', 'dsa-rk', String(i + 1)));
          li.appendChild(h('b', null, name(s.id)));
          li.appendChild(h('span', 'dsa-rk-via',
            'via ' + plural(s.mutual.length, 'mutual friend', 'mutual friends') + ' (' + s.mutual.map(name).join(', ') + ')'));
          list.appendChild(li);
          api.status('Rank ' + (i + 1) + ': ' + name(s.id) + ' with ' + plural(s.mutual.length, 'mutual friend', 'mutual friends') +
            (i === sug.length - 1 ? '. Sorted by mutual count, ties go to the smaller ID.' : '.'));
        } });
      });

      seq.push({ dur: 600, run: function () {
        Object.keys(edgeEl).forEach(function (k) { edgeEl[k].classList.remove('mut'); });
        Array.prototype.forEach.call(list.children, function (li) { li.classList.remove('is-new'); });
      } });
      return seq;
    }

    return { reset: reset, steps: steps, intro: 'Sample campus network. Press Step, or watch BFS spread out from You.' };
  }

  /* =============================================================== 2. TRIE */

  var T_WORDS = ['java', 'javascript', 'node', 'pandas', 'python', 'pytorch', 'react', 'robotics', 'rust'];

  function buildTrie(body, api) {
    function mk(ch, parent) { return { ch: ch, kids: {}, end: false, parent: parent, depth: parent ? parent.depth + 1 : 0, id: 0 }; }
    var root = mk('', null);
    var all = [root];
    T_WORDS.forEach(function (w) {
      var cur = root;
      for (var i = 0; i < w.length; i++) {
        var c = w[i];
        if (!cur.kids[c]) { cur.kids[c] = mk(c, cur); cur.kids[c].id = all.length; all.push(cur.kids[c]); }
        cur = cur.kids[c];
      }
      cur.end = true;
    });
    function kidsOf(n) { return Object.keys(n.kids).sort().map(function (k) { return n.kids[k]; }); }

    var leaf = 0, leaves = 0;
    (function count(n) { var k = kidsOf(n); if (!k.length) leaves++; k.forEach(count); })(root);
    var step = 312 / Math.max(1, leaves - 1);
    (function place(n) {
      var k = kidsOf(n);
      if (!k.length) { n.x = 24 + leaf * step; leaf++; }
      else { k.forEach(place); n.x = (k[0].x + k[k.length - 1].x) / 2; }
      n.y = 20 + n.depth * 28;
    })(root);

    var maxDepth = 0;
    all.forEach(function (n) { maxDepth = Math.max(maxDepth, n.depth); });

    var field = h('div', 'dsa-field');
    var lab = h('label', 'dsa-field-l', 'Prefix');
    var input = h('input', 'dsa-input');
    input.type = 'text';
    input.id = api.id + '-in';
    input.maxLength = 24;
    input.placeholder = 'try: ro';
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('autocapitalize', 'off');
    input.setAttribute('spellcheck', 'false');
    input.setAttribute('aria-label', 'Type a prefix or several words to search the sample trie');
    lab.htmlFor = input.id;
    field.appendChild(lab);
    field.appendChild(input);
    body.appendChild(field);

    var svg = sv('svg', {
      'class': 'dsa-svg dsa-trie-svg', viewBox: '0 0 360 ' + (40 + maxDepth * 28), role: 'img',
      'aria-label': 'Trie of sample keywords: ' + T_WORDS.join(', ')
    }, body);
    var gE = sv('g', null, svg), gN = sv('g', null, svg);
    var tx = sv('text', { x: 336, y: 24, 'class': 'dsa-trie-root-t', 'text-anchor': 'end' }, svg);
    tx.textContent = '';
    all.forEach(function (n) {
      if (n.parent) {
        n.eEl = sv('line', { x1: n.parent.x, y1: n.parent.y, x2: n.x, y2: n.y, 'class': 'dsa-edge' }, gE);
      }
      n.gEl = sv('g', { 'class': 'dsa-tn' + (n.end ? ' is-end' : ''), transform: 'translate(' + n.x + ',' + n.y + ')' }, gN);
      if (n.end) sv('circle', { r: 13.5, 'class': 'dsa-tn-ring' }, n.gEl);
      sv('circle', { r: 10.5, 'class': 'dsa-tn-c' }, n.gEl);
      var t = sv('text', { 'class': 'dsa-tn-t', 'text-anchor': 'middle', y: 3.5 }, n.gEl);
      t.textContent = n.parent ? n.ch : '∅';
    });

    var out = h('div', 'dsa-trie-out');
    out.setAttribute('aria-label', 'Completions');
    body.appendChild(out);
    var legend = h('p', 'dsa-hint');
    legend.appendChild(document.createTextNode('Double ring = end of a word. Children are kept sorted (std::map), so completions come out alphabetical.'));
    body.appendChild(legend);

    function walk(word) {
      var cur = root, path = [root], ok = true;
      for (var i = 0; i < word.length; i++) {
        var nx = cur.kids[word[i]];
        if (!nx) { ok = false; break; }
        cur = nx; path.push(cur);
      }
      return { node: cur, path: path, ok: ok, used: path.length - 1 };
    }
    function collect(n, pre, resArr, sub) {
      sub.push(n);
      if (n.end) resArr.push(pre);
      kidsOf(n).forEach(function (k) { collect(k, pre + k.ch, resArr, sub); });
    }

    function neutral() {
      all.forEach(function (n) { n.gEl.setAttribute('class', 'dsa-tn' + (n.end ? ' is-end' : '')); if (n.eEl) n.eEl.setAttribute('class', 'dsa-edge'); });
      clear(out);
      out.appendChild(h('p', 'dsa-trie-empty', 'Completions appear here.'));
    }

    function show(raw) {
      var words = raw.toLowerCase().split(/\s+/).filter(Boolean);
      if (!words.length) { neutral(); api.status('Type a prefix: the trie follows one edge per letter.'); return; }
      all.forEach(function (n) { n.gEl.setAttribute('class', 'dsa-tn' + (n.end ? ' is-end' : '')); if (n.eEl) n.eEl.setAttribute('class', 'dsa-edge'); });
      clear(out);
      var msgs = [];
      words.forEach(function (w, wi) {
        var r = walk(w);
        r.path.forEach(function (n, i) {
          n.gEl.classList.add('on-path');
          if (n.eEl) n.eEl.classList.add('on');
        });
        var row = h('div', 'dsa-trie-row');
        row.appendChild(h('span', 'dsa-trie-lbl', '"' + w + '"'));
        if (!r.ok) {
          r.node.gEl.classList.add('is-miss');
          row.appendChild(h('span', 'dsa-trie-none', 'no edge for "' + w[r.used] + '": 0 completions'));
          msgs.push('"' + w + '": stuck after ' + plural(r.used, 'edge', 'edges') + ', so no word starts with it');
        } else {
          r.node.gEl.classList.add('on-end');
          var res = [], sub = [];
          collect(r.node, w, res, sub);
          sub.forEach(function (n) { if (n !== r.node) { n.gEl.classList.add('in-sub'); if (n.eEl) n.eEl.classList.add('in-sub'); } });
          var ul = h('span', 'dsa-chips');
          res.forEach(function (x) { ul.appendChild(h('span', 'dsa-chip dsa-chip-mono', x)); });
          if (!res.length) ul.appendChild(h('span', 'dsa-trie-none', 'prefix exists, but no complete word yet'));
          row.appendChild(ul);
          if (wi === words.length - 1) {
            msgs.push('"' + w + '": ' + plural(r.used, 'edge', 'edges') + ' walked (O(P)), then DFS below finds ' + plural(res.length, 'word', 'words') + ' in alphabetical order');
          } else {
            msgs.push('"' + w + '": ' + plural(r.used, 'edge', 'edges') + ' walked');
          }
        }
        out.appendChild(row);
      });
      if (words.length > 1) {
        out.appendChild(h('p', 'dsa-trie-and', 'Several words = AND: each word is its own prefix lookup, and a post must match all of them.'));
      }
      api.status(msgs.join(' | '));
    }

    function sanitize(v) { return v.replace(/[^a-zA-Z0-9 ]/g, '').replace(/^\s+/, ''); }
    function onInput() {
      var v = sanitize(input.value);
      if (v !== input.value) input.value = v;
      api.takeover();
      show(v);
    }
    input.addEventListener('input', onInput);

    var script = ['p', 'py', 'pyt'];

    return {
      intro: 'Watch the prefix "py" walk down the trie, or type your own.',
      reset: function () { input.value = ''; neutral(); },
      steps: function () {
        var s = [{ dur: 900, run: function () { api.status('A trie stores one letter per node. Searching a prefix = follow edges.'); } }];
        script.forEach(function (p) {
          s.push({ dur: 1500, run: function () { input.value = p; show(p); } });
        });
        return s;
      },
      destroy: function () { input.removeEventListener('input', onInput); }
    };
  }

  /* =============================================================== 3. HEAP */

  var H_K = 4;
  var H_CANDS = [
    { id: 1, s: 42 }, { id: 2, s: 67 }, { id: 3, s: 25 }, { id: 4, s: 58 }, { id: 5, s: 31 },
    { id: 6, s: 80 }, { id: 7, s: 31 }, { id: 8, s: 12 }, { id: 9, s: 72 }, { id: 10, s: 49 }
  ];
  var H_POS = [{ x: 180, y: 30 }, { x: 105, y: 88 }, { x: 255, y: 88 }, { x: 62, y: 146 }];

  /* mirrors TopKRanker::getTopK: bounded min-heap with the worst on top;
     tie-break = higher score wins, then smaller ID (rankedBetter) */
  function simulateHeap(cands, k) {
    var heap = [], snaps = [], status = cands.map(function () { return 'pending'; });
    var swaps = 0, seen = 0, curIn = null, curEv = null;
    function better(a, b) { return a.s !== b.s ? a.s > b.s : a.id < b.id; }
    function nm(c) { return 'S' + c.id + ' (' + c.s + ')'; }
    function snap(o) {
      snaps.push({
        heap: heap.slice(), status: status.slice(), swaps: swaps, seen: seen,
        incoming: curIn, evicted: curEv, hl: o.hl || [], msg: o.msg, dur: o.dur || 800, result: o.result || null
      });
    }
    function swap(i, j) { var t = heap[i]; heap[i] = heap[j]; heap[j] = t; swaps++; }
    function up(i) {
      while (i > 0) {
        var p = (i - 1) >> 1;
        if (better(heap[p], heap[i])) {
          var m = nm(heap[i]) + ' is weaker than its parent ' + nm(heap[p]) + ': swap up';
          swap(p, i);
          snap({ hl: [p, i], msg: m, dur: 850 });
          i = p;
        } else break;
      }
    }
    function down(i) {
      for (;;) {
        var n = heap.length, l = 2 * i + 1, r = l + 1, w = i;
        if (l < n && better(heap[w], heap[l])) w = l;
        if (r < n && better(heap[w], heap[r])) w = r;
        if (w === i) break;
        var m = nm(heap[i]) + ' is stronger than child ' + nm(heap[w]) + ': swap down';
        swap(i, w);
        snap({ hl: [i, w], msg: m, dur: 850 });
        i = w;
      }
    }
    cands.forEach(function (c) {
      seen++; curIn = c; curEv = null;
      status[c.id - 1] = 'current';
      if (heap.length < k) {
        heap.push(c); status[c.id - 1] = 'kept';
        snap({ hl: [heap.length - 1], msg: nm(c) + ' arrives, heap has room (' + (heap.length - 1) + '/' + k + '): push at the end, sift up', dur: 900 });
        up(heap.length - 1);
      } else if (!better(c, heap[0])) {
        status[c.id - 1] = 'dropped';
        snap({ hl: [0], msg: nm(c) + ' vs weakest kept ' + nm(heap[0]) + ': not better' +
          (c.s === heap[0].s ? ' (tie, larger ID loses)' : '') + ', skip in O(1)', dur: 1300 });
      } else {
        snap({ hl: [0], msg: nm(c) + ' beats the root ' + nm(heap[0]) + ': evict the root', dur: 1000 });
        var ev = heap[0];
        status[ev.id - 1] = 'evicted';
        curEv = ev;
        var last = heap.pop();
        if (heap.length) { heap[0] = last; snap({ hl: [0], msg: 'pop: last item ' + nm(last) + ' moves to the root', dur: 850 }); down(0); }
        heap.push(c); status[c.id - 1] = 'kept';
        snap({ hl: [heap.length - 1], msg: 'push ' + nm(c) + ' at the end, sift up (' + Math.ceil(Math.log2(k)) + ' swaps at most)', dur: 850 });
        up(heap.length - 1);
      }
    });
    curIn = null; curEv = null;
    var res = heap.slice().sort(function (a, b) { return better(a, b) ? -1 : 1; });
    snap({ result: res, msg: 'Done: heap drained worst to best and reversed gives the Top-' + k + ', best first.', dur: 2600 });
    return snaps;
  }

  function buildHeap(body, api) {
    var N = H_CANDS.length, K = H_K;
    var snaps = simulateHeap(H_CANDS, K);
    var logk = Math.ceil(Math.log2(K));

    var meta = h('p', 'dsa-meta');
    meta.innerHTML = '<span>N = <b>' + N + '</b> candidates</span><span>k = <b>' + K + '</b></span><span>swaps <b data-r="sw">0</b></span>';
    body.appendChild(meta);

    var stream = h('div', 'dsa-stream');
    stream.setAttribute('aria-label', 'Candidates arriving, with match scores');
    var chipEl = H_CANDS.map(function (c) {
      var e = h('span', 'dsa-sc');
      e.appendChild(h('i', null, 'S' + c.id));
      e.appendChild(h('b', null, String(c.s)));
      stream.appendChild(e);
      return e;
    });
    body.appendChild(stream);

    var svg = sv('svg', { 'class': 'dsa-svg dsa-heap-svg', viewBox: '0 0 360 182', role: 'img', 'aria-label': 'Min-heap of the best four candidates so far, weakest at the root' }, body);
    var gE = sv('g', null, svg), gS = sv('g', null, svg), gN = sv('g', null, svg);
    H_POS.forEach(function (p) { sv('circle', { cx: p.x, cy: p.y, r: 24, 'class': 'dsa-slot' }, gS); });
    var edges = [[0, 1], [0, 2], [1, 3]].map(function (p) {
      return sv('line', { 'class': 'dsa-edge', x1: H_POS[p[0]].x, y1: H_POS[p[0]].y, x2: H_POS[p[1]].x, y2: H_POS[p[1]].y }, gE);
    });
    var rootTag = sv('text', { x: 212, y: 35, 'class': 'dsa-heap-tag' }, svg);
    rootTag.textContent = '← weakest kept';
    var nodeEl = {};
    H_CANDS.forEach(function (c) {
      var g = sv('g', { 'class': 'dsa-hn', transform: 'translate(180,-30)' }, gN);
      sv('circle', { r: 24, 'class': 'dsa-hn-c' }, g);
      var a = sv('text', { 'class': 'dsa-hn-id', 'text-anchor': 'middle', y: -3 }, g); a.textContent = 'S' + c.id;
      var b = sv('text', { 'class': 'dsa-hn-sc', 'text-anchor': 'middle', y: 12 }, g); b.textContent = String(c.s);
      nodeEl[c.id] = { g: g, placed: false };
    });

    var arr = h('div', 'dsa-arr');
    arr.setAttribute('aria-label', 'Heap stored as an array');
    var cells = [];
    for (var i = 0; i < K; i++) {
      var cell = h('span', 'dsa-cell');
      cell.appendChild(h('small', null, '[' + i + ']'));
      cell.appendChild(h('b', null, '—'));
      arr.appendChild(cell); cells.push(cell);
    }
    var evicted = h('span', 'dsa-evicted', 'evicted: —');
    arr.appendChild(evicted);
    body.appendChild(arr);

    var res = h('ol', 'dsa-rank dsa-rank-top');
    res.setAttribute('aria-label', 'Final Top-K, best first');
    body.appendChild(res);

    var why = h('p', 'dsa-hint');
    why.textContent = 'The heap never holds more than k = ' + K + ' items, so each push or pop costs at most log₂ ' + K + ' = ' + logk +
      ' swaps. N candidates × log k = O(N log k), versus O(N log N) to sort all of them.';
    body.appendChild(why);

    function render(s) {
      meta.querySelector('[data-r="sw"]').textContent = s ? s.swaps : 0;
      H_CANDS.forEach(function (c, i) {
        var st = s ? s.status[i] : 'pending';
        chipEl[i].setAttribute('class', 'dsa-sc is-' + st);
      });
      var inHeap = {};
      if (s) s.heap.forEach(function (c, i) { inHeap[c.id] = i; });
      H_CANDS.forEach(function (c) {
        var n = nodeEl[c.id], i = inHeap[c.id];
        if (i === undefined) {
          n.g.classList.remove('is-hl'); n.g.classList.add('is-gone');
          if (n.placed) { /* leave transform: it fades out in place */ }
          return;
        }
        var p = H_POS[i];
        if (!n.placed) {
          n.g.classList.add('no-tr');
          n.g.setAttribute('transform', 'translate(' + p.x + ',-30)');
          n.g.getBoundingClientRect();
          n.g.classList.remove('no-tr');
          n.placed = true;
        }
        n.g.classList.remove('is-gone');
        n.g.setAttribute('transform', 'translate(' + p.x + ',' + p.y + ')');
        tog(n.g, 'is-hl', s.hl.indexOf(i) >= 0);
      });
      var len = s ? s.heap.length : 0;
      edges.forEach(function (e, i) { tog(e, 'is-live', i + 1 < len); });
      
      for (var q = 0; q < K; q++) {
        var it = s && s.heap[q];
        cells[q].lastChild.textContent = it ? 'S' + it.id + ' · ' + it.s : '—';
        tog(cells[q], 'is-hl', s && s.hl.indexOf(q) >= 0);
        tog(cells[q], 'is-empty', !it);
      }
      evicted.textContent = 'evicted: ' + (s && s.evicted ? 'S' + s.evicted.id + ' · ' + s.evicted.s : '—');
      tog(evicted, 'is-on', s && s.evicted);
      clear(res);
      if (s && s.result) {
        s.result.forEach(function (c, i) {
          var li = h('li', 'is-new');
          li.appendChild(h('span', 'dsa-rk', String(i + 1)));
          li.appendChild(h('b', null, 'S' + c.id));
          li.appendChild(h('span', 'dsa-rk-via', 'match score ' + c.s));
          res.appendChild(li);
        });
      }
      tog(svg, 'is-final', s && s.result);
    }

    return {
      intro: 'Candidates stream in one by one; the heap keeps only the best ' + K + '.',
      reset: function () { render(null); },
      steps: function () {
        return snaps.map(function (s) {
          return { dur: s.dur, run: function () { render(s); api.status(s.msg); } };
        });
      }
    };
  }

  /* ============================================================ 4. JACCARD */

  var J_POOL = [
    { k: 'python', l: 'Python', kind: 'skill', r: 'AB' },
    { k: 'dsa', l: 'DSA', kind: 'skill', r: 'AB' },
    { k: 'ml', l: 'ML', kind: 'skill', r: 'AB' },
    { k: 'react', l: 'React', kind: 'skill', r: 'A' },
    { k: 'robotics', l: 'Robotics', kind: 'interest', r: 'A' },
    { k: 'music', l: 'Music', kind: 'interest', r: 'A' },
    { k: 'node', l: 'Node.js', kind: 'skill', r: 'B' },
    { k: 'chess', l: 'Chess', kind: 'interest', r: 'B' },
    { k: 'design', l: 'Design', kind: 'interest', r: 'B' }
  ];

  function buildJaccard(body, api) {
    var items = J_POOL.map(function (p) { return { k: p.k, l: p.l, kind: p.kind, r: p.r }; });
    var mode = 'split', level = 0, firstLayout = true;

    var stage = h('div', 'dsa-j');
    stage.setAttribute('data-mode', 'split');
    var lblA = h('span', 'dsa-j-lbl dsa-j-lbl-a', 'Student A');
    var lblB = h('span', 'dsa-j-lbl dsa-j-lbl-b', 'Student B');
    var vA = h('span', 'dsa-j-venn dsa-j-venn-a');
    var vB = h('span', 'dsa-j-venn dsa-j-venn-b');
    var cA = h('span', 'dsa-j-col dsa-j-col-a', 'only A');
    var cM = h('span', 'dsa-j-col dsa-j-col-m', 'A ∩ B');
    var cB = h('span', 'dsa-j-col dsa-j-col-b', 'only B');
    [vA, vB, lblA, lblB, cA, cM, cB].forEach(function (e) { stage.appendChild(e); });
    items.forEach(function (it, i) {
      it.ea = h('button', 'dsa-chip dsa-jc dsa-jc-' + it.kind, it.l);
      it.eb = h('button', 'dsa-chip dsa-jc dsa-jc-' + it.kind, it.l);
      [it.ea, it.eb].forEach(function (e) { e.type = 'button'; });
      stage.appendChild(it.ea);
      stage.appendChild(it.eb);
      var fire = function () { cycle(it); };
      it.ea.addEventListener('click', fire);
      it.eb.addEventListener('click', fire);
    });
    body.appendChild(stage);

    var legend = h('p', 'dsa-hint dsa-legend');
    legend.innerHTML = '<span class="dsa-key dsa-key-skill"></span>skill <span class="dsa-key dsa-key-interest"></span>interest. ' +
      'Both are lowercased and merged into one set per student, so "DSA" = "dsa". Tap a chip to move it between A, both and B.';
    body.appendChild(legend);

    var formula = h('div', 'dsa-formula');
    formula.setAttribute('aria-label', 'Jaccard formula');
    formula.innerHTML =
      '<span class="f-name">Jaccard</span> = ' +
      '<span class="f-n">|A∩B|</span> / <span class="f-d">|A∪B|</span>' +
      ' = <span class="f-nv"></span> / <span class="f-dv"></span> = <b class="f-sc"></b>';
    body.appendChild(formula);
    var gauge = h('div', 'dsa-gauge');
    var fill = h('span', 'dsa-gauge-f');
    gauge.appendChild(fill);
    body.appendChild(gauge);

    function counts() {
      var a = 0, ab = 0, b = 0;
      items.forEach(function (it) { if (it.r === 'A') a++; else if (it.r === 'AB') ab++; else b++; });
      return { a: a, ab: ab, b: b, union: a + ab + b };
    }

    function describe(it) {
      var where = it.r === 'AB' ? 'in both sets' : it.r === 'A' ? 'only in A' : 'only in B';
      return it.l + ', ' + where + '. Activate to change.';
    }

    function pack(list, W, y0, pitch) {
      var x = 0, y = y0;
      list.forEach(function (e) {
        var w = e.offsetWidth;
        if (x > 0 && x + w > W) { x = 0; y += pitch; }
        e.__x = Math.max(0, Math.min(x, W - w)); e.__y = y; x += w + 6;
      });
      return y + pitch;
    }

    function layout() {
      var W = stage.clientWidth;
      if (!W) return;
      var pitch = 30, put = function (e, x, y, vis) {
        e.style.transform = 'translate(' + Math.round(x) + 'px,' + Math.round(y) + 'px)';
        e.style.opacity = vis ? 1 : 0;
        e.style.pointerEvents = vis ? 'auto' : 'none';
        e.tabIndex = vis ? 0 : -1;
        e.setAttribute('aria-hidden', vis ? 'false' : 'true');
      };
      var inA = [], inB = [], colA = [], colM = [], colB = [];
      items.forEach(function (it) {
        if (it.r !== 'B') inA.push(it.ea);
        if (it.r !== 'A') inB.push(it.eb);
      });
      var endA = pack(inA, W, 22, pitch);
      var yB = endA + 10;
      var endB = pack(inB, W, yB + 22, pitch);
      var splitPos = {};
      inA.forEach(function (e) { splitPos[e.__id || (e.__id = ++uid)] = [e.__x, e.__y]; });
      inB.forEach(function (e) { splitPos[e.__id || (e.__id = ++uid)] = [e.__x, e.__y]; });
      var splitH = endB;

      var cw = Math.floor((W - 12) / 3);
      var ys = { a: 26, m: 26, b: 26 };
      var mergePos = {};
      items.forEach(function (it) {
        var col = it.r === 'A' ? 'a' : it.r === 'AB' ? 'm' : 'b';
        var x = col === 'a' ? 0 : col === 'm' ? cw + 6 : 2 * (cw + 6);
        var cwid = it.ea.offsetWidth;
        mergePos[it.k] = [Math.max(0, Math.min(x, W - cwid)), ys[col]];
        ys[col] += pitch;
      });
      var mergeH = Math.max(ys.a, ys.m, ys.b) + 4;
      var H = Math.max(splitH, mergeH, 170);
      stage.style.height = H + 'px';

      var split = mode === 'split';
      var show;
      items.forEach(function (it) {
        var mp = mergePos[it.k];
        if (split) {
          var pa = splitPos[it.ea.__id], pb = splitPos[it.eb.__id];
          put(it.ea, pa ? pa[0] : mp[0], pa ? pa[1] : mp[1], !!pa && it.r !== 'B');
          put(it.eb, pb ? pb[0] : mp[0], pb ? pb[1] : mp[1], !!pb && it.r !== 'A');
        } else {
          put(it.ea, mp[0], mp[1], it.r !== 'B');
          put(it.eb, mp[0], mp[1], it.r === 'B');
        }
        var primary = (it.r === 'B') ? it.eb : it.ea;
        if (split) primary = null;
        tog(it.ea, 'is-ab', it.r === 'AB');
        tog(it.eb, 'is-ab', it.r === 'AB');
        var lab = describe(it);
        it.ea.setAttribute('aria-label', lab);
        it.eb.setAttribute('aria-label', lab);
      });
      cA.style.transform = 'translate(0px,0px)';
      cM.style.transform = 'translate(' + (cw + 6) + 'px,0px)';
      cB.style.transform = 'translate(' + (2 * (cw + 6)) + 'px,0px)';
      cA.style.width = cM.style.width = cB.style.width = cw + 'px';
      lblA.style.transform = 'translate(0px,0px)';
      lblB.style.transform = 'translate(0px,' + (yB) + 'px)';
      vA.style.width = vB.style.width = Math.round(W * 0.64) + 'px';
      vA.style.height = vB.style.height = (H - 4) + 'px';
      vB.style.transform = 'translateX(' + Math.round(W * 0.36) + 'px)';
      if (firstLayout) {
        stage.classList.add('no-tr');
        stage.getBoundingClientRect();
        requestAnimationFrame(function () { stage.classList.remove('no-tr'); });
        firstLayout = false;
      }
    }

    function formulaView() {
      var c = counts();
      var sc = c.union ? c.ab / c.union : 0;
      tog(formula, 'l2', level >= 2);
      tog(formula, 'l3', level >= 3);
      tog(formula, 'l4', level >= 4);
      formula.querySelector('.f-nv').textContent = c.ab;
      formula.querySelector('.f-dv').textContent = c.union;
      formula.querySelector('.f-sc').textContent = sc.toFixed(2);
      fill.style.width = (level >= 4 ? Math.round(sc * 100) : 0) + '%';
      stage.setAttribute('data-hl', level === 2 ? 'int' : level === 3 ? 'union' : '');
      return c;
    }

    function setMode(m) {
      mode = m;
      stage.setAttribute('data-mode', m);
      layout();
    }

    function cycle(it) {
      api.takeover();
      var order = ['A', 'AB', 'B'];
      it.r = order[(order.indexOf(it.r) + 1) % 3];
      level = 4;
      setMode('merge');
      var c = formulaView();
      api.status('Now |A∩B| = ' + c.ab + ' and |A∪B| = ' + c.union + ', so the score is ' + (c.union ? (c.ab / c.union).toFixed(2) : '0.00') + '.');
    }

    var onResize = function () { layout(); };
    var ro = null;
    if (typeof ResizeObserver !== 'undefined') { ro = new ResizeObserver(onResize); ro.observe(stage); }
    else window.addEventListener('resize', onResize);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(function () { if (stage.isConnected) layout(); });

    return {
      intro: 'Two students, each with skills and interests. How similar are they?',
      reset: function () { level = 0; formulaView(); setMode('split'); },
      steps: function () {
        return [
          { dur: 1700, run: function () { level = 0; formulaView(); setMode('split'); api.status('Each student has a set of skills and interests (lowercased, duplicates removed).'); } },
          { dur: 1900, run: function () { setMode('merge'); api.status('Matching items slide together: those are the intersection.'); } },
          { dur: 1500, run: function () { level = 2; var c = formulaView(); api.status('Intersection: ' + c.ab + ' items appear in both sets.'); } },
          { dur: 1500, run: function () { level = 3; var c = formulaView(); api.status('Union: ' + c.union + ' distinct items between the two (shared items counted once).'); } },
          { dur: 2400, run: function () { level = 4; var c = formulaView(); api.status('Score = ' + c.ab + ' / ' + c.union + ' = ' + (c.union ? (c.ab / c.union).toFixed(2) : '0.00') + '. 0 means nothing in common, 1 means identical sets.'); } }
        ];
      },
      destroy: function () { if (ro) ro.disconnect(); else window.removeEventListener('resize', onResize); }
    };
  }

  /* ============================================================== 5. HASH */

  var HS_SKILLS = ['python', 'java', 'react', 'sql', 'dsa', 'ml', 'robotics', 'figma'];
  var HS_CODE = { p: 'python', j: 'java', r: 'react', s: 'sql', d: 'dsa', m: 'ml', o: 'robotics', f: 'figma' };
  var HS_STUDENTS = ['pd', 'js', 'rf', 'mp', 'ds', 'oj', 'rs', 'pf', 'md', 'jr', 'os', 'fd',
    'pm', 'sj', 'ro', 'dm', 'fs', 'jd', 'rm', 'of', 'pr', 'sd', 'jo', 'mf'].map(function (c) {
    return [HS_CODE[c[0]], HS_CODE[c[1]]];
  });
  var HS_BUCKETS = 7;

  function hsHash(s) {
    var x = 0;
    for (var i = 0; i < s.length; i++) x = (x * 31 + s.charCodeAt(i)) >>> 0;
    return x % HS_BUCKETS;
  }

  function buildHash(body, api) {
    var key = 'python';
    var index = {};
    HS_STUDENTS.forEach(function (sk, i) {
      sk.forEach(function (k) { (index[k] = index[k] || []).push(i + 1); });
    });
    var chains = [];
    for (var b = 0; b < HS_BUCKETS; b++) chains.push([]);
    HS_SKILLS.forEach(function (k) { chains[hsHash(k)].push(k); });
    var N = HS_STUDENTS.length;

    var picker = h('div', 'dsa-picker');
    picker.setAttribute('role', 'group');
    picker.setAttribute('aria-label', 'Choose a skill to look up');
    picker.appendChild(h('span', 'dsa-field-l', 'Find'));
    var pbtn = {};
    HS_SKILLS.forEach(function (k) {
      var bt = h('button', 'dsa-chip dsa-pick', k);
      bt.type = 'button';
      bt.addEventListener('click', function () { if (key !== k) { key = k; api.replay(); } else api.replay(); });
      picker.appendChild(bt); pbtn[k] = bt;
    });
    body.appendChild(picker);

    var cols = h('div', 'dsa-hs');
    var pl = h('div', 'dsa-hs-panel dsa-hs-lin');
    var ph = h('div', 'dsa-hs-panel dsa-hs-hash');
    cols.appendChild(pl); cols.appendChild(ph);
    body.appendChild(cols);

    pl.appendChild(h('h4', null, 'Linear scan'));
    var lc = h('p', 'dsa-hs-count');
    var lcN = h('b', null, '0');
    lc.appendChild(lcN); lc.appendChild(document.createTextNode(' of ' + N + ' students checked'));
    pl.appendChild(lc);
    var grid = h('div', 'dsa-hs-grid');
    grid.setAttribute('aria-label', 'All students, scanned one by one');
    var cell = [];
    for (var i = 0; i < N; i++) {
      var c = h('span', 'dsa-hs-cell');
      c.title = 'Student ' + (i + 1);
      c.textContent = String(i + 1);
      grid.appendChild(c); cell.push(c);
    }
    pl.appendChild(grid);

    ph.appendChild(h('h4', null, 'Inverted index'));
    var hc = h('p', 'dsa-hs-count');
    var hcN = h('b', null, '0');
    hc.appendChild(hcN); hc.appendChild(document.createTextNode(' steps to find the bucket'));
    ph.appendChild(hc);
    var hline = h('p', 'dsa-hs-hash-line', '');
    ph.appendChild(hline);
    var tbl = h('div', 'dsa-hs-tbl');
    tbl.setAttribute('aria-label', 'Hash buckets: skill to student IDs');
    var rows = [];
    chains.forEach(function (ch, bi) {
      var row = h('div', 'dsa-hs-row');
      row.appendChild(h('span', 'dsa-hs-b', String(bi)));
      var ent = h('span', 'dsa-hs-ent');
      ch.forEach(function (k) {
        var e = h('span', 'dsa-hs-e');
        e.setAttribute('data-k', k);
        e.appendChild(h('i', null, k));
        e.appendChild(h('b', null, index[k].join(' ')));
        ent.appendChild(e);
      });
      if (!ch.length) ent.appendChild(h('span', 'dsa-hs-empty', 'empty'));
      row.appendChild(ent);
      tbl.appendChild(row); rows.push(row);
    });
    ph.appendChild(tbl);

    var result = h('p', 'dsa-hs-result');
    body.appendChild(result);
    var note = h('p', 'dsa-hint', 'Sample hash: 31-multiplier string hash mod ' + HS_BUCKETS + ' buckets (the C++ side uses std::unordered_map; the same idea also indexes interests and departments).');
    body.appendChild(note);

    function hitsOf(k) { var o = []; HS_STUDENTS.forEach(function (sk, i) { if (sk.indexOf(k) >= 0) o.push(i); }); return o; }

    function locateSteps() { var bi = hsHash(key); return 1 + chains[bi].indexOf(key) + 1; }

    function reset() {
      lcN.textContent = '0'; hcN.textContent = '0';
      cell.forEach(function (c) { c.setAttribute('class', 'dsa-hs-cell'); });
      rows.forEach(function (r) { r.setAttribute('class', 'dsa-hs-row'); });
      Array.prototype.forEach.call(tbl.querySelectorAll('.dsa-hs-e'), function (e) { e.setAttribute('class', 'dsa-hs-e'); });
      hline.textContent = '';
      result.textContent = '';
      HS_SKILLS.forEach(function (k) { tog(pbtn[k], 'is-on', k === key); pbtn[k].setAttribute('aria-pressed', k === key ? 'true' : 'false'); });
    }

    function hashPart() {
      var bi = hsHash(key), pos = chains[bi].indexOf(key);
      hline.textContent = 'hash("' + key + '") mod ' + HS_BUCKETS + ' = ' + bi;
      rows[bi].classList.add('is-hit');
      tbl.querySelector('.dsa-hs-e[data-k="' + key + '"]').classList.add('is-hit');
      hcN.textContent = String(1 + pos + 1);
      return bi;
    }

    function scanPart(upTo) {
      var hits = hitsOf(key);
      for (var i = 0; i < N; i++) {
        var c = cell[i];
        c.className = 'dsa-hs-cell' + (i < upTo ? ' is-seen' : '') + (i < upTo && hits.indexOf(i) >= 0 ? ' is-found' : '');
      }
      lcN.textContent = String(upTo);
    }

    function finalText() {
      var m = hitsOf(key).length;
      result.textContent = '"' + key + '": ' + plural(m, 'student', 'students') + '. Linear scan: ' + N + ' checks. Hash index: ' +
        locateSteps() + ' steps to land on the bucket, then it just reads the ' + plural(m, 'ID', 'IDs') + ' (the answer itself).';
    }

    return {
      intro: 'Lookup a skill two ways: scan every student, or hash straight to its bucket.',
      reset: reset,
      steps: function () {
        return [
          { dur: 1100, run: function () { api.status('Question: which students have the skill "' + key + '"?'); } },
          { dur: 2300, run: function (instant) {
            api.status('Left: check students one by one. Right: hash the key and jump to its bucket.');
            if (instant) { hashPart(); scanPart(N); return; }
            var t = 0, iv = api.every(function () {
              t++;
              scanPart(Math.min(t, N));
              if (t === 3) hashPart();
              if (t >= N) clearInterval(iv);
            }, 70);
          } },
          { dur: 2800, run: function () { hashPart(); scanPart(N); finalText(); api.status('Same answer. ' + N + ' checks versus ' + locateSteps() + ' steps, and the gap grows with every new student (O(n) vs O(1) average).'); } }
        ];
      }
    };
  }

  /* -------------------------------------------------------------- registry */

  var REG = {
    graph: {
      label: 'Friend suggestions: breadth-first search on a sample graph',
      badge: 'BFS · O(V + E)',
      caption: 'A sample campus network. BFS spreads from You, then ranks friends-of-friends by mutual friends.',
      build: buildGraph
    },
    trie: {
      label: 'Keyword search: prefix walk down a trie',
      badge: 'Trie · O(P + output)',
      caption: 'Each letter is one edge. The path down the trie is the prefix; the subtree below it is every completion.',
      build: buildTrie
    },
    heap: {
      label: 'Top-K matching: bounded min-heap',
      badge: 'Min-heap · O(N log k)',
      caption: 'A stream of match scores meets a size-k heap whose root is the weakest of the current best k.',
      build: buildHeap
    },
    jaccard: {
      label: 'Skill match score: Jaccard similarity',
      badge: 'Jaccard · |A∩B| / |A∪B|',
      caption: 'Two students’ skills and interests become sets; the score is shared items over all distinct items.',
      build: buildJaccard
    },
    hash: {
      label: 'Fast lookup: hash index versus linear scan',
      badge: 'Hash map · O(1) avg',
      caption: 'An inverted index maps skill to student IDs, so a lookup jumps to one bucket instead of scanning everyone.',
      build: buildHash
    }
  };

  window.LandingDemos = {
    mount: function (el, name) {
      try {
        if (!el || !REG[name]) return false;
        mountDemo(el, REG[name]);
        return true;
      } catch (err) {
        if (window.console && console.error) console.error('LandingDemos: could not mount "' + name + '"', err);
        if (el) {
          el.textContent = '';
          var p = document.createElement('p');
          p.className = 'dsa-fallback';
          p.textContent = (REG[name] ? REG[name].caption : '');
          el.appendChild(p);
        }
        return false;
      }
    }
  };
})();
