// <kept-chat-head class="chat-head" data-view={title, avatar, icon, chat, sync, status, coverage, filter}>: a chat
// page's head (2026-12-19, from chat.js and viewer.chat): back to the chats, its picture and name, Sync and the chat's
// settings, its status line (<kept-status-bar>), what of its history is archived (the coverage line, following a
// running sync: the rail says it, kept-coverage) and the filter in force. ▴ folds it to one line, remembered in this
// browser (set on the element before it is drawn, so it never jumps); the progress bars inside go compact with it.
import { LitElement, html, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import '@kept/sync-button.js';
import '@kept/chat-settings.js';

class KeptChatHead extends LitElement {
  static properties = { view: { state: true }, folded: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {}; }
    this.folded = this.classList.contains('folded');
    this.onCoverage = e => { if (e.detail) this.view = {...this.view, coverage: e.detail}; };
    document.addEventListener('kept-coverage', this.onCoverage);
  }

  disconnectedCallback() {
    document.removeEventListener('kept-coverage', this.onCoverage);
    super.disconnectedCallback();
  }

  fold() {
    this.folded = !this.folded;
    try { localStorage.setItem('kept.headFolded', this.folded ? '1' : '0'); } catch (err) { /* private window */ }
  }

  updated() {
    this.classList.toggle('folded', this.folded);
    this.querySelectorAll('kept-progress').forEach(p => { p.compact = this.folded; });
  }

  render() {
    const v = this.view || {}, s = v.status;
    return html`<a class="back" href="/" title="the list of all archived chats">← All chats</a><h1
      class="chat-title">${unsafeHTML(v.avatar || '')}<span class="title-text" title=${v.title || ''}>${
      unsafeHTML(v.icon || '')}${v.title || ''}</span><span class="head-actions">${v.sync
      ? html`<kept-sync-button chat=${v.chat} label="⟳ Sync" full></kept-sync-button>` : nothing}<kept-chat-settings
      chat=${v.chat}></kept-chat-settings><button type="button" class="head-fold" aria-expanded=${this.folded ? 'false' : 'true'}
      title="fold the header to one line (the numbers and the run's stages in its tip); again to unfold"
      @click=${() => this.fold()}>▴</button></span></h1>${s
      ? html`<kept-status-bar class="muted status-bar chat-status" chat=${v.chat} container=${v.container}
          data-view=${JSON.stringify(s)}></kept-status-bar>`
      : html`<div class="muted">0 messages</div>`}${unsafeHTML(v.coverage || '')}${unsafeHTML(v.filter || '')}`;
  }
}

customElements.define('kept-chat-head', KeptChatHead);

// <kept-timeline-head class="chat-head" data-view={avatar, total, chats, dates, switch}>: the Timeline's head: how
// many messages from how many chats, the dates in force, and the chats without ★ shown or left out (a link flipping
// ?hidden=0)
class KeptTimelineHead extends LitElement {
  static properties = { view: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {}; }
  }

  render() {
    const v = this.view || {};
    return html`<a class="back" href="/" title="the list of all archived chats">← All chats</a><h1 class="chat-title">${
      unsafeHTML(v.avatar || '')}Timeline</h1><div class="muted">${(v.total || 0).toLocaleString('en-US')} messages from ${
      v.chats || 0} chats by date${v.dates ? ` · ${v.dates}` : ''}; each chat keeps its own groups; join and cut in the
      chat itself${v.switch ? html` · <a href=${v.switch.href}
        title="the chats without ★ (under Hidden chats on the main page)">${v.switch.text}</a>` : nothing}</div>`;
  }
}

customElements.define('kept-timeline-head', KeptTimelineHead);
