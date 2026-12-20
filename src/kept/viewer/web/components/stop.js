// <kept-stop>: Stop kept (D160), near the end of Settings, as the tray icon's Stop serve and `kept stop`: what stops with
// it (the runs it started save what they did; the queued jobs wait for the next start; the secret store locks), then a
// button. Once stopped, this page no longer answers: it says how to start kept again.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/callout/callout.js';

class KeptStop extends LitElement {
  static properties = { data: { state: true }, busy: { state: true }, done: { state: true }, error: { state: true } };

  static styles = css`
    :host { display: block; }
    section { background: var(--card); border-radius: 12px; padding: 16px 18px; margin: 18px 0; }
    h2 { margin: 0 0 6px; font-size: 18px; }
    p, ul { margin: 8px 0; }
    code { font-family: ui-monospace, Consolas, monospace; font-size: 13px; }
  `;

  connectedCallback() {
    super.connectedCallback();
    getJSON('/api/serve/stop').then(d => { this.data = d; }, () => {});
  }

  async stop() {
    this.busy = true;
    const answer = await post('/api/serve/stop', { confirm: true, from: 'the Settings page' });
    this.busy = false;
    if (answer.error) { this.error = answer.error; return; }
    this.done = true;
  }

  render() {
    const d = this.data;
    if (!d) return nothing;
    if (this.done) {
      return html`<section id="stop"><h2>kept has stopped</h2><p>This page no longer updates. Start kept again
        from the Start menu, or with <code>kept serve</code>.</p></section>`;
    }
    const runs = d.runs || [];
    return html`<section id="stop"><h2>Stop kept</h2>
      <p>Ends kept on this PC, as the tray icon's Stop serve does (<code>kept stop</code> on the command line).</p>
      <ul>
        ${runs.length ? runs.map(r => html`<li>Run ${r.run}, ${r.title}${r.what ? ` (${r.what})` : ''}, stops: it
          saves what it did and goes on next time.</li>`) : html`<li>No job is running.</li>`}
        ${d.queued ? html`<li>${d.queued.toLocaleString('en-US')} queued job${d.queued === 1 ? '' : 's'} wait for the
          next start.</li>` : nothing}
        <li>The secret store locks.</li>
      </ul>
      <wa-button variant="neutral" ?loading=${this.busy} @click=${() => this.stop()}>Stop kept</wa-button>
      ${this.error ? html`<wa-callout variant="danger">${this.error}</wa-callout>` : nothing}</section>`;
  }
}

customElements.define('kept-stop', KeptStop);
