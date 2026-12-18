// <kept-chats-refresh [label] [reload]>: starts "Refresh the chat list" (`kept telegram chats --refresh`): Telegram's
// list of your chats, groups, channels and folders, no messages. It says where the run is (running, or queued behind
// what holds Telegram's session) and, when it ends, how it went; it then fires `kept-chats-refreshed`, and with
// `reload` reloads the page so the list shows. A refusal or a failure is said in words, with the run's log one click
// away on the Jobs page.
import { LitElement, html, css, nothing } from 'lit';
import { post, getJSON } from '@kept/base.js';

const POLL_MS = 2000;

class KeptChatsRefresh extends LitElement {
  static properties = {
    label: {}, reload: { type: Boolean },
    run: { state: true }, queued: { state: true }, outcome: { state: true }, error: { state: true },
    busy: { state: true },
  };

  static styles = css`
    :host { display: inline-flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    a { color: var(--accent); }
    .error { color: var(--danger); }
    .ok { color: var(--ok, #246c44); }
  `;

  constructor() {
    super();
    this.label = 'Refresh the chat list';
    this.reload = false;
    this.run = 0;
    this.queued = null;
    this.outcome = '';
    this.error = '';
    this.busy = false;
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  async start() {
    this.busy = true;
    this.error = '';
    this.outcome = '';
    const answer = await post('/api/jobs/start', { job: 'chats', values: { refresh: true } });
    this.busy = false;
    if (answer.error) { this.error = answer.error; return; }
    this.run = answer.run || 0;
    this.queued = answer.queued ? answer : null;
    this.watch();
  }

  /** Until the run ends: its state from the Jobs page's own feed (a queued run gets its number when it starts). */
  async watch() {
    clearTimeout(this.timer);
    const state = await getJSON('/api/jobs/state');
    if (state.error) { this.timer = setTimeout(() => this.watch(), POLL_MS); return; }
    const mine = (state.runs || []).find(r => this.run ? r.id === this.run : r.job === 'chats' && this.queued
      && !(state.queue || []).some(q => q.id === this.queued.queued));
    if (mine && !this.run) { this.run = mine.id; this.queued = null; }
    if (!mine || mine.state === 'running') { this.timer = setTimeout(() => this.watch(), POLL_MS); return; }
    this.run = 0;
    if (mine.state !== 'done') {
      this.error = `It ${mine.state === 'failed' ? 'failed' : 'stopped'}: see run ${mine.id} on the Jobs page.`;
      return;
    }
    this.outcome = 'done';
    this.dispatchEvent(new CustomEvent('kept-chats-refreshed', { bubbles: true, composed: true }));
    if (this.reload) location.reload();
  }

  render() {
    if (this.run) return html`<span>Getting your chat list… <a href="/jobs">run ${this.run} ›</a></span>`;
    if (this.queued) {
      return html`<span>Waiting its turn: ${this.queued.why}. <a href="/jobs">Jobs ›</a></span>`;
    }
    return html`<wa-button size="small" ?loading=${this.busy} @click=${() => this.start()}>${this.label}</wa-button>
      ${this.outcome ? html`<span class="ok">✓ Updated.</span>` : nothing}
      ${this.error ? html`<span class="error">${this.error}</span>` : nothing}`;
  }
}

customElements.define('kept-chats-refresh', KeptChatsRefresh);
