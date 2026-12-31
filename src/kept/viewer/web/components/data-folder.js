// <kept-data-folder>: the data folder and the models, on the settings page (D074, Q78). It shows where the data is and
// how much each part holds (backup, rebuildable, downloadable), opens the folder in Explorer or a terminal there, and
// lists each model with a Download button (the `models` job: resumed, checked by SHA-256). While a download runs, the
// card reads /api/data again every few seconds to show how far it got. Move to... notes another folder; the data
// moves there when kept starts next (now the archive is open), and Cancel takes the request back.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/badge/badge.js';
import 'webawesome/components/callout/callout.js';
import 'webawesome/components/progress-bar/progress-bar.js';
import 'webawesome/components/input/input.js';
import '@kept/otherdisk-guide.js';

const size = bytes => {
  const units = ['bytes', 'KB', 'MB', 'GB', 'TB'];
  let value = bytes, unit = 0;
  while (value >= 1000 && unit < units.length - 1) { value /= 1000; unit += 1; }
  return `${unit ? value.toFixed(value < 10 ? 1 : 0) : value} ${units[unit]}`;
};

class KeptDataFolder extends LitElement {
  static properties = {
    data: { state: true },
    error: { state: true },
    note: { state: true },
    started: { state: true },  // model key -> the run started from here
  };

  static styles = css`
    [data-place] { scroll-margin-top: calc(var(--header-height, 56px) + 16px); }
    :host { display: block; }
    .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 6px 22px 14px;
      margin-bottom: 18px; box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 6px 18px rgba(0,0,0,.04); }
    .head { display: flex; gap: 14px; align-items: flex-start; padding: 14px 0 10px; }
    .icon { font-size: 24px; width: 42px; height: 42px; display: grid; place-items: center; }
    h2 { margin: 0; font-size: 17px; }
    p { margin: 2px 0 0; color: var(--muted); font-size: 13px; }
    code { font-family: ui-monospace, Consolas, monospace; font-size: 12.5px; word-break: break-all; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 8px 0; }
    .parts { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; margin: 10px 0; }
    .part { border: 1px solid var(--line); border-radius: 10px; padding: 8px 10px; }
    .part b { display: block; } .part span { color: var(--muted); font-size: 12.5px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 6px; }
    td, th { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: middle; }
    th { color: var(--muted); font-weight: 600; }
    .why { color: var(--muted); font-size: 12px; }
    wa-progress-bar { --height: 6px; min-width: 120px; }
    .move { align-items: end; } .move wa-input { flex: 1 1 320px; }
    .move-hint { margin: -4px 0 8px; font-size: 13px; color: var(--muted, var(--wa-color-text-quiet)); }
  `;

  constructor() {
    super();
    this.data = null;
    this.error = '';
    this.note = '';
    this.started = {};
  }

  connectedCallback() {
    super.connectedCallback();
    this.refresh();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  async refresh() {
    const found = await getJSON('/api/data');
    if (found.error) { this.error = found.error; return; }
    this.data = found;
    this.error = '';
    const downloading = found.models.some(m => this.started[m.key] && m.state !== 'present');
    clearTimeout(this.timer);
    if (downloading) this.timer = setTimeout(() => this.refresh(), 3000);
  }

  // A cache emptied on demand (the user: "make sure that db is purgeable", "on demand"): asked twice, as a removal
  async empty(cache) {
    if (this.emptying !== cache.key) { this.emptying = cache.key; this.requestUpdate(); return; }
    this.emptying = '';
    const answer = await post('/api/data/empty', { cache: cache.key });
    this.note = answer.error ? `⚠ ${answer.error}` : `${cache.title}: emptied, ${size(answer.freed)} freed.`;
    this.refresh();
  }

  async open(what) {
    const answer = await post(`/api/data/${what}`, {});
    this.note = answer.error ? `⚠ ${answer.error}` : '';
  }

  async moveTo() {
    const field = this.renderRoot.querySelector('#move-to');
    const answer = await post('/api/data/move', { folder: field.value });
    this.note = answer.error ? `⚠ ${answer.error}` : '';
    if (!answer.error) this.refresh();
  }

  async cancelMove() {
    const answer = await post('/api/data/move-cancel', {});
    this.note = answer.error ? `⚠ ${answer.error}` : '';
    this.refresh();
  }

  async startJob(job, values = {}) {  // a job of the Jobs page, its log linked here
    const answer = await post('/api/jobs/start', { job, values });
    this.note = answer.error ? `⚠ ${answer.error}` : answer.run ? html`Started: <a href="/jobs/${answer.run}/log">its log</a>`
      : `Queued: ${answer.why || 'it starts when what it needs is free'}`;
  }

  async download(model) {
    const answer = await post('/api/jobs/start', { job: 'models', values: { model: model.key } });
    if (answer.error) { this.note = `⚠ ${answer.error}`; return; }
    this.started = { ...this.started, [model.key]: answer.run };
    this.note = '';
    this.refresh();
  }

  renderModel(m) {
    const run = this.started[m.key];
    let state;
    if (m.state === 'present') state = html`<wa-badge variant="success">here</wa-badge>`;
    else if (run) state = html`<wa-progress-bar value=${Math.round(100 * m.bytes / m.bytes_total)}></wa-progress-bar>
      <a href="/jobs/${run}/log">log</a>`;
    else if (m.state === 'partial') state = html`<wa-badge variant="warning">${size(m.bytes)} so far</wa-badge>`;
    else state = html`<wa-badge variant="neutral">missing</wa-badge>`;
    const action = m.state === 'present' || run ? nothing : html`<wa-button size="s"
      variant=${m.needed ? 'brand' : 'neutral'} appearance=${m.needed ? 'accent' : 'outlined'}
      @click=${() => this.download(m)}>${m.state === 'partial' ? 'Resume' : 'Download'}</wa-button>`;
    return html`<tr>
      <td>${m.title}<div class="why">${m.what}${m.needed ? html` · <b>needed: ${m.needed}</b>` : nothing}</div></td>
      <td>${size(m.bytes_total)}</td><td>${state}</td><td>${action}</td></tr>`;
  }

  render() {
    if (this.error) return html`<wa-callout variant="danger">${this.error}</wa-callout>`;
    const d = this.data;
    return html`<section class="card">
      <div class="head"><span class="icon">🗂</span><div><h2>Data and models</h2>
        <p>Where kept keeps your data, apart from the program, by what it takes to get each part back.</p></div></div>
      ${d ? html`
        <div class="row" id="data-folder" data-place="The folder"><code>${d.folder}</code>
          <wa-button size="s" appearance="outlined" @click=${() => this.open('open')}>Open</wa-button>
          <wa-button size="s" appearance="outlined" @click=${() => this.open('terminal')}>Terminal here</wa-button></div>
        ${this.note ? html`<p>${this.note}</p>` : nothing}
        <div class="parts" id="data-parts" data-place="What it holds">${d.parts.map(p => html`<div class="part"><b>${p.name} · ${size(p.bytes)}</b>
          <span>${p.about}</span></div>`)}</div>
        ${(d.caches || []).length ? html`<h3 id="data-caches" data-place="Caches">Caches</h3><p class="move-hint">Kept to save time, made again as needed.</p>
          <table class="caches">${d.caches.map(c => html`<tr><td><b>${c.title}</b><br><span class="move-hint">${c.about}
            </span></td><td>${size(c.bytes)}</td><td><wa-button size="s" appearance="outlined"
            variant=${this.emptying === c.key ? 'danger' : 'neutral'} ?disabled=${!c.bytes}
            @click=${() => this.empty(c)}>${this.emptying === c.key ? 'Really empty?' : 'Empty'}</wa-button></td></tr>`)}
          </table>` : nothing}
        ${(d.media || []).length ? html`<p id="data-files" data-place="Files">Files: ${d.media.map(m => `${m.items.toLocaleString('en-US')} ${
          m.storage === 'inline' ? 'inside the database' : 'beside it'} (${size(m.bytes)})`).join(' · ')}.
          <a href="/settings#media">Settings > Media storage</a> decides which; <a href="/jobs">Jobs</a>: Rebalance, or Move files by hand.</p>` : nothing}
        ${d.pending ? html`<wa-callout variant="warning">The data moves to <code>${d.pending}</code> when kept starts
            next: stop kept from its tray icon, then start it again.
            <wa-button size="s" appearance="outlined" @click=${this.cancelMove}>Cancel</wa-button></wa-callout>`
          : html`<div class="row move" id="data-move" data-place="Move"><wa-input id="move-to" placeholder="D:\\kept" label="Move to another folder"
              ></wa-input><wa-button appearance="outlined" @click=${this.moveTo}>Move</wa-button></div>
              <p class="move-hint">a new or empty folder; the data moves when kept starts next</p>`}
        <h3 id="data-other-disk" data-place="Another disk">Stored files on another disk</h3>
        <p class="move-hint">A NAS or a second drive for the files beside the archive, moved there one checked file at a
          time while kept goes on; the small files and the databases stay here.</p>
        <kept-otherdisk-guide></kept-otherdisk-guide>
        <h3 id="data-models" data-place="Models">Models</h3>
        <table><tr><th>Model</th><th>Size</th><th></th><th></th></tr>
          ${d.models.map(m => this.renderModel(m))}</table>
        <div class="row"><wa-button size="s" appearance="outlined" @click=${() => this.startJob('models-check')}
          title="hash every downloaded model file against its pinned SHA-256 (kept models check)">Check the
          files</wa-button></div>
        <p>Downloaded at the approved versions, each checked by its SHA-256; a partial download
          resumes.</p>` : html`<p>Reading the data folder…</p>`}
    </section>`;
  }
}

customElements.define('kept-data-folder', KeptDataFolder);
