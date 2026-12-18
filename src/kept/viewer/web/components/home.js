// <kept-home>: the main page's chats (/; D095, D130): the setup guide's invite while it is unfinished, the Timeline's
// row, the ★ chats in the user's order, then Hidden chats (archived, without ★) folded, in the user's order too. Each
// row has its numbers, dates, state and running work, a ⠿ handle to drag it within its list, and its ★. It draws
// /api/home; `kept chats list` prints the same numbers.
// Drawn into the page, not a shadow root: the status poll in chat.js updates each row's badge (.chat-badge) and bar
// (<kept-progress>) while a sync runs, and the rows share the page's stylesheet.
import { LitElement, html, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { getJSON, post } from '@kept/base.js';
import './star-button.js';
import './sync-button.js';

const counted = (n, word) => `${n.toLocaleString('en-US')} ${word}${n === 1 ? '' : 's'}`;

// "1,234 messages · 56 images · 2 videos · 1.2 GB": what a chat holds, the kinds it has none of left out
const numbers = c => [
  counted(c.messages, 'message'),
  ...[['images', 'image'], ['videos', 'video'], ['files', 'file']].filter(([k]) => c[k]).map(([k, w]) => counted(c[k], w)),
  ...(c.size ? [c.size] : []),
].join(' · ');

class KeptHome extends LitElement {
  static properties = { data: { state: true }, error: { state: true }, showHidden: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  load() {
    getJSON('/api/home').then(d => { this.data = d; }, e => { this.error = String(e); });
  }

  /** The chats of one list, as shown: ★ or hidden. */
  list(favourite) {
    return this.data.chats.filter(c => c.favourite === favourite);
  }

  // ---- dragging a row by its handle within its own list (as messages in a chat)
  dragStart(e, c) {
    e.stopPropagation();
    this.dragging = c;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', String(c.chat_id));
  }

  /** Where the pointer is over a row of the dragged chat's list: before or after it; null elsewhere. */
  dropSpot(e) {
    const row = e.target.closest?.('[data-chat]');
    if (!this.dragging || !row) return null;
    const over = this.data.chats.find(c => String(c.chat_id) === row.dataset.chat);
    if (!over || over.favourite !== this.dragging.favourite || over === this.dragging) return null;
    const box = row.getBoundingClientRect();
    return { row, over, after: e.clientY > box.top + box.height / 2 };
  }

  unmark() {
    this.querySelectorAll('.drop-before, .drop-after').forEach(r => r.classList.remove('drop-before', 'drop-after'));
  }

  dragOver(e) {
    const spot = this.dropSpot(e);
    this.unmark();
    if (!spot) return;
    e.preventDefault();
    spot.row.classList.add(spot.after ? 'drop-after' : 'drop-before');
  }

  async drop(e) {
    const spot = this.dropSpot(e);
    this.unmark();
    const moved = this.dragging;
    this.dragging = null;
    if (!spot) return;
    e.preventDefault();
    const order = this.list(moved.favourite).filter(c => c !== moved);
    order.splice(order.indexOf(spot.over) + (spot.after ? 1 : 0), 0, moved);
    const others = this.list(!moved.favourite);
    this.data = { ...this.data, chats: moved.favourite ? [...order, ...others] : [...others, ...order] };
    const answer = await post('/api/home/order', { chats: order.map(c => c.chat_id) });
    if (answer.error) { this.error = answer.error; this.load(); }
  }

  badge(c) {  // the chat's state; the failed part opens its failed messages (a link inside the row's link)
    return c.badge.map(([cls, text], i) => html`${i ? ' ' : ''}<span class="badge-part ${cls}" title=${this.data.tips[cls] || nothing}
      role=${cls === 'failed' ? 'link' : nothing} tabindex=${cls === 'failed' ? '0' : nothing}
      data-href=${cls === 'failed' ? `/chat/${c.container}?tags=failed` : nothing}>${text}</span>`);
  }

  row(c) {
    const grip = html`<span class="handle" draggable="true" title="Drag to change its place in this list"
      @dragstart=${e => this.dragStart(e, c)} @click=${e => { e.preventDefault(); e.stopPropagation(); }}>⠿</span>`;
    const star = html`<kept-star chat=${c.chat_id} ?on=${c.favourite} @kept-star=${() => this.load()}></kept-star>`;
    if (!c.archived) {  // starred in All chats, not archived yet: its Archive button
      return html`<div class="home-row not-yet" data-chat=${c.chat_id}>${grip}${unsafeHTML(c.avatar)}<span class="chat-info">
        <span class="chat-name">${unsafeHTML(c.icon)}${c.title}</span>
        <span class="meta"><span>not archived yet · <kept-sync-button chat=${c.chat_id}></kept-sync-button></span></span>
        </span>${star}</div>`;
    }
    return html`<a href="/chat/${c.container}" data-chat=${c.chat_id} draggable="false"
      class=${c.favourite ? '' : 'hidden-chat'}>${grip}${unsafeHTML(c.avatar)}<span class="chat-info">
      <span class="chat-name">${unsafeHTML(c.icon)}${c.title}</span>
      <span class="meta"><span>${numbers(c)}</span><span class="span">${c.from} – ${c.to}</span></span>
      <span class="chat-badge" data-chat=${c.chat_id}>${this.badge(c)}</span>
      <kept-progress class="sync-progress" key=${c.chat_id} data-view=${JSON.stringify(c.progress ?? null)}
        ?hidden=${!c.progress}></kept-progress></span>${star}</a>`;
  }

  timeline(t) {  // every chat in one, by date: a chat of chats
    return html`<a href="/all" class="timeline-row" title="every archived message by date, from every chat">
      ${unsafeHTML(t.avatar)}<span class="chat-info"><span class="chat-name">Timeline</span>
      <span class="meta"><span>${numbers(t)} · ${t.chats} chats</span><span class="span">${t.from} – ${t.to}</span></span>
      <span class="chat-badge muted">every chat in one, by date</span></span></a>`;
  }

  render() {
    if (this.error) return html`<p class="muted">Cannot read the archive: ${this.error}</p>`;
    if (!this.data) return html`<p class="muted">Reading the archive…</p>`;
    const d = this.data;
    const shown = this.list(true), hidden = this.list(false);
    return html`
      ${d.setup_needed ? html`<a class="setup-invite" href="/setup"><b>👋 Finish setting up kept</b><span>A few
        questions, each explained: a lock for your Telegram login, connecting Telegram, what to do with photos and
        videos. About ten minutes.</span><span class="go">Open the setup guide ›</span></a>` : nothing}
      <h1>Archived chats <a class="all-chats-link" href="/chats">All your chats (${d.known.toLocaleString('en-US')}) →</a></h1>
      <div class="chats" @dragover=${e => this.dragOver(e)} @drop=${e => this.drop(e)}
        @dragend=${() => { this.dragging = null; this.unmark(); }}>${d.timeline ? this.timeline(d.timeline) : nothing}
        ${shown.map(c => this.row(c))}
        ${d.chats.length ? nothing : html`<p class="muted">Nothing archived yet.</p>`}
        ${d.chats.length && !shown.length ? html`<p class="muted">No ★ chats: star one under Hidden chats, or in
          All your chats.</p>` : nothing}</div>
      ${hidden.length ? html`<button class="hidden-toggle" @click=${() => { this.showHidden = !this.showHidden; }}>
        ${this.showHidden ? '▾' : '▸'} Hidden chats (${hidden.length})</button>
        ${this.showHidden ? html`<div class="chats" @dragover=${e => this.dragOver(e)} @drop=${e => this.drop(e)}
          @dragend=${() => { this.dragging = null; this.unmark(); }}>${hidden.map(c => this.row(c))}</div>`
          : nothing}` : nothing}`;
  }
}

customElements.define('kept-home', KeptHome);
