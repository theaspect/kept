// <kept-status>: Statistics (/status; Q303, D261; D095: the first server-drawn page made a component). What kept
// holds, what is left, where the files are, what deduplication saved and how big each part is (/api/statistics),
// then the numbers by chat (/status.json, the same `kept status` prints), read again every 2 s while a sync runs.
// The slow numbers are counted in the background: the page says when, and Recount counts them again.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { localTime } from '@kept/when.js';
import { linked } from '@kept/places.js';
import { on } from '@kept/events.js';
import { followRows, openAt } from '@kept/address.js';

const count = n => (n || 0).toLocaleString('en');
const bytes = b => {
  for (const [unit, n] of [['TB', 1e12], ['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if ((b || 0) >= n) return `${(b / n).toFixed(1)} ${unit}`;
  }
  return `${Math.round(b || 0)} B`;
};
const size = mb => bytes((mb || 0) * 1e6);
const plural = (n, one, many) => `${count(n)} ${n === 1 ? one : (many || `${one}s`)}`;

// What each kind of projection is, in the page's words (the rest shown by their own name)
const KINDS = {
  translation: 'Translations', ocr: 'Text in pictures', description: 'Descriptions of pictures', speech: 'Speech',
  preview: 'Link previews', article: 'Articles (Instant View)', thread: 'Threads', captions: 'Captions',
  video: 'Linked videos', 'x-post': 'X posts', 'linked-message': 'Linked messages', story: 'Stories',
};
const LEVELS = { crucial: 'Crucial', media: 'Media', costly: 'Costly to redo', rebuildable: 'Rebuildable',
  downloadable: 'Downloadable', scratch: 'Scratch' };

class KeptStatus extends LitElement {
  static properties = { data: { state: true }, stats: { state: true }, error: { state: true } };

  static styles = css`
    :host { display: block; }
    h1 { margin: 4px 0 6px; font-size: 26px; }
    h2 { margin: 22px 0 6px; font-size: 18px; }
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
    .away { color: var(--warn, #b26b00); }
    ul.left { margin: 4px 0; padding-left: 20px; font-size: 14px; }
    ul.left li { margin: 2px 0; }
    .big { font-size: 20px; font-weight: 600; }
    button.link { background: none; border: none; padding: 0; color: var(--accent); cursor: pointer; font: inherit;
      text-decoration: underline; }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.load();
    this.loadStats();
    this.unlisten = on(['kept/run/ended', 'kept/chat/changed'], () => { clearTimeout(this.timer); this.load(); });
  }

  // the address holds the place (60-FRONTEND): the section or chat at the top, as ?at=; back there once both the
  // sections and the table are drawn (the sections above would push a row drawn first down)
  firstUpdated() { followRows(this.renderRoot, '[data-at]', 'at'); }

  updated() {
    if (!this.opened && this.data && this.stats) this.opened = openAt(this.renderRoot, '[data-at]', 'at');
  }

  disconnectedCallback() {
    this.unlisten?.();
    super.disconnectedCallback();
    clearTimeout(this.timer);
    clearTimeout(this.statsTimer);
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

  async loadStats() {
    clearTimeout(this.statsTimer);
    try {
      this.stats = await getJSON('/api/statistics', 'Statistics');
    } catch (e) {
      this.stats = { error: String(e) };
    }
    if (this.stats && this.stats.counting) this.statsTimer = setTimeout(() => this.loadStats(), 2000);  // its end
  }

  async recount() {
    await post('/api/statistics/count', {});
    this.stats = { ...this.stats, counting: true };
    this.statsTimer = setTimeout(() => this.loadStats(), 1000);
  }

  row(c, total = false) {
    const name = total ? 'All chats' : html`<a href="/chat/${c.container}">${c.title}</a>`;
    return html`<tr data-at=${total ? nothing : c.chat_id}><td>${name}</td><td>${count(c.messages)}</td><td>${count(c.versions)}</td>
      <td>${count(c.images)}</td><td>${count(c.videos)}</td><td>${count(c.files)}</td><td>${size(c.stored_mb)}</td>
      <td>${count(c.pending)} (${size(c.pending_mb)})</td><td>${count(c.failed)}</td>
      <td>${count(c.captures_ok)} / ${count(c.captures_none)} / ${count(c.captures_error)}</td>
      <td>${total ? '' : localTime(c.last_change)}</td></tr>`;
  }

  holds(s) {  // each source, then what was made from them (counted)
    const c = s.counted || {};
    const kinds = {};
    for (const p of c.projections || []) (kinds[p.kind] ||= []).push(p);
    const made = c.made || [];
    return html`<h2 data-at="holds">What kept holds</h2>
      <div class="wrap"><table><thead><tr><th>source</th><th>chats</th><th>messages</th><th>versions</th>
        <th>pictures</th><th>videos</th><th>files</th><th>stored</th></tr></thead>
        <tbody>${s.sources.map(r => html`<tr><td>${r.title}</td><td>${count(r.chats)}</td><td>${count(r.messages)}</td>
          <td>${count(r.versions)}</td><td>${count(r.images)}</td><td>${count(r.videos)}</td><td>${count(r.files)}</td>
          <td>${size(r.stored_mb)}</td></tr>`)}</tbody></table></div>
      ${c.counted_at ? html`<div class="wrap"><table><thead><tr><th>made from them</th><th>by</th><th>count</th></tr></thead>
        <tbody>${Object.entries(kinds).map(([kind, rows]) => rows.map((p, i) => html`<tr>
          <td>${i ? '' : KINDS[kind] || kind}</td><td>${p.producer}</td><td>${count(p.count)}</td></tr>`))}
          <tr><td>Link pages</td><td>all producers</td><td>${count(c.pages)}</td></tr>
          ${made.map(m => html`<tr><td>${m.title}</td><td>${m.by}</td><td>${count(m.count)}</td></tr>`)}
          </tbody></table></div>` : nothing}`;
  }

  left(s) {
    const l = s.left || {};
    if (!l.checked_at) return html`<h2 data-at="left">What is left</h2><p class="note">Not counted yet: the
      <a href="/doctor">Doctor page</a> counts it.</p>`;
    return html`<h2 data-at="left">What is left</h2>
      ${l.kinds.length ? html`<ul class="left">${l.kinds.map(k => html`<li>${k.what}: ${k.total
        ? plural(k.total, k.unit, k.plural) : ''}${k.note ? html` <span class="note">(${linked(k.note)})</span>` : nothing}
        </li>`)}</ul>` : html`<p>Nothing: everything kept has what it needs.</p>`}
      <p class="note">As the <a href="/doctor">Doctor page</a> counted it ${localTime(l.checked_at)}; it counts again there.</p>`;
  }

  places(s) {
    return html`<h2 data-at="places">Where the files are</h2>
      <div class="wrap"><table><thead><tr><th>where</th><th>files</th><th>size</th><th>free there</th></tr></thead>
        <tbody>${s.places.map(p => html`<tr><td>${p.title}${p.reachable ? nothing
          : html` <span class="away">(not reachable now)</span>`}</td><td>${count(p.files)}</td><td>${bytes(p.bytes)}</td>
          <td>${p.free == null ? '—' : bytes(p.free)}</td></tr>`)}</tbody></table></div>
      <p class="note">The stored files beside the database; the small ones are inside media.sqlite, on this PC
        (Settings > Media storage says which go where).</p>`;
  }

  saved(s) {
    const d = (s.counted || {}).dedup;
    if (!d) return nothing;
    return html`<h2 data-at="saved">Saved by deduplication</h2>
      <p><span class="big">${bytes(d.bytes)}</span> not stored twice: ${plural(d.files, 'file')} held by more than one
        message (${plural(d.messages, 'further message')}), ${count(d.across_chats)} of them in more than one chat.
        Each file is kept once, by its contents.</p>`;
  }

  storage(s) {
    return html`<h2 data-at="storage">Storage</h2>
      <div class="wrap"><table><thead><tr><th>level</th><th>size</th></tr></thead>
        <tbody>${s.levels.map(l => html`<tr><td title=${l.about || ''}>${LEVELS[l.name] || l.name}</td>
          <td>${bytes(l.bytes)}</td></tr>`)}</tbody></table></div>
      <div class="wrap"><table><thead><tr><th>database</th><th>size</th><th>its -wal</th></tr></thead>
        <tbody>${s.databases.map(d => html`<tr><td>${d.level}/${d.name}</td><td>${bytes(d.bytes)}</td>
          <td>${d.wal ? bytes(d.wal) : '—'}</td></tr>`)}</tbody></table></div>`;
  }

  counted(s) {
    const c = s.counted || {};
    const when = c.counted_at ? html`Counted ${localTime(c.counted_at)} in ${c.seconds} s.` : html`Not counted yet.`;
    return html`<p class="note">${when} ${c.error ? html`<span class="away">${c.error}</span>` : nothing}
      ${s.counting ? html`Counting…` : html`<button class="link" @click=${() => this.recount()}
        title="count the slow numbers again: what was made, how files are kept, what deduplication saved">Recount</button>`}</p>`;
  }

  render() {
    if (this.error) return html`<p class="note">Cannot read the status: ${this.error}</p>`;
    if (!this.data) return html`<p class="note">Reading the archive…</p>`;
    const t = this.data.totals;
    const s = this.stats;
    return html`<a class="back" href="/">← All chats</a><h1>Statistics</h1>
      <p class="line">${t.line} ${t.syncing ? html`<span class="syncing">● syncing now</span>` : 'idle'}</p>
      ${!s ? html`<p class="note">Counting…</p>` : s.error && !s.sources ? html`<p class="note">${s.error}</p>`
        : html`${this.holds(s)}${this.counted(s)}${this.left(s)}${this.places(s)}${this.saved(s)}${this.storage(s)}`}
      <h2 data-at="chats">By chat</h2>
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
