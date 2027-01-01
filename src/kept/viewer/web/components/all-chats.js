// <kept-all-chats>: every chat kept knows (2026-12-19, from chat.js and viewer.all_chats), drawn from
// /api/chats/all: your chat list and the chats messages were forwarded from, archived ones with their numbers, the
// rest with Archive (a sync, starring it), a chat whose messages disappear said so. Typing filters by name; a row of
// toggles each narrows by yours, archived, kind or folder (one pick per row, a second click clears it); sorted
// archived first, by the newest message, or by name. It opens on your own chats.
import { followRows, openAt, param, setParams } from '@kept/address.js';
import { exact, short } from '@kept/numbers.js';
import { HIDDEN_PLACES, PLACES, placeChips } from '@kept/telegram-place.js';
import { LitElement, html, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { getJSON, post } from '@kept/base.js';
import { on } from '@kept/events.js';
import '@kept/sync-button.js';
import '@kept/star-button.js';

const gone = c => (c.telegram === 'gone' ? 1 : 0);  // deleted accounts last, whatever the order
const SORTS = {
  order: (x, y) => x.order - y.order,
  date: (x, y) => gone(x) - gone(y) || y.active - x.active || x.title.localeCompare(y.title),
  name: (x, y) => gone(x) - gone(y) || x.title.localeCompare(y.title),
};

class KeptAllChats extends LitElement {
  static properties = { data: { state: true }, error: { state: true }, words: { state: true },
                        picked: { state: true }, sort: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    // the address holds the words, the picks, the order and the chat being read (60-FRONTEND)
    this.words = param('q').toLowerCase();
    this.picked = {};  // every chat but those not in your Telegram (the user: "hidden by default but possible to see")
    for (const key of ['place', 'kind', 'folder']) if (param(key)) this.picked[key] = param(key);
    if (param('kept')) this.picked.archived = param('kept') === 'yes';
    this.sort = SORTS[param('sort')] ? param('sort') : 'order';
    this.load();
    this.unlisten = on('kept/chat/changed', () => this.load());  // kept, hidden or starred elsewhere (D262)
  }

  disconnectedCallback() {
    this.unlisten?.();
    super.disconnectedCallback();
  }

  load() {
    getJSON('/api/chats/all', 'All your chats').then(d => { if (d.error) this.error = d.error; else this.data = d; });
  }

  updated() {
    if (this.opened || !this.data) return;
    this.opened = openAt(this, '[data-row]', 'row');
    if (this.opened) followRows(this, '[data-row]', 'row');
  }

  toAddress() {
    const p = this.picked;
    setParams({ q: this.words, place: p.place, kind: p.kind, folder: p.folder,
      kept: p.archived === undefined ? '' : p.archived ? 'yes' : 'no', sort: this.sort === 'order' ? '' : this.sort });
  }

  // Remove from kept, asked twice (Q217: hidden, nothing deleted; "should also stop any jobs related to that chat")
  async remove(c) {
    if (this.removing !== c.chat_id) { this.removing = c.chat_id; this.requestUpdate(); return; }
    this.removing = null;
    const answer = await post('/api/jobs/remove-chat', { chat: c.chat_id });
    if (answer.error) { this.error = answer.error; return; }
    c.removed = true;
    this.requestUpdate();
  }

  pick(key, value) {
    const picked = {...this.picked};
    if (picked[key] === value) delete picked[key]; else picked[key] = value;
    this.picked = picked;
    this.toAddress();
  }

  shows(c) {
    const p = this.picked;
    return (!this.words || c.title.includes(this.words))
      && (p.place === undefined ? !HIDDEN_PLACES.includes(c.telegram) : c.telegram === p.place)
      && (p.archived === undefined || c.archived === p.archived)
      && (p.kind === undefined || c.kind === p.kind)
      && (p.folder === undefined || c.folders.includes(p.folder));
  }

  toggle(key, value, label, tip) {
    return html`<button type="button" class="pick ${this.picked[key] === value ? 'on' : ''}" title=${tip || nothing}
      @click=${() => this.pick(key, value)}>${label}</button>`;
  }

  row(c) {
    const chips = placeChips(c);
    const state = c.removed  // removed from kept (Q217): nothing deleted, Keep brings it back
      ? html`<span class="not-archived removed-state" title=${`${exact(c.count)} messages, hidden everywhere`}>removed
          from kept · <kept-sync-button chat=${c.chat_id} star></kept-sync-button></span>`
      : c.archived
      ? html`<span class="archived-state" title=${`${exact(c.count)} messages in kept`}>${short(c.count)} message${
          c.count === 1 ? '' : 's'} in kept · last ${c.last} · <button type="button" class="remove ${this.removing ===
          c.chat_id ? 'really' : ''}" title="hide it everywhere in kept and stop its jobs; nothing is deleted, Keep brings it back"
          @click=${() => this.remove(c)}>${this.removing === c.chat_id ? 'Really remove?' : 'Remove from kept'}</button></span>`
      : c.timer
        ? html`<span class="not-archived timed" title="Telegram's API terms forbid keeping messages from disappearing, so a sync skips this chat">⏱ messages disappear after ${c.timer} · not archived</span>`
        : html`<span class="not-archived">${c.posted ? html`<span title=${`its last message is number ${
          exact(c.posted)}: about that many were ever posted, deleted ones included`}>~${short(c.posted)} messages</span>
          · ` : nothing}not in kept · <kept-sync-button chat=${c.chat_id} star></kept-sync-button></span>`;
    const name = c.href ? html`<a href=${c.href}>${unsafeHTML(c.name_html)}</a>` : unsafeHTML(c.name_html);
    return html`<div class="known-chat" data-row=${c.chat_id}>${unsafeHTML(c.avatar)}<span class="chat-info"><span class="chat-line"><span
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
      autocomplete="off" .value=${this.words} @input=${e => { this.words = e.target.value.trim().toLowerCase();
        this.toAddress(); }}><span class="filter-group">${
      Object.entries(PLACES).map(([key, [label, tip]]) => this.toggle('place', key,
        `${label} (${(d.places[key] || 0).toLocaleString('en-US')})`, tip))}</span><span
      class="filter-group">${this.toggle('archived', true, 'in kept')}${this.toggle('archived', false, 'not in kept')}</span><span
      class="filter-group">${d.kinds.map(k => this.toggle('kind', k.kind, k.name))}</span><span class="filter-group">${
      d.folders.map(l => this.toggle('folder', l.name, `${l.name} (${l.count})`, 'your Telegram folder'))}</span><span
      class="filter-group sort-group">sort: ${
      [['order', 'in kept first'], ['date', 'recent'], ['name', 'name']].map(([key, label]) => html`<button type="button"
        class="sort ${this.sort === key ? 'on' : ''}" @click=${() => { this.sort = key; this.toAddress(); }}>${label}</button>`)}</span><span
      id="chat-count" class="muted">${shown.length.toLocaleString('en-US')} shown</span></div><div id="all-chats">${
      repeat(shown, c => c.chat_id, c => this.row(c))}</div>`;
  }
}

customElements.define('kept-all-chats', KeptAllChats);
