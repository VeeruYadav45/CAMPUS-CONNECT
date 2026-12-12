/* Campus Connect - phone navigation (<= 860px).
   The bottom bar and the "More" sheet add no tab logic of their own: every button
   clicks the matching sidebar item, so setupNavigation() in app.js stays the single
   place that switches tabs. This file only (1) forwards those clicks, (2) mirrors
   the active tab and the unread/request/invite badges onto the bar, (3) runs the
   sheet, (4) opens/closes the phone chat thread. */
(function () {
  'use strict';
  const MQ = window.matchMedia('(max-width: 860px)');
  const $ = id => document.getElementById(id);
  const BAR_TABS = ['feed', 'students', 'projects', 'messages'];

  const bar = $('m-tabbar');
  const sheet = $('m-sheet');
  const backdrop = $('m-sheet-backdrop');
  const moreBtn = $('m-tab-more');
  if (!bar || !sheet || !backdrop || !moreBtn) return;

  const sidebarItem = tab => document.querySelector('.sidebar .nav-item[data-tab="' + tab + '"]');

  // ---- active tab -> highlight ---------------------------------------------
  function syncActive() {
    const active = document.querySelector('.sidebar .nav-item.active');
    const tab = active ? active.dataset.tab : null;     // null while a profile is open
    const current = BAR_TABS.includes(tab) ? tab : 'more';
    bar.querySelectorAll('.m-tab').forEach(b => {
      const on = b.dataset.mTab === current;
      b.classList.toggle('active', on);
      if (on) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
    });
    const msgs = $('tab-messages');
    if (msgs && !msgs.classList.contains('active')) closeThread();
    syncCover();
  }
  const nav = document.querySelector('.sidebar-nav');
  if (nav) new MutationObserver(syncActive).observe(nav, { attributes: true, subtree: true, attributeFilter: ['class'] });
  // A profile replaces the active tab without touching the sidebar buttons' count: watch the panes too.
  document.querySelectorAll('.tab-pane').forEach(p => new MutationObserver(syncActive).observe(p, { attributes: true, attributeFilter: ['class'] }));

  // ---- bar buttons reuse the sidebar handler --------------------------------
  bar.addEventListener('click', e => {
    const btn = e.target.closest('.m-tab');
    if (!btn) return;
    const tab = btn.dataset.mTab;
    if (tab === 'more') { sheet.classList.contains('open') ? closeSheet() : openSheet(); return; }
    const item = sidebarItem(tab);
    if (!item) return;
    const wasActive = item.classList.contains('active');
    item.click();
    if (wasActive) {
      // Tapping the current tab again: back to its list (messages) / top of the page.
      if (tab === 'messages') closeThread();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } else {
      window.scrollTo(0, 0);
    }
  });

  // ---- badge mirroring --------------------------------------------------------
  function mirror(srcId, dstId) {
    const src = $(srcId), dst = $(dstId);
    if (!src || !dst) return 0;
    const hidden = src.classList.contains('hidden');
    dst.textContent = src.textContent;
    dst.title = src.title || '';
    dst.classList.toggle('hidden', hidden);
    return hidden ? 0 : (parseInt(src.textContent, 10) || 1);
  }
  function syncBadges() {
    mirror('messages-badge', 'm-badge-messages');
    const r = mirror('requests-badge', 'm-badge-requests');
    const i = mirror('invites-badge', 'm-badge-invites');
    $('m-dot-more').classList.toggle('hidden', !(r || i));
    const total = ($('messages-badge')?.title || '');
    const lab = bar.querySelector('[data-m-tab="messages"]');
    if (lab) lab.setAttribute('aria-label', $('m-badge-messages').classList.contains('hidden') ? 'Messages' : 'Messages, ' + total);
    moreBtn.setAttribute('aria-label', (r || i) ? 'More, you have requests or invitations' : 'More');
  }
  ['messages-badge', 'requests-badge', 'invites-badge'].forEach(id => {
    const el = $(id);
    if (el) new MutationObserver(syncBadges).observe(el, { attributes: true, childList: true, characterData: true, subtree: true });
  });

  // ---- More sheet --------------------------------------------------------------
  let opener = null, closeTimer = 0;
  const items = () => Array.from(sheet.querySelectorAll('.m-sheet-item'));

  function openSheet() {
    clearTimeout(closeTimer);
    opener = document.activeElement;
    backdrop.hidden = false; sheet.hidden = false;
    void sheet.offsetHeight;                       // start the transition from the closed position
    backdrop.classList.add('open'); sheet.classList.add('open');
    moreBtn.setAttribute('aria-expanded', 'true');
    document.addEventListener('keydown', onSheetKey, true);
    syncCover();
    const first = items()[0];
    if (first) first.focus({ preventScroll: true });
  }
  function closeSheet(focusTarget) {
    if (!sheet.classList.contains('open')) return;
    backdrop.classList.remove('open'); sheet.classList.remove('open');
    moreBtn.setAttribute('aria-expanded', 'false');
    document.removeEventListener('keydown', onSheetKey, true);
    closeTimer = setTimeout(() => { sheet.hidden = true; backdrop.hidden = true; }, 320);
    syncCover();
    const back = focusTarget || (opener && document.contains(opener) ? opener : moreBtn);
    if (back && back.focus) back.focus({ preventScroll: true });
  }
  function onSheetKey(e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeSheet(); return; }
    if (e.key !== 'Tab') return;
    const list = items();
    const first = list[0], last = list[list.length - 1];
    if (!sheet.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  backdrop.addEventListener('click', () => closeSheet());
  sheet.addEventListener('click', e => {
    const b = e.target.closest('.m-sheet-item');
    if (!b) return;
    const go = b.dataset.mGo;
    const target = { network: () => sidebarItem('network'), groups: () => sidebarItem('groups'),
      profile: () => $('btn-my-profile'), about: () => $('btn-about'), signout: () => $('btn-ms-logout') }[go];
    // Close first (so focus lands somewhere sane), then run the real handler.
    closeSheet(bar.querySelector('.m-tab.active') || moreBtn);
    const el = target && target();
    if (el) {
      el.click();
      if (go === 'network' || go === 'groups') window.scrollTo(0, 0);
    }
  });
  MQ.addEventListener('change', () => { if (!MQ.matches) { closeSheet(); closeThread(); } });

  // ---- Messages: list -> thread -> back ----------------------------------------
  const msgsPane = $('tab-messages');
  function openThread() { if (MQ.matches && msgsPane) { msgsPane.classList.add('chat-open'); syncCover(); window.scrollTo(0, 0); } }
  function closeThread() { if (msgsPane && msgsPane.classList.contains('chat-open')) { msgsPane.classList.remove('chat-open'); syncCover(); } }
  $('chat-partners-list')?.addEventListener('click', e => { if (e.target.closest('.chat-partner-item')) openThread(); });
  $('chat-back')?.addEventListener('click', () => {
    closeThread();
    // stop the 3 s poll and forget the thread, like leaving the tab does
    if (typeof State !== 'undefined') {
      if (State.chatPollTimer) { clearInterval(State.chatPollTimer); State.chatPollTimer = null; }
      State.selectedChatPartnerId = null;
      if (typeof renderChatContacts === 'function') renderChatContacts();
    }
    window.scrollTo(0, 0);
  });

  // ---- Projects: the details sit below the list on a phone, so bring them into view
  $('project-posts-list')?.addEventListener('click', e => {
    if (!MQ.matches || !e.target.closest('.project-card-item')) return;
    setTimeout(() => $('project-active-details')?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 120);
  });

  // ---- the cat steps aside whenever something full-screen is up ---------------
  function syncCover() {
    const modal = document.querySelector('.modal-backdrop:not(.hidden)');
    const thread = msgsPane && msgsPane.classList.contains('chat-open');
    document.body.classList.toggle('m-cover', !!(modal || thread || sheet.classList.contains('open')));
    document.body.classList.toggle('m-modal-open', !!modal);
  }
  document.querySelectorAll('.modal-backdrop').forEach(m =>
    new MutationObserver(syncCover).observe(m, { attributes: true, attributeFilter: ['class'] }));

  syncActive();
  syncBadges();
})();
