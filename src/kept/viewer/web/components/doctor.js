// <kept-doctor>: the Doctor page (D083). The last check's report: each kind of missing data, how much, in which chats
// and what fixes it; then Check, Fix (the quick things here, the Offline steps queued) and Fix with Telegram (also a
// sync of the chats missing files or history, and a link capture). Each button starts the doctor job (`kept doctor check`)
// through the Jobs page's endpoint; the page reads /api/doctor again every 2 s while that run is under way.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { linked } from '@kept/places.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/callout/callout.js';
import { followRows, openAt } from '@kept/address.js';

const FIXED_BY = {
  here: 'Fix makes them in seconds',
  work: 'Fix queues the Offline steps',
  sync: 'Fix with Telegram queues a sync',
  links: 'Fix with Telegram queues a link capture',
};
const SHOWN_CHATS = 3;

const count = (n, unit, plural) => `${n.toLocaleString('en-US')} ${n === 1 ? unit : plural || unit + 's'}`;

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

class KeptDoctor extends LitElement {
  static properties = { state: { state: true }, error: { state: true }, busy: { state: true } };

  static styles = css`
    :host { display: block; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 6px 0 14px; }
    .muted { color: var(--muted, var(--wa-color-text-quiet)); font-size: 13px; }
    .error { color: var(--danger, var(--wa-color-danger-fill-loud)); font-size: 13px; }
    a { color: var(--accent, var(--wa-color-brand-fill-loud)); text-decoration: none; }
    a:hover { text-decoration: underline; }
    .table { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
    td, th { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--line, var(--wa-color-surface-border));
      vertical-align: top; }
    th { color: var(--muted, var(--wa-color-text-quiet)); font-weight: 600; }
    td.n { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    tr.ok td { color: var(--muted, var(--wa-color-text-quiet)); }
    .tg { font-size: 11.5px; border: 1px solid currentColor; border-radius: 6px; padding: 0 4px; margin-left: 4px;
      color: var(--muted, var(--wa-color-text-quiet)); white-space: nowrap; }
    ul { margin: 6px 0 0; padding-left: 18px; }
    wa-callout { margin: 10px 0; }
  `;

  constructor() {
    super();
    this.state = null;
    this.error = '';
    this.busy = '';
    this.timer = 0;
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  // the address holds the place (60-FRONTEND): the kind at the top, as ?at=, and back there once drawn
  firstUpdated() { followRows(this.renderRoot, '[data-at]', 'at'); }

  updated() {
    if (!this.opened && this.state) this.opened = openAt(this.renderRoot, '[data-at]', 'at');
  }

  async load() {
    clearTimeout(this.timer);
    const state = await getJSON('/api/doctor');
    if (state.error) this.error = state.error;
    else this.state = state;
    if (this.state && (this.state.run || this.state.queued)) this.timer = setTimeout(() => this.load(), 2000);
  }

  async start(kind) {
    this.busy = kind;
    const values = kind === 'check' ? {} : kind === 'fix' ? { fix: true } : { fix: true, telegram: true };
    const answer = await post('/api/jobs/start', { job: 'doctor', values });
    this.busy = '';
    this.error = answer.error || '';
    await this.load();
  }

  buttons() {
    const s = this.state || {};
    const report = s.report;
    const missing = report ? report.kinds.some(k => k.total > 0) : false;
    const telegram = report ? report.kinds.some(k => k.total > 0 && k.telegram) : false;
    if (s.run) {
      return html`<div class="row"><span>the doctor is at work · <a href="/jobs">run ${s.run} ›</a></span></div>`;
    }
    if (s.queued) return html`<div class="row"><a href="/jobs">the doctor is queued ›</a></div>`;
    return html`<div class="row">
      <wa-button size="s" ?loading=${this.busy === 'check'} @click=${() => this.start('check')}
        title="count what is missing (kept doctor check); changes nothing">Check</wa-button>
      <wa-button size="s" appearance="outlined" ?disabled=${!missing} ?loading=${this.busy === 'fix'}
        @click=${() => this.start('fix')}
        title="make the quick things now and queue the Offline steps (kept doctor fix); no Telegram"
        >Fix</wa-button>
      <wa-button size="s" appearance="outlined" ?disabled=${!telegram} ?loading=${this.busy === 'telegram'}
        @click=${() => this.start('telegram')}
        title="also queue a sync of the chats missing files or history and a link capture (kept doctor fix --telegram): reading time on your account, paced like any sync"
        >Fix with Telegram</wa-button>
      ${this.error ? html`<span class="error">${this.error}</span>` : nothing}
    </div>`;
  }

  where(kind) {
    if (!kind.chats.length) return kind.total ? html`<span class="muted">the whole archive</span>` : nothing;
    const shown = kind.chats.slice(0, SHOWN_CHATS);
    const more = kind.chats.length - shown.length;
    return html`${shown.map((c, i) => html`${i ? ', ' : ''}<a href="/chat/${c.container}">${c.title}</a>
      <span class="muted">${c.count.toLocaleString('en-US')}</span>`)}${more
      ? html`<span class="muted">, and ${count(more, 'more chat')}</span>` : nothing}`;
  }

  fixed(report) {
    const f = report.fixed;
    if (!f) return nothing;
    const made = Object.entries(f.made || {});
    return html`<wa-callout variant="success"><strong>Fixed:</strong>
      ${made.length ? html`made here: ${made.map(([key, n], i) => {
        const kind = report.kinds.find(k => k.key === key);
        return html`${i ? '; ' : ''}${count(n, kind ? kind.unit : 'item', kind && kind.plural)} (${kind ? kind.what : key})`;
      })}.` : nothing}
      ${f.queued.length ? html`<ul>${f.queued.map(q => html`<li>queued: ${q.title}${q.chats.length
        ? ` of ${count(q.chats.length, 'chat')}` : ''} (${q.why})</li>`)}</ul>` : nothing}
      ${(this.state.waiting || []).length ? html`<div class="muted">still waiting: ${this.state.waiting.map(w => w.title)
        .join(', ')} · <a href="/jobs">Jobs ›</a></div>` : nothing}
    </wa-callout>`;
  }

  render() {
    if (!this.state) return this.error ? html`<p class="error">${this.error}</p>` : html`<p class="muted">Loading…</p>`;
    const report = this.state.report;
    return html`
      <p class="muted">Walks through everything in kept and counts what kept would make or fetch and has not yet,
        as your settings and each chat's own settings ask.</p>
      ${this.buttons()}
      ${!report ? html`<p class="muted">Never checked yet: press Check.</p>` : html`
        <p class="muted">Checked ${when(report.checked_at)} in ${report.seconds} s.</p>
        ${this.fixed(report)}
        <div class="table"><table>
          <tr><th>What</th><th>Missing</th><th>Where</th><th>Fixed by</th></tr>
          ${report.kinds.map(k => html`<tr data-at=${k.key} class=${k.total ? '' : 'ok'}>
            <td>${k.what}${k.telegram ? html`<span class="tg" title="fetched from Telegram">Telegram</span>` : nothing}</td>
            <td class="n">${k.total ? count(k.total, k.unit, k.plural) : k.note ? '–' : '✓ none'}</td>
            <td>${this.where(k)}</td>
            <td class="muted">${linked(k.note) || (k.total ? FIXED_BY[k.fix] || '' : '')}</td>
          </tr>`)}
        </table></div>`}`;
  }
}

customElements.define('kept-doctor', KeptDoctor);
