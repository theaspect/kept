// <kept-sync-button chat="id" [label="Archive"] [full]>: starts the Sync job for one chat (the same as
// `kept sync --chat id`), then links to the run on the Jobs page. On the all-chats page it reads "Archive" (a first
// sync reads the whole history); in a chat's header "⟳ Sync" (incremental unless the chat is set to full, D079) with
// `full`: a second button reads every message again (`--full`). While another run holds Telegram's session the
// job is queued (D081) and the button says its place; a refusal is said beside the buttons.
import { LitElement, html, css, nothing } from 'lit';
import { post } from '@kept/base.js';
import 'webawesome/components/button/button.js';

class KeptSyncButton extends LitElement {
  static properties = {
    chat: {}, label: {}, full: { type: Boolean },
    run: { state: true }, queued: { state: true }, error: { state: true }, busy: { state: true },
  };

  static styles = css`
    :host { display: inline-flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 13px; font-weight: 400; }
    a { color: var(--accent); text-decoration: none; white-space: nowrap; } a:hover { text-decoration: underline; }
    .error { color: var(--danger); font-size: 12.5px; }
  `;

  constructor() {
    super();
    this.label = 'Archive';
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
  }

  render() {
    if (this.run) {
      return html`<a href="/jobs" title="follow it, or stop it, on the Jobs page">syncing · run ${this.run} ›</a>`;
    }
    if (this.queued) {
      return html`<a href="/jobs" title="${this.queued.why}; it starts by itself when that ends (cancel it on the Jobs page)"
        >queued · number ${this.queued.position} ›</a>`;
    }
    return html`<wa-button size="s" appearance="outlined" ?loading=${this.busy === 'sync'}
        title="start the Sync job for this chat (kept sync --chat ${this.chat}): ${this.full
          ? 'the new messages and the last days again, or every message if the chat is set to full'
          : 'its whole history, the first time'}" @click=${() => this.start(false)}>${this.label}</wa-button>
      ${this.full ? html`<wa-button size="s" appearance="plain" ?loading=${this.busy === 'full'}
        title="read every message of this chat again (kept sync --chat ${this.chat} --full): finds edits and deletions anywhere"
        @click=${() => this.start(true)}>Full</wa-button>` : nothing}
      ${this.error ? html`<span class="error">${this.error}</span>` : nothing}`;
  }
}

customElements.define('kept-sync-button', KeptSyncButton);
