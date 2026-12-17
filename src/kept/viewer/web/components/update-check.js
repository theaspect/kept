// <kept-update-check build="1.0.0+20261218.abc1234">: this kept's version and a button asking GitHub whether a newer
// one is published (D123). Nothing is asked until the button is pressed; the answer proposes the update: what
// changed, the zip to download, how to put it in place. `kept version check` says the same.
import { LitElement, html, css, nothing } from 'lit';
import { post } from '@kept/base.js';

const size = bytes => {
  for (const [unit, n] of [['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if (bytes >= n) return `${(bytes / n).toFixed(1)} ${unit}`;
  }
  return `${bytes || 0} B`;
};

class KeptUpdateCheck extends LitElement {
  static properties = { build: {}, busy: { state: true }, found: { state: true }, error: { state: true } };

  static styles = css`
    :host { display: block; margin-top: 22px; padding-top: 12px; border-top: 1px solid var(--line); font-size: 14px; }
    h2 { font-size: 16px; margin: 0 0 6px; }
    a { color: var(--accent); }
    .muted { color: var(--muted); } .err { color: var(--danger); }
    .row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    button { font: inherit; font-size: 13px; border: 1px solid var(--line); background: var(--card); color: var(--text);
      border-radius: 6px; padding: 4px 12px; cursor: pointer; }
    button:disabled { opacity: .5; cursor: default; }
    .card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; margin-top: 10px; }
    .newer { border-color: var(--accent); }
    pre { white-space: pre-wrap; font: inherit; font-size: 13px; margin: 8px 0; max-height: 18em; overflow: auto; }
  `;

  async check() {
    this.busy = true;
    this.error = '';
    const answer = await post('/api/update-check', {});
    this.busy = false;
    if (answer.error) this.error = answer.error; else this.found = answer;
  }

  result(f) {
    if (!f.newer) return html`<div class="card">✓ ${f.said[0].toUpperCase() + f.said.slice(1)}.
      ${f.latest ? html`<a href=${f.url} target="_blank" rel="noopener noreferrer">Releases</a>` : nothing}</div>`;
    return html`<div class="card newer"><b>kept ${f.latest} is available</b>
      <span class="muted">(you have ${f.current}${f.published ? `; published ${f.published}` : ''})</span>
      ${f.notes ? html`<pre>${f.notes}</pre>` : nothing}
      <div class="row">${f.asset ? html`<a href=${f.asset.url} target="_blank" rel="noopener noreferrer">Download
        ${f.asset.name}</a> <span class="muted">${size(f.asset.bytes)}</span>` : nothing}
        <a href=${f.url} target="_blank" rel="noopener noreferrer">the release on GitHub</a></div>
      <p class="muted">${f.how}</p></div>`;
  }

  render() {
    return html`<h2>Version</h2>
      <div class="row"><span>kept ${this.build}</span>
        <button ?disabled=${this.busy} @click=${() => this.check()}
          title="asks GitHub (github.com/theaspect/kept) for the newest release: only when pressed">
          ${this.busy ? 'Asking GitHub…' : 'Check for updates'}</button></div>
      ${this.error ? html`<p class="err">⚠ Not checked: ${this.error}.</p>` : nothing}
      ${this.found ? this.result(this.found) : nothing}`;
  }
}

customElements.define('kept-update-check', KeptUpdateCheck);
