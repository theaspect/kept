// <kept-sync-button chat="id" [label="Keep"] [full]>: starts the Sync job for one chat (the same as
// `kept telegram sync --chat id`), then links to the run on the Jobs page. On the all-chats page it reads "Keep" (a first
// sync reads the whole history); in a chat's header "⟳ Sync" (incremental unless the chat is set to full, D079) with
// `full`: a second button reads every message again (`--full`). While another run holds Telegram's session the
// job is queued (D081) and the button says its place; a refusal is said beside the buttons. With `star` (All chats),
// archiving a chat also stars it, so it shows on the main page (D130).
import { LitElement, html, css, nothing } from 'lit';
import { post } from '@kept/base.js';

class KeptSyncButton extends LitElement {
  static properties = {
    chat: {}, label: {}, full: { type: Boolean }, star: { type: Boolean },
    run: { state: true }, queued: { state: true }, error: { state: true }, busy: { state: true },
  };

  static styles = css`
    :host { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 400; }
    /* small rounded buttons, like the header's other controls (the AI switch, Chat settings) */
    button { font: inherit; font-size: 12px; line-height: 1.4; border: 1px solid var(--line); border-radius: 12px;
      background: var(--card); color: var(--text); padding: 2px 10px; cursor: pointer; white-space: nowrap; }
    button:hover { border-color: var(--accent); color: var(--accent); }
    button.quiet { color: var(--muted); }
    button[disabled] { opacity: .6; cursor: progress; }
    a { color: var(--accent); text-decoration: none; white-space: nowrap; } a:hover { text-decoration: underline; }
    .error { color: var(--danger); font-size: 12.5px; }
  `;

  constructor() {
    super();
    this.label = 'Keep';  // into kept (Q215: never "Archive", Telegram's word)
    this.full = false;
    this.run = 0;
    this.queued = null;
    this.error = '';
    this.busy = '';
  }

  async start(full) {
    this.busy = full ? 'full' : 'sync';
    const values = { chats: [this.chat], ...(full ? { full: true } : {}) };
    const answer = await post('/api/jobs/start', { job: 'sync', values });
    this.busy = '';
    this.error = answer.error || '';
    if (answer.run) this.run = answer.run;
    if (answer.queued) this.queued = answer;
    if (this.star && (answer.run || answer.queued)) {  // archived from All chats: on the main page too
      await post('/api/home/star', { chat_id: Number(this.chat), on: true });
      const star = this.closest('.known-chat')?.querySelector('kept-star');
      if (star) star.on = true;
    }
  }

  render() {
    if (this.run) {
      return html`<a href="/jobs" title="follow it, or stop it, on the Jobs page">syncing · run ${this.run} ›</a>`;
    }
    if (this.queued) {
      return html`<a href="/jobs" title="${this.queued.why}; it starts by itself when that ends (cancel it on the Jobs page)"
        >queued · number ${this.queued.position} ›</a>`;
    }
    return html`<button type="button" ?disabled=${Boolean(this.busy)}
        title="start the Sync job for this chat (kept telegram sync --chat ${this.chat}): ${this.full
          ? 'the new messages and the last days again, or every message if the chat is set to full'
          : 'its whole history, the first time'}" @click=${() => this.start(false)}
        >${this.busy === 'sync' ? 'starting…' : this.label}</button>
      ${this.full ? html`<button type="button" class="quiet" ?disabled=${Boolean(this.busy)}
        title="read every message of this chat again (kept telegram sync --chat ${this.chat} --full): finds edits and deletions anywhere"
        @click=${() => this.start(true)}>${this.busy === 'full' ? 'starting…' : 'Full sync'}</button>` : nothing}
      ${this.error ? html`<span class="error">${this.error}</span>` : nothing}`;
  }
}

customElements.define('kept-sync-button', KeptSyncButton);
