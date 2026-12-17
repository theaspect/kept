// <kept-home>: the home page's archived chats (/; D095): the setup guide's invite while it is unfinished, then one row
// per chat (the most recently active first) with its numbers, dates, state and running work, and the Timeline's row
// when there are several. It draws /api/home; `kept chats list` prints the same numbers.
// Drawn into the page, not a shadow root: the status poll in chat.js updates each row's badge (.chat-badge) and bar
// (<kept-progress>) while a sync runs, and the rows share the page's stylesheet.
import { LitElement, html, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { getJSON, post } from '@kept/base.js';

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
    getJSON('/api/home').then(d => { this.data = d; }, e => { this.error = String(e); });
  }

  badge(c) {  // the chat's state; the failed part opens its failed messages (a link inside the row's link)
    return c.badge.map(([cls, text], i) => html`${i ? ' ' : ''}<span class="badge-part ${cls}" title=${this.data.tips[cls] || nothing}
      role=${cls === 'failed' ? 'link' : nothing} tabindex=${cls === 'failed' ? '0' : nothing}
      data-href=${cls === 'failed' ? `/chat/${c.container}?tags=failed` : nothing}>${text}</span>`);
  }

  async hide(e, c) {  // the eye: off the list (under Hidden chats), or back; a link's click must not open the chat
    e.preventDefault();
    e.stopPropagation();
    const answer = await post('/api/chat-settings', { chat_id: c.chat_id, name: 'hidden', value: !c.hidden });
    if (answer.error) { this.error = answer.error; return; }
    c.hidden = !c.hidden;
    this.data = { ...this.data };
  }

  row(c) {
    const tip = c.hidden ? 'Show on the home page again' : 'Hide from the home page (still in All chats, search and the Timeline)';
    return html`<a href="/chat/${c.container}" class=${c.hidden ? 'hidden-chat' : ''}>${unsafeHTML(c.avatar)}<span class="chat-info">
      <span class="chat-name">${unsafeHTML(c.icon)}${c.title}</span>
      <span class="meta"><span>${numbers(c)}</span><span class="span">${c.from} – ${c.to}</span></span>
      <span class="chat-badge" data-chat=${c.chat_id}>${this.badge(c)}</span>
      <kept-progress class="sync-progress" key=${c.chat_id} data-view=${JSON.stringify(c.progress ?? null)}
        ?hidden=${!c.progress}></kept-progress></span>
      <span class="eye" role="button" tabindex="0" title=${tip} aria-label=${tip}
        @click=${e => this.hide(e, c)} @keydown=${e => { if (e.key === 'Enter' || e.key === ' ') this.hide(e, c); }}
        >${c.hidden ? '🙈' : '👁'}</span></a>`;  // the eye: shown; the covered eyes: hidden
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
    const shown = d.chats.filter(c => !c.hidden), hidden = d.chats.filter(c => c.hidden);
    return html`
      ${d.setup_needed ? html`<a class="setup-invite" href="/setup"><b>👋 Finish setting up Kept</b><span>A few
        questions, each explained: a lock for your Telegram login, connecting Telegram, what to do with photos and
        videos. About ten minutes.</span><span class="go">Open the setup guide ›</span></a>` : nothing}
      <h1>Archived chats <a class="all-chats-link" href="/chats">All your chats (${d.known.toLocaleString('en-US')}) →</a></h1>
      <div class="chats">${d.timeline ? this.timeline(d.timeline) : nothing}${shown.map(c => this.row(c))}
        ${d.chats.length ? nothing : html`<p class="muted">Nothing archived yet.</p>`}</div>
      ${hidden.length ? html`<button class="hidden-toggle" @click=${() => { this.showHidden = !this.showHidden; }}>
        ${this.showHidden ? '▾' : '▸'} Hidden chats (${hidden.length})</button>
        ${this.showHidden ? html`<div class="chats">${hidden.map(c => this.row(c))}</div>` : nothing}` : nothing}`;
  }
}

customElements.define('kept-home', KeptHome);
