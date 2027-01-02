// <kept-home>: the main page's chats (/; D095, D130): the setup guide's invite while it is unfinished, the Timeline's
// row, the ★ chats in the user's order, then Hidden chats (archived, without ★) folded, in the user's order too. Each
// row has its numbers, dates, state and running work, and the messages' drag handle on its right edge, to move it
// within its list, or across into the other one (D147: dragged into Hidden chats it loses its ★, dragged out it
// gets it back; the folded Hidden chats opens under the pointer, and takes a drop at its top). A chat starred but
// not archived yet dropped there loses its ★ and leaves the page, back in All chats alone, a note saying so (D151).
// All chats stars and unstars too. It draws /api/home; `kept chats list` prints the same numbers.
// Drawn into the page, not a shadow root (the rows share the page's stylesheet). While a sync runs, the status poll
// in chat.js sends its readings (the `kept-status` event): each row's badge is redrawn here from them, and its bar
// (<kept-progress>) takes its own. Nothing else writes into these rows: chat.js rewriting a badge removed Lit's
// markers in it, and the next render (a row moved) stopped halfway, a chat shown twice (2026-12-19).
// The rows are keyed by chat (repeat): a moved row is the same element, its bar and state with it.
import { followRows, openAt, param, setParams } from '@kept/address.js';
import { placeChips } from '@kept/telegram-place.js';  // Telegram's lists and your folders (Q215)
import { LitElement, html, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { getJSON, post } from '@kept/base.js';
import { brief, exactly, short } from '@kept/numbers.js';
import { runTarget } from '@kept/status-bar.js';
import { on } from '@kept/events.js';
import './sync-button.js';

// "375k messages · 56k images · 12k videos · 133 GB": what the Timeline holds at a glance (the user, 2026-12-23: "here
// too big numbers not human readable"), the kinds it has none of left out; `say` exactly gives the tip's 374,827
const KINDS = [['images', 'image'], ['videos', 'video'], ['files', 'file']];
const numbers = (c, say = brief) => [
  say(c.messages, 'message'),
  ...KINDS.filter(([k]) => c[k]).map(([k, w]) => say(c[k], w)),
  ...(c.size ? [c.size] : []),
].join(' · ');

// A row's number as a quiet link to the chat filtered to what it counts (a link inside the row's link, chat.js): the
// user, 2026-12-22: "failed is clickable link other should be links too if possible". Underlined on hover only, the
// failed one red then: red and underlined on the badge's line it stood out more than it should.
const quiet = (c, text, tag, tip, cls = '') => html`<span class="row-link ${cls}" role="link" tabindex="0"
  data-href=${`/chat/${c.container}${tag ? `?tags=${tag}` : ''}`} title=${tip}>${text}</span>`;

const LINKED = [['images', 'image', 'photo'], ['videos', 'video', 'video'], ['files', 'file', 'document']];

// A chat's numbers, each a link to its messages of that kind, its failed downloads (the badge's part), then its size
const linkedNumbers = (c, tips = {}) => {
  const failed = (c.badge || []).find(([cls]) => cls === 'failed');
  const parts = [
    quiet(c, brief(c.messages, 'message'), '', `${exactly(c.messages, 'message')}: open the chat`),
    ...LINKED.filter(([k]) => c[k]).map(([k, w, tag]) => quiet(c, brief(c[k], w), tag,
      `${exactly(c[k], w)}: show its messages with ${w}s`)),
    ...(failed ? [quiet(c, failed[1], 'failed', [failed[2], tips.failed || 'show the messages whose files failed to download'].filter(Boolean).join(': '),
      'failed')] : []),
    ...(c.size ? [c.size] : []),  // last: the one figure that opens nothing (the user: "swap errors with size")
  ];
  return parts.map((part, i) => html`${i ? ' · ' : ''}${part}`);
};

// The dates a chat spans, on its name's line, right: one date when only one is known (an export of likes has none)
// The badge's parts that stand at the row's right: the coverage, how long ago a sync read the chat
const RIGHT_PARTS = new Set(['complete', 'gaps', 'partial', 'unknown', 'read']);

// Where the chat's own app opens it (D173): a quiet ↗ after the name, a link inside the row's link (chat.js)
const appLink = c => c.app_link ? html`<span class="app-link" role="link" tabindex="0" data-href=${c.app_link}
  data-target="_blank" title="Open in Telegram" aria-label="Open in Telegram">↗</span>` : nothing;

const span = c => c.from || c.to ? html`<span class="span">${[c.from, c.to].filter(Boolean)
  .filter((d, i, all) => all.indexOf(d) === i).join(' – ')}</span>` : nothing;

class KeptHome extends LitElement {
  static properties = { data: { state: true }, error: { state: true }, showHidden: { state: true },
                        filter: { state: true },
                        dragOn: { state: true }, note: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.onStatus = e => this.takeStatus(e.detail);
    document.addEventListener('kept-status', this.onStatus);
    // the address holds the filter, Hidden chats unfolded and the chat being read (60-FRONTEND)
    this.filter = param('q');
    this.showHidden = param('hidden') === '1';
    this.load();
    // a chat hidden, starred or removed on another page or by a command, a sync ended: both lists' counts (D262)
    this.unlisten = on(['kept/chat/changed', 'kept/run/ended'], () => { if (!this.dragOn) this.load(); });
  }

  updated() {
    if (this.opened || !this.data) return;
    this.opened = openAt(this, '[data-row]', 'row');
    if (this.opened) followRows(this, '[data-row]', 'row');
  }

  setFilter(words) {
    this.filter = words;
    setParams({ q: words.trim() });
  }

  setShowHidden(on) {
    this.showHidden = on;
    setParams({ hidden: on ? '1' : '' });
  }

  disconnectedCallback() {
    this.unlisten?.();
    document.removeEventListener('kept-status', this.onStatus);
    super.disconnectedCallback();
  }

  /** The status poll's reading: each chat's badge (its state, what is pending or failed), drawn by this component. */
  takeStatus(status) {
    if (!this.data || !status || !status.chats) return;
    const states = new Map(status.chats.filter(c => c.badge).map(c => [String(c.chat_id), c]));
    let changed = false;
    const chats = this.data.chats.map(c => {
      const state = states.get(String(c.chat_id));
      if (!state) return c;
      const { badge, runs = [] } = state;  // its state, and the runs its "syncing now" opens
      if (JSON.stringify([badge, runs]) === JSON.stringify([c.badge, c.runs || []])) return c;
      changed = true;
      return { ...c, badge, runs };
    });
    const t = this.data.timeline, totals = status.totals || {};
    const now = t && { syncing: Boolean(totals.syncing), problems: totals.problems || 0, runs: totals.runs || [] };
    if (now && JSON.stringify(now) !== JSON.stringify(t.status)) {  // the Timeline row's mark and retry link
      changed = true;
      this.data = { ...this.data, chats, timeline: { ...t, status: now } };
      return;
    }
    if (changed) this.data = { ...this.data, chats };
  }

  // The archive's state at the Timeline row's top right, as each chat's row has its own: "syncing now" opening the
  // run's log (or the Jobs page for several), what can be retried opening the Errors page (Q204)
  timelineStatus(t) {
    const s = t.status || {};
    const target = runTarget(s.runs || []);
    const word = s.syncing ? '● syncing now' : target ? '● working now' : '';
    const mark = !word ? nothing : target
      ? html`<span class="badge-part syncing row-link" role="link" tabindex="0" data-href=${target.href}
          title=${target.tip}>${word}</span>`
      : html`<span class="badge-part syncing">${word}</span>`;
    const retry = s.problems ? html`<span class="badge-part errors-link row-link" role="link" tabindex="0"
      data-href="/errors" title="${s.problems.toLocaleString('en-US')} downloads and links the next sync tries again: the Errors page">↻ ${
      short(s.problems)} to retry</span>` : nothing;
    return word || s.problems ? html`<span class="row-status">${mark}${retry}</span>` : nothing;
  }

  load() {
    getJSON('/api/home', 'Chats in kept').then(d => { this.data = d; }, e => { this.error = String(e); });
  }

  /** The chats of one list, as shown: ★ or hidden. */
  list(favourite) {
    return this.data.chats.filter(c => c.favourite === favourite);
  }

  // ---- dragging a row, by any part of it or its handle, within its list or into the other one (D147; D190: the
  // handle alone, at the row's right end, was far from Hidden chats at the left); a click without a move opens the
  // chat. The place is where the line shows: under the row it would follow (under the Timeline for the top of the ★
  // list; on the Hidden chats button for the top of that list), kept while the pointer crosses the gaps between rows,
  // so a release on the line itself lands there. `target` is the list it lands in: true ★, false hidden.
  // ---- the quick filter (the user, 2026-12-23: "also a quick filter here"): the rows whose name holds every word
  // typed, the hidden ones included, as they are typed. Dragging waits until it is cleared: a place among the rows
  // shown is not a place in the whole list.

  filtered(list) {
    const words = (this.filter || '').toLowerCase().replaceAll('ё', 'е').split(/\s+/).filter(Boolean);
    if (!words.length) return list;
    return list.filter(c => {
      const name = String(c.title || '').toLowerCase().replaceAll('ё', 'е');
      return words.every(w => name.includes(w));
    });
  }

  dragStart(e, c) {
    if (this.filter) { e.preventDefault(); return; }
    e.stopPropagation();
    this.dragging = c;
    this.place = null;
    this.target = c.favourite;
    this.dragOn = true;  // the Hidden chats button shows, as a place to drop, even with none hidden
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', String(c.chat_id));
    const row = e.currentTarget.closest?.('[data-row]');  // the row as the picture, not the avatar grabbed
    if (row) e.dataTransfer.setDragImage(row, Math.min(e.offsetX || 24, 200), 24);
    requestAnimationFrame(() => this.querySelector(`[data-row="${c.chat_id}"]`)?.classList.add('dragging'));
  }

  /** Where the pointer is: [the list (true ★, false hidden), the place in it (0 = the top)], or null when over no
   * row. A chat not archived yet may go into Hidden chats too: it leaves the page then (D151). */
  placeAt(e) {
    if (!this.dragging) return null;
    if (e.target.closest?.('.timeline-row')) return [true, 0];
    if (e.target.closest?.('.hidden-toggle')) return [false, 0];
    if (e.target.closest?.('.no-stars')) return [true, 0];
    const row = e.target.closest?.('[data-row]');  // the row, not its badge (which names the chat too)
    if (!row) return null;
    const over = this.data.chats.find(c => String(c.chat_id) === row.dataset.row);
    if (!over) return null;
    const rest = this.list(over.favourite).filter(c => c !== this.dragging);
    if (over === this.dragging) {  // over itself: where it is now
      return [over.favourite, this.list(over.favourite).indexOf(this.dragging)];
    }
    const box = row.getBoundingClientRect();
    return [over.favourite, rest.indexOf(over) + (e.clientY > box.top + box.height / 2 ? 1 : 0)];
  }

  unmark() {
    this.querySelectorAll('.drop-before, .drop-after, .drop-into')
      .forEach(r => r.classList.remove('drop-before', 'drop-after', 'drop-into'));
  }

  /** The line for a place: under the row before it; at the top, under the Timeline (★), on the Hidden chats button
   * (hidden), or over the first row. */
  mark(target, place) {
    this.unmark();
    const rest = this.list(target).filter(c => c !== this.dragging);
    if (place > 0) {
      this.querySelector(`[data-row="${rest[place - 1].chat_id}"]`)?.classList.add('drop-after');
      return;
    }
    const top = target ? this.querySelector('.timeline-row') : this.querySelector('.hidden-toggle');
    if (top) { top.classList.add(target ? 'drop-after' : 'drop-into'); return; }
    const first = rest[0] && this.querySelector(`[data-row="${rest[0].chat_id}"]`);
    (first || this.querySelector('.no-stars'))?.classList.add('drop-before');
  }

  dragOver(e) {
    if (!this.dragging) return;
    const found = this.placeAt(e);
    if (found !== null) {
      [this.target, this.place] = found;
      this.mark(this.target, this.place);
      if (!this.target && !this.showHidden && e.target.closest?.('.hidden-toggle')) this.setShowHidden(true);  // unfold
    }
    if (this.place !== null) e.preventDefault();  // a release anywhere in the list lands on the line shown
    if (e.clientY < 80) window.scrollBy(0, -20);  // towards an edge to scroll, as in a chat
    else if (e.clientY > window.innerHeight - 60) window.scrollBy(0, 20);
  }

  endDrag() {
    this.unmark();
    this.querySelectorAll('.dragging').forEach(r => r.classList.remove('dragging'));
    this.dragging = null;
    this.place = null;
    this.dragOn = false;
  }

  async drop(e) {
    const dragged = this.dragging, place = this.place, target = this.target;
    this.endDrag();
    if (!dragged || place === null) return;
    e.preventDefault();
    e.stopPropagation();  // not a message join (chat.js listens on the document)
    if (!dragged.archived && !target) return this.unstar(dragged);
    this.note = '';
    const moved = { ...dragged, favourite: target };
    const order = this.list(target).filter(c => c.chat_id !== moved.chat_id);
    order.splice(place, 0, moved);
    const others = this.list(!target).filter(c => c.chat_id !== moved.chat_id);
    this.data = { ...this.data, chats: target ? [...order, ...others] : [...others, ...order] };
    const across = target !== dragged.favourite ? { moved: moved.chat_id, on: target } : {};
    const answer = await post('/api/home/order', { chats: order.map(c => c.chat_id), ...across });
    if (answer.error) { this.error = answer.error; this.load(); }
  }

  /** A chat not archived yet dropped into Hidden chats (D151): Hidden chats lists archived chats alone, so it loses
   * its ★ and leaves the page; All chats still has it, where ★ brings it back. */
  async unstar(c) {
    this.data = { ...this.data, chats: this.data.chats.filter(other => other.chat_id !== c.chat_id) };
    this.note = c.title;
    const answer = await post('/api/home/star', { chat_id: c.chat_id, on: false });
    if (answer.error) { this.error = answer.error; this.note = ''; this.load(); }
  }

  badge(c) {  // the chat's state; the failed part opens its failed messages (a link inside the row's link); the dates
    // it spans at the right, one column down the page (the user: "align ... to the right so it will be aligned for
    // eye scan"). Its coverage and age stand beside its name (status())
    // failed: on the numbers' line; syncing: beside the name (status())
    const parts = c.badge.filter(([cls]) => cls !== 'failed' && cls !== 'syncing' && !RIGHT_PARTS.has(cls));
    return html`${parts.map(([cls, text, tip], i) => cls === 'pending'  // what waits to download: those messages
      ? html`${i ? ' ' : ''}${quiet(c, text, 'pending', [tip, this.data.tips[cls] || 'show the messages whose files wait to download'].filter(Boolean).join(': '), `badge-part ${cls}`)}`
      : html`${i ? ' ' : ''}<span class="badge-part ${cls}" title=${tip || this.data.tips[cls] || nothing}>${text}</span>`)}${
      c.from || c.to ? html` <span class="badge-part right-start">${span(c)}</span>` : nothing}`;
  }

  // Its coverage and how long ago it was read, beside its name: what is most worth a glance (the user, 2026-12-23:
  // "swap range and status, status is more important one")
  status(c) {
    // while kept adds to the chat, "syncing now" (its run's log) stands where its coverage does (the user,
    // 2026-12-23: "when it's syncing it should came instead of all messages")
    const syncing = c.badge.find(([cls]) => cls === 'syncing');
    if (syncing) {
      const target = runTarget(c.runs || []);
      const mark = target ? html`<span class="badge-part syncing row-link" role="link" tabindex="0"
          data-href=${target.href} title=${target.tip}>${syncing[1]}</span>`
        : html`<span class="badge-part syncing" title=${syncing[2] || this.data.tips.syncing || nothing}>${syncing[1]}</span>`;
      return html`<span class="row-status">${mark}</span>`;
    }
    const parts = c.badge.filter(([cls]) => RIGHT_PARTS.has(cls));
    return parts.length ? html`<span class="row-status">${parts.map(([cls, text, tip, href]) => href  // its sync's log
      ? html`<span class="badge-part ${cls} row-link" role="link" tabindex="0" data-href=${href}
          title="${tip || this.data.tips[cls] || ''}\n\nClick: the log of the sync that read it">${text}</span>`
      : html`<span class="badge-part ${cls}" title=${tip || this.data.tips[cls] || nothing}>${text}</span>`)}</span>` : nothing;
  }

  row(c) {
    const grip = html`<span class="handle" draggable="true"
      title=${c.archived ? 'Drag to change its place, or into Hidden chats and back'
        : 'Drag to change its place, or into Hidden chats to take it off this page (not in kept yet)'}
      @dragstart=${e => this.dragStart(e, c)} @click=${e => { e.preventDefault(); e.stopPropagation(); }}></span>`;
    if (!c.archived) {  // starred in All chats, not archived yet: its Archive button
      return html`<div class="home-row not-yet" data-row=${c.chat_id} draggable="true" @dragstart=${e => this.dragStart(e, c)}>${unsafeHTML(c.avatar)}<span class="chat-info">
        <span class="name-line"><span class="chat-name">${unsafeHTML(c.icon)}${c.title}</span></span>
        <span class="meta"><span>not in kept yet · <kept-sync-button chat=${c.chat_id}></kept-sync-button></span></span>
        </span>${grip}${this.eye(c)}</div>`;
    }
    return html`<a href="/chat/${c.container}" data-row=${c.chat_id} draggable="true" @dragstart=${e => this.dragStart(e, c)}
      class=${c.favourite ? '' : 'hidden-chat'}>${unsafeHTML(c.avatar)}<span class="chat-info">
      <span class="name-line"><span class="chat-name">${unsafeHTML(c.icon)}${c.title}</span>${appLink(c)}<span
        class="tg-place">${placeChips(c, true)}</span>${this.status(c)}</span>
      <span class="meta"><span>${linkedNumbers(c, this.data.tips)}</span></span>
      <span class="chat-badge" data-chat=${c.chat_id}>${this.badge(c)}</span>
      <kept-progress class="sync-progress" key=${c.chat_id} chat-link="/chat/${c.container}" data-view=${JSON.stringify(c.progress ?? null)}
        ?hidden=${!c.progress}></kept-progress></span>${grip}${this.eye(c)}</a>`;
  }

  /** The eye under the row's drag handle, at its right edge: in one place on every row (beside the name it moved
   * with each name's length: the user, 2027-01-02, "eye dancing around ... put outside under the handle"). The user: "dragging isn't convenient. we need some kind of icon to quickly hide
   * reveal chats"): on a ★ chat it hides it, to the top of Hidden chats (its ★ off, D147); on a hidden one it shows
   * it again, at the end of the ★ list. As a drop across the lists, both counts following at once. */
  eye(c) {
    const hide = c.favourite;
    const tip = !c.archived ? 'Hide: off this page (not in kept yet, its ★ off); All your chats still has it, where ★ brings it back'
      : hide ? 'Hide: into Hidden chats, at their top (its ★ off)' : 'Show: back among the ★ chats, at their end';
    return html`<button type="button" class="eye ${hide ? '' : 'shown'}" aria-label=${hide ? 'hide this chat' : 'show this chat'}
      title=${tip} @click=${e => this.toggle(e, c)}>${hide ? '🙈' : '👁'}</button>`;
  }

  async toggle(e, c) {
    e.preventDefault();
    e.stopPropagation();  // not the row's link
    if (!c.archived) return this.unstar(c);  // Hidden chats lists archived chats alone (D151): it leaves the page
    const target = !c.favourite;
    const moved = { ...c, favourite: target };
    const order = this.list(target).filter(other => other.chat_id !== c.chat_id);
    if (target) order.push(moved); else order.unshift(moved);
    const others = this.list(!target).filter(other => other.chat_id !== c.chat_id);
    this.data = { ...this.data, chats: target ? [...order, ...others] : [...others, ...order] };
    const answer = await post('/api/home/order', { chats: order.map(other => other.chat_id), moved: c.chat_id, on: target });
    if (answer.error) { this.error = answer.error; this.load(); }
  }

  timeline(t) {  // every chat in one, by date: a chat of chats
    return html`<a href="/all" class="timeline-row" title="every message in kept by date, from every chat">
      ${unsafeHTML(t.avatar)}<span class="chat-info"><span class="name-line"><span class="chat-name">Timeline</span><span
        class="timeline-hint">every chat in one, by date</span>${this.timelineStatus(t)}</span>
      <span class="meta"><span title="${numbers(t, exactly)} · ${exactly(t.chats, 'chat')}">${numbers(t)} · ${
        brief(t.chats, 'chat')}</span></span>
      <span class="chat-badge">${t.from || t.to ? html`<span class="badge-part right-start">${span(t)}</span>` : nothing}</span>
      <kept-progress class="sync-progress" key="all" data-view=${JSON.stringify(t.progress ?? null)}
        ?hidden=${!t.progress}></kept-progress></span></a>`;
  }

  render() {
    if (this.error) return html`<p class="muted">Cannot read the archive: ${this.error}</p>`;
    if (!this.data) return html`<p class="muted">Reading the archive…</p>`;
    const d = this.data;
    const filtering = Boolean((this.filter || '').trim());
    const shown = this.filtered(this.list(true)), hidden = this.filtered(this.list(false));
    return html`
      ${d.setup_needed ? html`<a class="setup-invite" href="/setup"><b>👋 Finish setting up kept</b><span>A few
        questions, each explained: a lock for your Telegram login, connecting Telegram, what to do with photos and
        videos. About ten minutes.</span><span class="go">Open the setup guide ›</span></a>` : nothing}
      <h1>Chats in kept <input class="chat-filter" type="search" placeholder="Filter by name" .value=${this.filter || ''}
        @input=${e => this.setFilter(e.target.value)} aria-label="show only the chats whose name holds these words"
        title="show only the chats whose name holds these words; Esc clears"
        @keydown=${e => { if (e.key === 'Escape') { this.setFilter(''); e.target.value = ''; } }}>
        <a class="all-chats-link" href="/chats">All your chats (${short(d.known)}) →</a></h1>
      ${this.note ? html`<p class="muted home-note">${this.note} left this page: it was not in kept yet, and Hidden
        chats lists chats in kept. It is still in <a href="/chats">All your chats</a>, where ★ brings it back.
        <button class="link" @click=${() => { this.note = ''; }} title="hide this note">✕</button></p>` : nothing}
      <div class="chats" @dragover=${e => this.dragOver(e)} @drop=${e => this.drop(e)}
        @dragend=${() => this.endDrag()}>${d.timeline && !filtering ? this.timeline(d.timeline) : nothing}
        ${repeat(shown, c => c.chat_id, c => this.row(c))}
        ${d.chats.length ? nothing : html`<p class="muted">Nothing in kept yet.</p>`}
        ${filtering && !shown.length && !hidden.length ? html`<p class="muted">No chat in kept has a name holding
          “${this.filter.trim()}”. <a href="/chats">All your chats</a> lists the others.</p>` : nothing}
        ${d.chats.length && !shown.length && !filtering ? html`<p class="muted no-stars">No ★ chats: star one in All your chats,
          or drag one here from Hidden chats.</p>` : nothing}</div>
      ${hidden.length || (this.dragOn && !filtering) ? html`<button class="hidden-toggle" @click=${() => this.setShowHidden(!this.showHidden)}
        @dragover=${e => this.dragOver(e)} @drop=${e => this.drop(e)}
        title="drop a chat here to hide it: it leaves the ★ list, at the top of Hidden chats">
        ${this.showHidden || filtering ? '▾' : '▸'} Hidden chats (${hidden.length})</button>
        ${this.showHidden || filtering ? html`<div class="chats" @dragover=${e => this.dragOver(e)} @drop=${e => this.drop(e)}
          @dragend=${() => this.endDrag()}>${repeat(hidden, c => c.chat_id, c => this.row(c))}</div>`
          : nothing}` : nothing}`;
  }
}

customElements.define('kept-home', KeptHome);
