// <kept-all-chats>: every chat kept knows (2026-12-19, from chat.js and viewer.all_chats), drawn from
// /api/chats/all: your chat list and the chats messages were forwarded from, archived ones with their numbers, the
// rest with Archive (a sync, starring it), a chat whose messages disappear said so. Typing filters by name; a row of
// toggles each narrows by yours, archived, kind or folder (one pick per row, a second click clears it); sorted
// archived first, by the newest message, or by name. It opens on your own chats.
import { exact, short } from '@kept/numbers.js';
import { LitElement, html, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { getJSON } from '@kept/base.js';
import '@kept/sync-button.js';
import '@kept/star-button.js';

const SORTS = {
  order: (x, y) => x.order - y.order,
  date: (x, y) => y.active - x.active || x.title.localeCompare(y.title),
  name: (x, y) => x.title.localeCompare(y.title),
};

// Telegram's own lists by their names in Telegram: its Archived folder is not kept's archive (the user, 2026-12-25:
// "somehow mark deleted chats, \"telegram\" archived ones")
const listName = n => ({ main: 'main list', archive: "Telegram's Archived" })[n] || n;

class KeptAllChats extends LitElement {
  static properties = { data: { state: true }, error: { state: true }, words: { state: true },
                        picked: { state: true }, sort: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.words = '';
    this.picked = {yours: true};  // the page opens on your own chats, not the channels seen in forwards
    this.sort = 'order';
    getJSON('/api/chats/all', 'All your chats').then(d => { if (d.error) this.error = d.error; else this.data = d; });
  }

  pick(key, value) {
    const picked = {...this.picked};
    if (picked[key] === value) delete picked[key]; else picked[key] = value;
    this.picked = picked;
  }

  shows(c) {
    const p = this.picked;
    return (!this.words || c.title.includes(this.words))
      && (p.yours === undefined || c.yours === p.yours)
      && (p.archived === undefined || c.archived === p.archived)
      && (p.kind === undefined || c.kind === p.kind)
      && (p.list === undefined || c.lists.includes(p.list));
  }

  toggle(key, value, label, tip) {
    return html`<button type="button" class="pick ${this.picked[key] === value ? 'on' : ''}" title=${tip || nothing}
      @click=${() => this.pick(key, value)}>${label}</button>`;
  }

  row(c) {
    const chips = c.lists.length ? c.lists.map(n => html`<span class="list-chip">${listName(n)}</span>`)
      : html`<span class="list-chip faint">seen as a forward source</span>`;
    const state = c.archived
      ? html`<span class="archived-state">${c.count.toLocaleString('en-US')} message${c.count === 1 ? '' : 's'} · last ${c.last}</span>`
      : c.timer
        ? html`<span class="not-archived timed" title="Telegram's API terms forbid keeping messages from disappearing, so a sync skips this chat">⏱ messages disappear after ${c.timer} · not archived</span>`
        : html`<span class="not-archived">${c.posted ? html`<span title=${`its last message is number ${
          exact(c.posted)}: about that many were ever posted, deleted ones included`}>~${short(c.posted)} messages</span>
          · ` : nothing}not archived · <kept-sync-button chat=${c.chat_id} star></kept-sync-button></span>`;
    const name = c.href ? html`<a href=${c.href}>${unsafeHTML(c.name_html)}</a>` : unsafeHTML(c.name_html);
    return html`<div class="known-chat">${unsafeHTML(c.avatar)}<span class="chat-info"><span class="chat-line"><span
      class="chat-name"><kept-star chat=${c.chat_id} ?on=${c.starred}></kept-star>${name}</span>${c.active_day
      ? html`<span class="last-active">${c.active_day}</span>` : nothing}</span><span class="meta"><span
      class="chips"><span class="kind-name">${c.kind_name}</span>${chips}</span>${state}</span></span></div>`;
  }

  render() {
    if (this.error) return html`<p class="muted">Cannot read the chats: ${this.error}</p>`;
    if (!this.data) return html`<p class="muted">Reading the chats…</p>`;
    const d = this.data;
    const shown = d.chats.filter(c => this.shows(c)).sort(SORTS[this.sort]);
    return html`<div class="chat-filters"><input id="chat-filter" type="search" placeholder="Filter by name"
      autocomplete="off" @input=${e => { this.words = e.target.value.trim().toLowerCase(); }}><span class="filter-group">${
      this.toggle('yours', true, 'in your chats', 'the chats in your chat list (any folder, the archive too) and the archived ones')}${
      this.toggle('yours', false, 'only seen in forwards', 'channels and groups you are not in: kept saw them only as the origin of forwarded messages')}</span><span
      class="filter-group">${this.toggle('archived', true, 'archived')}${this.toggle('archived', false, 'not archived')}</span><span
      class="filter-group">${d.kinds.map(k => this.toggle('kind', k.kind, k.name))}</span><span class="filter-group">${
      d.lists.map(l => this.toggle('list', l.name, `${listName(l.name)} (${l.count})`))}</span><span class="filter-group sort-group">sort: ${
      [['order', 'archived first'], ['date', 'recent'], ['name', 'name']].map(([key, label]) => html`<button type="button"
        class="sort ${this.sort === key ? 'on' : ''}" @click=${() => { this.sort = key; }}>${label}</button>`)}</span><span
      id="chat-count" class="muted">${shown.length.toLocaleString('en-US')} shown</span></div><div id="all-chats">${
      repeat(shown, c => c.chat_id, c => this.row(c))}</div>`;
  }
}

customElements.define('kept-all-chats', KeptAllChats);
