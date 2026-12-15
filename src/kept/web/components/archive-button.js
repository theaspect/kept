// <kept-archive-button chat="id">: on the all-chats page, beside a chat not archived yet: Archive starts the Sync
// job for that chat (the same as `kept sync --chat id`; a first sync reads the whole history), then links to the run
// on the Jobs page. A refusal (another run holds Telegram's session) is said beside the button.
import { LitElement, html, css, nothing } from 'lit';
import { post } from '@kept/base.js';
import 'webawesome/components/button/button.js';

class KeptArchiveButton extends LitElement {
  static properties = { chat: {}, run: { state: true }, error: { state: true }, busy: { state: true } };

  static styles = css`
    :host { display: inline-flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    a { color: var(--accent); text-decoration: none; } a:hover { text-decoration: underline; }
    .error { color: var(--danger); font-size: 12.5px; }
  `;

  constructor() {
    super();
    this.run = 0;
    this.error = '';
    this.busy = false;
  }

  async archive() {
    this.busy = true;
    const answer = await post('/api/jobs/start', { job: 'sync', values: { chats: [this.chat] } });
    this.busy = false;
    this.error = answer.error || '';
    if (!answer.error) this.run = answer.run;
  }

  render() {
    if (this.run) return html`<a href="/jobs" title="follow it, or stop it, on the Jobs page">archiving · run ${this.run} ›</a>`;
    return html`<wa-button size="s" appearance="outlined" ?loading=${this.busy}
        title="start the Sync job for this chat (kept sync --chat ${this.chat})" @click=${() => this.archive()}>Archive</wa-button>
      ${this.error ? html`<span class="error">${this.error}</span>` : nothing}`;
  }
}

customElements.define('kept-archive-button', KeptArchiveButton);
