// <kept-jobs>: the Jobs page (D065, 60-FRONTEND step 2). A card per job (its fields, Run, Schedule every N hours), the
// schedules (turn on or off, remove) and the runs (what each is doing, Stop, its log). It reads the jobs once from
// /api/jobs, and the runs and schedules from /api/jobs/state, again every 2 s while a run is under way. Every job
// runs the same command as the command line (the card says which).
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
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

class KeptJobs extends LitElement {
  static properties = {
    catalog: { state: true }, state: { state: true }, errors: { state: true }, busy: { state: true },
    notes: { state: true },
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
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    .acts { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
    td, th { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line, var(--wa-color-surface-border));
      vertical-align: top; }
    th { color: var(--muted, var(--wa-color-text-quiet)); font-weight: 600; }
    .live { color: var(--muted, var(--wa-color-text-quiet)); font-size: 12.5px; margin-top: 2px; }
  `;

  constructor() {
    super();
    this.catalog = null;
    this.state = null;
    this.errors = {};
    this.notes = {};
    this.busy = '';
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  async load() {
    this.catalog = await getJSON('/api/jobs');
    await this.refresh();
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

  async run(job) {
    this.busy = `run:${job.name}`;
    const answer = await post('/api/jobs/start', { job: job.name, values: this.valuesOf(job) });
    this.busy = '';
    this.say(job.name, answer.error || '');
    this.notes = { ...this.notes, [job.name]: answer.queued
      ? `Queued as #${answer.queued}, ${answer.position} in line: ${answer.why}. It starts by itself when that ends.` : '' };
    if (!answer.error) this.refresh();
  }

  async schedule(job) {
    const hours = parseFloat(this.renderRoot.querySelector(`[data-job="${job.name}"] .every`).value);
    const answer = await post('/api/schedules/add', { job: job.name, values: this.valuesOf(job),
      every_minutes: Math.round(hours * 60) });
    this.say(job.name, answer.error || '');
    if (!answer.error) this.refresh();
  }

  async scheduleAction(action, id) {
    await post(`/api/schedules/${action}`, { id });
    this.refresh();
  }

  async cancel(entry) {
    this.busy = `cancel:${entry.id}`;
    await post('/api/jobs/cancel', { queued: entry.id });
    this.busy = '';
    this.refresh();
  }

  async stop(run) {
    this.busy = `stop:${run.id}`;
    await post('/api/jobs/stop', { run: run.id });
    this.busy = '';
    this.refresh();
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
    return html`<section class="card" data-job=${job.name}>
      <h3>${job.title}${job.holds.map(h => html`<wa-badge variant="warning" appearance="outlined"
        title="one run at a time holds it">${h}</wa-badge>`)}<wa-badge appearance="outlined"
        variant=${job.power === 'low' ? 'success' : 'neutral'} title=${POWER_TIPS[job.power]}>${job.power_mark}</wa-badge></h3>
      <p class="help">${job.help}</p>
      <div class="fields">${job.params.map(p => this.renderField(job, p))}</div>
      <p class="muted">same as <code>kept ${job.command} …</code></p>
      <div class="foot">
      <wa-button size="s" variant="brand" ?loading=${this.busy === `run:${job.name}`} @click=${() => this.run(job)}>Run</wa-button>
      <div class="row">
        <span class="muted">or every</span>
        <wa-input size="s" class="every" type="number" min="0.1" step="0.5" value="6"></wa-input>
        <span class="muted">hours</span>
        <wa-button size="s" appearance="outlined" title="run it by itself while kept runs (a missed run catches up at the next start)"
          @click=${() => this.schedule(job)}>Schedule</wa-button>
      </div></div>
      ${error ? html`<wa-callout variant="danger">${error}</wa-callout>` : nothing}
      ${this.notes[job.name] ? html`<wa-callout variant="neutral">${this.notes[job.name]}</wa-callout>` : nothing}
    </section>`;
  }

  renderSchedules() {
    const rows = this.state.schedules;
    if (!rows.length) {
      return html`<p class="muted">No schedules yet: give a job an interval above and press Schedule. Scheduled jobs
        run while kept runs.</p>`;
    }
    return html`<p class="muted">They run while kept runs; a run missed while it was off runs at the next start.</p>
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
    const rows = this.state.turns || [];
    if (!rows.length) return html`<p class="muted">Nothing held: a job started now runs at once.</p>`;
    const who = t => t.run ? html`<a href="/jobs/${t.run}/log">run ${t.run}</a>` : html`process ${t.pid}`;
    return html`<table><tr><th></th><th>what</th><th>by</th><th>doing</th></tr>
      ${rows.map(t => html`<tr><td><wa-badge variant=${t.state === 'holds' ? 'brand' : 'neutral'}
          appearance=${t.state === 'holds' ? 'accent' : 'outlined'}>${t.state === 'holds' ? 'holds' : 'waits for'}</wa-badge></td>
        <td>${t.name}${t.mode ? html` <span class="muted" title=${t.mode === 'reads'
          ? 'reading: others may read it at the same time; a writer waits' : 'writing: alone, everyone else waits'}>(${
          t.mode === 'reads' ? 'reading' : 'writing'})</span>` : nothing}</td>
        <td>${who(t)}${t.card ? html`<div class="live">${t.card}</div>` : nothing}</td><td>${t.what}</td></tr>`)}</table>`;
  }

  renderQueue() {
    const rows = this.state.queue || [];
    if (!rows.length) return html`<p class="muted">Nothing waiting: a job that needs a session another run holds
      waits here, and starts by itself when that run ends.</p>`;
    return html`<table><tr><th>#</th><th>job</th><th>waits for</th><th>queued from</th><th>queued</th><th></th></tr>
      ${rows.map(q => html`<tr data-queued=${q.id}><td title=${`${q.position} in line`}>${q.id}</td><td>${q.title}${named(q)}<div class="live">${q.argv}</div></td>
        <td>${q.waits_for}</td><td>${q.how}</td><td>${q.queued}</td>
        <td><wa-button size="s" appearance="plain" variant="danger" title="take it out of the queue"
          ?loading=${this.busy === `cancel:${q.id}`} @click=${() => this.cancel(q)}>Cancel</wa-button></td></tr>`)}</table>`;
  }

  renderRuns() {
    const rows = this.state.runs;
    if (!rows.length) return html`<p class="muted">No runs yet.</p>`;
    return html`<table><tr><th>job</th><th>started from</th><th>started</th><th>took</th><th>state</th><th></th></tr>
      ${rows.map(r => {
        const [variant, word] = STATES[r.state] || ['neutral', r.state];
        const label = r.state === 'failed' ? `${word} (${r.code})` : word;
        return html`<tr><td>${r.title}${named(r)}<div class="live">${r.argv}</div></td><td>${r.how}</td><td>${r.started}</td>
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
    return html`
      <div class="grid">${this.catalog.jobs.map(job => this.renderCard(job))}</div>
      <h2>Who holds what</h2>${this.renderTurns()}
      <h2>Queue</h2>${this.renderQueue()}
      <h2>Runs</h2>${this.renderRuns()}
      <h2>Schedules</h2>${this.renderSchedules()}`;
  }
}

customElements.define('kept-jobs', KeptJobs);
