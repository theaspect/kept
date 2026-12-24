// <kept-status>: the archive's numbers, by chat (/status; D095: the first server-drawn page made a component). It
// draws /status.json, the same numbers `kept status` prints, and reads it again every 2 s while a sync runs.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON } from '@kept/base.js';
import { localTime } from '@kept/when.js';

const count = n => (n || 0).toLocaleString('en');
const size = mb => {
  const bytes = (mb || 0) * 1e6;
  for (const [unit, n] of [['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if (bytes >= n) return `${(bytes / n).toFixed(1)} ${unit}`;
  }
  return `${Math.round(bytes)} B`;
};

class KeptStatus extends LitElement {
  static properties = { data: { state: true }, error: { state: true } };

  static styles = css`
    :host { display: block; }
    h1 { margin: 4px 0 6px; font-size: 26px; }
    a { color: var(--accent); }
    .back { color: var(--muted); text-decoration: none; font-size: 14px; }
    .line { color: var(--muted); margin: 0 0 12px; font-size: 14px; }
    .syncing { color: var(--ok); font-weight: 600; white-space: nowrap; }
    .wrap { overflow-x: auto; }
    table { border-collapse: collapse; font-size: 13px; width: 100%; }
    th, td { text-align: right; padding: 6px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
    th:first-child, td:first-child { text-align: left; white-space: normal; min-width: 14em; }
    th { color: var(--muted); font-weight: 600; }
    tfoot td { font-weight: 600; }
    .note { color: var(--muted); font-size: 13px; }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  async load() {
    try {
      this.data = await getJSON('/status.json');
      this.error = '';
    } catch (e) {
      this.error = String(e);
    }
    if (this.data && this.data.totals.syncing) this.timer = setTimeout(() => this.load(), 2000);
  }

  row(c, total = false) {
    const name = total ? 'All chats' : html`<a href="/chat/${c.container}">${c.title}</a>`;
    return html`<tr><td>${name}</td><td>${count(c.messages)}</td><td>${count(c.versions)}</td>
      <td>${count(c.images)}</td><td>${count(c.videos)}</td><td>${count(c.files)}</td><td>${size(c.stored_mb)}</td>
      <td>${count(c.pending)} (${size(c.pending_mb)})</td><td>${count(c.failed)}</td>
      <td>${count(c.captures_ok)} / ${count(c.captures_none)} / ${count(c.captures_error)}</td>
      <td>${total ? '' : localTime(c.last_change)}</td></tr>`;
  }

  render() {
    if (this.error) return html`<p class="note">Cannot read the status: ${this.error}</p>`;
    if (!this.data) return html`<p class="note">Reading the archive…</p>`;
    const t = this.data.totals;
    return html`<a class="back" href="/">← All chats</a><h1>Archive status</h1>
      <p class="line">${t.line} ${t.syncing ? html`<span class="syncing">● syncing now</span>` : 'idle'}</p>
      <div class="wrap"><table id="status-table">
        <thead><tr><th>chat</th><th>messages</th><th>versions</th><th>images</th><th>videos</th><th>files</th>
          <th>stored</th><th>to download</th><th>failed</th><th>links ok / none / error</th><th>last change</th></tr></thead>
        <tbody>${this.data.chats.map(c => this.row(c))}</tbody>
        ${this.data.chats.length > 1 ? html`<tfoot>${this.row(t, true)}</tfoot>` : nothing}
      </table></div>
      <p><a href="/errors">All errors →</a></p>
      <p class="note">Pending sizes are what Telegram declares; "none" are links Telegram has no preview for. Updates
        every 2 seconds while a sync runs. The same numbers: <code>kept status</code>.</p>`;
  }
}

customElements.define('kept-status', KeptStatus);
