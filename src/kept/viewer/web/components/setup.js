// <kept-setup>: the setup guide (D085). Nine steps in order, each saying what it is for in plain words: welcome,
// installing kept on this PC (a program folder, Start menu and desktop shortcuts, D128; kept started at sign-in, D209), where the archive lives, a lock for the Telegram login (the secret store's essentials), connecting Telegram (its API keys
// and the login), what to do with photos and videos (three levels: the settings and the models), the checks, and a
// first chat. It reads /api/setup (again every 3 s while a model downloads), reuses <kept-secret-store essentials>
// and <kept-telegram> (whose kept-vault and kept-telegram events tick the steps), and finishes with /api/setup/done.
import { LitElement, html, css, nothing } from 'lit';
import './chats-refresh.js';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/input/input.js';
import '@kept/secret-store.js';
import '@kept/telegram.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/switch/switch.js';
import 'webawesome/components/callout/callout.js';
import 'webawesome/components/badge/badge.js';
import 'webawesome/components/spinner/spinner.js';

const STEPS = [
  ['welcome', 'Welcome'],
  ['install', 'Install on this PC'],
  ['folder', 'Where your archive lives'],
  ['hello', 'Windows Hello'],
  ['lock', 'A lock for your login'],
  ['telegram', 'Connect Telegram'],
  ['chats', 'Your chat list'],
  ['features', 'Photos, videos and search'],
  ['check', 'Check everything'],
  ['start', 'Start archiving'],
];

const STEP_VIEWS = { install: 'installStep' };  // a step whose view is named apart from its action

const LEVELS = [
  ['light', 'Light', 'Just the archive. Text in pictures is read by Windows itself. Nothing to download.'],
  ['recommended', 'Recommended', 'Adds transcripts of videos and voice messages, search by meaning, and a model '
    + 'that reads the text in pictures and describes what they show. Much faster with a graphics card.'],
  ['best', 'Best', 'All of Recommended, with the bigger model for search by meaning: it finds what you meant more '
    + 'often. Best with a graphics card.'],
];

const WHISPER = new Set(['Whisper on the GPU', 'Whisper on the CPU', 'Whisper model']);
const MODEL_CHECKS = new Set([...WHISPER, 'Search by meaning']);  // left out when Light was chosen: no models wanted

// The checks of the settings page, in plain words
const CHECKS = {
  'Whisper on the GPU': 'Transcribing on the graphics card',
  'Whisper on the CPU': 'Transcribing on the processor',
  'Whisper model': 'The transcription model',
  'GPU': 'Graphics card',
  'Sound from videos': 'Reading the sound of videos',
  'Windows OCR': 'Reading text in pictures (Windows)',
  'Telegram connection': 'Reaching Telegram',
  'Search by meaning': 'Search by meaning',
};

const size = bytes => {
  for (const [unit, n] of [['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if (bytes >= n) return `${(bytes / n).toFixed(bytes >= 10 * n ? 0 : 1)} ${unit}`;
  }
  return `${bytes} bytes`;
};

class KeptSetup extends LitElement {
  static properties = {
    state: { state: true }, health: { state: true }, step: { state: true }, seen: { state: true },
    busy: { state: true }, error: { state: true }, started: { state: true }, restarting: { state: true },
    recreateOk: { state: true },
  };

  static styles = css`
    :host { display: block; }
    .layout { display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 28px; align-items: start; }
    ol.steps { list-style: none; margin: 0; padding: 0; position: sticky; top: calc(var(--header-height, 56px) + 16px); }
    ol.steps button { display: flex; align-items: center; gap: 10px; width: 100%; text-align: left; font: inherit;
      font-size: 14px; padding: 8px 10px; border: 0; border-radius: 8px; background: none; color: var(--text);
      cursor: pointer; }
    ol.steps button:hover { background: var(--card); }
    ol.steps button.current { background: var(--card); color: var(--accent); font-weight: 600;
      box-shadow: inset 3px 0 0 var(--accent); }
    .mark { width: 22px; height: 22px; border-radius: 50%; display: grid; place-items: center; font-size: 12px;
      flex: none; border: 1.5px solid var(--line); color: var(--muted); }
    .done .mark { background: var(--ok, #246c44); border-color: var(--ok, #246c44); color: #fff; }
    .card { background: var(--card); border-radius: 14px; padding: 22px 26px; }
    h1 { font-size: 26px; margin: 0 0 6px; } h2 { font-size: 21px; margin: 0 0 10px; }
    p, li { line-height: 1.55; font-size: 15px; } .muted { color: var(--muted); }
    .field { display: flex; gap: 8px; align-items: end; flex-wrap: wrap; margin: 10px 0; }
    .field wa-input { flex: 1 1 320px; }
    p.hint { margin-top: -4px; font-size: 13px; }
    label.check { display: flex; gap: 8px; align-items: center; margin: 6px 0; cursor: pointer; }
    ol.how { padding-left: 22px; } ol.how li { margin: 4px 0; }
    .foot { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; margin-top: 22px; }
    .foot .missing { color: var(--danger); font-size: 13.5px; max-width: 46ch; }
    .foot .skip { margin-left: auto; font-size: 13px; color: var(--muted); background: none; border: 0;
      cursor: pointer; text-decoration: underline; }
    .levels { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin: 14px 0; }
    .level { border: 1.5px solid var(--line); border-radius: 12px; padding: 14px; background: var(--bg);
      text-align: left; font: inherit; color: var(--text); cursor: pointer; display: flex; flex-direction: column;
      gap: 6px; }
    .level:hover { border-color: var(--accent); }
    .offer { border-top: 1px solid var(--line); margin-top: 18px; padding-top: 14px; }
    .offer p { margin: 6px 0 0; }
    .level.chosen { border-color: var(--accent); box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 30%, transparent); }
    .level b { font-size: 16px; } .level .size { font-size: 13px; color: var(--muted); margin-top: auto; }
    .tag { font-size: 11px; padding: 1px 7px; border-radius: 10px; background: var(--accent); color: var(--on-accent, #fff);
      align-self: flex-start; }
    ul.plain { list-style: none; padding: 0; margin: 10px 0; }
    ul.plain li { display: flex; gap: 10px; align-items: baseline; padding: 6px 0; border-bottom: 1px solid var(--line); }
    ul.plain li:last-child { border-bottom: 0; }
    .ok { color: var(--ok, #246c44); } .warn { color: var(--warn, #80590c); }
    .detail { color: var(--muted); font-size: 13px; }
    details.tech { font-size: 13px; color: var(--muted); } details.tech code { font-size: 12px; }
    code.path { font-size: 13px; background: var(--bg); padding: 2px 6px; border-radius: 6px; overflow-wrap: anywhere; }
    wa-callout { margin: 12px 0; }
    @media (max-width: 760px) { .layout { grid-template-columns: 1fr; } ol.steps { position: static; display: flex;
      flex-wrap: wrap; gap: 4px; } ol.steps button { width: auto; } ol.steps .name { display: none; }
      ol.steps button.current .name { display: inline; } .card { padding: 18px; } }
  `;

  constructor() {
    super();
    this.state = null;
    this.health = null;
    this.step = '';
    this.seen = new Set();
    this.busy = '';
    this.error = '';
    this.started = null;
    this.restarting = '';
    this.timer = 0;
    this.addEventListener('kept-vault', () => this.load());
    this.addEventListener('kept-telegram', e => {
      const was = this.state && this.state.telegram;
      if (!was || was.keys !== e.detail.keys || was.login_stored !== e.detail.login_stored) this.load();
    });
  }

  connectedCallback() {
    super.connectedCallback();
    this.load().then(() => { this.step = this.firstOpen(); });
    this.runChecks();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.timer);
  }

  async load() {
    clearTimeout(this.timer);
    const state = await getJSON('/api/setup');
    if (state.error) { this.error = state.error; return; }
    const arrived = this.state && !this.state.models_ready && state.models_ready;
    this.state = state;
    if (arrived && this.step === 'check') this.runChecks();  // the downloads finished: the ⚠ they caused go
    const level = state.levels[state.level];
    const fetching = [level, ...state.offers.filter(o => o.on)].some(o => o && o.models.some(m => m.state !== 'present'));
    if (fetching) this.timer = setTimeout(() => this.load(), 3000);
  }

  async runChecks() {
    this.health = null;
    const found = await getJSON('/api/settings/health');
    this.health = Array.isArray(found) ? found.filter(item => CHECKS[item.what]) : [];
  }

  /** The checks that matter for what was chosen: Light transcribes nothing, so Whisper's parts are not asked for. */
  relevant() {
    const light = this.state && this.state.level === 'light';
    return (this.health || []).filter(h => !(light && MODEL_CHECKS.has(h.what)));
  }

  /** Whether a step is done, from the state (welcome and the folder: once seen). */
  done(key) {
    const s = this.state;
    if (!s) return false;
    return {
      welcome: this.seen.has('welcome') || s.lock.exists || s.install.done,
      install: s.install.done || Boolean(s.install.possible),
      folder: this.seen.has('folder') || s.lock.exists,
      hello: Boolean(s.hello.choice) || s.lock.exists,
      lock: s.lock.exists,
      telegram: s.telegram.keys && s.telegram.login_stored,
      chats: s.chats > 0,
      features: Boolean(s.chosen),
      check: this.health !== null && this.health.length > 0 && !this.relevant().some(h => h.state === 'warn'),
      start: s.messages > 0,
    }[key];
  }

  /** What the current step still lacks, in a few words, or '' (done, or nothing to do there). Next still goes on:
   * the user may well come back later. */
  missing(key) {
    const s = this.state;
    if (!s || this.done(key)) return '';
    const downloading = s.chosen && s.level !== 'light' && !s.models_ready;
    return {
      install: 'kept is not installed yet: it runs from where you unzipped it',
      hello: s.hello.exists ? 'choose: use the key found, or recreate it' : 'not confirmed yet',
      lock: s.lock.exists ? 'the lock is closed: open it' : 'the lock is not set up yet',
      telegram: !s.telegram.keys ? "Telegram's API keys are not entered yet"
        : !['idle', 'ready', 'failed', 'cancelled'].includes(s.telegram.login_step || 'idle')
          ? 'the login waits for your answer above' : 'Telegram is not connected yet',
      chats: 'no chat list yet',
      features: !s.chosen ? 'nothing chosen yet: no downloads started' : '',
      check: this.health === null ? '' : downloading ? 'the downloads are not done yet'
        : 'some parts cannot run yet (⚠)',
    }[key] || '';
  }

  firstOpen() {
    const open = STEPS.find(([key]) => !this.done(key));
    return open ? open[0] : 'start';
  }

  go(key) {
    this.seen = new Set([...this.seen, this.step]);
    this.step = key;
    this.error = '';
    if (key === 'check') this.runChecks();
    this.renderRoot.querySelector('.card')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }

  next() {
    const i = STEPS.findIndex(([key]) => key === this.step);
    if (i < STEPS.length - 1) this.go(STEPS[i + 1][0]);
  }

  back() {
    const i = STEPS.findIndex(([key]) => key === this.step);
    if (i > 0) this.go(STEPS[i - 1][0]);
  }

  /** kept starts again (from its program folder, or to move its data): wait until it answers, then reload. */
  async waitForRestart(where) {
    this.restarting = where;
    await new Promise(done => setTimeout(done, 3000));  // the old one ends first
    for (let i = 0; i < 90; i++) {
      try {
        const response = await fetch('/api/setup', { cache: 'no-store' });
        if (response.ok) { location.reload(); return; }
      } catch (e) { /* not back yet */ }
      await new Promise(done => setTimeout(done, 1000));
    }
    this.restarting = '';
    this.error = 'kept did not start again by itself: start it from the Start menu (or its kept.exe).';
  }

  async browse(field, title) {
    const input = this.renderRoot.querySelector(field);
    const answer = await post('/api/setup/pick-folder', { start: input.value, title });
    if (answer.error) { this.error = answer.error; return; }
    if (answer.folder) input.value = answer.folder;
  }

  async install() {
    const folder = this.renderRoot.querySelector('#program').value;
    this.busy = 'install';
    const answer = await post('/api/setup/install', {
      folder, start_menu: this.renderRoot.querySelector('#start-menu').checked,
      desktop: this.renderRoot.querySelector('#desktop').checked,
      startup: this.renderRoot.querySelector('#startup').checked,
    });
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    this.error = '';
    if (answer.restart) { this.waitForRestart(`kept is starting again from ${folder}`); return; }
    this.state = answer.state;  // stays on the step, marked installed
  }

  async moveData() {
    const folder = this.renderRoot.querySelector('#data').value;
    this.busy = 'data';
    const answer = await post('/api/setup/data-folder', { folder });
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    this.error = '';
    this.waitForRestart(`kept is starting again with its archive in ${folder}`);
  }

  async chooseHello(choice) {
    this.busy = `hello-${choice}`;
    const answer = await post('/api/setup/hello', { choice });
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    this.error = '';
    this.state = answer.state;  // stays on the step: Next is no longer red
  }

  async choose(level) {
    this.busy = level;
    const answer = await post('/api/setup/level', { level });
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    this.error = '';
    for (const model of answer.download) {  // queued one after another: the models job holds the downloads
      const started = await post('/api/jobs/start', { job: 'models', values: { model } });
      if (started.error) { this.error = started.error; break; }
    }
    await this.load();
  }

  /** Turn on (or off) what a module offers beside the levels (D169): finding people. On queues its downloads. */
  async offer(name, on) {
    this.busy = `offer-${name}`;
    const answer = await post('/api/setup/offer', { name, on });
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    this.error = '';
    for (const model of answer.download) {
      const started = await post('/api/jobs/start', { job: 'models', values: { model } });
      if (started.error) { this.error = started.error; break; }
    }
    await this.load();
  }

  async archiveSaved() {
    this.busy = 'saved';
    const answer = await post('/api/jobs/start', { job: 'sync', values: { chats: [String(this.state.saved_chat)] } });
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    this.started = answer;
  }

  async finish() {
    this.busy = 'done';
    const answer = await post('/api/setup/done', {});
    this.busy = '';
    if (answer.error) { this.error = answer.error; return; }
    location.href = '/';
  }

  // ---- the steps

  welcome() {
    const s = this.state;
    return html`
      <h1>Welcome to kept</h1>
      ${!s.lock.exists && !s.messages ? html`<wa-callout variant="primary"><b>This is kept's first run on this
        PC.</b> Nothing is set up yet, so this guide walks you through it once, step by step. You can leave it and come
        back: it opens again from the settings page.</wa-callout>` : nothing}
      <p>kept keeps a copy of your Telegram on this computer: your chats and channels, every edit, messages deleted
        later, photos, videos and files, and what the links in them pointed to. You read and search it here, in your
        browser, even offline.</p>
      <p><b>It stays yours.</b> Everything is kept on this PC. kept only reads from Telegram: it never sends, changes or
        deletes anything there, and it reads slowly on purpose so Telegram doesn't mistake it for a robot.</p>
      <p>You'll need:</p>
      <ul>
        <li>your phone: Telegram sends a login code to the app;</li>
        <li>about ten minutes;</li>
        <li>some disk space: chats are small, photos and videos are not. ${size(s.folder.free)} is free where your
          archive will be.</li>
      </ul>`;
  }

  installStep() {
    const s = this.state;
    const i = s.install;
    if (i.possible) {
      return html`<h2>Install on this PC</h2><p class="muted">Nothing to install here: ${i.possible}.</p>`;
    }
    const there = i.there;
    return html`
      <h2>Install on this PC</h2>
      <p>kept runs from <code class="path">${i.here}</code> now. Installing gives it a program folder of its own and a
        shortcut to start it, then starts it again from there.${there ? '' : ' After that, the folder you unzipped can be deleted.'}</p>
      <div class="field">
        <wa-input id="program" label="Program folder" value=${i.default}></wa-input>
        <wa-button appearance="outlined" @click=${() => this.browse('#program', 'Where to install kept')}>Browse…</wa-button>
      </div>
      <p class="muted hint">Only the program: your archive has a folder of its own (the next step).</p>
      <label class="check"><input type="checkbox" id="start-menu" ?checked=${!i.done || i.shortcuts.start_menu}>
        A shortcut in the Start menu</label>
      <label class="check"><input type="checkbox" id="desktop" ?checked=${i.shortcuts.desktop}>
        A shortcut on the desktop</label>
      <label class="check"><input type="checkbox" id="startup" ?checked=${!i.done || i.shortcuts.startup}>
        Start kept when I sign in to Windows (in the tray, without opening the browser)</label>
      <p><wa-button variant="brand" ?loading=${this.busy === 'install'} @click=${() => this.install()}>
        ${i.done ? 'Install again' : 'Install'}</wa-button></p>
      ${i.done ? html`<p class="ok">✓ Installed${i.shortcuts.start_menu ? ': kept is in the Start menu' : ''}.</p>`
        : nothing}`;
  }

  hello() {
    const h = this.state.hello;
    const chosen = { use: 'You chose to use the key found.', recreate: 'The old key was deleted: the lock makes a new one.',
      create: 'kept makes its key at the next step.', passphrase: 'The lock uses a passphrase.' }[h.choice];
    if (!h.available) {
      return html`
        <h2>Windows Hello</h2>
        <p>Windows Hello (your fingerprint, face or PIN) is not set up on this PC${h.error ? html` (${h.error})` : ''}.
          kept locks your Telegram login with a <b>passphrase</b> instead: you type it each time you unlock.</p>
        <p class="muted">Rather use your fingerprint or a PIN? Set up Windows Hello in <a href="ms-settings:signinoptions">Windows Settings >
          Accounts > Sign-in options</a>, then start kept again.</p>
        ${chosen ? html`<p class="ok">✓ ${chosen}</p>` : html`<wa-button variant="brand"
          ?loading=${this.busy === 'hello-passphrase'} @click=${() => this.chooseHello('passphrase')}>Use a
          passphrase</wa-button>`}`;
    }
    if (!h.exists) {
      return html`
        <h2>Windows Hello</h2>
        <p>Windows Hello is set up on this PC. kept makes a key of its own in it at the next step: Windows asks for
          your fingerprint, face or PIN, and from then on that is how you unlock kept.</p>
        ${chosen ? html`<p class="ok">✓ ${chosen}</p>` : html`<wa-button variant="brand"
          ?loading=${this.busy === 'hello-create'} @click=${() => this.chooseHello('create')}>Continue</wa-button>`}`;
    }
    return html`
      <h2>Windows Hello</h2>
      <p><b>We found a Windows Hello key for kept on this PC,</b> made by an earlier install. Do you want to use it, or
        recreate it?</p>
      <div class="levels">
        <button class="level ${h.choice === 'use' ? 'chosen' : ''}" ?disabled=${Boolean(this.busy)}
          @click=${() => this.chooseHello('use')}>
          <span class="tag">recommended</span><b>Use it</b>
          <span>Your fingerprint, face or PIN unlocks this kept too. An earlier kept's lock keeps working.</span>
        </button>
        <button class="level ${h.choice === 'recreate' ? 'chosen' : ''}"
          ?disabled=${Boolean(this.busy) || !this.recreateOk} @click=${() => this.chooseHello('recreate')}>
          <b>Recreate it</b>
          <span>A new key. An earlier kept's lock that used the old one then opens with its recovery key only.</span>
        </button>
      </div>
      <label class="check"><input type="checkbox" .checked=${Boolean(this.recreateOk)}
        @change=${e => { this.recreateOk = e.target.checked; }}>I have the recovery key of any earlier kept on this
        PC, or I don't need it (to recreate)</label>
      ${chosen ? html`<p class="ok">✓ ${chosen}</p>` : nothing}`;
  }

  folder() {
    const s = this.state;
    return html`
      <h2>Where your archive lives</h2>
      <p>Everything kept keeps is in one folder:</p>
      <p><code class="path">${s.folder.path}</code> · ${size(s.folder.free)} free</p>
      <p>Inside it, <b>backup</b> is the part to copy when you back up your computer: it can't be made again.
        <b>rebuildable</b> and <b>downloadable</b> kept makes or fetches again by itself.</p>
      ${s.folder.pending ? html`<wa-callout variant="warning">A move to ${s.folder.pending} is waiting: it happens when
        kept starts next.</wa-callout>` : nothing}
      ${s.lock.exists || s.messages ? html`<p class="muted">Another disk has more room? Change the folder on the
        <a href="/settings#data">settings page</a> (Data and models): the archive moves there when kept starts next.</p>`
        : html`<p>Another disk has more room? Choose the folder now, while the archive is still empty:</p>
        <div class="field">
          <wa-input id="data" label="The archive's folder" value=${s.install.data_shown}></wa-input>
          <wa-button appearance="outlined" @click=${() => this.browse('#data', "Where kept keeps your archive")}>Browse…
          </wa-button>
        </div>
        <p><wa-button ?loading=${this.busy === 'data'} @click=${() => this.moveData()}>Use this folder</wa-button>
          <span class="muted">kept starts again with it.</span></p>`}`;
  }

  lock() {
    const s = this.state;
    return html`
      <h2>A lock for your Telegram login</h2>
      <p>Logging in to Telegram leaves a login on this PC that works like a key to your account: anyone who copies
        it could read your chats. So kept keeps it, with the keys it needs, in a locked box, and only you can open
        it${s.lock.hello ? ': with Windows Hello (your fingerprint, face or PIN), or with a passphrase' :
        ' with a passphrase'}.</p>
      <p><b>Save the ${s.lock.hello ? 'recovery key' : 'passphrase'} somewhere safe</b> (a password manager, or on
        paper)${s.lock.hello ? ': if Windows Hello is reset, or you move to a new computer, it is the only way back in'
        : ': without it the box stays shut'}. kept never shows it again.</p>
      <kept-secret-store essentials></kept-secret-store>
      ${s.lock.exists && !s.lock.open ? html`<p class="muted">The box is locked: open it to go on. It locks itself again
        after 15 minutes without use.</p>` : nothing}`;
  }

  telegram() {
    const s = this.state;
    if (!s.lock.open) {
      return html`<h2>Connect Telegram</h2>
        <wa-callout variant="warning">First open the lock (the step before): your Telegram login goes inside it.
        </wa-callout>
        <wa-button @click=${() => this.go('lock')}>Go to the lock</wa-button>`;
    }
    return html`
      <h2>Connect Telegram</h2>
      ${s.telegram.keys ? nothing : html`
        <p>Telegram asks every program that reads chats to be registered by its user. It's free and takes two
          minutes:</p>
        <ol class="how">
          <li>Open <a href="https://my.telegram.org" target="_blank" rel="noopener noreferrer">my.telegram.org</a> and
            sign in with your phone number. The code comes in the Telegram app, not by SMS.</li>
          <li>Choose <b>API development tools</b>.</li>
          <li>Fill in any app title and short name, for example "My archive" and "myarchive". The other fields can
            stay empty.</li>
          <li>Copy <b>api_id</b> (a number, like 1234567) and <b>api_hash</b> (32 letters and digits, like
            0123456789abcdef0123456789abcdef) into the fields below, then press Save.</li>
        </ol>
        <p class="muted">They tell Telegram which program is asking. They are not your password, but keep them to
          yourself.</p>`}
      ${s.telegram.keys && !s.telegram.login_stored ? html`<p>Now log in, as on a new phone: your number, the code
        Telegram sends to your app, and your two-step password if you set one.</p>` : nothing}
      ${s.telegram.login_stored ? html`<p class="ok">✓ Connected. kept can read your chats.</p>` : nothing}
      <kept-telegram></kept-telegram>`;
  }

  chats() {
    const s = this.state;
    if (!s.telegram.login_stored) {
      return html`<h2>Your chat list</h2>
        <wa-callout variant="warning">Connect Telegram first (the step before): the list comes from your account.
        </wa-callout>
        <wa-button @click=${() => this.go('telegram')}>Go to Connect Telegram</wa-button>`;
    }
    return html`
      <h2>Your chat list</h2>
      <p>kept asks Telegram which chats you have: chats, groups, channels and your folders. Only the list, no
        messages yet. It takes a few seconds.</p>
      ${s.chats ? html`<p class="ok">✓ ${s.chats.toLocaleString('en-US')} chats in your list. You pick which to
        archive at the end of this guide, or later on <a href="/chats">All your chats</a>.</p>` : nothing}
      <kept-chats-refresh label=${s.chats ? 'Get it again' : 'Get my chat list'}
        @kept-chats-refreshed=${() => this.load()}></kept-chats-refresh>
      <p class="muted">New chats, groups and folders: refresh it on <a href="/chats">All your chats</a>.</p>`;
  }

  features() {
    const s = this.state;
    const gpu = (this.health || []).find(h => h.what === 'GPU');
    const suggested = gpu && gpu.state === 'ok' ? 'best' : 'recommended';
    const chosen = s.chosen ? s.levels[s.level] : null;  // the defaults match Best too: not a choice, nothing fetched
    return html`
      <h2>Photos, videos and search</h2>
      <p>kept can do more with what it keeps, here on this computer, with models it downloads once:</p>
      <ul>
        <li><b>Transcripts:</b> what is said in videos and voice messages, as text you can search.</li>
        <li><b>Search by meaning:</b> find "a video about a dog" even when nobody wrote those words.</li>
        <li><b>Text in pictures:</b> screenshots and memes become searchable.</li>
      </ul>
      ${gpu ? html`<p class="muted">${gpu.state === 'ok' ? `Graphics card: ${gpu.detail}.` :
        'No graphics card found: the models run on the processor, slower.'}</p>` : nothing}
      <div class="levels">${LEVELS.map(([key, title, what]) => html`
        <button class="level ${chosen && s.level === key ? 'chosen' : ''}" @click=${() => this.choose(key)}
          ?disabled=${Boolean(this.busy)} aria-pressed=${chosen && s.level === key ? 'true' : 'false'}>
          ${key === suggested ? html`<span class="tag">suggested for this PC</span>` : nothing}
          <b>${title}</b><span>${what}</span>
          <span class="size">${s.levels[key].bytes ? `${size(s.levels[key].bytes)} to download` :
            s.levels[key].models.length ? 'downloaded already' : 'nothing to download'}</span>
          ${this.busy === key ? html`<wa-spinner></wa-spinner>` : nothing}
        </button>`)}</div>
      ${chosen && chosen.models.length ? html`${this.downloads(chosen)}
        ${chosen.models.some(m => m.state !== 'present') ? html`<wa-callout variant="primary"><b>Wait until the
          downloads are done</b> before the last checks: until then the parts they bring show as missing. They go on
          in the background, so you can carry on with the guide meanwhile.</wa-callout>` : nothing}` : nothing}
      ${chosen ? nothing : html`<p><b>Choose one</b> to set it up: its downloads start when you click.</p>`}
      ${s.offers.map(o => html`<div class="offer">
        <wa-switch ?checked=${o.on} ?disabled=${Boolean(this.busy)} @change=${e => this.offer(o.name, e.target.checked)}>
          <b>${o.title}</b></wa-switch>
        <p class="muted">${o.what} Off unless you turn it on${o.models.length ? `; ${size(o.models.reduce((n, m) =>
          n + m.bytes, 0))} to download` : ''}.</p>
        ${o.on && o.models.length ? this.downloads(o) : nothing}</div>`)}
      <p class="muted">Every part can be changed later on the settings page.</p>`;
  }

  /** The chosen models, each with its download's progress: read again every 3 s while one is missing. */
  downloads(level) {
    return html`<ul class="plain">${level.models.map(m => html`<li>
      <span class=${m.state === 'present' ? 'ok' : 'warn'}>${m.state === 'present' ? '✓' : '⬇'}</span>
      <span>${m.what}<br><span class="detail">${m.title} · ${m.state === 'present' ? `${size(m.bytes)}, downloaded` :
        m.have ? `${size(m.have)} of ${size(m.bytes)} (${Math.floor(100 * m.have / m.bytes)}%)`
        : `${size(m.bytes)}, waiting its turn`}</span></span></li>`)}</ul>`;
  }

  check() {
    const s = this.state;
    const level = s.chosen && s.level !== 'light' ? s.levels[s.level] : null;
    return html`
      <h2>Check everything</h2>
      <p>kept checks that each part works on this PC.</p>
      ${level && !s.models_ready ? html`<h3>Downloads</h3>${this.downloads(level)}` : nothing}
      ${this.health === null ? html`<p><wa-spinner></wa-spinner> Checking…</p>` : html`
        <ul class="plain">${this.relevant().map(h => html`<li>
          <span class=${h.state === 'ok' ? 'ok' : h.state === 'warn' ? 'warn' : 'muted'}>${h.state === 'ok' ? '✓' :
            h.state === 'warn' ? '⚠' : '–'}</span>
          <span>${CHECKS[h.what]}<br><span class="detail">${h.detail}</span>
            ${h.commands ? html`<details class="tech"><summary>For whoever helps you set it up</summary>
              ${h.where ? html`In ${h.where}: ` : nothing}${h.commands.map(c => html`<br><code>${c}</code>`)}
              </details>` : nothing}</span></li>`)}</ul>
        ${this.relevant().some(h => h.state === 'warn') ? html`<p class="muted">⚠ marks a part that cannot run yet. The
          rest works without it; what it would add is simply left out.</p>` : html`<p class="ok">✓ All good.</p>`}`}
      ${this.modelsNote()}
      <wa-button appearance="outlined" @click=${() => this.runChecks()}>Check again</wa-button>`;
  }

  /** Why a model is missing on the checks step, with the way to fetch it: not chosen yet, or still downloading. */
  modelsNote() {
    const s = this.state;
    const level = s.levels[s.level];
    if (s.level === 'light' || !level || s.models_ready) return nothing;
    if (!s.chosen) {
      return html`<wa-callout variant="warning">The models are not downloaded: choose what kept does with photos and
        videos first. <wa-button size="small" @click=${() => this.go('features')}>Choose</wa-button></wa-callout>`;
    }
    const left = level.models.filter(m => m.state !== 'present');
    return html`<wa-callout variant="primary"><b>Wait until the downloads are done:</b> ${left.map(m => m.title)
      .join(', ')} ${left.length === 1 ? 'is' : 'are'} still downloading, so ${left.length === 1 ? 'it shows' :
      'they show'} as missing (⚠). The checks run again by themselves when the downloads finish
      (<a href="#" @click=${e => { e.preventDefault(); this.go('features'); }}>see the downloads</a>).</wa-callout>`;
  }

  start() {
    const s = this.state;
    return html`
      <h2>Start archiving</h2>
      ${!s.telegram.login_stored ? html`<wa-callout variant="warning">Connect Telegram first (the step of that name).</wa-callout>`
        : !s.chats ? html`<wa-callout variant="warning">Get your chat list first (Your chat list): the chats to archive
          come from it.</wa-callout><wa-button @click=${() => this.go('chats')}>Go to the chat list</wa-button>`
        : html`
        <p>Choose which chats to keep. A good first try is <b>Saved Messages</b>: it's usually small, and you'll see
          how an archived chat looks.</p>
        ${this.started ? html`<p class="ok">✓ Started: <a href="/jobs">follow it on the Jobs page ›</a></p>`
          : s.saved_chat ? html`<wa-button variant="brand" ?loading=${this.busy === 'saved'}
            @click=${() => this.archiveSaved()}>Archive Saved Messages now</wa-button>` : nothing}
        <p>Then pick more on <a href="/chats">All your chats</a>: press <b>Keep</b> next to each one. A big chat
          can take hours the first time; later syncs only fetch what's new.</p>`}
      <p class="muted">You can come back to this guide from the settings page.</p>`;
  }

  render() {
    const s = this.state;
    if (!s) return this.error ? html`<wa-callout variant="danger">${this.error}</wa-callout>` : html`<p class="muted">Loading…</p>`;
    const i = STEPS.findIndex(([key]) => key === this.step);
    const last = i === STEPS.length - 1;
    return html`<div class="layout">
      <ol class="steps" aria-label="setup steps">${STEPS.map(([key, name], n) => html`<li>
        <button class="${key === this.step ? 'current' : ''} ${this.done(key) ? 'done' : ''}"
          aria-current=${key === this.step ? 'step' : 'false'} @click=${() => this.go(key)}>
          <span class="mark">${this.done(key) ? '✓' : n + 1}</span><span class="name">${name}</span></button></li>`)}
      </ol>
      <div class="card">
        ${this.restarting ? html`<p><wa-spinner></wa-spinner> ${this.restarting}: this page reloads by itself.</p>`
          : this[STEP_VIEWS[this.step] || this.step || 'welcome']()}
        ${this.error ? html`<wa-callout variant="danger">${this.error}</wa-callout>` : nothing}
        <div class="foot">
          ${i > 0 ? html`<wa-button appearance="plain" @click=${() => this.back()}>‹ Back</wa-button>` : nothing}
          ${last ? html`<wa-button variant="brand" ?loading=${this.busy === 'done'} @click=${() => this.finish()}>
            Finish</wa-button>` : html`<wa-button variant=${this.missing(this.step) ? 'danger' : 'brand'}
            @click=${() => this.next()}>Next ›</wa-button>`}
          ${!last && this.missing(this.step) ? html`<span class="missing">⚠ Not done here: ${this.missing(this.step)}.
            You can still go on and come back.</span>` : nothing}
          ${last || s.done ? nothing : html`<button class="skip" @click=${() => this.finish()}
            title="hide this guide; it stays on the settings page">Skip the guide</button>`}
        </div>
      </div>
    </div>`;
  }
}

customElements.define('kept-setup', KeptSetup);
