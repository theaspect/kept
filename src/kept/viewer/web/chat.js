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
  const picked = { yours: '1' };  // the page opens on your own chats, not the channels seen in forwards
  const apply = () => {
    const words = box.value.trim().toLowerCase();
    let shown = 0;
    rows.forEach(r => {
      const ok = (!words || r.dataset.title.includes(words))
        && (picked.yours === undefined || r.dataset.yours === picked.yours)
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
// can report wrong sizes, e.g. 320x320 for a portrait clip), keeping the same height cap. A card's videos size
// themselves (message-body.js, fitVideo); this serves the pages still drawn on the server (an Instant View).
document.addEventListener('loadedmetadata', e => {
  const v = e.target;
  if (!(v instanceof HTMLVideoElement) || v.closest('kept-message')) return;
  if (!v.classList.contains('media') || !v.videoWidth || !v.videoHeight) return;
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

// A chat's coverage line ("older than ... not loaded") follows a running sync: the rail asks for it with its ticks
// (<kept-rail>) and says it
document.addEventListener('kept-coverage', e => {
  const shown = document.querySelector('.chat-head .coverage');
  if (!shown || !e.detail) return;
  const fresh = new DOMParser().parseFromString(e.detail, 'text/html').querySelector('.coverage');
  if (fresh) shown.replaceWith(fresh);
});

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

// The list of cards (<kept-message-list>, D099) loads, scrolls and holds its place itself; once its first page is in,
// a chat page's rail and block editing start, driving it through its methods.
document.addEventListener('kept-list-ready', e => {
  const holder = e.target, list = holder.list;
  // Blocks (D023): drag a message's handle onto another message to join them, out of a block to detach;
  // Shift+click selects a range of handles, Ctrl+click one more; the bar drags a whole block, its scissors break
  // it up. Every change can be undone from the notice or with Ctrl+Z.
  const token = document.querySelector('meta[name="kept-token"]')?.content;
  // The chat's own id, as the page names it to the server: the address holds its container id since D111
  const chatList = /^[/]chat[/][0-9]+$/.test(location.pathname) && document.querySelector('kept-message-list[kind="chat"]');
  if (token && chatList) {
    const chat = +chatList.getAttribute('chat');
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
      await holder.refreshRange(Math.min(...span(list.firstElementChild)), Math.max(...span(list.lastElementChild)));
      const kept = anchors.find(a => document.getElementById(a.id));
      if (kept) holder.own(() => window.scrollBy(0, document.getElementById(kept.id).getBoundingClientRect().top - kept.top));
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
});
// The tag sidebar's "My tags" follows the cards' own tags (D056) without a reload: each card adds and removes its tags
// itself and says so (`kept-tag`, with the tag's new count across the chat)
document.addEventListener('kept-tag', e => {
  const data = e.detail, nav = document.getElementById('tags');
  if (!nav || !data) return;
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
});
