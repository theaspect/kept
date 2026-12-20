// <kept-telegram>: Telegram on the Secrets page (D078): its API keys into the secret store, and the login, one step at a
// time (phone number, code, email, two-step password), answered here instead of in a terminal; and Log out on this
// PC (as `kept telegram logout`: the login deleted, the API keys and the archive kept), confirmed first. It reads
// /api/telegram, and again every 1.5 s while a login is under way. What is typed goes to this PC's viewer only.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/input/input.js';
import 'webawesome/components/callout/callout.js';
import 'webawesome/components/badge/badge.js';
import 'webawesome/components/spinner/spinner.js';

const ASKING = new Set(['phone', 'code', 'email', 'email_code', 'password']);

// Each login step: what goes in the field (its placeholder), and what to do then and what comes next
const GUIDE = {
  phone: ['Your phone number with its country code, like +1 555 010 0100',
    'Press Send. Telegram then sends a login code to your Telegram app (on your phone or another computer).'],
  code: ['Paste the code from the Telegram app here, like 12345',
    'The code arrives in the Telegram app, in the chat named "Telegram". Paste it and press Send. If you set a '
    + 'two-step password, Telegram asks for it next.'],
  email: ['Your login email address',
    'Press Send. Telegram then sends a code to that email.'],
  email_code: ['Paste the code from the email here, like 123456',
    'Press Send. If you set a two-step password, Telegram asks for it next.'],
  password: ['Your Telegram two-step password',
    'The password you set in Telegram (Settings, Privacy and Security, Two-Step Verification). Press Send: then '
    + 'you are signed in and your name shows here.'],
};

class KeptTelegram extends LitElement {
  static properties = { data: { state: true }, error: { state: true }, editKeys: { state: true },
                        leaving: { state: true } };

  static styles = css`
    :host { display: block; }
    .box { background: var(--card, var(--wa-color-surface-raised)); border-radius: 12px; padding: 14px 16px;
      margin: 10px 0; display: flex; flex-direction: column; gap: 10px; }
    h3 { margin: 0; font-size: 15px; }
    .muted { color: var(--muted, var(--wa-color-text-quiet)); font-size: 13px; margin: 0; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .row.end { align-items: end; } .row wa-input { flex: 1 1 260px; }
    code { font-family: ui-monospace, Consolas, monospace; }
    .next { margin: 0; font-size: 13.5px; padding: 8px 12px; border-radius: 8px;
      background: color-mix(in srgb, var(--accent, #3b5bdb) 10%, transparent); }
  `;

  constructor() {
    super();
    this.data = null;
    this.error = '';
    this.editKeys = false;
    this.leaving = false;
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
    const found = await getJSON('/api/telegram');
    if (found.error) { this.error = found.error; return; }
    this.data = found;
    this.dispatchEvent(new CustomEvent('kept-telegram', { detail: found, bubbles: true, composed: true }));
    const step = found.login.step;
    clearTimeout(this.timer);
    if (step === 'starting' || found.login.working || ASKING.has(step)) {
      this.timer = setTimeout(() => this.refresh(), 1500);
    }
  }

  async act(action, body = {}) {
    const answer = await post(`/api/telegram/${action}`, body);
    if (answer.error) { this.error = answer.error; return false; }
    this.error = '';
    this.data = answer;
    this.refresh();
    return true;
  }

  async saveKeys() {
    const id = this.renderRoot.querySelector('#api-id'), hash = this.renderRoot.querySelector('#api-hash');
    if (await this.act('keys', { api_id: id.value, api_hash: hash.value })) {
      hash.value = '';                       // gone from the page
      this.editKeys = false;
    }
  }

  async send() {
    const field = this.renderRoot.querySelector('#answer');
    const value = field.value;
    field.value = '';                        // gone from the page
    await this.act('answer', { value });
  }

  renderKeys(d) {
    if (d.keys && !this.editKeys) {
      return html`<div class="row"><span>API keys: <code>api_id ${d.api_id}</code>, the hash sealed in the store.</span>
        <wa-button size="s" appearance="outlined" @click=${() => { this.editKeys = true; }}>Replace</wa-button></div>`;
    }
    return html`
      <p class="muted">Telegram's API keys identify this program to Telegram (not a password). Get them once at
        <a href="https://my.telegram.org" target="_blank" rel="noopener noreferrer">my.telegram.org</a> → API
        development tools.</p>
      <div class="row end">
        <wa-input id="api-id" label="api_id" placeholder="Paste api_id here, like 1234567" inputmode="numeric"
          autocomplete="off"></wa-input>
        <wa-input id="api-hash" label="api_hash" type="password" password-toggle autocomplete="off"
          placeholder="Paste api_hash here, like 0123456789abcdef0123456789abcdef"></wa-input>
        <wa-button variant="brand" @click=${this.saveKeys}>Save</wa-button>
        ${d.keys ? html`<wa-button appearance="plain" @click=${() => { this.editKeys = false; }}>Cancel</wa-button>`
          : nothing}
      </div>
      <p class="muted">Press Save. Then log in to Telegram with your phone number, here.</p>`;
  }

  renderLogin(d) {
    const login = d.login, step = login.step;
    if (step === 'starting') {
      return html`<div class="row"><wa-spinner></wa-spinner> Opening Telegram…</div>`;
    }
    if (ASKING.has(step)) {
      return html`
        ${login.test ? html`<p class="muted">Telegram's test servers: a test number 99966XYYYY; the code is X five
          times.</p>` : nothing}
        <div class="row end">
          <wa-input id="answer" label=${login.prompt} hint=${login.hint ? `hint: ${login.hint}` : ''}
            placeholder=${(GUIDE[step] || [''])[0]}
            type=${step === 'password' ? 'password' : 'text'} ?password-toggle=${step === 'password'}
            ?disabled=${login.working}
            autocomplete="off" @keydown=${e => { if (e.key === 'Enter') this.send(); }}></wa-input>
          <wa-button variant="brand" ?loading=${login.working} @click=${this.send}>Send</wa-button>
          <wa-button appearance="plain" @click=${() => this.act('cancel')}>Cancel</wa-button>
        </div>
        ${login.working ? html`<p class="next">Sent: waiting for Telegram's answer…</p>`
          : GUIDE[step] ? html`<p class="next">${GUIDE[step][1]}</p>` : nothing}
        ${login.connection ? html`<wa-callout variant="warning">${login.connection}</wa-callout>` : nothing}
        ${login.error ? html`<wa-callout variant="danger">${login.error}</wa-callout>` : nothing}`;
    }
    const outcome = step === 'ready' ? html`<wa-badge variant="success">signed in as ${login.name}</wa-badge>`
      : step === 'failed' ? html`<wa-callout variant="danger">${login.error}</wa-callout>`
      : step === 'cancelled' ? html`<span class="muted">cancelled</span>` : nothing;
    return html`<div class="row">
      <span>${d.login_stored ? 'A login is stored.' : 'Not logged in yet.'}</span>
      <wa-button ?disabled=${!d.keys} variant=${d.login_stored ? 'neutral' : 'brand'}
        appearance=${d.login_stored ? 'outlined' : 'accent'} @click=${() => this.act('start')}>
        ${d.login_stored ? 'Check the login' : 'Log in'}</wa-button>
      ${d.login_stored && !this.leaving ? html`<wa-button appearance="plain" @click=${() => { this.leaving = true; }}
        title="delete the login on this PC; the API keys and the archive stay">Log out…</wa-button>` : nothing}
      ${outcome}</div>
      ${this.leaving ? html`<div class="row"><span>Log out on this PC? The login is deleted (Telegram lists this
        device until then); the API keys and the archive stay. Log in again here any time.</span>
        <wa-button variant="danger" @click=${async () => { if (await this.act('logout', { confirm: true })) this.leaving = false; }}>
          Log out</wa-button>
        <wa-button appearance="plain" @click=${() => { this.leaving = false; }}>Cancel</wa-button></div>` : nothing}`;
  }

  render() {
    const d = this.data;
    if (!d) return nothing;
    if (!d.open) return nothing;  // the store's own section asks to unlock it first
    return html`<section class="box">
      <h3>Telegram</h3>
      ${this.renderKeys(d)}
      ${this.renderLogin(d)}
      ${this.error ? html`<wa-callout variant="danger">${this.error}</wa-callout>` : nothing}
    </section>`;
  }
}

customElements.define('kept-telegram', KeptTelegram);
