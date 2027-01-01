// <kept-jobs>: the Jobs page (D065, 60-FRONTEND step 2), two views apart, each with its search (the user: "jobs admin
// cards and jobs queue should be separated", "and both searchable"): Runs (who holds what, the queue, the runs: what
// each is doing, Stop, its log) and Start a job (a card per job: its fields, Run, Schedule every N hours; the
// schedules: turn on or off, remove). The view and both searches are in the address (?view=start, ?q=, ?find=); a
// hidden card keeps what was typed in it. It reads the jobs once from
// /api/jobs, and the runs and schedules from /api/jobs/state, again every 2 s while a run is under way. Every job
// runs the same command as the command line (the card says which).
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { followRows, openAt, param, setParams } from '@kept/address.js';
import { on } from '@kept/events.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/input/input.js';
import 'webawesome/components/select/select.js';
import 'webawesome/components/option/option.js';
import 'webawesome/components/checkbox/checkbox.js';
import 'webawesome/components/badge/badge.js';

// What a job's power mark means (D132): which background level lets it run
const POWER_TIPS = {
  low: 'Runs at Low power and Full power.',
  high: 'Runs at Full power only: at Low power it waits in the queue.',
  'low+high': 'At Low power it does its first part (reading, downloading); reading pictures, transcribing and the '
    + 'search index wait for Full power.',
};
import 'webawesome/components/callout/callout.js';
import '@kept/progress.js';

const STATES = {
  running: ['brand', 'running'], stopping: ['warning', 'stopping'], done: ['success', 'done'],
  stopped: ['warning', 'stopped'], failed: ['danger', 'failed'], ended: ['neutral', 'ended without saying'],
};

// The chats a run works on, by name, each a link (the user, on bare ids in the queue: "isn't clear which job")
const named = r => (r.chats || []).length ? html`: ${r.chats.map((c, i) => html`${i ? ', ' : ''}<a href=${c.href}
  >${c.title}</a>${c.about ? html` <span class="muted chat-about">${c.about}</span>` : nothing}`)}` : nothing;

// Whether every word of the search is somewhere in these texts (any case); no words: everything matches
const matches = (words, ...texts) => {
  if (!words.length) return true;
  const hay = texts.flat().filter(Boolean).join(' ').toLowerCase();
  return words.every(w => hay.includes(w));
};
const wordsOf = text => text.toLowerCase().split(/\s+/).filter(Boolean);
const chatsOf = r => (r.chats || []).flatMap(c => [c.title, c.about]);
// "Runs (3 of 40)" while a search hides some
const counted = (title, shown, all) => html`<h2>${title}${shown < all ? html` <span class="muted"
  >(${shown} of ${all})</span>` : nothing}</h2>`;

class KeptJobs extends LitElement {
  static properties = {
    catalog: { state: true }, state: { state: true }, errors: { state: true }, busy: { state: true },
    notes: { state: true }, view: { state: true }, q: { state: true }, find: { state: true },
  };

  static styles = css`
    :host { display: block; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(320px, 1fr)); gap: 12px;
      margin: 10px 0 24px; }
    .card { background: var(--card, var(--wa-color-surface-raised)); border-radius: 12px; padding: 12px 14px;
      display: flex; flex-direction: column; gap: 10px; }
    h3 { margin: 0; font-size: 15px; display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
    h2 { font-size: 17px; margin: 18px 0 6px; }
    .help, .muted { color: var(--muted, var(--wa-color-text-quiet)); font-size: 13px; margin: 0; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .every { width: 5.5em; }
    .fields { display: flex; flex-wrap: wrap; gap: 8px 10px; align-items: end; }
    .fields > wa-select { flex: 1 1 100%; } .fields > .half { flex: 1 1 140px; }
    .foot { margin-top: auto; display: flex; flex-direction: column; gap: 8px; align-items: flex-start; }
    .fields > wa-checkbox[data-all-chats] { flex: 1 1 100%; }
    code { font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
    tr.pointed > td { background: var(--wa-color-brand-fill-quiet, rgba(80, 120, 230, 0.15)); }  /* gone to (#run-N) */
    tr > td { transition: background 0.6s; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    .acts { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
    td, th { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line, var(--wa-color-surface-border));
      vertical-align: top; }
    th { color: var(--muted, var(--wa-color-text-quiet)); font-weight: 600; }
    .live { color: var(--muted, var(--wa-color-text-quiet)); font-size: 12.5px; margin-top: 2px; }
    .bar { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; margin: 4px 0 10px; }
    .toggle { display: inline-flex; border: 1px solid var(--line, var(--wa-color-surface-border)); border-radius: 8px;
      overflow: hidden; }
    .toggle button { font: inherit; font-size: 13px; border: 0; padding: 5px 14px; cursor: pointer;
      background: var(--card, var(--wa-color-surface-raised)); color: var(--muted, var(--wa-color-text-quiet)); }
    .toggle button.on { background: var(--accent); color: var(--on-accent); }
    input[type=search] { font: inherit; font-size: 13px; padding: 5px 10px; width: 260px; max-width: 70vw;
      border: 1px solid var(--line, var(--wa-color-surface-border)); border-radius: 8px;
      background: var(--card, var(--wa-color-surface-raised)); color: inherit; }
    [hidden] { display: none !important; }
  `;

  constructor() {
    super();
    this.catalog = null;
    this.state = null;
    this.errors = {};
    this.notes = {};
    this.busy = '';
    this.view = param('view') === 'start' ? 'start' : 'runs';
    this.q = param('q');
    this.find = param('find');
  }

  show(view) {
    this.view = view;
    setParams({ view: view === 'start' ? 'start' : '' });
  }

  // "run 227" in a text the server words (why a job waits), as a link to that run's row
  runLinks(text) {
    const parts = [];
    let at = 0;
    for (const found of String(text || '').matchAll(/\brun (\d+)\b/g)) {
      parts.push(text.slice(at, found.index),
        html`<a href="#run-${found[1]}" @click=${e => this.goTo(e, `run-${found[1]}`)}>${found[0]}</a>`);
      at = found.index + found[0].length;
    }
    return parts.length ? [...parts, text.slice(at)] : text;
  }

  // A run's or a queue entry's row: the runs view, the row in view and marked for a moment; the address keeps it
  async goTo(event, anchor) {
    event?.preventDefault();
    if (this.view !== 'runs') this.show('runs');
    history.replaceState(history.state, '', `${location.pathname}${location.search}#${anchor}`);
    await this.updateComplete;
    const row = this.renderRoot.querySelector(`#${anchor}`);
    if (!row) return;  // started or ended meanwhile: the runs view shows where it is now
    row.scrollIntoView({ block: 'center', behavior: 'smooth' });
    row.classList.add('pointed');
    setTimeout(() => row.classList.remove('pointed'), 2500);
  }

  search(key, value) {
    this[key] = value;
    setParams({ [key]: value.trim() });
  }

  // The view's search box: as you type; Esc clears
  searchBox(key, placeholder, tip) {
    return html`<input type="search" placeholder=${placeholder} title=${`${tip}; Esc clears`} aria-label=${tip}
      autocomplete="off" .value=${this[key]} @input=${e => this.search(key, e.target.value)}
      @keydown=${e => { if (e.key === 'Escape') { e.target.value = ''; this.search(key, ''); } }}>`;
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
    this.unlisten = on('kept/run/*', () => this.refresh());  // a run started or ended anywhere (D262)
  }

  // the address holds the place (60-FRONTEND): the run or queued job at the top, as ?at=, and back there once drawn
  firstUpdated() { followRows(this.renderRoot, '[data-at]', 'at'); }

  updated() {
    if (!this.opened && this.state) this.opened = openAt(this.renderRoot, '[data-at]', 'at');
  }

  disconnectedCallback() {
    this.unlisten?.();
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  async load() {
    this.catalog = await getJSON('/api/jobs');
    await this.refresh();
    const anchor = location.hash.slice(1);
    if (/^(run|queued)-\d+$/.test(anchor)) this.goTo(null, anchor);
  }

  async refresh() {
    const found = await getJSON('/api/jobs/state');
    if (found.error) return;
    this.state = found;
    clearTimeout(this.timer);
    if (found.running) this.timer = setTimeout(() => this.refresh(), 2000);
  }

  say(job, message) {
    this.errors = { ...this.errors, [job]: message };
  }

  valuesOf(job) {
    const card = this.renderRoot.querySelector(`[data-job="${job.name}"]`);
    const values = {};
    for (const param of job.params) {
      const field = card.querySelector(`[data-param="${param.name}"]`);
      if (!field) continue;
      if (param.kind === 'flag') values[param.name] = field.checked;
      else if (param.kind === 'chats') values[param.name] = field.value || [];
      else values[param.name] = field.value;
    }
    const all = card.querySelector('[data-all-chats]');
    if (all && all.checked) values.chats = 'loaded';
    return values;
  }

  // One request at a time: busy is set before the first await, so a second click (a double click comes before the
  // button redraws) finds it and does nothing; the user could start a job twice (2026-12-27)
  async run(job) {
    if (this.busy) return;
    this.busy = `run:${job.name}`;
    try {
      const answer = await post('/api/jobs/start', { job: job.name, values: this.valuesOf(job) });
      this.say(job.name, answer.error || '');
      this.notes = { ...this.notes, [job.name]: answer.queued
        ? html`Queued as <a href="#queued-${answer.queued}" @click=${e => this.goTo(e, `queued-${answer.queued}`)}
          >#${answer.queued}</a>, ${answer.position} in line: ${this.runLinks(answer.why)}. It starts by itself when
          that ends.`
        : answer.run ? html`Started as <a href="#run-${answer.run}" @click=${e => this.goTo(e, `run-${answer.run}`)}
          >run ${answer.run}</a>: follow it there (its progress, its log, Stop).` : '' };
      if (!answer.error) await this.refresh();
    } finally {
      this.busy = '';
    }
  }

  async schedule(job) {
    if (this.busy) return;
    this.busy = `schedule:${job.name}`;
    try {
      const hours = parseFloat(this.renderRoot.querySelector(`[data-job="${job.name}"] .every`).value);
      const answer = await post('/api/schedules/add', { job: job.name, values: this.valuesOf(job),
        every_minutes: Math.round(hours * 60) });
      this.say(job.name, answer.error || '');
      if (!answer.error) await this.refresh();
    } finally {
      this.busy = '';
    }
  }

  async scheduleAction(action, id) {
    await post(`/api/schedules/${action}`, { id });
    this.refresh();
  }

  async cancel(entry) {
    if (this.busy) return;
    this.busy = `cancel:${entry.id}`;
    try {
      await post('/api/jobs/cancel', { queued: entry.id });
      await this.refresh();
    } finally {
      this.busy = '';
    }
  }

  async stop(run) {
    if (this.busy) return;
    this.busy = `stop:${run.id}`;
    try {
      await post('/api/jobs/stop', { run: run.id });
      await this.refresh();
    } finally {
      this.busy = '';
    }
  }

  renderField(job, param) {
    const tip = param.help || '';
    if (param.kind === 'chats') {
      return html`
        <wa-select size="s" data-param=${param.name} label=${param.label} title=${tip} multiple with-clear
          placeholder=${job.chats_required ? 'choose chats' : 'all'}>
          ${this.catalog.chats.map(([id, title]) => html`<wa-option value=${String(id)}>${title}</wa-option>`)}
        </wa-select>
        ${job.chats_required ? html`<wa-checkbox size="s" data-all-chats>all chats in kept</wa-checkbox>` : nothing}`;
    }
    if (param.kind === 'date') return html`<wa-input size="s" class="half" data-param=${param.name} type="date" label=${param.label} title=${tip}></wa-input>`;
    if (param.kind === 'int') return html`<wa-input size="s" class="half" data-param=${param.name} type="number" min="0" label=${param.label} title=${tip}></wa-input>`;
    if (param.kind === 'text') return html`<wa-input size="s" class="half" data-param=${param.name} label=${param.label} placeholder=${tip} title=${tip}></wa-input>`;
    if (param.kind === 'choice') {
      return html`<wa-select size="s" data-param=${param.name} label=${param.label} title=${tip}
        value=${param.options[0] ? param.options[0][0] : ''}>
        ${param.options.map(([value, label]) => html`<wa-option value=${value}>${label}</wa-option>`)}</wa-select>`;
    }
    return html`<wa-checkbox size="s" data-param=${param.name} title=${tip}>${param.label}</wa-checkbox>`;
  }

  renderCard(job) {
    const error = this.errors[job.name];
    const hidden = !matches(wordsOf(this.find), job.title, job.help, job.command, job.name, job.holds);
    return html`<section class="card" data-job=${job.name} ?hidden=${hidden}>
      <h3>${job.title}${job.holds.map(h => html`<wa-badge variant="warning" appearance="outlined"
        title="one run at a time holds it">${h}</wa-badge>`)}<wa-badge appearance="outlined"
        variant=${job.power === 'low' ? 'success' : 'neutral'} title=${POWER_TIPS[job.power]}>${job.power_mark}</wa-badge></h3>
      <p class="help">${job.help}</p>
      <div class="fields">${job.params.map(p => this.renderField(job, p))}</div>
      <p class="muted">same as <code>kept ${job.command} …</code></p>
      <div class="foot">
      <wa-button size="s" variant="brand" ?loading=${this.busy === `run:${job.name}`} ?disabled=${!!this.busy}
        @click=${() => this.run(job)}>Run</wa-button>
      <div class="row">
        <span class="muted">or every</span>
        <wa-input size="s" class="every" type="number" min="0.1" step="0.5" value="6"></wa-input>
        <span class="muted">hours</span>
        <wa-button size="s" appearance="outlined" title="run it by itself while kept runs (a missed run catches up at the next start)"
          ?loading=${this.busy === `schedule:${job.name}`} ?disabled=${!!this.busy}
          @click=${() => this.schedule(job)}>Schedule</wa-button>
      </div></div>
      ${error ? html`<wa-callout variant="danger">${error}</wa-callout>` : nothing}
      ${this.notes[job.name] ? html`<wa-callout variant="neutral">${this.notes[job.name]}</wa-callout>` : nothing}
    </section>`;
  }

  renderSchedules() {
    const all = this.state.schedules;
    const rows = all.filter(s => matches(wordsOf(this.find), s.title, s.argv, s.every));
    if (!all.length) {
      return html`<h2>Schedules</h2><p class="muted">No schedules yet: give a job an interval above and press
        Schedule. Scheduled jobs run while kept runs.</p>`;
    }
    return html`${counted('Schedules', rows.length, all.length)}
      <p class="muted">They run while kept runs; a run missed while it was off runs at the next start.</p>
      <table><tr><th>job</th><th>how often</th><th>last run</th><th>next run</th><th></th></tr>
      ${rows.map(s => html`<tr><td>${s.title}<div class="live">${s.argv}</div></td><td>${s.every}</td>
        <td>${s.last}</td><td>${s.next}</td>
        <td><wa-button size="s" appearance="outlined" @click=${() => this.scheduleAction('toggle', s.id)}>
            ${s.enabled ? 'Turn off' : 'Turn on'}</wa-button>
          <wa-button size="s" appearance="plain" variant="danger" @click=${() => this.scheduleAction('remove', s.id)}>
            Remove</wa-button></td></tr>`)}</table>`;
  }

  // Who holds what (D164): Telegram's session, a chat, the search index (read or written, D150), a graphics card;
  // and who waits for it. As `kept jobs list` prints it.
  renderTurns() {
    const all = this.state.turns || [];
    const rows = all.filter(t => matches(wordsOf(this.q), t.name, t.card, t.what, t.run && `run ${t.run}`));
    if (!all.length) return html`<h2>Who holds what</h2><p class="muted">Nothing held: a job started now runs at once.</p>`;
    const who = t => t.run ? html`<a href="/jobs/${t.run}/log">run ${t.run}</a>` : html`process ${t.pid}`;
    return html`${counted('Who holds what', rows.length, all.length)}
      <table><tr><th></th><th>what</th><th>by</th><th>doing</th></tr>
      ${rows.map(t => html`<tr><td><wa-badge variant=${t.state === 'holds' ? 'brand' : 'neutral'}
          appearance=${t.state === 'holds' ? 'accent' : 'outlined'}>${t.state === 'holds' ? 'holds' : 'waits for'}</wa-badge></td>
        <td>${t.name}${t.mode ? html` <span class="muted" title=${t.mode === 'reads'
          ? 'reading: others may read it at the same time; a writer waits' : 'writing: alone, everyone else waits'}>(${
          t.mode === 'reads' ? 'reading' : 'writing'})</span>` : nothing}</td>
        <td>${who(t)}${t.card ? html`<div class="live">${t.card}</div>` : nothing}</td><td>${t.what}</td></tr>`)}</table>`;
  }

  renderQueue() {
    const all = this.state.queue || [];
    const rows = all.filter(q => matches(wordsOf(this.q), q.title, q.argv, q.waits_for, q.how, `#${q.id}`, chatsOf(q)));
    if (!all.length) return html`<h2>Queue</h2><p class="muted">Nothing waiting: a job that needs a session another
      run holds waits here, and starts by itself when that run ends.</p>`;
    return html`${counted('Queue', rows.length, all.length)}<table><tr><th>#</th><th>job</th><th>waits for</th><th>queued from</th><th>queued</th><th></th></tr>
      ${rows.map(q => html`<tr data-queued=${q.id} id="queued-${q.id}" data-at="queued-${q.id}"><td title=${`${q.position} in line`}>${q.id}</td><td>${q.title}${named(q)}<div class="live">${q.argv}</div></td>
        <td>${this.runLinks(q.waits_for)}</td><td>${q.how}</td><td>${q.queued}</td>
        <td><wa-button size="s" appearance="plain" variant="danger" title="take it out of the queue"
          ?loading=${this.busy === `cancel:${q.id}`} @click=${() => this.cancel(q)}>Cancel</wa-button></td></tr>`)}</table>`;
  }

  renderRuns() {
    const all = this.state.runs;
    const rows = all.filter(r => matches(wordsOf(this.q), r.title, r.argv, r.how, r.started, `run ${r.id}`,
      (STATES[r.state] || [])[1] || r.state, chatsOf(r)));
    if (!all.length) return html`<h2>Runs</h2><p class="muted">No runs yet.</p>`;
    return html`${counted('Runs', rows.length, all.length)}<table><tr><th>job</th><th>started from</th><th>started</th><th>took</th><th>state</th><th></th></tr>
      ${rows.map(r => {
        const [variant, word] = STATES[r.state] || ['neutral', r.state];
        const label = r.state === 'failed' ? `${word} (${r.code})` : word;
        return html`<tr id="run-${r.id}" data-at="run-${r.id}"><td>${r.title}${named(r)}<div class="live">${r.argv}</div></td><td>${r.how}</td><td>${r.started}</td>
          <td>${r.took}</td><td><wa-badge variant=${variant}>${label}</wa-badge>
            ${r.progress ? html`<kept-progress .view=${r.progress}></kept-progress>` : nothing}</td>
          <td><div class="acts">${r.log ? html`<a href="/jobs/${r.id}/log">log</a>`
              : html`<span class="muted">kept.log</span>`}
            ${r.state === 'running' ? html`<wa-button size="s" appearance="plain" variant="danger"
              title="stop now, as Ctrl+C: what it kept stays, and it continues where it stopped when run again" ?loading=${this.busy === `stop:${r.id}`}
              @click=${() => this.stop(r)}>Stop</wa-button>` : nothing}</div></td></tr>`;
      })}</table>`;
  }

  render() {
    if (!this.catalog || !this.state) return html`<p class="muted">Reading the jobs…</p>`;
    if (this.catalog.error) return html`<wa-callout variant="danger">${this.catalog.error}</wa-callout>`;
    const runs = this.view === 'runs';
    const running = this.state.runs.filter(r => r.state === 'running').length;
    const queued = (this.state.queue || []).length;
    const shownJobs = this.catalog.jobs.filter(j => matches(wordsOf(this.find), j.title, j.help, j.command, j.name, j.holds));
    return html`
      <div class="bar"><div class="toggle" role="tablist">
        <button role="tab" class=${runs ? 'on' : ''} aria-selected=${runs} @click=${() => this.show('runs')}
          >Runs and queue${running || queued ? ` · ${[running && `${running} running`, queued && `${queued} queued`]
            .filter(Boolean).join(', ')}` : ''}</button>
        <button role="tab" class=${runs ? '' : 'on'} aria-selected=${!runs} @click=${() => this.show('start')}
          >Start a job</button></div>
        ${runs ? this.searchBox('q', 'Search runs and queue', 'show only the runs and queued jobs whose job, chats or command hold these words')
          : this.searchBox('find', 'Search jobs', 'show only the jobs and schedules whose name, description or command hold these words')}
      </div>
      <div ?hidden=${!runs}>${this.renderTurns()}${this.renderQueue()}${this.renderRuns()}</div>
      <div ?hidden=${runs}>
        <div class="grid">${this.catalog.jobs.map(job => this.renderCard(job))}</div>
        ${shownJobs.length ? nothing : html`<p class="muted">No job matches “${this.find}”.</p>`}
        ${this.renderSchedules()}</div>`;
  }
}

customElements.define('kept-jobs', KeptJobs);
