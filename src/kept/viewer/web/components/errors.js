// <kept-errors>: what failed and is retried by the next sync, what recovered, and the log's recent warnings (/errors;
// D095). It draws /api/errors, the same as `kept errors list` prints.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { followRows, openAt } from '@kept/address.js';

const size = bytes => {
  for (const [unit, n] of [['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if (bytes >= n) return `${(bytes / n).toFixed(1)} ${unit}`;
  }
  return `${bytes || 0} B`;
};

class KeptErrors extends LitElement {
  static properties = { data: { state: true }, all: { state: true }, error: { state: true },
                        started: { state: true }, busy: { state: true } };

  static styles = css`
    :host { display: block; }
    h1 { margin: 4px 0 6px; font-size: 26px; } h2 { font-size: 18px; margin: 22px 0 8px; }
    h2.ok { color: var(--ok); }
    a { color: var(--accent); } .back { color: var(--muted); text-decoration: none; font-size: 14px; }
    .muted { color: var(--muted); }
    .toggle { display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; margin: 4px 0; }
    .toggle button { font: inherit; font-size: 13px; border: 0; background: var(--card); color: var(--muted);
      padding: 4px 12px; cursor: pointer; }
    .toggle button.on { background: var(--accent); color: var(--on-accent); }
    .wrap { overflow-x: auto; }
    table { border-collapse: collapse; font-size: 13px; width: 100%; }
    th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
    th { color: var(--muted); font-weight: 600; }
    td.when { white-space: nowrap; } .err { color: var(--danger); } .was { color: var(--muted); }
    .url { overflow-wrap: anywhere; font-size: 12px; } .snippet { color: var(--muted); font-size: 12px; }
    ul.log { list-style: none; padding: 0; margin: 0; font-size: 13px; }
    ul.log li { padding: 4px 0; border-bottom: 1px solid var(--line); white-space: pre-wrap; overflow-wrap: anywhere; }
    .lvl-warning { color: var(--warn); } .lvl-error, .lvl-critical { color: var(--danger); }
    p.retry { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    p.retry button { font: inherit; font-size: 14px; border: 0; border-radius: 8px; padding: 7px 14px; cursor: pointer;
      background: var(--accent); color: var(--on-accent); }
    p.retry button[disabled] { opacity: .6; cursor: default; }
    button.again { font: inherit; font-size: 13px; border: 1px solid var(--line); border-radius: 8px; padding: 3px 10px;
      cursor: pointer; background: var(--card); color: inherit; white-space: nowrap; }
    button.again[disabled] { opacity: .6; cursor: default; }
    td.size { white-space: nowrap; }
  `;

  constructor() {
    super();
    this.all = new URLSearchParams(location.search).get('show') === 'all';
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  // the address holds the place (60-FRONTEND): the section or row at the top, as ?at=, and back there once drawn
  firstUpdated() { followRows(this.renderRoot, '[data-at]', 'at'); }

  updated() {
    if (!this.opened && this.data) this.opened = openAt(this.renderRoot, '[data-at]', 'at');
  }

  async load() {
    try {
      this.data = await getJSON(`/api/errors${this.all ? '?show=all' : ''}`);
      this.error = '';
    } catch (e) {
      this.error = String(e);
    }
  }

  /** Retry now: one Sync job for the chats with failures (a sync retries their downloads and link captures). */
  async retry() {
    this.busy = true;
    const answer = await post('/api/jobs/start', { job: 'sync', values: { chats: this.data.retry_chats.map(String) } });
    this.busy = false;
    this.started = answer;
  }

  /** Try again: skipped downloads pending again (`files`, or every one), then a sync of their chats fetches them. */
  async again(files) {
    this.busy = true;
    const answer = await post('/api/errors/retry', files ? { files } : { all: true });
    if (answer.error) {
      this.busy = false;
      this.started = answer;
      return;
    }
    this.started = answer.chats.length
      ? await post('/api/jobs/start', { job: 'sync', values: { chats: answer.chats.map(String) } })
      : { note: `${answer.retried} to try again: kept fetches them when it next works on that X archive.` };
    this.busy = false;
    this.load();
  }

  retryBar(d) {
    const chats = d.retry_chats.length;
    const s = this.started;
    if (!chats) return s ? html`<p class="retry">${this.said(s)}</p>` : nothing;
    return html`<p class="retry"><button type="button" ?disabled=${this.busy || (s && !s.error)}
      @click=${() => this.retry()}>${this.busy ? 'Starting…' : `↻ Retry now (sync ${chats} chat${chats === 1 ? '' : 's'})`}
      </button> ${this.said(s)}</p>`;
  }

  said(s) {
    return !s ? nothing : s.error ? html`<span class="err">${s.error}</span>` : s.note ? html`<span>${s.note}</span>`
      : s.run ? html`<span>Started: <a href="/jobs">run ${s.run} on the Jobs page ›</a></span>`
      : html`<span>Queued: ${s.why}. <a href="/jobs">Jobs ›</a></span>`;
  }

  show(all) {
    this.all = all;
    history.replaceState(null, '', all ? '/errors?show=all' : '/errors');
    this.load();
  }

  message(m) {  // as a reader recognizes it: date and number (a link to it in its chat), chat, the start of its text
    return html`<a href="/chat/${m.container}?before=${m.message_id + 1}#m${m.message_id}">${m.date} · #${m.number}</a>
      <div class="muted">${m.chat}</div><div class="snippet">${m.snippet || html`<i>no text</i>`}</div>`;
  }

  render() {
    if (this.error) return html`<p class="muted">Cannot read the errors: ${this.error}</p>`;
    if (!this.data) return html`<p class="muted">Reading the archive…</p>`;
    const d = this.data;
    return html`<a class="back" href="/">← All chats</a><h1>Errors</h1>
      <div class="toggle"><button class=${this.all ? '' : 'on'} @click=${() => this.show(false)}>Unrecovered</button>
        <button class=${this.all ? 'on' : ''} @click=${() => this.show(true)}>All</button></div>
      <p class="muted">Failed downloads and link captures are tried again by the next syncs, on up to 3 days in all,
        then skipped. The same list:
        <code>kept errors list${this.all ? ' --all' : ''}</code>.</p>
      ${this.retryBar(d)}
      <h2 data-at="failed">Failed downloads (${d.failed.length})</h2>
      ${d.failed.length ? html`<div class="wrap"><table>
        <tr><th>when</th><th>message</th><th>file</th><th>size</th><th>error</th></tr>
        ${d.failed.map((f, i) => html`<tr data-at="failed-${i}"><td class="when">${f.at}</td><td>${this.message(f)}</td>
          <td title=${f.role}>${f.file}</td><td class="size">${size(f.bytes)}</td><td class="err">${f.error}</td></tr>`)}
      </table></div>` : html`<p class="muted">None.</p>`}
      <h2 data-at="skipped">Skipped after 3 tries (${d.skipped.length})</h2>
      ${d.skipped.length ? html`<p class="muted">Not tried again by itself. Try again: waiting for download again, its
        tries from zero, and a sync of its chat started. <button type="button" class="again" ?disabled=${this.busy}
        @click=${() => this.again(null)}>↻ Try all ${d.skipped.length} again</button></p>
      <div class="wrap"><table>
        <tr><th>when</th><th>message</th><th>file</th><th>size</th><th>why</th><th></th></tr>
        ${d.skipped.map((f, i) => html`<tr data-at="skipped-${i}"><td class="when">${f.at}</td><td>${this.message(f)}</td>
          <td title=${f.role}>${f.file}</td><td class="size">${size(f.bytes)}</td><td class="err">${f.error}</td>
          <td><button type="button" class="again" ?disabled=${this.busy}
            @click=${() => this.again([[f.chat_id, f.message_id, f.unique_id]])}>Try again</button></td></tr>`)}
      </table></div>` : html`<p class="muted">None.</p>`}
      <h2 data-at="captures">Link capture errors (${d.captures.length})</h2>
      ${d.captures.length ? html`<div class="wrap"><table>
        <tr><th>when</th><th>message</th><th>kind</th><th>url</th><th>error</th></tr>
        ${d.captures.map((c, i) => html`<tr data-at="captures-${i}"><td class="when">${c.at}</td><td>${this.message(c)}</td><td>${c.kind}</td>
          <td class="url">${c.url}</td><td class="err">${c.error}</td></tr>`)}
      </table></div>` : html`<p class="muted">None.</p>`}
      ${this.all ? html`<h2 class="ok">✓ Recovered (${d.recovered_count})</h2>
        ${d.recovered.length ? html`<div class="wrap"><table>
          <tr><th>recovered</th><th>message</th><th>what</th><th>failed</th><th>the error was</th></tr>
          ${d.recovered.map((r, i) => html`<tr data-at="recovered-${i}"><td class="when">${r.recovered}</td><td>${this.message(r)}</td>
            <td>${r.what}${r.url ? html`<div class="muted url">${r.url}</div>` : nothing}</td>
            <td class="when">${r.failed}</td><td class="was">${r.was}</td></tr>`)}
        </table></div>` : html`<p class="muted">None.</p>`}`
      : d.recovered_count ? html`<p class="muted"><a href="/errors?show=all" @click=${e => { e.preventDefault();
          this.show(true); }}>✓ ${d.recovered_count} recovered errors</a> are hidden.</p>` : nothing}
      <h2 data-at="log">Recent warnings and errors in the log (${d.log.length})</h2>
      ${d.log.length ? html`<ul class="log">${d.log.map((l, i) => html`<li data-at="log-${i}"><span class="muted">${l.when}</span>
        <b class="lvl-${l.level.toLowerCase()}">${l.level}</b> ${l.text}</li>`)}</ul>`
      : html`<p class="muted">None.</p>`}`;
  }
}

customElements.define('kept-errors', KeptErrors);
