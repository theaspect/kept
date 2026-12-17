// <kept-job-button job="name" values='{"key": value}' label="Look again" [tip="..."]>: starts one job with these
// values (the same as the Jobs page would), then links to its run on the Jobs page. While another run holds what it
// needs, the job is queued (D081) and the button says its place; a refusal is said beside it.
import { LitElement, html, css, nothing } from 'lit';
import { post } from '@kept/base.js';

class KeptJobButton extends LitElement {
  static properties = {
    job: {}, values: {}, label: {}, tip: {},
    run: { state: true }, queued: { state: true }, error: { state: true }, busy: { state: true },
  };

  static styles = css`
    :host { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; margin: 4px 0; }
    button { font: inherit; font-size: 12px; line-height: 1.4; border: 1px solid var(--line); border-radius: 12px;
      background: var(--card); color: var(--text); padding: 2px 10px; cursor: pointer; white-space: nowrap; }
    button:hover { border-color: var(--accent); color: var(--accent); }
    button[disabled] { opacity: .6; cursor: progress; }
    a { color: var(--accent); text-decoration: none; white-space: nowrap; } a:hover { text-decoration: underline; }
    .error { color: var(--danger); font-size: 12.5px; }
  `;

  constructor() {
    super();
    this.values = '{}';
    this.label = 'Start';
    this.tip = '';
    this.run = 0;
    this.queued = null;
    this.error = '';
    this.busy = false;
  }

  async start() {
    this.busy = true;
    let values = {};
    try { values = JSON.parse(this.values || '{}'); } catch { values = {}; }
    const answer = await post('/api/jobs/start', { job: this.job, values });
    this.busy = false;
    this.error = answer.error || '';
    if (answer.run) this.run = answer.run;
    if (answer.queued) this.queued = answer;
  }

  render() {
    if (this.run) {
      return html`<a href="/jobs" title="follow it on the Jobs page; its log says what it found">started · run ${this.run} ›</a>`;
    }
    if (this.queued) {
      return html`<a href="/jobs" title="${this.queued.why}; it starts by itself when that ends (cancel it on the Jobs page)"
        >queued · number ${this.queued.position} ›</a>`;
    }
    return html`<button type="button" ?disabled=${this.busy} title=${this.tip || nothing} @click=${() => this.start()}
        >${this.busy ? 'starting…' : this.label}</button>
      ${this.error ? html`<span class="error">${this.error}</span>` : nothing}`;
  }
}

customElements.define('kept-job-button', KeptJobButton);
