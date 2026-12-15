// <tg-secret-store>: the Secrets page (D063, 60-FRONTEND). It draws /api/vault/status (names, kinds and ways in, never a
// value) and posts each change to /api/vault/<action>; after a change it reads the status again, no page reload. A
// value or passphrase typed here is sent once and then cleared from the page.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@tg/base.js';
import '@tg/passphrase.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/input/input.js';
import 'webawesome/components/select/select.js';
import 'webawesome/components/option/option.js';
import 'webawesome/components/checkbox/checkbox.js';
import 'webawesome/components/textarea/textarea.js';
import 'webawesome/components/callout/callout.js';
import 'webawesome/components/badge/badge.js';

const b64 = buf => btoa(String.fromCharCode(...new Uint8Array(buf)));
const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));

// Passkeys (WebAuthn PRF, D070): the authenticator computes a secret for a salt; that secret opens the store.
async function prfOf(credential, salt) {
  const got = await navigator.credentials.get({ publicKey: {
    challenge: crypto.getRandomValues(new Uint8Array(32)), rpId: location.hostname, userVerification: 'required',
    allowCredentials: [{ type: 'public-key', id: unb64(credential) }],
    extensions: { prf: { eval: { first: unb64(salt) } } } } });
  const result = got.getClientExtensionResults().prf;
  if (!result?.results?.first) throw new Error('this browser or authenticator gave no PRF secret');
  return b64(result.results.first);
}

function passkeyProblem(viewer) {
  if (/^[0-9.]+$|^\[/.test(location.hostname)) {
    return `open the viewer as ${viewer} (passkeys need a site name, not an address)`;
  }
  if (!window.PublicKeyCredential) return 'this browser has no passkeys (WebAuthn)';
  return '';
}

class TgSecretStore extends LitElement {
  static properties = {
    status: { state: true },
    busy: { state: true },      // the action under way
    errors: { state: true },    // section -> message
    notes: { state: true },     // section -> message (not an error)
    createKind: { state: true },
    addKind: { state: true },
  };

  static styles = css`
    :host { display: block; max-width: 900px; }
    .box { background: var(--card, var(--wa-color-surface-raised)); border-radius: 12px; padding: 14px 16px;
      margin: 10px 0; display: flex; flex-direction: column; gap: 10px; }
    h3 { margin: 0; font-size: 15px; }
    .muted { color: var(--muted, var(--wa-color-text-quiet)); font-size: 13px; margin: 0; }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .state { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin: 12px 0; }
    h3.secrets { margin-top: 16px; }
    ul { margin: 0; padding-left: 18px; } li { margin: 4px 0; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    td, th { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line, var(--wa-color-surface-border)); }
    code { font-family: ui-monospace, Consolas, monospace; }
    wa-textarea::part(textarea) { font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
  `;

  constructor() {
    super();
    this.status = null;
    this.busy = '';
    this.errors = {};
    this.notes = {};
    this.createKind = '';
    this.addKind = 'passphrase';
  }

  connectedCallback() {
    super.connectedCallback();
    this.refresh();
  }

  async refresh() {
    this.status = await getJSON('/api/vault/status');
    if (!this.createKind && this.status && !this.status.error) this.createKind = this.status.hello ? 'hello' : 'passphrase';
  }

  field(id) {
    return this.renderRoot.querySelector('#' + id);
  }

  say(section, message, isError = true) {
    this.errors = { ...this.errors, [section]: isError ? message : '' };
    this.notes = { ...this.notes, [section]: isError ? '' : message };
  }

  /** One change: busy while it runs, its error under its own box, the status read again after it. */
  async act(section, action, body, clear = []) {
    this.busy = action;
    this.say(section, action === 'unlock' || action === 'import-login' || this.createKind === 'hello'
      ? 'Working… (Windows Hello may ask for your fingerprint, face or PIN)' : 'Working…', false);
    const answer = await post('/api/vault/' + action, body);
    clear.forEach(el => { if (el) { el.clear ? el.clear() : (el.value = ''); } });  // gone from the page
    this.busy = '';
    if (answer.error) return this.say(section, answer.error);
    this.say(section, '', false);
    await this.refresh();
  }

  error(section) {
    const message = this.errors[section], note = this.notes[section];
    if (message) return html`<wa-callout variant="danger">${message}</wa-callout>`;
    if (note) return html`<p class="muted">${note}</p>`;
    return nothing;
  }

  // ---- the parts of the page

  renderCreate() {
    const hello = this.createKind === 'hello';
    const create = () => {
      const pass = this.field('create-pass'), saved = this.field('create-saved');
      if (!saved.checked) return this.say('create', 'save the key somewhere safe first, and tick the box');
      this.act('create', 'create', { unlock: this.createKind, passphrase: pass.value, saved: 'on' }, [pass]);
    };
    return html`
      <section class="box">
        <h3>Create the secret store</h3>
        <wa-select label="Unlock with" .value=${this.createKind} @change=${e => { this.createKind = e.target.value; }}>
          ${this.status.hello ? html`<wa-option value="hello">Windows Hello (fingerprint, face or PIN)</wa-option>` : nothing}
          <wa-option value="passphrase">a passphrase (any system)</wa-option>
        </wa-select>
        <tg-passphrase id="create-pass" heading=${hello
          ? 'Recovery key: it opens the store if Windows Hello is ever lost (a new PC, a Hello reset)'
          : 'Passphrase'}></tg-passphrase>
        <wa-checkbox id="create-saved">I saved it somewhere safe (a password manager, or on paper): it cannot be shown
          again</wa-checkbox>
        <div class="row"><wa-button variant="brand" ?loading=${this.busy === 'create'} @click=${create}>Create</wa-button></div>
        ${this.error('create')}
      </section>`;
  }

  renderState() {
    const s = this.status;
    const how = s.unlock === 'hello' ? 'Windows Hello' : s.unlock === 'passphrase' ? 'a passphrase'
      : 'any of its ways in (below)';
    return html`
      <div class="state">
        ${s.open ? html`<wa-badge variant="success">open</wa-badge>` : html`<wa-badge variant="warning">locked</wa-badge>`}
        <span>${s.open ? 'It locks itself after 15 idle minutes.' : `It unlocks with ${how}.`}</span>
        ${s.open ? html`<wa-button size="s" appearance="outlined" ?loading=${this.busy === 'lock'}
          @click=${() => this.act('state', 'lock', {})}>Lock now</wa-button>` : nothing}
      </div>
      ${this.error('state')}`;
  }

  renderUnlock() {
    const kinds = new Set(this.status.unlockers.map(u => u.kind));
    const passkeys = this.status.unlockers.filter(u => u.kind === 'webauthn');
    const unlock = () => {
      const pass = this.field('unlock-pass');
      this.act('unlock', 'unlock', { passphrase: pass?.value || '' }, [pass]);
    };
    const hint = kinds.has('hello') && kinds.has('passphrase') ? 'Leave it empty to use Windows Hello (fingerprint, face or PIN).'
      : kinds.has('hello') ? 'Windows Hello asks for your fingerprint, face or PIN.' : '';
    return html`
      ${kinds.has('passphrase') || kinds.has('hello') ? html`
        <section class="box">
          <h3>Unlock</h3>
          ${kinds.has('passphrase') ? html`<wa-input id="unlock-pass" type="password" label="Passphrase" password-toggle
            autocomplete="current-password" @keydown=${e => { if (e.key === 'Enter') unlock(); }}></wa-input>` : nothing}
          ${hint ? html`<p class="muted">${hint}</p>` : nothing}
          <div class="row"><wa-button variant="brand" ?loading=${this.busy === 'unlock'} @click=${unlock}>Unlock</wa-button></div>
          ${this.error('unlock')}
        </section>` : nothing}
      ${passkeys.length ? html`
        <section class="box">
          <h3>Unlock with a passkey</h3>
          <p class="muted">The browser asks Windows Hello (fingerprint, face or PIN) or your phone. Works at
            <code>${this.status.viewer}</code>.</p>
          <div class="row">${passkeys.map(u => html`<wa-button @click=${() => this.unlockWithPasskey(u)}>${u.label}</wa-button>`)}</div>
          ${this.error('passkey-unlock')}
        </section>` : nothing}`;
  }

  async unlockWithPasskey(unlocker) {
    const problem = passkeyProblem(this.status.viewer);
    if (problem) return this.say('passkey-unlock', problem);
    this.say('passkey-unlock', 'Waiting for the passkey…', false);
    try {
      const prf = await prfOf(unlocker.credential_id, unlocker.salt);
      await this.act('passkey-unlock', 'unlock', { prf, unlocker: unlocker.id });
    } catch (err) {
      this.say('passkey-unlock', err.name === 'NotAllowedError' ? 'cancelled, or not allowed here' : String(err.message || err));
    }
  }

  renderWays() {
    const s = this.status;
    return html`
      <section class="box">
        <h3>Ways to open it</h3>
        <ul>${s.unlockers.map(u => html`<li>${u.label} <span class="muted">(${u.kind}, added ${(u.added || '').slice(0, 10)})</span>
          ${s.open && s.unlockers.length > 1 ? html`<wa-button size="s" appearance="plain" variant="danger"
            ?loading=${this.busy === 'remove-unlock:' + u.id}
            @click=${() => this.act('ways', 'remove-unlock', { id: u.id })}>Remove</wa-button>` : nothing}</li>`)}</ul>
        ${this.error('ways')}
      </section>`;
  }

  renderAddWay() {
    const add = () => {
      const pass = this.field('add-pass'), label = this.field('add-label');
      this.act('add-way', 'add-unlock', { unlock: this.addKind, passphrase: this.addKind === 'passphrase' ? pass?.value : '',
        label: label.value }, [pass, label]);
    };
    return html`
      <section class="box">
        <h3>Add a way to open it</h3>
        <wa-select label="Kind" .value=${this.addKind} @change=${e => { this.addKind = e.target.value; }}>
          ${this.status.hello ? html`<wa-option value="hello">Windows Hello on this PC</wa-option>` : nothing}
          <wa-option value="passphrase">a passphrase</wa-option>
        </wa-select>
        ${this.addKind === 'passphrase' ? html`<tg-passphrase id="add-pass"></tg-passphrase>` : nothing}
        <wa-input id="add-label" label="Label" placeholder="e.g. laptop fingerprint"></wa-input>
        <div class="row"><wa-button variant="brand" ?loading=${this.busy === 'add-unlock'} @click=${add}>Add</wa-button></div>
        ${this.error('add-way')}
      </section>`;
  }

  async checkBrowser() {
    const problem = passkeyProblem(this.status.viewer);
    if (problem) return this.say('passkey', problem);
    const platform = await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
    const caps = PublicKeyCredential.getClientCapabilities ? await PublicKeyCredential.getClientCapabilities() : {};
    const prf = caps['extension:prf'] === true ? 'yes' : caps['extension:prf'] === false ? 'no' : 'unknown (try adding one)';
    this.say('passkey', `Windows Hello / built-in authenticator: ${platform ? 'yes' : 'no'} · PRF: ${prf}`, false);
  }

  async addPasskey() {
    const problem = passkeyProblem(this.status.viewer);
    if (problem) return this.say('passkey', problem);
    this.say('passkey', 'Making a passkey: follow the browser…', false);
    try {
      const salt = crypto.getRandomValues(new Uint8Array(32));
      const made = await navigator.credentials.create({ publicKey: {
        rp: { name: 'tg-sync', id: location.hostname }, challenge: crypto.getRandomValues(new Uint8Array(32)),
        user: { id: crypto.getRandomValues(new Uint8Array(16)), name: 'tg-sync secret store', displayName: 'tg-sync' },
        pubKeyCredParams: [{ type: 'public-key', alg: -7 }, { type: 'public-key', alg: -257 }],
        authenticatorSelection: { userVerification: 'required', residentKey: 'preferred' },
        extensions: { prf: { eval: { first: salt } } } } });
      const created = made.getClientExtensionResults().prf || {};
      if (created.enabled === false) return this.say('passkey', 'this authenticator does not support PRF: it cannot open the store');
      const id = b64(made.rawId);
      const prf = created.results?.first ? b64(created.results.first) : await prfOf(id, b64(salt));
      const label = this.field('passkey-label');
      await this.act('passkey', 'add-passkey', { credential_id: id, rp_id: location.hostname, salt: b64(salt), prf,
        label: label.value || 'passkey' }, [label]);
    } catch (err) {
      this.say('passkey', err.name === 'NotAllowedError' ? 'cancelled, or not allowed here' : String(err.message || err));
    }
  }

  renderPasskey() {
    return html`
      <section class="box">
        <h3>Add a passkey (fingerprint, face or PIN in the browser)</h3>
        <p class="muted">The browser makes a passkey for tg-sync on this device (Windows Hello, or a phone) and asks it
          for a secret that opens the store. Needs a browser with the PRF extension, at
          <code>${this.status.viewer}</code>.</p>
        <wa-input id="passkey-label" label="Label" placeholder="e.g. laptop fingerprint"></wa-input>
        <div class="row">
          <wa-button appearance="outlined" @click=${this.checkBrowser}>Check this browser</wa-button>
          <wa-button variant="brand" ?loading=${this.busy === 'add-passkey'} @click=${this.addPasskey}>Add a passkey</wa-button>
        </div>
        ${this.error('passkey')}
      </section>`;
  }

  renderImport() {
    return html`
      <section class="box">
        <h3>Move the login vault in</h3>
        <p class="muted">Telegram's API keys, the database key and the proxy secret, sealed into this store (Windows
          Hello opens the login vault once). From then on a sync opens Telegram with this store; the login vault stays
          as it was until you remove it.</p>
        <div class="row"><wa-button ?loading=${this.busy === 'import-login'}
          @click=${() => this.act('import', 'import-login', {})}>Move them in</wa-button></div>
        ${this.error('import')}
      </section>`;
  }

  renderSecrets() {
    const s = this.status;
    if (!s.secrets.length) return html`<p class="muted">No secrets yet.</p>`;
    return html`
      <table>
        <tr><th>name</th><th>kind</th><th>account</th><th>saved</th><th>size</th><th></th></tr>
        ${s.secrets.map(x => html`<tr>
          <td><code>${x.name}</code></td><td>${s.kinds[x.kind] || x.kind}</td><td>${x.account}</td>
          <td>${(x.updated || '').slice(0, 16).replace('T', ' ')}</td><td>${x.size.toLocaleString('en')} bytes</td>
          <td><wa-button size="s" appearance="plain" variant="danger" ?disabled=${!s.open} title="remove it for good"
            @click=${() => this.act('secrets', 'remove', { name: x.name })}>Remove</wa-button></td></tr>`)}
      </table>
      ${this.error('secrets')}`;
  }

  renderAdd() {
    const save = () => {
      const name = this.field('put-name'), kind = this.field('put-kind'), account = this.field('put-account');
      const value = this.field('put-value');
      if (!name.value || !value.value) return this.say('put', 'a name and a value, both');
      this.act('put', 'put', { name: name.value, kind: kind.value, account: account.value, value: value.value },
        [value]);
    };
    return html`
      <section class="box">
        <h3>Add or replace a secret</h3>
        <wa-input id="put-name" label="Name" hint="e.g. proxy/home, google/me/cookies" required
          pattern="[a-z0-9][a-z0-9._@+/-]*"></wa-input>
        <wa-select id="put-kind" label="Kind" value="other">
          ${Object.entries(this.status.kinds).map(([key, label]) => html`<wa-option value=${key}>${label}</wa-option>`)}
        </wa-select>
        <wa-input id="put-account" label="Account (optional)"></wa-input>
        <wa-textarea id="put-value" label="Value (sealed at once, never shown again)" rows="4" required></wa-textarea>
        <div class="row"><wa-button variant="brand" ?loading=${this.busy === 'put'} @click=${save}>Save</wa-button></div>
        ${this.error('put')}
      </section>`;
  }

  render() {
    const s = this.status;
    if (!s) return html`<p class="muted">Reading the secret store…</p>`;
    if (s.error) return html`<wa-callout variant="danger">${s.error}</wa-callout>`;
    const intro = html`<p class="muted">Passwords, keys and cookies of the accounts tg-sync uses, sealed under one key
      that is never stored. Values are never shown again once saved.</p>`;
    if (!s.exists) return html`${intro}${this.renderCreate()}`;
    return html`
      ${intro}
      ${this.renderState()}
      ${s.open ? nothing : this.renderUnlock()}
      ${this.renderWays()}
      ${s.open ? this.renderAddWay() : nothing}
      ${s.open ? this.renderPasskey() : nothing}
      ${s.open && !s.holds_telegram ? this.renderImport() : nothing}
      <h3 class="secrets">Secrets</h3>
      ${this.renderSecrets()}
      ${s.open ? this.renderAdd() : nothing}`;
  }
}

customElements.define('tg-secret-store', TgSecretStore);
