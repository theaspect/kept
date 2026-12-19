// Block editing on a chat's page (D023), started by <kept-message-list> once its first page is in (2026-12-19, from
// chat.js): drag a message's handle onto another message to join them, out of a block to detach; Shift+click selects a
// range of handles, Ctrl+click one more; the bar drags a whole block, its scissors break it up. Every change can be
// undone from the notice or with Ctrl+Z. It drives the list through its methods (own, refreshRange) and marks its
// cards (selected, drop lines, a flash): classes on the card elements the list made, never inside what a card drew.
export function editBlocks(holder) {
  const list = holder.list, topBar = document.querySelector('header');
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
  }}
