// The server-drawn pages' script (chat, Timeline, search...): moved out of viewer.py (D095).
// Images enlarge on the page instead of opening their file: Esc, the close button (shown on hover) or a click
// outside the image closes it. Ctrl, Shift or middle click still open the file in a new tab.
const lightbox = (() => {
  const box = document.createElement('div');
  box.id = 'lightbox';
  box.hidden = true;
  box.innerHTML = '<img alt=""><button type="button" class="lb-close" aria-label="Close" title="Close (Esc)">✕</button>';
  document.body.append(box);
  const img = box.querySelector('img');
  const close = () => {
    if (box.hidden) return;
    box.hidden = true;
    img.removeAttribute('src');
    document.documentElement.classList.remove('lightbox-open');
  };
  box.addEventListener('click', e => { if (e.target !== img) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  return {
    open(src, alt) {
      img.src = src;
      img.alt = alt || '';
      box.hidden = false;
      document.documentElement.classList.add('lightbox-open');
      box.querySelector('.lb-close').focus({preventScroll: true});
    },
  };
})();
document.addEventListener('click', e => {
  const zoom = e.target.closest('a.zoom');
  if (zoom && e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) {
    e.preventDefault();
    const shown = zoom.querySelector('img');
    lightbox.open(zoom.href, shown && shown.alt);
    return;
  }
  if (e.target.classList.contains('spoiler')) e.target.classList.add('shown');
  const button = e.target.closest('.tab-button');
  if (button) {  // show the panel at the clicked button's position, in this tab group only
    const group = button.closest('.tabs');
    const buttons = [...group.querySelector(':scope > .tab-bar').children];
    const panels = [...group.querySelectorAll(':scope > .tab-panel')];
    const index = buttons.indexOf(button);
    buttons.forEach((b, i) => b.classList.toggle('active', i === index));
    panels.forEach((p, i) => p.classList.toggle('active', i === index));
    group.querySelectorAll('video').forEach(v => { if (!v.closest('.tab-panel.active')) v.pause(); });
  } });

// All chats: filter by name as you type; toggles narrow by archived, type and list (one pick per row of toggles).
const known = document.getElementById('all-chats');
if (known) {
  const box = document.getElementById('chat-filter'), counter = document.getElementById('chat-count');
  const rows = [...known.querySelectorAll('.known-chat')];
  const picked = {};
  const apply = () => {
    const words = box.value.trim().toLowerCase();
    let shown = 0;
    rows.forEach(r => {
      const ok = (!words || r.dataset.title.includes(words))
        && (picked.archived === undefined || r.dataset.archived === picked.archived)
        && (picked.kind === undefined || r.dataset.kind === picked.kind)
        && (picked.list === undefined || r.dataset.lists.split('|').includes(picked.list));
      r.hidden = !ok;
      shown += ok;
    });
    counter.textContent = `${shown.toLocaleString()} shown`;
  };
  box.addEventListener('input', apply);
  document.querySelector('.chat-filters').addEventListener('click', e => {
    const b = e.target.closest('button.pick');
    if (!b) return;
    const key = Object.keys(b.dataset)[0], value = b.dataset[key];
    const on = picked[key] === value;
    b.parentElement.querySelectorAll('button.pick').forEach(x => x.classList.remove('on'));
    if (on) delete picked[key]; else { picked[key] = value; b.classList.add('on'); }
    apply();
  });
  document.querySelector('.sort-group').addEventListener('click', e => {  // reorder the rows in place
    const b = e.target.closest('button.sort');
    if (!b) return;
    b.parentElement.querySelectorAll('button.sort').forEach(x => x.classList.toggle('on', x === b));
    const by = {
      order: (x, y) => x.dataset.order - y.dataset.order,
      date: (x, y) => y.dataset.date - x.dataset.date || x.dataset.title.localeCompare(y.dataset.title),
      name: (x, y) => x.dataset.title.localeCompare(y.dataset.title),
    }[b.dataset.sort];
    known.append(...rows.slice().sort(by));
  });
  known.addEventListener('click', e => {  // a click on the command selects it, ready to copy
    const command = e.target.closest('code.command');
    if (command) getSelection().selectAllChildren(command);
  });
  apply();
}

// Chat pages: read top-down, newest at the bottom. Opens at the newest message, at a #m... message from search,
// or at the top of a day chosen on the rail. Pages load while scrolling near either end.
// Videos are sized from Telegram's dimensions up front; once the browser knows the real ones, use those (Telegram
// can report wrong sizes, e.g. 320x320 for a portrait clip), keeping the same height cap.
document.addEventListener('loadedmetadata', e => {
  const v = e.target;
  if (!(v instanceof HTMLVideoElement) || !v.classList.contains('media') || !v.videoWidth || !v.videoHeight) return;
  const shown = v.getAttribute('width') && v.getAttribute('height') ? v.getAttribute('width') / v.getAttribute('height') : 0;
  const real = v.videoWidth / v.videoHeight;
  if (shown && Math.abs(shown - real) < 0.02) return;
  v.style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`;
  v.style.width = `min(100%, ${Math.round(520 * real)}px)`;
  v.style.height = 'auto';
}, true);

// A playing video pauses once it is scrolled out of view (the user, 2026-12-14); only videos that play are watched,
// so cards loaded later and preview tabs need nothing more. Fullscreen is left alone.
const offscreen = new IntersectionObserver(entries => entries.forEach(entry => {
  const video = entry.target;
  if (!entry.isIntersecting && !video.paused && document.fullscreenElement !== video) video.pause();
}));
document.addEventListener('play', e => {
  if (e.target instanceof HTMLVideoElement) offscreen.observe(e.target);
}, true);
document.addEventListener('pause', e => {
  if (e.target instanceof HTMLVideoElement) offscreen.unobserve(e.target);
}, true);

// The tag sidebar's filter: tags whose name holds the typed text, sections with none hidden; Enter opens the first
// match, Esc clears.
document.addEventListener('input', e => {
  if (!e.target.matches('.tags-filter')) return;
  const wanted = e.target.value.trim().toLowerCase();
  const nav = e.target.closest('#tags');
  nav.querySelectorAll('a.tag').forEach(t => { t.hidden = Boolean(wanted) && !t.dataset.name.includes(wanted); });
  nav.querySelectorAll('.tag-section').forEach(s => { s.hidden = !s.querySelector('a.tag:not([hidden])'); });
});
document.addEventListener('keydown', e => {
  if (!e.target.matches || !e.target.matches('.tags-filter')) return;
  if (e.key === 'Escape') {
    e.target.value = '';
    e.target.dispatchEvent(new Event('input', {bubbles: true}));
  } else if (e.key === 'Enter') {
    const first = e.target.closest('#tags').querySelector('a.tag:not([hidden])');
    if (first) location.href = first.href;
  }
});

// The tag sidebar: only its icons, or the names too (remembered in this browser).
document.addEventListener('click', e => {
  const toggle = e.target.closest('.tags-toggle');
  if (!toggle) return;
  const narrow = document.documentElement.classList.toggle('tags-narrow');
  toggle.textContent = narrow ? '»' : '«';
  try { localStorage.setItem('kept-tags-narrow', narrow ? '1' : '0'); } catch (err) { /* private window */ }
});
document.querySelectorAll('.tags-toggle').forEach(t => {
  t.textContent = document.documentElement.classList.contains('tags-narrow') ? '»' : '«';
});

// A span acting as a link inside a link (the failed count on a home row): go to its own page, not the row's.
document.addEventListener('click', e => {
  const link = e.target.closest('[data-href]');
  if (!link) return;
  e.preventDefault();
  e.stopPropagation();
  location.href = link.dataset.href;
});
document.addEventListener('keydown', e => {
  const link = e.target.closest && e.target.closest('[data-href]');
  if (!link || e.key !== 'Enter') return;
  e.preventDefault();
  location.href = link.dataset.href;
});

// Status (home and /status): while a sync runs, refresh the numbers every 2 s; reload the table on /status.
const statusBar = document.querySelector('.status-bar');
if (statusBar) {
  let railFetched = 0, wasSyncing = statusBar.dataset.live === '1';
  const refresh = async () => {
    try {
      const data = await (await fetch('/status.json')).json();
      const chatId = statusBar.dataset.chat;
      const own = chatId ? data.chats.find(c => String(c.chat_id) === chatId) : data.totals;
      if (own) {
        document.getElementById('status-line').textContent = statusBar.dataset.short && own.short ? own.short : own.line;
        const failedLink = statusBar.querySelector('.failed-link');
        if (failedLink) {
          failedLink.hidden = !own.failed;
          failedLink.textContent = `⚠ ${own.failed.toLocaleString('en')} failed`;
        }
        const flag = statusBar.querySelector('.syncing');
        if (flag) flag.textContent = own.syncing ? '● syncing now' : (location.pathname === '/status' ? 'idle' : '');
      }
      const rail = document.getElementById('rail');
      // The rail's colours while a sync runs: only the rail (?part=rail), at most every 10 s; fetching the whole page
      // every 2 s cost 100-870 ms of the viewer's time each (2026-12-14)
      const ended = wasSyncing && own && !own.syncing;  // one last refresh when the sync ends
      wasSyncing = Boolean(own && own.syncing);
      if (chatId && rail && own && (own.syncing || ended) && !rail.matches(':hover') &&
          (ended || Date.now() - railFetched > 10000)) {
        railFetched = Date.now();
        const railUrl = new URL(location.href);
        railUrl.searchParams.set('part', 'rail');
        const railDoc = new DOMParser().parseFromString(await (await fetch(railUrl.pathname + railUrl.search)).text(),
                                                        'text/html');
        const fresh = railDoc.getElementById('rail');
        const history = railDoc.querySelector('.coverage'), shownHistory = document.querySelector('.chat-head .coverage');
        if (history && shownHistory) shownHistory.replaceWith(history);  // "older than ... not loaded" follows the sync
        if (fresh) {
          const old = [...rail.querySelectorAll('.rail-tick')], updated = [...fresh.querySelectorAll('.rail-tick')];
          const same = old.length === updated.length && old.every((t, i) => t.dataset.start === updated[i].dataset.start);
          if (same) {  // update colours and tooltips in place: the magnification and highlight stay untouched
            updated.forEach((u, i) => {
              ['pending', 'failed'].forEach(c => old[i].classList.toggle(c, u.classList.contains(c)));
              Object.assign(old[i].dataset, u.dataset);
              old[i].setAttribute('aria-label', u.dataset.label);
            });
            window.dispatchEvent(new Event('rail-counts'));  // the tooltip may need room for a bigger number
          } else {  // new days appeared: rebuild, keeping the highlight of the period being read
            const current = rail.querySelector('.rail-tick.current');
            rail.innerHTML = fresh.innerHTML;
            if (current) rail.querySelector(`.rail-tick[data-start="${current.dataset.start}"]`)?.classList.add('current');
            window.dispatchEvent(new Event('rail-redrawn'));
          }
        }
      }
      document.querySelectorAll('.chat-badge[data-chat]').forEach(el => {  // home: each chat's own state
        const c = data.chats.find(x => String(x.chat_id) === el.dataset.chat);
        if (!c || !c.badge) return;
        el.replaceChildren(...c.badge.flatMap(([cls, text], i) => [
          ...(i ? [document.createTextNode(' ')] : []),
          Object.assign(document.createElement('span'), {className: `badge-part ${cls}`, textContent: text},
                        BADGE_TIPS[cls] ? {title: BADGE_TIPS[cls]} : {},
                        cls === 'failed' ? {role: 'link', tabIndex: 0} : {}),
        ]));
        el.querySelectorAll('.badge-part.failed').forEach(s => { s.dataset.href = `/chat/${el.dataset.chat}?tags=failed`; });
      });
      const shownCards = document.getElementById('messages');
      if (chatId && shownCards) {  // card tints follow downloads as they finish or fail
        const cardsNow = [...shownCards.querySelectorAll('.msg[id^="m"]')].slice(0, 1000);
        if (cardsNow.length) {
          const ids = cardsNow.map(c => c.id.slice(1)).join(',');
          const states = await (await fetch(`/downloads.json?chat=${chatId}&ids=${ids}`)).json();
          cardsNow.forEach(c => {
            const s = states[c.id.slice(1)];
            if (c.classList.contains('download-pending') && s !== 'pending') c.dataset.redraw = '1';  // its file came
            c.classList.toggle('download-pending', s === 'pending');
            c.classList.toggle('download-failed', s === 'failed');
            if (s) c.title = s === 'failed' ? 'a file of this message failed to download'
                                            : 'a file of this message is waiting to download';
            else c.removeAttribute('title');
          });
        }
      }
      document.dispatchEvent(new CustomEvent('kept-status', {detail: data}));  // the bars of running work
      if (location.pathname === '/status' && data.totals.syncing) {
        const fresh = new DOMParser().parseFromString(await (await fetch('/status')).text(), 'text/html');
        document.getElementById('status-table').replaceWith(fresh.getElementById('status-table'));
      }
      setTimeout(refresh, (own && own.syncing) || data.totals.syncing ? 2000 : 15000);
    } catch (e) { setTimeout(refresh, 15000); }
  };
  setTimeout(refresh, statusBar.dataset.live === '1' ? 2000 : 15000);
}

// The chat header folds to one line (its button; remembered in this browser, restored before the first paint).
document.addEventListener('click', e => {
  const button = e.target.closest('.head-fold');
  if (!button) return;
  const head = button.closest('.chat-head');
  const folded = head.classList.toggle('folded');
  button.setAttribute('aria-expanded', String(!folded));
  head.querySelectorAll('kept-progress').forEach(p => { p.compact = folded; });
  try { localStorage.setItem('kept.headFolded', folded ? '1' : '0'); } catch (err) { /* private window */ }
});

// The chat title bar sticks right under the top bar, whatever height the top bar has.
const topBar = document.querySelector('header');
const keepHeight = () => {
  const root = document.documentElement.style, chatHead = document.querySelector('.chat-head');
  root.setProperty('--header-height', topBar.offsetHeight + 'px');
  root.setProperty('--chat-head-height', (chatHead ? chatHead.offsetHeight : 0) + 'px');
};
keepHeight();
window.addEventListener('resize', keepHeight);
// The chat head grows and shrinks on its own (the live progress lines of a running sync come and go): measure again
// whenever it does, or the cards' sticky headers stop short of it and a strip of the card shows between them.
if (window.ResizeObserver) {
  const watcher = new ResizeObserver(keepHeight);
  watcher.observe(topBar);
  const head = document.querySelector('.chat-head');
  if (head) watcher.observe(head);
}

const list = document.getElementById('messages');
if (list) {
  const mode = list.dataset.mode;
  const target = location.hash && document.querySelector(location.hash);
  // Where the page itself last put the view; any other scroll is the reader's (wheel, keys, or dragging the
  // scrollbar, which sends no pointer events).
  let ownScrollY = null;
  const ours = fn => { fn(); ownScrollY = window.scrollY; };
  // Hold a message, not the list: older pages load above the chosen day right away, and "the top of the list"
  // would then be an older day (the rail seemed to jump back up, 2026-12-14).
  const dayStart = mode === 'after' ? list.firstElementChild : null;
  const settle = () => ours(() => {
    if (target) target.scrollIntoView({block: 'center'});
    else if (mode === 'newest') window.scrollTo(0, document.documentElement.scrollHeight);
    else if (dayStart) dayStart.scrollIntoView({block: 'start'});
  });
  // Images and videos grow the page as they load; until the reader scrolls (or for 8 s), keep the opening
  // position: the newest message at the bottom, the search hit, or the chosen day.
  let pinned = true;
  const unpin = () => { pinned = false; };
  ['wheel', 'keydown', 'touchstart', 'pointerdown'].forEach(e => window.addEventListener(e, unpin, {once: true}));
  setTimeout(unpin, 8000);
  window.addEventListener('scroll', () => {
    if (pinned && ownScrollY !== null && Math.abs(window.scrollY - ownScrollY) > 4) unpin();
  });
  settle();
  new ResizeObserver(() => { if (pinned) settle(); }).observe(list);
  window.addEventListener('load', () => { if (pinned) settle(); });

  // A header pinned under the chat title (its card's top scrolled away) loses its rounded top corners: the white
  // card behind showed through them as little triangles (2026-12-14).
  let stuckFrame = 0;
  const markStuck = () => {
    stuckFrame = 0;
    list.querySelectorAll('.msg-top').forEach(band => {
      const r = band.getBoundingClientRect();
      if (r.bottom < 0 || r.top > window.innerHeight) return band.classList.remove('stuck');
      band.classList.toggle('stuck', r.top > band.parentElement.getBoundingClientRect().top + 1);
    });
  };
  window.addEventListener('scroll', () => { if (!stuckFrame) stuckFrame = requestAnimationFrame(markStuck); });

  const MAX_CARDS = 300;  // cards kept in the page; the far end is unloaded and re-fetched when scrolled back to
  const cursorLink = (sentinel, key, id) => {
    const url = new URL(sentinel.dataset.href || location.href, location.origin);
    url.searchParams.delete('before'); url.searchParams.delete('after'); url.searchParams.delete('skip');
    url.searchParams.set(key, id);
    url.searchParams.set('fragment', '1');
    return url.pathname + url.search;
  };
  const trim = keptOlder => {
    if (list.dataset.all) return;  // the timeline: ids of different chats do not order; keep every loaded card
    const items = [...list.children];
    if (items.length <= MAX_CARDS) return;
    const extra = items.slice(...(keptOlder ? [MAX_CARDS] : [0, items.length - MAX_CARDS]));
    const ids = el => el.dataset.first ? [+el.dataset.first, +el.dataset.last]  // blocks, placeholders: their place
      : [...(el.id ? [el] : []), ...el.querySelectorAll('[id^="m"]')].map(x => +x.id.slice(1)).filter(n => n);
    if (keptOlder) {  // dropped the newest: the bottom loads again after the last kept message
      extra.forEach(el => el.remove());
      const last = Math.max(...ids(list.lastElementChild));
      const s = document.getElementById('newer-sentinel');
      s.dataset.href = cursorLink(s, 'after', last); s.textContent = 'scroll down for newer messages';
    } else {  // dropped the oldest: keep the view still, the top loads again before the first kept message
      const before = document.documentElement.scrollHeight;
      extra.forEach(el => el.remove());
      ours(() => window.scrollBy(0, document.documentElement.scrollHeight - before));
      const first = Math.min(...ids(list.firstElementChild));
      const s = document.getElementById('older-sentinel');
      s.dataset.href = cursorLink(s, 'before', first); s.textContent = 'scroll up for older messages';
    }
  };
  const loading = new Set();
  let paused = false;  // while the rail is dragged: pages loading mid-drag would shift everything
  const load = async (sentinel, older) => {
    const link = sentinel.dataset.href;
    if (!link || loading.has(sentinel) || paused) return;
    loading.add(sentinel);
    sentinel.textContent = older ? 'loading older messages…' : 'loading newer messages…';
    const url = new URL(link, location.origin);
    url.searchParams.set('fragment', '1');  // only the messages: no sidebar counts, rail or status to compute
    const doc = new DOMParser().parseFromString(await (await fetch(url.pathname + url.search)).text(), 'text/html');
    const items = [...doc.getElementById('messages').children];
    if (older) {
      const before = document.documentElement.scrollHeight;
      list.prepend(...items);
      ours(() => window.scrollBy(0, document.documentElement.scrollHeight - before));  // keep the view where it was
    } else {
      list.append(...items);
    }
    trim(older);
    const next = doc.getElementById(sentinel.id);
    sentinel.dataset.href = next ? next.dataset.href : '';
    sentinel.textContent = sentinel.dataset.href
      ? (older ? 'scroll up for older messages' : 'scroll down for newer messages')
      : (older ? 'beginning of the archive' : 'newest message');
    loading.delete(sentinel);
  };
  const watch = (id, older) => {
    const sentinel = document.getElementById(id);
    if (sentinel) new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) load(sentinel, older); },
                                           {rootMargin: '800px 0px'}).observe(sentinel);
  };
  watch('older-sentinel', true);
  watch('newer-sentinel', false);

  // While a sync runs (the status poll's kept-status event), every 10 s and once more when it ends: an end of the list
  // that is shown (its sentinel says "beginning of the archive" or "newest message") takes what the sync has read
  // beyond it, with the page's own note on what is still not loaded; cards whose file arrived are drawn again.
  // Scrolling and dragging go first: nothing changes while a page loads or the rail is dragged.
  const idsOf = el => [...(el.id && /^m[0-9]/.test(el.id) ? [el] : []), ...el.querySelectorAll('[id^="m"]')]
    .map(x => +x.id.slice(1)).filter(n => n);
  const fetchDoc = async link => new DOMParser().parseFromString(await (await fetch(link)).text(), 'text/html');
  const growEnd = async older => {
    const sentinel = document.getElementById(older ? 'older-sentinel' : 'newer-sentinel');
    if (!sentinel || sentinel.dataset.href || loading.has(sentinel) || paused) return;  // not this end: scrolling loads
    const shown = [...list.children].flatMap(idsOf);
    if (!shown.length) return;
    const edge = older ? Math.min(...shown) : Math.max(...shown);
    loading.add(sentinel);
    try {  // the page reaching past the edge, the edge included (its note on what is not loaded is about it)
      const doc = await fetchDoc(cursorLink(sentinel, older ? 'before' : 'after', older ? edge + 1 : edge - 1));
      const fresh = doc.getElementById('messages');
      if (!fresh) return;
      const have = new Set(shown);
      const items = [...fresh.children].filter(el => {
        const ids = idsOf(el);
        return ids.length ? !ids.some(id => have.has(id)) : older && el.classList.contains('gap');
      });
      if (older) {
        const before = document.documentElement.scrollHeight;
        if (list.firstElementChild?.classList.contains('gap')) list.firstElementChild.remove();  // the page's own now
        list.prepend(...items);
        ours(() => window.scrollBy(0, document.documentElement.scrollHeight - before));  // the view stays still
      } else {
        list.append(...items);
      }
      const next = doc.getElementById(sentinel.id);
      sentinel.dataset.href = next ? next.dataset.href : '';
      sentinel.textContent = sentinel.dataset.href
        ? (older ? 'scroll up for older messages' : 'scroll down for newer messages')
        : (older ? 'beginning of the archive' : 'newest message');
    } finally {
      loading.delete(sentinel);
    }
  };
  const redraw = async () => {  // cards whose file arrived: the stretch they are in, drawn again
    const stale = [...list.querySelectorAll('.msg[data-redraw]')].slice(0, 60);
    if (!stale.length || paused) return;
    const ids = stale.map(c => +c.id.slice(1));
    const link = new URL(location.href);
    ['before', 'after', 'skip'].forEach(k => link.searchParams.delete(k));
    link.searchParams.set('first', Math.min(...ids)); link.searchParams.set('last', Math.max(...ids));
    link.searchParams.set('fragment', '1');
    const doc = await fetchDoc(link.pathname + link.search);
    stale.forEach(card => {
      const fresh = doc.getElementById(card.id);
      if (fresh && fresh.classList.contains('msg')) card.replaceWith(fresh);
      else delete card.dataset.redraw;  // drawn elsewhere (a block's place): the next visit shows it
    });
  };
  const chatPage = location.pathname.match(/^[/]chat[/](-?[0-9]+)$/);
  let liveAt = 0, liveSyncing = false, liveBusy = false;
  document.addEventListener('kept-status', async e => {
    if (!chatPage || list.dataset.all || liveBusy) return;
    const own = (e.detail.chats || []).find(c => String(c.chat_id) === chatPage[1]);
    const syncing = Boolean(own && own.syncing), ended = liveSyncing && !syncing;
    liveSyncing = syncing;
    const due = ended || (syncing && Date.now() - liveAt > 10000);
    if (!due && !list.querySelector('.msg[data-redraw]')) return;
    liveBusy = true;
    try {
      if (due) {
        liveAt = Date.now();
        await growEnd(true);
        await growEnd(false);
      }
      await redraw();
    } catch (err) {
      // the viewer busy or gone: the next reading tries again
    } finally {
      liveBusy = false;
    }
  });

  // The address bar follows the message being read: reloading or sharing it opens the chat right there.
  // replaceState: no reload, no extra history entries; skipped while the opening position is still settling.
  let lastId = null;
  const followInUrl = card => {
    if (list.dataset.all) return;  // the timeline's address is a date cursor, not one chat's message
    const id = +card.id.slice(1);
    if (!id || id === lastId || pinned) return;
    lastId = id;
    const url = new URL(location.href);
    ['before', 'after', 'skip'].forEach(k => url.searchParams.delete(k));
    url.searchParams.set('before', +(card.dataset.pos || id) + 1);  // a block member: the page of the block's place
    url.hash = card.id;
    history.replaceState(null, '', url.pathname + url.search + url.hash);
  };

  // Timeline rail (Time Machine style): ticks grow near the pointer, a label floats beside them, and the period
  // being read is highlighted.
  const rail = document.getElementById('rail');
  const tip = document.getElementById('rail-tip');
  if (rail && tip) {
    let ticks = [...rail.querySelectorAll('.rail-tick')];
    let lines = ticks.map(t => t.querySelector('.rail-line'));
    let labels = ticks.map(t => t.querySelector('.rail-month'));  // only month starts have one
    window.addEventListener('rail-redrawn', () => {
      ticks = [...rail.querySelectorAll('.rail-tick')];
      lines = ticks.map(t => t.querySelector('.rail-line'));
      labels = ticks.map(t => t.querySelector('.rail-month'));
    });
    // While hovering, the tip glides with the pointer and only its text follows the nearest period; snapping to
    // packed ticks made it hop about (2026-12-14). Scrolling still puts it beside the period being read.
    // Two lines (the date, then the counts) in a box of steady width: one-day and several-day ticks alternate,
    // and a box sized to each text made its edge jump (2026-12-14). "2025-02-11 – 2025-02-13" reads "2025-02-11 – 13".
    // The period, then three fixed slots: only the numbers change as the pointer moves (labels never move or
    // turn singular, 2026-12-14). Anchored by its first line: a line of failed files grows downward.
    const make = (tag, className, textContent = '') => Object.assign(document.createElement(tag), {className, textContent});
    const slots = ['failed', 'pending', 'n'].map(key => {  // messages rightmost: always there, always in place
      const cell = make('span', 'tip-slot');
      const number = make('span', 'tip-num');
      cell.append(number, make('span', 'tip-word', {pending: 'pending', n: 'messages', failed: 'failed'}[key]));
      return {key, cell, number};
    });
    const tipDate = make('div', 'tip-date'), tipFailed = make('div', 'tip-failed');
    const row = make('div', 'tip-slots');
    row.append(...slots.map(s => s.cell));
    tip.replaceChildren(tipDate, row, tipFailed);
    // Sized to this rail: each number as wide as its largest value here, a column dropped when it is zero on every
    // tick, and the box as wide as its widest date with those columns, measured once (a worst-case box was wide
    // and sparse, 2026-12-14). Redone when the rail changes.
    const sizeTip = () => {
      const all = ticks.map(t => t.dataset);
      tip.style.width = 'max-content';
      slots.forEach(({key, cell, number}) => {
        cell.hidden = key !== 'n' && !all.some(d => +d[key] > 0);
        number.style.minWidth = Math.max(1, ...all.map(d => (+d[key] || 0).toLocaleString().length)) + 'ch';
        number.textContent = '';
      });
      const wasHidden = tip.hidden;
      tip.style.visibility = 'hidden';
      tip.hidden = false;
      tipFailed.textContent = '';
      let widest = 0;
      for (const when of new Set(all.map(d => d.when || d.start))) {
        tipDate.textContent = when;
        widest = Math.max(widest, tip.getBoundingClientRect().width);
      }
      tip.style.width = Math.ceil(widest) + 'px';
      tip.hidden = wasHidden;
      tip.style.visibility = '';
    };
    sizeTip();
    window.addEventListener('rail-redrawn', sizeTip);
    window.addEventListener('rail-counts', sizeTip);
    const showTip = (tick, text, y) => {
      const r = tick.getBoundingClientRect(), d = tick.dataset;
      tipDate.textContent = d.when || d.start;
      slots.forEach(({key, cell, number}) => {
        const value = +(d[key] || 0);
        number.textContent = value.toLocaleString();
        cell.classList.toggle('zero', !value);
      });
      tipFailed.textContent = d.failedNames || '';
      tip.style.top = (y ?? r.top + r.height / 2) + 'px';
      tip.hidden = false;
    };
    // Magnify the ticks around a height on the screen (the pointer, or the period being read); returns the
    // nearest tick.
    // Month labels never overlap. Which ones show is decided at rest, with room for the magnified size (1.5x), so
    // hovering never hides or reveals one ("hide and seek is not good while hovering", 2026-12-14).
    const declutter = () => {
      const placed = [];
      labels.map((l, i) => l && {l, i}).filter(Boolean)
        .forEach(({l, i}) => {
          const r = ticks[i].getBoundingClientRect(), middle = r.top + r.height / 2;
          const half = l.offsetHeight * 1.5 / 2 + 1;
          const clash = placed.some(p => middle - half < p.bottom && middle + half > p.top);
          l.classList.toggle('crowded', clash);
          if (!clash) placed.push({top: middle - half, bottom: middle + half});
        });
    };
    declutter();
    window.addEventListener('resize', () => declutter());
    window.addEventListener('rail-redrawn', () => declutter());
    const magnify = (y, centers) => {  // centers: tick middles measured once (while dragging)
      let nearest = null, best = Infinity;
      ticks.forEach((t, i) => {
        let middle = centers && centers[i];
        if (middle === undefined) { const r = t.getBoundingClientRect(); middle = r.top + r.height / 2; }
        const d = Math.abs(y - middle);
        const grow = Math.max(0, 1 - d / 90);  // like the Dock: the closer, the bigger
        lines[i].style.width = (12 + 30 * grow) + 'px';
        lines[i].style.opacity = 0.5 + 0.5 * grow;
        if (labels[i]) {  // like Time Machine: the dates near the pointer grow too
          labels[i].style.transform = `scale(${1 + 0.5 * grow})`;
          labels[i].style.color = grow > 0.5 ? 'var(--text)' : '';
        }
        if (d < best) { best = d; nearest = t; }
      });
      return nearest;
    };
    const relax = () => {
      lines.forEach(l => { l.style.width = ''; l.style.opacity = ''; });
      labels.forEach(l => { if (l) { l.style.transform = ''; l.style.opacity = ''; l.style.color = ''; } });
      tip.hidden = true;
    };
    let hovering = false, fade = null, scrolled = false;
    // The magnification rests on the period being read once the reader has scrolled; only its date label fades.
    const restOnCurrent = () => {
      const current = ticks.find(t => t.classList.contains('current'));
      if (!current) return relax();
      const r = current.getBoundingClientRect();
      magnify(r.top + r.height / 2);
    };
    rail.addEventListener('mousemove', e => {
      hovering = true;
      clearTimeout(fade);
      const nearest = magnify(e.clientY);
      if (nearest) showTip(nearest, null, e.clientY);
    });
    rail.addEventListener('mouseleave', () => {
      hovering = false;
      tip.hidden = true;
      if (scrolled) restOnCurrent(); else relax();
    });
    window.addEventListener('rail-redrawn', () => { if (scrolled && !hovering) restOnCurrent(); });

    // Drag along the rail to scroll: the page follows live through the loaded days; let go over a day not loaded
    // yet and the page opens there. A plain click on a tick still jumps (Q33, 2026-12-14).
    let drag = null;
    const cardOn = tick => [...list.querySelectorAll('[data-day]')]
      .find(c => c.dataset.day >= tick.dataset.start && c.dataset.day <= tick.dataset.end);
    // Kept light so the rail keeps up with the pointer: ticks measured once per drag (the rail does not move),
    // one step per frame for the latest position only, and a scroll only when the day under the pointer changes
    // (every mouse event did all of it, and the work trailed behind, 2026-12-14).
    let frame = 0;
    const step = () => {
      frame = 0;
      if (!drag) return;
      const tick = magnify(drag.y, drag.centers);
      if (!tick) return;
      showTip(tick, null, drag.y);
      if (tick === drag.tick) return;
      drag.tick = tick;
      const card = cardOn(tick);
      if (card) ours(() => card.scrollIntoView({block: 'start'}));
      else showDay(tick);
    };
    // A day not loaded shows at once while dragging: a small page (DRAG_PAGE messages, fast to render) from that
    // day replaces the list. A short pause skips days swept past; a request overtaken by the pointer is dropped
    // (waiting for the release felt broken, 2026-12-14). Scrolling from there loads full pages again.
    const DRAG_PAGE = 20;
    let dayTimer = 0, dayRequest = null, wanted = null;
    const showDay = (tick, wait = 60) => {
      wanted = tick;
      clearTimeout(dayTimer);
      dayTimer = setTimeout(async () => {
        if (dayRequest) dayRequest.abort();
        dayRequest = new AbortController();
        const url = new URL(tick.href, location.origin);
        url.searchParams.set('limit', DRAG_PAGE);
        url.searchParams.set('fragment', '1');
        let doc;
        try {
          const response = await fetch(url.pathname + url.search, {signal: dayRequest.signal});
          doc = new DOMParser().parseFromString(await response.text(), 'text/html');
        } catch (e) { return; }  // overtaken: a newer day is on its way
        if (wanted !== tick || cardOn(tick)) return;
        list.replaceChildren(...doc.getElementById('messages').children);
        ['older-sentinel', 'newer-sentinel'].forEach(id => {  // scrolling on from here continues from this day
          const mine = document.getElementById(id), theirs = doc.getElementById(id);
          if (mine && theirs) { mine.dataset.href = theirs.dataset.href; mine.textContent = theirs.textContent; }
        });
        const first = cardOn(tick) || list.firstElementChild;
        if (first) ours(() => first.scrollIntoView({block: 'start'}));
      }, wait);
    };
    rail.addEventListener('pointerdown', e => {
      if (e.button !== 0 || e.target.closest('.rail-now')) return;
      drag = {startY: e.clientY, y: e.clientY, moved: false, tick: null,
              centers: ticks.map(t => { const r = t.getBoundingClientRect(); return r.top + r.height / 2; })};
      rail.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    rail.addEventListener('pointermove', e => {
      if (!drag) return;
      if (!drag.moved && Math.abs(e.clientY - drag.startY) < 4) return;  // a click, so far
      if (!drag.moved) {
        drag.moved = true;
        rail.classList.add('dragging');
        hovering = true;
        paused = true;
      }
      drag.y = e.clientY;
      if (!frame) frame = requestAnimationFrame(step);
    });
    const resumeLoading = () => {  // pages near either end that would have loaded during the drag load now
      paused = false;
      [['older-sentinel', true], ['newer-sentinel', false]].forEach(([id, older]) => {
        const sentinel = document.getElementById(id), r = sentinel && sentinel.getBoundingClientRect();
        if (r && r.bottom > -800 && r.top < window.innerHeight + 800) load(sentinel, older);
      });
    };
    const endDrag = e => {
      if (!drag) return;
      const {moved, tick} = drag;
      drag = null;
      rail.classList.remove('dragging');
      if (moved) resumeLoading();
      if (!moved) {  // a click: the tick under the pointer opens its day, as a link would
        const clicked = document.elementFromPoint(e.clientX, e.clientY)?.closest('.rail-tick');
        if (clicked) location.href = clicked.href;
        return;
      }
      if (tick && !cardOn(tick)) showDay(tick, 0);  // not shown yet: right away, in place
    };
    rail.addEventListener('pointerup', endDrag);
    rail.addEventListener('pointercancel', () => {
      const moved = drag && drag.moved;
      drag = null;
      rail.classList.remove('dragging');
      if (moved) resumeLoading();
    });
    rail.addEventListener('click', e => {  // pointer clicks are handled above; Enter on a focused tick still opens it
      if (e.detail && e.target.closest('.rail-tick')) e.preventDefault();
    });
    const showWhereWeAre = () => {
      const current = ticks.find(t => t.classList.contains('current'));
      if (!current || hovering) return;
      scrolled = true;
      restOnCurrent();
      showTip(current);
      clearTimeout(fade);
      fade = setTimeout(() => { if (!hovering) tip.hidden = true; }, 1500);
    };
    let ticking = false;
    const mark = () => {
      ticking = false;
      const probe = window.innerHeight / 3;
      const card = [...list.querySelectorAll('[data-day]')].find(c => c.getBoundingClientRect().bottom > probe);
      if (!card) return;
      const day = card.dataset.day;
      ticks.forEach(t => t.classList.toggle('current', t.dataset.start <= day && day <= t.dataset.end));
      // The band: every period with a message on screen, like a scrollbar's thumb.
      const onScreen = [...list.querySelectorAll('[data-day]')].filter(c => {
        const r = c.getBoundingClientRect();
        return r.bottom > topBar.offsetHeight && r.top < window.innerHeight;
      }).map(c => c.dataset.day);
      if (onScreen.length) {
        const first = onScreen.reduce((a, b) => a < b ? a : b), last = onScreen.reduce((a, b) => a > b ? a : b);
        ticks.forEach(t => t.classList.toggle('in-view', t.dataset.start <= last && t.dataset.end >= first));
      }
      followInUrl(card);
      // Show where we are once the reader scrolls, or right away when they came to a chosen place
      // (a rail day, a search hit, an errors-page link); a plain opening at the newest message stays calm.
      if (!pinned || mode === 'after' || target) showWhereWeAre();
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(mark); } });
    mark();
  }

  // Blocks (D023): drag a message's handle onto another message to join them, out of a block to detach;
  // Shift+click selects a range of handles, Ctrl+click one more; the bar drags a whole block, its scissors break
  // it up. Every change can be undone from the notice or with Ctrl+Z.
  const token = document.querySelector('meta[name="kept-token"]')?.content;
  const chatMatch = location.pathname.match(/^[/]chat[/](-?[0-9]+)$/);
  if (token && chatMatch) {
    const chat = +chatMatch[1];
    const note = document.createElement('div');
    note.id = 'toast';
    note.hidden = true;
    document.body.append(note);
    let noteTimer = null, noteActions = {};
    const notify = (text, actions = {}, ms = 0) => {
      clearTimeout(noteTimer);
      noteActions = actions;
      note.replaceChildren(Object.assign(document.createElement('span'), {textContent: text}),
        ...Object.keys(actions).map(name => Object.assign(document.createElement('button'), {type: 'button', textContent: name})));
      note.hidden = !text;
      if (ms) noteTimer = setTimeout(() => { note.hidden = true; }, ms);
    };
    note.addEventListener('click', e => {
      const button = e.target.closest('button');
      if (button && noteActions[button.textContent]) noteActions[button.textContent]();
    });

    // A change reloads the page at the message it concerns; the notice survives the reload.
    const post = async body => {
      let data = {};
      try {
        const response = await fetch('/api/blocks', {method: 'POST', body: JSON.stringify({chat_id: chat, ...body}),
                                                     headers: {'Content-Type': 'application/json', 'X-Token': token}});
        data = await response.json();
        if (!response.ok) return notify('⚠ ' + (data.error || response.status), {}, 6000);
      } catch (e) { return notify('⚠ the viewer did not answer', {}, 6000); }
      if (!data.changed) return notify(data.message || 'nothing changed', {}, 2500);
      selected = [];
      await refreshInPlace(body.target, body.messages || []);
      if (data.undo) notify('Undone', {}, 3000);
      else notify(data.message.charAt(0).toUpperCase() + data.message.slice(1), {'Undo': undo}, 8000);
    };
    const undo = () => post({action: 'undo'});

    // After a change, fetch the stretch already loaded and swap it in, holding the view still: the card dropped
    // onto stays where it was on screen, else the first card that was in view (a reload jumped to the block's
    // anchor, which looked random, 2026-12-14).
    const span = el => el.dataset.first ? [+el.dataset.first, +el.dataset.last]
      : [...(el.id ? [el] : []), ...el.querySelectorAll('[id^="m"]')].map(x => +x.id.slice(1)).filter(n => n);
    const refreshInPlace = async (target, moving) => {
      if (!list.firstElementChild) return location.reload();
      const top = topBar.offsetHeight;
      const inView = [...list.querySelectorAll('.msg[id^="m"], .moved')].filter(el => {
        const r = el.getBoundingClientRect();
        return r.bottom > top && r.top < window.innerHeight && !moving.includes(+el.id.slice(1));
      });
      const anchors = [...(target ? [document.getElementById('m' + target)] : []), ...inView]
        .filter(Boolean).map(el => ({id: el.id, top: el.getBoundingClientRect().top}));
      const url = new URL(location.href);
      ['before', 'after', 'skip'].forEach(k => url.searchParams.delete(k));
      url.searchParams.set('first', Math.min(...span(list.firstElementChild)));
      url.searchParams.set('last', Math.max(...span(list.lastElementChild)));
      url.searchParams.set('fragment', '1');
      const doc = new DOMParser().parseFromString(await (await fetch(url.pathname + url.search)).text(), 'text/html');
      list.replaceChildren(...doc.getElementById('messages').children);
      const kept = anchors.find(a => document.getElementById(a.id));
      if (kept) ours(() => window.scrollBy(0, document.getElementById(kept.id).getBoundingClientRect().top - kept.top));
      const changed = target && document.getElementById('m' + target);
      const shown = changed && (changed.closest('.block') || changed);
      if (shown) { shown.classList.remove('flash'); void shown.offsetWidth; shown.classList.add('flash'); }
    };

    let selected = [], lastClicked = null;
    const handleIds = () => [...list.querySelectorAll('.handle')].map(h => +h.dataset.id);
    const inOrder = () => handleIds().filter(id => selected.includes(id));
    const showSelection = () => {
      list.querySelectorAll('.msg.selected').forEach(m => m.classList.remove('selected'));
      selected.forEach(id => document.getElementById('m' + id)?.classList.add('selected'));
      if (!selected.length) return notify('');
      const n = selected.length, actions = {};
      if (n > 1) actions['Join'] = () => {
        const [first, ...rest] = inOrder();
        post({action: 'join', messages: rest, target: first, place: 'after'});
      };
      actions['Detach'] = () => post({action: 'detach', messages: inOrder()});
      actions['Clear'] = () => { selected = []; showSelection(); };
      notify(`${n} message${n === 1 ? '' : 's'} selected`, actions);
    };
    // A click on a message's pinned header band (not on its links) or on a block's pill goes back to its top,
    // like GitHub's sticky file headers.
    const toTopOf = el => {
      const chatHead = document.querySelector('.chat-head');
      const below = topBar.offsetHeight + (chatHead ? chatHead.offsetHeight : 0) + (el.classList.contains('block') ? 16 : 4);
      window.scrollBy({top: el.getBoundingClientRect().top - below, behavior: 'smooth'});
    };
    list.addEventListener('click', e => {
      const pill = e.target.closest('.block-handle');
      if (pill) return toTopOf(pill.closest('.block'));
      const band = e.target.closest('.msg-top');
      if (band && !e.target.closest('a, button')) return toTopOf(band.closest('.msg'));
    });
    list.addEventListener('click', e => {  // per-message view choices and the way back from a split
      const fold = e.target.closest('.msg-collapse'), hide = e.target.closest('.msg-hide');
      const back = e.target.closest('.rejoin'), peek = e.target.closest('.collapsed-line');
      const reveal = e.target.closest('.block-hidden');
      if (fold) return post({action: 'collapse', messages: [+fold.dataset.id],
                             value: !fold.closest('.msg').classList.contains('collapsed')});
      if (hide) return post({action: 'hide', messages: [+hide.dataset.id],
                             value: !hide.closest('.msg').classList.contains('hidden-part')});
      if (back) return post({action: back.dataset.scope === 'group' ? 'rejoin-group' : 'rejoin',
                             messages: [+back.dataset.id]});
      if (peek) return peek.closest('.msg').classList.toggle('peek');  // a look, not remembered
      if (reveal) return reveal.closest('.block').classList.toggle('show-hidden');
    });
    list.addEventListener('click', e => {
      const cut = e.target.closest('.part-cut');
      if (cut) return post({action: 'detach', messages: [+cut.dataset.id]});
      const handle = e.target.closest('.handle');
      if (handle) {
        e.preventDefault();
        const id = +handle.dataset.id;
        if (e.shiftKey && lastClicked !== null) {
          const all = handleIds(), a = all.indexOf(lastClicked), b = all.indexOf(id);
          if (a >= 0 && b >= 0) selected = [...new Set([...selected, ...all.slice(Math.min(a, b), Math.max(a, b) + 1)])];
        } else if (e.ctrlKey || e.metaKey) {
          selected = selected.includes(id) ? selected.filter(x => x !== id) : [...selected, id];
        } else {
          selected = selected.length === 1 && selected[0] === id ? [] : [id];
        }
        lastClicked = id;
        return showSelection();
      }
      const scissors = e.target.closest('.block-break');
      if (scissors) {
        const block = scissors.closest('.block');
        const members = block.dataset.members.split(',').map(Number);
        const automatic = ['auto', 'dup', 'reply'].some(k => block.classList.contains(k));
        return post({action: automatic ? 'break' : 'detach', messages: members});
      }
      const opener = e.target.closest('.moved .open-here');  // a placeholder: its message opened right here
      if (opener) {
        e.preventDefault();
        const box = opener.closest('.moved');
        const shown = box.querySelector('.opened');
        const open = !(shown && !shown.hidden);
        opener.setAttribute('aria-expanded', String(open));
        opener.querySelector('.arrow').textContent = open ? '▾' : '▸';
        if (shown) { shown.hidden = !open; return; }
        const holder = Object.assign(document.createElement('div'), {className: 'opened', textContent: 'loading…'});
        box.append(holder);
        fetch(`/message/${opener.dataset.chat}/${opener.dataset.message}/card`).then(r => r.text()).then(text => {
          const card = new DOMParser().parseFromString(text, 'text/html').querySelector('.msg');
          if (!card) { holder.textContent = 'not in the archive'; return; }
          card.removeAttribute('id');  // the same message may be on the page in its block: one id, one place
          card.classList.add('opened-copy');
          holder.replaceChildren(card);
        }).catch(() => { holder.textContent = 'the viewer cannot be reached'; });
        return;
      }
      const jump = e.target.closest('a.jump');  // a placeholder: go to its block, right here when it is loaded
      const there = jump && document.getElementById(jump.dataset.target);
      if (there) {
        e.preventDefault();
        there.scrollIntoView({block: 'center', behavior: 'smooth'});
        there.classList.remove('flash');
        void there.offsetWidth;
        there.classList.add('flash');
      }
    });
    document.addEventListener('keydown', e => {
      if (e.target.closest && e.target.closest('input, textarea')) return;
      if (e.key === 'Escape' && selected.length) { selected = []; showSelection(); }
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z') { e.preventDefault(); undo(); }
    });

    let dragging = null;
    const dropPlace = (card, y) => {
      const r = card.getBoundingClientRect();
      return y < r.top + r.height / 2 ? 'before' : 'after';
    };
    const unmark = () => list.querySelectorAll('.drop-before, .drop-after')
      .forEach(c => c.classList.remove('drop-before', 'drop-after'));
    const cardAt = e => e.target instanceof Element ? e.target.closest('#messages .msg') : null;
    list.addEventListener('dragstart', e => {
      const whole = e.target.closest('.block-handle'), one = e.target.closest('.handle');
      if (!whole && !one) return;
      if (whole) dragging = whole.closest('.block').dataset.members.split(',').map(Number);
      else {
        const id = +one.dataset.id;
        dragging = selected.includes(id) && selected.length > 1 ? inOrder() : [id];
      }
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', dragging.join(','));
      const shown = whole ? whole.closest('.block') : one.closest('.msg');
      e.dataTransfer.setDragImage(shown, Math.max(0, shown.offsetWidth - 30), 16);
      if (dragging.length > 1) notify(`moving ${dragging.length} messages: drop on a message to join, elsewhere to detach`);
    });
    document.addEventListener('dragover', e => {
      if (!dragging) return;
      e.preventDefault();
      unmark();
      const card = cardAt(e);
      if (card && !dragging.includes(+card.id.slice(1))) card.classList.add('drop-' + dropPlace(card, e.clientY));
      if (e.clientY < topBar.offsetHeight + 60) window.scrollBy(0, -20);  // drag towards an edge to scroll
      else if (e.clientY > window.innerHeight - 60) window.scrollBy(0, 20);
    });
    document.addEventListener('drop', e => {
      if (!dragging) return;
      e.preventDefault();
      const moving = dragging, card = cardAt(e);
      dragging = null;
      unmark();
      if (!card) return post({action: 'detach', messages: moving});
      const target = +card.id.slice(1);
      if (!moving.includes(target)) post({action: 'join', messages: moving, target, place: dropPlace(card, e.clientY)});
    });
    document.addEventListener('dragend', () => { dragging = null; unmark(); });
  }
}
// Tags of your own on a card (D056): "+ tag" opens a field suggesting the tags already used (yours first, then
// hashtags), Enter adds, Esc cancels; × removes one. The sidebar's "My tags" follows without a reload.
(() => {
  const token = (document.querySelector('meta[name="kept-token"]') || {}).content || '';
  let names = null;
  const datalist = () => document.getElementById('tag-options') ||
    document.body.appendChild(Object.assign(document.createElement('datalist'), {id: 'tag-options'}));
  const fill = () => datalist().replaceChildren(...(names || []).map(n => Object.assign(document.createElement('option'), {value: n})));
  const suggest = async () => {
    if (names) return;
    try { names = (await (await fetch('/api/tag-names')).json()).names || []; } catch (err) { names = []; }
    fill();
  };
  const send = async (box, tag, add) => {
    try {
      const response = await fetch('/api/tags', {method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Token': token},
        body: JSON.stringify({chat_id: +box.dataset.chat, message_id: +box.dataset.id, tag, add})});
      const data = await response.json();
      return response.ok ? data : {error: data.error || String(response.status)};
    } catch (err) { return {error: 'the viewer did not answer'}; }
  };
  const sidebar = data => {
    const nav = document.getElementById('tags');
    if (!nav) return;
    let link = [...nav.querySelectorAll('a.tag')].find(a => a.dataset.key === data.key);
    if (!data.count) { if (link) link.remove(); return; }
    if (!link) {
      let section = [...nav.querySelectorAll('.tag-section')].find(s => (s.querySelector('.tag-title') || {}).textContent === 'My tags');
      if (!section) {
        section = Object.assign(document.createElement('div'), {className: 'tag-section'});
        section.append(Object.assign(document.createElement('div'), {className: 'tag-title', textContent: 'My tags'}));
        const first = nav.querySelector('.tag-section');
        if (first) nav.insertBefore(section, first); else nav.append(section);
      }
      link = Object.assign(document.createElement('a'), {className: 'tag', href: data.href, title: data.label});
      link.dataset.key = data.key;
      link.dataset.name = data.name;
      const name = Object.assign(document.createElement('span'), {className: 'tag-name'});
      name.append(Object.assign(document.createElement('span'), {className: 'tag-icon', textContent: '🏷'}),
                  Object.assign(document.createElement('span'), {className: 'tag-text', textContent: data.name}));
      link.append(name, Object.assign(document.createElement('span'), {className: 'tag-count'}));
      section.append(link);
    }
    link.querySelector('.tag-count').textContent = data.count.toLocaleString('en-US');
  };
  const chip = data => {
    const span = Object.assign(document.createElement('span'), {className: 'mtag custom'});
    span.dataset.key = data.key;
    span.append(Object.assign(document.createElement('a'), {className: 'mtag-link', href: data.href,
                                                            textContent: data.label, title: 'show only the messages tagged ' + data.label}),
                Object.assign(document.createElement('button'), {type: 'button', className: 'mtag-remove',
                                                                 textContent: '×', title: 'remove the tag ' + data.name}));
    return span;
  };
  document.addEventListener('click', async e => {
    const add = e.target.closest && e.target.closest('.mtag-add');
    const remove = e.target.closest && e.target.closest('.mtag-remove');
    if (!add && !remove) return;
    e.preventDefault();
    e.stopPropagation();
    const box = (add || remove).closest('.msg-tags');
    if (remove) {
      const span = remove.closest('.mtag');
      const data = await send(box, span.dataset.key.slice(4), false);
      if (data.error) { remove.title = '⚠ ' + data.error; return; }
      span.remove();
      sidebar(data);
      return;
    }
    const input = Object.assign(document.createElement('input'), {type: 'text', className: 'mtag-input',
                                                                  placeholder: 'new or existing tag'});
    input.setAttribute('list', 'tag-options');
    input.setAttribute('aria-label', 'a tag for this message');
    add.hidden = true;
    box.append(input);
    input.focus();
    suggest();
    const close = () => { input.remove(); add.hidden = false; };
    input.addEventListener('input', () => input.setCustomValidity(''));
    input.addEventListener('blur', () => setTimeout(() => { if (document.activeElement !== input) close(); }, 200));
    input.addEventListener('keydown', async k => {
      if (k.key === 'Escape') { k.preventDefault(); close(); return; }
      if (k.key !== 'Enter' || !input.value.trim()) return;
      k.preventDefault();
      const data = await send(box, input.value, true);
      if (data.error) { input.setCustomValidity(data.error); input.reportValidity(); return; }
      if (!box.querySelector(`.mtag[data-key="${CSS.escape(data.key)}"]`))
        box.insertBefore(chip(data), box.querySelector('.mtag:not(.custom)') || add);
      sidebar(data);
      if (names && !names.includes(data.name)) { names.unshift(data.name); fill(); }
      close();
    });
  }, true);
})();

// The chat's switch for AI assistants (D059): one click shares the chat with the MCP server, or stops.
document.addEventListener('click', async e => {
  const button = e.target.closest && e.target.closest('.share-switch');
  if (!button) return;
  const token = (document.querySelector('meta[name="kept-token"]') || {}).content || '';
  const shared = button.dataset.on !== '1';
  try {
    const response = await fetch('/api/chat-share', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Token': token},
      body: JSON.stringify({chat_id: +button.dataset.chat, shared})});
    const data = await response.json();
    if (!response.ok) { button.title = '⚠ ' + (data.error || response.status); return; }
  } catch (err) { button.title = '⚠ the viewer did not answer'; return; }
  button.dataset.on = shared ? '1' : '0';
  button.classList.toggle('on', shared);
  button.textContent = '🤖 ' + (shared ? 'shared with AI' : 'not shared with AI');
});
