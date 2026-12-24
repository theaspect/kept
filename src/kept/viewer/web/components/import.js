// <kept-import>: bring an export into the archive (/import, D115). X (Twitter) data exports for now: the ones in the
// Downloads folder, or any path; a look into one first (what it holds, what is new against the archive, the earlier
// imports of that account: a range missing from one export shows there), then the import as a job, followed on Jobs.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { localDay } from '@kept/when.js';

const size = bytes => {
  for (const [unit, n] of [['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if (bytes >= n) return `${(bytes / n).toFixed(1)} ${unit}`;
  }
  return `${bytes || 0} B`;
};
const count = n => (n || 0).toLocaleString('en-US');
const day = unix => (unix ? localDay(unix) : '?');  // local, as every date shown

class KeptImport extends LitElement {
  static properties = { found: { state: true }, path: { state: true }, look: { state: true },
                        busy: { state: true }, error: { state: true }, started: { state: true },
                        media: { state: true } };

  static styles = css`
    :host { display: block; max-width: 900px; }
    h1 { margin: 4px 0 6px; font-size: 26px; } h2 { font-size: 18px; margin: 22px 0 8px; }
    a { color: var(--accent); } .muted { color: var(--muted); } .err { color: var(--danger); }
    .card { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 12px 16px;
      margin: 10px 0; }
    ul.files { list-style: none; padding: 0; margin: 0; }
    ul.files li { display: flex; gap: 10px; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--line);
      font-size: 13px; }
    ul.files li .name { flex: 1; overflow-wrap: anywhere; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    input[type=text] { flex: 1; min-width: 240px; font: inherit; font-size: 13px; padding: 5px 8px;
      border: 1px solid var(--line); border-radius: 6px; background: var(--bg); color: var(--text); }
    button { font: inherit; font-size: 13px; border: 1px solid var(--line); background: var(--card); color: var(--text);
      border-radius: 6px; padding: 4px 12px; cursor: pointer; }
    button.main { background: var(--accent); color: var(--on-accent); border-color: var(--accent); }
    button:disabled { opacity: .5; cursor: default; }
    table { border-collapse: collapse; font-size: 13px; margin: 6px 0; }
    th, td { text-align: left; padding: 4px 10px 4px 0; border-bottom: 1px solid var(--line); }
    td.n { text-align: right; font-variant-numeric: tabular-nums; }
    th { color: var(--muted); font-weight: 600; }
  `;

  constructor() {
    super();
    this.path = '';
    this.media = true;
  }

  connectedCallback() {
    super.connectedCallback();
    getJSON('/api/x/exports').then(d => { this.found = d; });
  }

  async inspect(path) {
    this.path = path;
    this.look = null;
    this.started = null;
    this.error = '';
    this.busy = true;
    const answer = await getJSON(`/api/x/preview?path=${encodeURIComponent(path)}`);
    this.busy = false;
    if (answer.error) this.error = answer.error; else this.look = answer;
  }

  async start() {
    this.busy = true;
    const answer = await post('/api/x/start', { path: this.path, media: this.media });
    this.busy = false;
    if (answer.error) this.error = answer.error; else this.started = answer;
  }

  render() {
    return html`<h1>Import</h1>
      <p class="muted">Bring an export into the archive, beside your Telegram chats. X (Twitter): the archive of your
        data, from X's <a href="https://x.com/settings/download_your_data" target="_blank" rel="noopener">Settings >
        Your account > Download an archive of your data</a>. Several exports of one account
        merge: a post is kept once, and nothing an older export had is dropped.</p>
      <h2>X exports</h2>
      ${this.exports()}
      <div class="row">
        <input type="text" placeholder="or the path of an export's .zip" .value=${this.path}
          @input=${e => { this.path = e.target.value; }} @keydown=${e => { if (e.key === 'Enter') this.inspect(this.path); }}>
        <button ?disabled=${this.busy || !this.path} @click=${() => this.inspect(this.path)}>Look into it</button>
      </div>
      ${this.busy && !this.look ? html`<p class="muted">Reading the export (a few seconds for a big one)…</p>` : nothing}
      ${this.error ? html`<p class="err">⚠ ${this.error}</p>` : nothing}
      ${this.look ? this.preview(this.look) : nothing}`;
  }

  exports() {
    const found = this.found;
    if (!found) return html`<p class="muted">Looking in your Downloads folder…</p>`;
    if (found.error) return html`<p class="err">⚠ ${found.error}</p>`;
    if (!found.exports.length) {
      return html`<p class="muted">kept looked in your Downloads folder, ${found.folder}, for files named
        twitter-….zip (the name X gives its exports) and found none.</p>`;
    }
    return html`<p class="muted">Found in your Downloads folder, ${found.folder}: the files named twitter-….zip (the
        name X gives its exports), newest first. Nothing is read from them until you choose one.</p>
      <ul class="files">${found.exports.map(f => html`<li><span class="name">${f.name}</span>
      <span class="muted">${size(f.bytes)}</span>
      <button ?disabled=${this.busy} @click=${() => this.inspect(f.path)}>Look into it</button></li>`)}</ul>`;
  }

  preview(x) {
    const posts = x.posts || {};
    const total = (posts.posts || 0) + (posts.replies || 0) + (posts.reposts || 0) + (x.deleted || 0) + (x.community || 0);
    return html`<div class="card">
      <div><b>@${x.account.username}</b> <span class="muted">${x.account.name}</span></div>
      <div class="muted">Made by X on ${localDay(x.generated)}${x.partial ? ' · a partial export' : ''} · posts from
        ${day(x.first)} to ${day(x.last)}</div>
      <table>
        <tr><th>In this export</th><th></th><th>New to the archive</th></tr>
        <tr><td>Posts, replies, reposts</td><td class="n">${count(posts.posts)} · ${count(posts.replies)} ·
          ${count(posts.reposts)}</td><td class="n">${count(x.new.posts)} of ${count(total)}</td></tr>
        <tr><td>Deleted · community posts</td><td class="n">${count(x.deleted)} · ${count(x.community)}</td><td></td></tr>
        <tr><td>Likes</td><td class="n">${count(x.likes)}</td><td class="n">${count(x.new.likes)}</td></tr>
        <tr><td>Direct messages</td><td class="n">${count(x.messages)} in ${count(x.conversations)} conversations</td>
          <td class="n">${count(x.new.messages)}</td></tr>
        <tr><td>Pictures and videos</td><td class="n">${count(x.media_files)} · ${size(x.media_bytes)}</td><td></td></tr>
      </table>
      ${x.earlier.length ? html`<div class="muted">Imported before for this account:
        ${x.earlier.map(e => html`<div>· ${e.file}: made ${localDay(e.generated)}, imported ${localDay(e.imported)}</div>`)}
        A post an earlier export had and this one lacks stays in the archive.</div>`
        : html`<div class="muted">The first export of this account.</div>`}
      <div class="row" style="margin-top:10px">
        <label><input type="checkbox" .checked=${this.media} @change=${e => { this.media = e.target.checked; }}>
          With the pictures and videos (${size(x.media_bytes)}; stored once each)</label>
      </div>
      <div class="row" style="margin-top:8px">
        <button class="main" ?disabled=${this.busy || this.started} @click=${() => this.start()}>Import</button>
        ${this.started ? (this.started.run
          ? html`<span>Started: <a href="/jobs/${this.started.run}/log">its log</a> · <a href="/jobs">Jobs</a></span>`
          : html`<span>Queued (${this.started.why || 'behind another run'}) · <a href="/jobs">Jobs</a></span>`)
          : nothing}
      </div>
    </div>`;
  }
}

customElements.define('kept-import', KeptImport);
