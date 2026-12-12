/* ==========================================================================
   Campus Connect - personal profiles
   Avatars, the profile page (#/u/<handle>) and the "Edit profile" editor with
   in-browser crop. Loaded after app.js and uses its globals (State, API,
   escapeHtml, nameHtml, ...). Every piece of user text goes through escapeHtml.
   The local C++ server has no handle/bio/links/avatarUrl: everything below
   falls back to monogram avatars and #/u/id/<id> links, and the editor hides
   the fields that server cannot store.
   ========================================================================== */

// --- Avatars ---------------------------------------------------------------
const AVATAR_URL_RE = /^\/api\/avatars\/[0-9a-f]{32}$/;
const AVATAR_SIZES = ['xs', 'sm', 'md', 'lg', 'xl'];

// Accepts a student object or a student id; newer data from State wins.
function resolveStudent(s) {
  if (s == null) return {};
  const id = typeof s === 'object' ? s.id : s;
  const known = State.students.find(x => x.id === id);
  return known || (typeof s === 'object' ? s : { id });
}

function monogram(name, size) {
  const words = String(name || '?').trim().split(/\s+/).filter(Boolean);
  const two = size === 'lg' || size === 'xl';
  const letters = two && words.length > 1 ? words[0][0] + words[1][0] : (words[0] || '?')[0];
  return letters.toUpperCase();
}

// Round photo, or a gradient monogram when there is no photo (or it fails to load).
function avatarHtml(student, size = 'md') {
  const s = resolveStudent(student);
  if (!AVATAR_SIZES.includes(size)) size = 'md';
  const url = typeof s.avatarUrl === 'string' && AVATAR_URL_RE.test(s.avatarUrl) ? s.avatarUrl : '';
  const hue = Number.isInteger(s.id) ? Math.abs(s.id) % 5 : 0;
  const founder = s.id != null && isFounderId(s.id) ? ' founder-avatar' : '';
  const img = url
    ? `<img src="${escapeHtml(url)}" alt="" loading="lazy" decoding="async" onerror="this.remove()">`
    : '';
  return `<span class="av av-${size} av-g${hue}${founder}" aria-hidden="true"><span class="av-mono">${escapeHtml(monogram(s.name, size))}</span>${img}</span>`;
}

function profileHref(student) {
  const s = resolveStudent(student);
  return s.handle ? `#/u/${encodeURIComponent(s.handle)}` : `#/u/id/${s.id}`;
}

function avatarLinkHtml(student, size = 'md') {
  const s = resolveStudent(student);
  if (s.id == null) return avatarHtml(s, size);
  return `<a class="av-link" href="${escapeHtml(profileHref(s))}" tabindex="-1" aria-hidden="true">${avatarHtml(s, size)}</a>`;
}

function openProfile(handleOrId) {
  const hash = typeof handleOrId === 'number' || /^\d+$/.test(String(handleOrId))
    ? `#/u/id/${handleOrId}`
    : `#/u/${encodeURIComponent(String(handleOrId).replace(/^@/, '').toLowerCase())}`;
  if (location.hash === hash) { window.CCProfile.route(); return; }
  location.hash = hash;
}

window.CCProfile = (() => {
  const HANDLE_RE = /^[a-z0-9._]{3,20}$/;
  const pane = () => document.getElementById('tab-profile');
  const P = { id: null, tab: 'posts', prevTab: 'students' };
  const E = { photo: null, removePhoto: false, opener: null, me: null };

  const meId = () => signedInStudentId() ?? State.activeStudentId;
  const hasProfileFields = s => !!s && 'handle' in s;
  const isOpen = () => pane()?.classList.contains('active') || false;
  const hashRoute = () => {
    const m = /^#\/u\/(.+)$/.exec(location.hash);
    return m ? m[1] : null;
  };
  const authorOf = p => p.authorId ?? p.studentId;

  // --- routing ---
  function findFromRoute(raw) {
    let key;
    try { key = decodeURIComponent(raw); } catch (e) { return null; }
    const byId = /^id\/(\d+)$/.exec(key);
    if (byId) return State.students.find(s => s.id === parseInt(byId[1], 10)) || null;
    key = key.replace(/^@/, '').toLowerCase();
    return State.students.find(s => (s.handle || '').toLowerCase() === key) || null;
  }

  function leaveProfile() {
    const prev = document.querySelector(`.nav-item[data-tab="${P.prevTab}"]`) || document.querySelector('.nav-item');
    prev?.click();
  }

  // Members-only: signed-out visitors (starting page showing) never get a profile view.
  function route() {
    const raw = hashRoute();
    if (document.body.classList.contains('landing-active') || !State.students.length) return;
    if (raw === null) {
      if (isOpen()) leaveProfile();
      return;
    }
    if (!isOpen()) {
      P.prevTab = document.querySelector('.nav-item.active')?.dataset.tab || P.prevTab;
    }
    const student = findFromRoute(raw);
    activate();
    if (!student) { P.id = null; renderNotFound(); return; }
    if (P.id !== student.id) P.tab = 'posts';
    P.id = student.id;
    render();
  }

  function activate() {
    document.querySelectorAll('.nav-item').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach(t => t.classList.remove('active'));
    pane().classList.add('active');
    if (State.chatPollTimer) { clearInterval(State.chatPollTimer); State.chatPollTimer = null; }
    window.scrollTo(0, 0);
    document.querySelector('.content-viewport')?.scrollTo(0, 0);
  }

  // --- rendering ---
  function countsFor(id) {
    return {
      connections: State.connections.filter(c => c.a === id || c.b === id).length,
      posts: State.feedPosts.filter(p => authorOf(p) === id),
      projects: State.projectPosts.filter(p => authorOf(p) === id)
    };
  }

  function safeLinks(links) {
    return (Array.isArray(links) ? links : []).filter(u => typeof u === 'string' && u.startsWith('https://') && !/\s/.test(u)).slice(0, 3);
  }
  function linkLabel(u) { return u.replace(/^https:\/\//, '').replace(/\/$/, ''); }

  function tags(list, kind) {
    return (list || []).map(t => `<span class="tag-badge ${kind}">${escapeHtml(t)}</span>`).join('');
  }

  function postsPanel(posts) {
    if (!posts.length) return `<div class="pf-empty">No posts yet.</div>`;
    return posts.map(p => `
      <article class="pf-item">
        <p class="pf-item-body">${escapeHtml(p.content)}</p>
        <span class="pf-item-meta">${escapeHtml(p.timestamp || '')}</span>
      </article>`).join('');
  }

  function projectsPanel(projects) {
    if (!projects.length) return `<div class="pf-empty">No projects yet.</div>`;
    return projects.map(p => `
      <button type="button" class="pf-item pf-item-btn" data-project="${p.id}">
        <span class="pf-item-title">${escapeHtml(p.projectTitle || 'Project #' + p.id)}</span>
        <span class="tags-list">${tags(p.requiredSkills, 'skill')}</span>
        <span class="pf-item-meta">Team of ${escapeHtml(p.teamSizeNeeded || 2)}</span>
      </button>`).join('');
  }

  function render() {
    const s = State.students.find(x => x.id === P.id);
    if (!s) { renderNotFound(); return; }
    const me = meId();
    const mine = s.id === me;
    const c = countsFor(s.id);
    const links = safeLinks(s.links);
    const founder = isFounderId(s.id);
    const canMessage = !mine && (signedInStudentId() ? isConnected(signedInStudentId(), s.id) : true);

    const actions = mine
      ? `<button type="button" class="btn btn-primary" id="btn-edit-profile">Edit profile</button>`
      : `${connectButtonHtml(s.id)}
         ${canMessage ? `<button type="button" class="btn btn-secondary btn-sm" id="btn-profile-message">Message</button>` : ''}
         ${amFounder() && s.avatarUrl ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-founder-remove-photo" title="Remove as founder">Remove photo</button>` : ''}`;

    pane().innerHTML = `
      <div class="pf-wrap">
        <header class="pf-hero hue-${Math.abs(s.id) % 5}">
          <div class="pf-banner" aria-hidden="true"></div>
          <div class="pf-head">
            <div class="pf-ring${founder ? ' is-founder' : ''}">${avatarHtml(s, 'xl')}</div>
            <div class="pf-ident">
              <h1 class="pf-name">${nameHtml(s.name, s.id, { link: false })}</h1>
              ${s.handle ? `<p class="pf-handle">@${escapeHtml(s.handle)}</p>` : `<p class="pf-handle pf-handle-id">Student #${s.id}</p>`}
              <p class="pf-dept">${escapeHtml(s.department)}, year ${escapeHtml(s.year)}</p>
            </div>
            <div class="pf-actions">${actions}</div>
          </div>
          <dl class="pf-stats">
            <div><dt>${c.connections === 1 ? 'connection' : 'connections'}</dt><dd>${c.connections}</dd></div>
            <div><dt>${c.posts.length === 1 ? 'post' : 'posts'}</dt><dd>${c.posts.length}</dd></div>
            <div><dt>${c.projects.length === 1 ? 'project' : 'projects'}</dt><dd>${c.projects.length}</dd></div>
          </dl>
          ${s.bio ? `<p class="pf-bio">${escapeHtml(s.bio)}</p>` : (mine && hasProfileFields(s) ? `<p class="pf-bio pf-bio-empty">Add a short bio so people know who you are.</p>` : '')}
          ${links.length ? `<ul class="pf-links">${links.map(u => `<li><a href="${escapeHtml(u)}" target="_blank" rel="noopener noreferrer nofollow ugc"><span class="pf-link-dot" aria-hidden="true"></span><span class="pf-link-text">${escapeHtml(linkLabel(u))}</span></a></li>`).join('')}</ul>` : ''}
          ${(s.skills || []).length || (s.interests || []).length ? `
          <div class="pf-tags">
            ${(s.skills || []).length ? `<div class="pf-tagrow"><span class="pf-tags-label">Skills</span><div class="tags-list">${tags(s.skills, 'skill')}</div></div>` : ''}
            ${(s.interests || []).length ? `<div class="pf-tagrow"><span class="pf-tags-label">Interests</span><div class="tags-list">${tags(s.interests, 'interest')}</div></div>` : ''}
          </div>` : ''}
        </header>

        <div class="pf-tabs" role="tablist" aria-label="Posts and projects">
          <button type="button" role="tab" id="pf-tab-posts" aria-selected="${P.tab === 'posts'}" aria-controls="pf-panel" data-pf-tab="posts">Posts <span>${c.posts.length}</span></button>
          <button type="button" role="tab" id="pf-tab-projects" aria-selected="${P.tab === 'projects'}" aria-controls="pf-panel" data-pf-tab="projects">Projects <span>${c.projects.length}</span></button>
        </div>
        <div class="pf-panel" id="pf-panel" role="tabpanel" aria-labelledby="pf-tab-${P.tab}">
          ${P.tab === 'posts' ? postsPanel(c.posts) : projectsPanel(c.projects)}
        </div>
      </div>`;
  }

  function renderNotFound() {
    pane().innerHTML = `
      <div class="pf-wrap">
        <div class="pf-notfound">
          <div class="pf-nf-mark" aria-hidden="true">?</div>
          <h1>Profile not found</h1>
          <p>No student here uses that handle. It may have been changed, or mistyped.</p>
          <button type="button" class="btn btn-secondary" id="btn-pf-back">Back to students</button>
        </div>
      </div>`;
  }

  // --- clicks inside the profile ---
  function onPaneClick(e) {
    const t = e.target.closest('button');
    if (!t) return;
    if (t.id === 'btn-edit-profile') openEditor(t);
    else if (t.id === 'btn-pf-back') { history.replaceState(null, '', location.pathname + location.search); document.querySelector('.nav-item[data-tab="students"]')?.click(); }
    else if (t.id === 'btn-profile-message') {
      State.selectedChatPartnerId = P.id;
      document.getElementById('tab-btn-messages')?.click();
    } else if (t.id === 'btn-founder-remove-photo') removeOthersPhoto();
    else if (t.dataset.pfTab) { P.tab = t.dataset.pfTab; render(); document.getElementById(`pf-tab-${P.tab}`)?.focus(); }
    else if (t.dataset.project) {
      const id = parseInt(t.dataset.project, 10);
      document.getElementById('tab-btn-projects')?.click();
      if (typeof selectProjectPost === 'function') selectProjectPost(id);
    }
  }

  async function removeOthersPhoto() {
    const s = State.students.find(x => x.id === P.id);
    if (!s || !confirm(`Remove ${s.name}'s profile photo?`)) return;
    try {
      await API.post(`/api/students/${s.id}/avatar/delete`, {});
      showToast('Photo removed.', 'success');
      await refreshAllData();
    } catch (e) { /* toast shown by API */ }
  }

  // --- top bar ---
  function afterData() {
    const me = State.students.find(s => s.id === signedInStudentId());
    const slot = document.getElementById('ms-user-avatar');
    if (slot) slot.innerHTML = me ? avatarHtml(me, 'xs') : '';
    if (isOpen() && !document.body.classList.contains('landing-active')) {
      if (P.id !== null && !State.students.some(s => s.id === P.id)) renderNotFound();
      else if (P.id !== null) render();
    }
  }

  // ==========================================================================
  // Editor
  // ==========================================================================
  const $ = id => document.getElementById(id);
  const modal = () => $('modal-edit-profile');
  const show = (el, msg) => { el.textContent = msg || ''; el.hidden = !msg; };

  function checkHandle(raw, selfId) {
    let v = raw.trim();
    if (v.startsWith('@')) v = v.slice(1);
    if (/\s/.test(v)) return { error: "Handles can't contain spaces. Use dots or underscores, like aditya.bagri." };
    v = v.toLowerCase();
    if (!v) return { error: 'Pick a handle.' };
    if (v.length < 3) return { error: 'Use at least 3 characters.' };
    if (v.length > 20) return { error: 'Use 20 characters or fewer.' };
    if (!/^[a-z0-9._]+$/.test(v)) return { error: 'Use only letters, numbers, dots and underscores.' };
    if (v.startsWith('.') || v.endsWith('.')) return { error: "A handle can't start or end with a dot." };
    if (v.includes('..')) return { error: "A handle can't have two dots in a row." };
    if (State.students.some(s => s.id !== selfId && (s.handle || '').toLowerCase() === v)) return { error: 'That handle is taken. Try another.' };
    return { value: v };
  }

  function readLinks() {
    const out = [];
    for (let i = 0; i < 3; i++) {
      const v = $(`edit-link-${i}`).value.trim();
      if (!v) continue;
      if (/\s/.test(v)) return { error: `Link ${i + 1} can't contain spaces.` };
      if (!v.startsWith('https://') || v.length <= 8) return { error: `Link ${i + 1} must start with https://` };
      if (v.length > 200) return { error: `Link ${i + 1} is too long (200 characters at most).` };
      out.push(v);
    }
    return { value: out };
  }

  function paintPhotoNow(me) {
    const hasPhoto = !!(me && me.avatarUrl) && !E.removePhoto;
    $('ep-photo-now').innerHTML = avatarHtml(E.removePhoto ? { ...me, avatarUrl: null } : me, 'lg');
    $('ep-photo-remove').hidden = !hasPhoto;
    $('ep-photo-choose').textContent = hasPhoto || E.photo ? 'Change photo' : 'Choose photo';
  }

  function openEditor(opener) {
    const me = State.students.find(s => s.id === meId());
    if (!me) { showToast('Select a student first or sign in.', 'warning'); return; }
    E.me = me; E.photo = null; E.removePhoto = false; E.opener = opener || document.activeElement;
    const full = hasProfileFields(me);
    modal().querySelectorAll('.pf-only').forEach(el => { el.hidden = !full; });
    $('edit-department').value = me.department || '';
    $('edit-year').value = me.year || 2;
    $('edit-skills').value = (me.skills || []).join(', ');
    $('edit-interests').value = (me.interests || []).join(', ');
    if (full) {
      $('edit-handle').value = me.handle || '';
      $('edit-bio').value = me.bio || '';
      const links = safeLinks(me.links);
      for (let i = 0; i < 3; i++) $(`edit-link-${i}`).value = links[i] || '';
      $('ep-crop').hidden = true;
      paintPhotoNow(me);
      updateBioCount();
      validateHandleLive();
    }
    ['ep-photo-error', 'ep-links-error', 'ep-form-error'].forEach(id => show($(id), ''));
    modal().classList.remove('hidden');
    $(full ? 'edit-handle' : 'edit-department').focus();
  }

  function closeEditor() {
    modal().classList.add('hidden');
    E.photo = null;
    const op = E.opener; E.opener = null;
    if (op && op.isConnected && op.offsetParent !== null) op.focus();
  }

  function updateBioCount() {
    const n = $('edit-bio').value.length;
    const el = $('ep-bio-count');
    el.textContent = `${n} / 160`;
    el.classList.toggle('is-near', n >= 140);
  }

  function validateHandleLive() {
    const msg = $('ep-handle-msg');
    const input = $('edit-handle');
    const r = checkHandle(input.value, E.me?.id);
    const same = r.value && r.value === (E.me?.handle || '').toLowerCase();
    msg.classList.toggle('ep-error', !!r.error);
    msg.classList.toggle('ep-ok', !r.error && !same);
    input.setAttribute('aria-invalid', r.error ? 'true' : 'false');
    msg.textContent = r.error || (same ? 'This is your current handle.' : `@${r.value} is available.`);
    return r;
  }

  // --- photo: pick, crop, resize ---
  const CROP = 240;     // canvas size on screen
  const OUT = 256;      // saved photo size
  const MAX_FILE = 15 * 1024 * 1024;

  function photoError(msg) { show($('ep-photo-error'), msg); }

  async function onPhotoPicked(file) {
    photoError('');
    if (!file) return;
    const type = (file.type || '').toLowerCase();
    if (!type.startsWith('image/') || type === 'image/svg+xml') {
      photoError("That file isn't a photo. Choose a JPEG, PNG or WebP image.");
      return;
    }
    if (/hei[cf]/.test(type)) {
      photoError("HEIC photos aren't supported here. Export it as JPEG or PNG and try again.");
      return;
    }
    if (file.size > MAX_FILE) {
      photoError(`That photo is ${(file.size / 1048576).toFixed(1)} MB. Choose one under 15 MB.`);
      return;
    }
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      if (!img.naturalWidth || !img.naturalHeight) throw new Error('empty');
      E.photo = { img, iw: img.naturalWidth, ih: img.naturalHeight, zoom: 1, cx: CROP / 2, cy: CROP / 2 };
      $('edit-photo-zoom').value = '1';
      E.removePhoto = false;
      $('ep-crop').hidden = false;
      clampCrop(); drawCrop();
      paintPhotoNow(E.me);
      $('ep-crop-canvas').focus();
    } catch (e) {
      E.photo = null;
      $('ep-crop').hidden = true;
      photoError("Couldn't read that image. Choose a JPEG, PNG or WebP photo.");
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function cropScale() { const p = E.photo; return Math.max(CROP / p.iw, CROP / p.ih) * p.zoom; }
  function clampCrop() {
    const p = E.photo; if (!p) return;
    const sc = cropScale();
    const hw = p.iw * sc / 2, hh = p.ih * sc / 2;
    p.cx = Math.min(hw, Math.max(CROP - hw, p.cx));
    p.cy = Math.min(hh, Math.max(CROP - hh, p.cy));
  }
  function paintCrop(ctx, size) {
    const p = E.photo, sc = cropScale(), f = size / CROP;
    ctx.fillStyle = '#111726';
    ctx.fillRect(0, 0, size, size);
    ctx.drawImage(p.img, (p.cx - p.iw * sc / 2) * f, (p.cy - p.ih * sc / 2) * f, p.iw * sc * f, p.ih * sc * f);
  }
  function drawCrop() {
    if (!E.photo) return;
    paintCrop($('ep-crop-canvas').getContext('2d'), CROP);
  }

  // Square 256x256, WebP (JPEG where WebP isn't available), kept well under the 150 KB limit.
  function exportCrop() {
    const c = document.createElement('canvas');
    c.width = c.height = OUT;
    paintCrop(c.getContext('2d'), OUT);
    let q = 0.85;
    let url = c.toDataURL('image/webp', q);
    let mime = 'image/webp';
    if (!url.startsWith('data:image/webp')) { mime = 'image/jpeg'; url = c.toDataURL(mime, q); }
    while (url.length * 0.75 > 140 * 1024 && q > 0.3) { q -= 0.15; url = c.toDataURL(mime, q); }
    return url;
  }

  function setupCrop() {
    const cv = $('ep-crop-canvas');
    let drag = null;
    cv.addEventListener('pointerdown', e => {
      if (!E.photo) return;
      drag = { x: e.clientX, y: e.clientY };
      cv.setPointerCapture(e.pointerId);
      cv.classList.add('is-dragging');
    });
    cv.addEventListener('pointermove', e => {
      if (!drag || !E.photo) return;
      const k = CROP / cv.getBoundingClientRect().width;
      E.photo.cx += (e.clientX - drag.x) * k;
      E.photo.cy += (e.clientY - drag.y) * k;
      drag = { x: e.clientX, y: e.clientY };
      clampCrop(); drawCrop();
    });
    const end = () => { drag = null; cv.classList.remove('is-dragging'); };
    cv.addEventListener('pointerup', end);
    cv.addEventListener('pointercancel', end);
    cv.addEventListener('keydown', e => {
      const step = { ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, -8], ArrowDown: [0, 8] }[e.key];
      if (!step || !E.photo) return;
      e.preventDefault();
      E.photo.cx += step[0]; E.photo.cy += step[1];
      clampCrop(); drawCrop();
    });
    $('edit-photo-zoom').addEventListener('input', e => {
      if (!E.photo) return;
      E.photo.zoom = parseFloat(e.target.value) || 1;
      clampCrop(); drawCrop();
    });
    $('ep-crop-cancel').addEventListener('click', () => {
      E.photo = null; $('ep-crop').hidden = true; photoError('');
      paintPhotoNow(E.me);
    });
  }

  // --- save ---
  async function saveProfile(e) {
    e.preventDefault();
    const me = E.me;
    if (!me) return;
    const full = hasProfileFields(me);
    const formErr = $('ep-form-error');
    show(formErr, ''); show($('ep-links-error'), '');

    const department = $('edit-department').value.trim();
    const year = parseInt($('edit-year').value, 10);
    if (!department) { show(formErr, 'Enter your department, for example CSE.'); $('edit-department').focus(); return; }
    if (!(year >= 1 && year <= 6)) { show(formErr, 'Choose your year (1 to 4).'); $('edit-year').focus(); return; }

    let profileBody = null;
    if (full) {
      const h = validateHandleLive();
      if (h.error) { $('edit-handle').focus(); return; }
      const l = readLinks();
      if (l.error) { show($('ep-links-error'), l.error); return; }
      const bio = $('edit-bio').value.trim();
      if (bio.length > 160) { show(formErr, 'Keep your bio to 160 characters.'); return; }
      profileBody = {};
      if (h.value !== (me.handle || '').toLowerCase()) profileBody.handle = h.value;
      if (bio !== (me.bio || '')) profileBody.bio = bio;
      if (JSON.stringify(l.value) !== JSON.stringify(safeLinks(me.links))) profileBody.links = l.value;
      if (!Object.keys(profileBody).length) profileBody = null;
    }

    const skills = $('edit-skills').value.split(',').map(x => x.trim()).filter(Boolean);
    const interests = $('edit-interests').value.split(',').map(x => x.trim()).filter(Boolean);
    const save = $('ep-save');
    save.disabled = true;
    try {
      if (profileBody) {
        try {
          await API.post('/api/me/profile', profileBody);
        } catch (ex) {
          const msg = ex.message || 'Could not save your profile.';
          if (/taken/i.test(msg)) {
            const m = $('ep-handle-msg');
            m.textContent = 'That handle is taken. Try another.';
            m.classList.add('ep-error'); m.classList.remove('ep-ok');
            $('edit-handle').setAttribute('aria-invalid', 'true');
            $('edit-handle').focus();
          } else {
            show(formErr, msg);
          }
          return;   // nothing else is saved when the profile fields are refused
        }
      }
      if (full && E.photo) {
        await API.post('/api/me/avatar', { image: exportCrop() });
      } else if (full && E.removePhoto && me.avatarUrl) {
        await API.post('/api/me/avatar/delete', {});
      }
      await API.post(`/api/students/${me.id}/update`, { department, year, skills, interests });
      const oldHandle = me.handle;
      await refreshAllData();
      closeEditor();
      showToast('Profile saved.', 'success');
      const fresh = State.students.find(s => s.id === me.id);
      if (isOpen() && P.id === me.id && fresh && fresh.handle && fresh.handle !== oldHandle) {
        history.replaceState(null, '', location.pathname + location.search + profileHref(fresh));
      }
      afterData();
    } catch (ex) {
      show(formErr, 'Could not save your profile: ' + (ex.message || ex));
    } finally {
      save.disabled = false;
    }
  }

  // --- wiring ---
  function init() {
    pane().addEventListener('click', onPaneClick);
    window.addEventListener('hashchange', route);
    // Leaving the profile through the sidebar drops its address from the URL.
    document.querySelectorAll('.nav-item').forEach(b => b.addEventListener('click', () => {
      if (hashRoute() !== null) history.replaceState(null, '', location.pathname + location.search);
    }));
    const openOwn = () => {
      const me = State.students.find(x => x.id === signedInStudentId());
      if (me) openProfile(me.handle || me.id);
    };
    $('btn-my-profile')?.addEventListener('click', openOwn);
    document.querySelector('.ms-badge')?.addEventListener('click', openOwn);

    $('btn-close-edit-profile-modal')?.addEventListener('click', closeEditor);
    $('btn-cancel-edit-profile')?.addEventListener('click', closeEditor);
    modal()?.addEventListener('keydown', e => { if (e.key === 'Escape') closeEditor(); });
    $('form-edit-profile')?.addEventListener('submit', saveProfile);
    $('edit-handle')?.addEventListener('input', validateHandleLive);
    $('edit-bio')?.addEventListener('input', updateBioCount);
    $('ep-photo-choose')?.addEventListener('click', () => $('edit-photo-file').click());
    $('ep-photo-remove')?.addEventListener('click', () => {
      E.removePhoto = true; E.photo = null; $('ep-crop').hidden = true; photoError('');
      paintPhotoNow(E.me);
    });
    $('edit-photo-file')?.addEventListener('change', async e => {
      const f = e.target.files && e.target.files[0];
      await onPhotoPicked(f);
      e.target.value = '';
    });
    setupCrop();
  }
  document.addEventListener('DOMContentLoaded', init);

  return { route, afterData, isOpen };
})();
