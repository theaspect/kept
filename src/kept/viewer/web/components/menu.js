// <kept-menu data-view={links, levels, level}>: the top bar's right end on every page (2026-12-19, from chat.js and
// viewer.page): the 🔒 Unlock button while the secret store is locked (D142), and the ☰ menu: the pages (each icon
// in a box of one width, so the names start in one column), unlocking or locking the store, and the background
// work's three levels (D132, as the tray sets them), then kept on GitHub (a new tab). Every 10 s it looks at the
// store, the level and whether a job runs (/api/glance), and the tab's icon follows them (D172): in view or not, as
// the tab is what shows when the page is not;
// unlocking is Windows Hello in place, or the Secrets page when the store has no Hello unlock (or Hello was
// cancelled). The menu closes on a click elsewhere and on Escape.
import { LitElement, html, nothing } from 'lit';
import { post } from '@kept/base.js';

const PLACES = [  // what the ☰ menu opens on this PC, as the tray does (D189)
  ['app', '📁', 'Open the app folder', 'where kept is installed: its program and its own Python'],
  ['data', '🗄', 'Open the data folder', 'a folder for each level of what losing it costs: crucial, media, costly, ...'],
  ['log', '📜', 'Open the log', "kept's log, in this PC's viewer for text files"],
];
const LOCKED_TIP = "The secret store is locked: Telegram's syncs and downloads wait. Click to unlock it";

class KeptMenu extends LitElement {
  static properties = { view: { state: true }, store: { state: true }, busy: { state: true }, said: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {}; }
    this.store = {exists: false, open: false, hello: false};
    this.onClick = e => { const menu = this.querySelector('details.menu'); if (menu && !menu.contains(e.target)) menu.open = false; };
    this.onKey = e => { if (e.key === 'Escape') { const menu = this.querySelector('details.menu'); if (menu) menu.open = false; } };
    this.onShown = () => this.look();
    document.addEventListener('click', this.onClick);
    document.addEventListener('keydown', this.onKey);
    document.addEventListener('visibilitychange', this.onShown);
    this.timer = setInterval(this.onShown, 10000);
    // the search box focused: the search's model loads while the words are typed (D177), once a page
    const box = document.querySelector('header form input[name="q"]');
    if (box) box.addEventListener('focus', () => post('/api/search/warm', {}), {once: true});
    this.look();
  }

  disconnectedCallback() {
    document.removeEventListener('click', this.onClick);
    document.removeEventListener('keydown', this.onKey);
    document.removeEventListener('visibilitychange', this.onShown);
    clearInterval(this.timer);
    super.disconnectedCallback();
  }

  async look() {
    try {
      const response = await fetch('/api/glance', {headers: {Accept: 'application/json'}});
      const glance = await response.json();
      this.store = {...this.store, ...glance.store};
      if (glance.level && glance.level !== this.view.level) this.view = {...this.view, level: glance.level};  // the tray's
      const icon = document.querySelector('link[rel="icon"]');
      if (icon && icon.getAttribute('href') !== glance.icon) { icon.setAttribute('href', glance.icon); icon.title = glance.words; }
    } catch (err) { /* serve gone: left as it was */ }
  }

  async unlock() {
    if (!this.store.hello) { location.href = '/secrets'; return; }
    this.busy = 'unlock';
    const answer = await post('/api/vault/unlock', {});
    this.busy = null;
    if (answer.error) { location.href = '/secrets'; return; }  // cancelled or refused: the page says why
    this.look();
  }

  async lock() {
    this.busy = 'lock';
    await post('/api/vault/lock', {});
    this.busy = null;
    this.look();
  }

  async openPlace(what) {  // opens on this PC (Explorer, Notepad); a failure says itself in the item for a moment
    const answer = await post('/api/open', {what});
    if (!answer.error) return;
    this.said = {place: what, text: 'could not open it: see the log'};
    setTimeout(() => { this.said = null; }, 4000);
  }

  async setLevel(level) {
    const answer = await post('/api/background-level', {level});
    if (answer.error) { this.said = {level, text: 'kept did not answer: try again'}; return; }
    this.said = null;
    this.view = {...this.view, level};
    this.look();  // the tab's icon at once
  }

  render() {
    const v = this.view || {}, s = this.store;
    const locked = s.exists && !s.open;
    const unlockButton = locked ? html`<button type="button" class="lock-mark" title=${LOCKED_TIP}
      ?disabled=${this.busy === 'unlock'} @click=${() => this.unlock()}>${
      this.busy === 'unlock' ? '🔒 Waiting for Windows Hello…' : '🔒 Unlock'}</button>` : nothing;
    const lockRow = s.exists ? html`<button type="button" class="menu-lock" ?disabled=${Boolean(this.busy)}
      title=${s.open ? "forget the key now: Telegram's syncs and downloads wait until it is unlocked again"
                     : "Telegram's syncs and downloads wait for it: unlock it with Windows Hello"}
      @click=${() => s.open ? this.lock() : this.unlock()}><span class="menu-icon" aria-hidden="true">${s.open ? '🔓' : '🔒'}</span><span
      class="menu-name">${this.busy === 'lock' ? 'Locking…' : this.busy === 'unlock' ? 'Waiting for Windows Hello…'
        : s.open ? 'Lock the secret store' : 'Unlock the secret store'}</span></button>` : nothing;
    const levels = (v.levels || []).length ? html`<div class="menu-levels" role="group" aria-label="Background work"><div
      class="menu-title">Background work</div>${v.levels.map(l => {
        const on = l.level === v.level;
        return html`<button type="button" class="level-choice ${on ? 'on' : ''}" data-level=${l.level}
          title=${this.said && this.said.level === l.level ? this.said.text : l.tip} aria-pressed=${on ? 'true' : 'false'}
          @click=${() => this.setLevel(l.level)}><span class="menu-icon" aria-hidden="true">${on ? '●' : '○'}</span><span
          class="menu-name">${l.label}</span></button>`;
      })}</div>` : nothing;
    // this PC's places, as the tray opens them (D189): the page names one, kept opens it here
    const places = html`<div class="menu-places" role="group" aria-label="This PC"><div class="menu-title">This PC</div>${
      PLACES.map(([what, icon, name, tip]) => html`<button type="button" class="menu-open" title=${tip}
        @click=${() => this.openPlace(what)}><span class="menu-icon" aria-hidden="true">${icon}</span><span
        class="menu-name">${this.said && this.said.place === what ? this.said.text : name}</span></button>`)}</div>`;
    const source = v.source ? html`<div class="menu-source"><a class="settings-link" href=${v.source.href}
      title=${v.source.tip} target="_blank" rel="noopener noreferrer"><span class="menu-icon"
      aria-hidden="true">${v.source.icon}</span><span class="menu-name">${v.source.name}</span></a></div>` : nothing;
    return html`${unlockButton}<details class="menu"><summary title="Settings, jobs and more" aria-label="Menu">☰</summary><nav>${
      (v.links || []).map(l => html`<a class="settings-link" href=${l.href} title=${l.tip}><span class="menu-icon"
        aria-hidden="true">${l.icon}</span><span class="menu-name">${l.name}</span></a>`)}${lockRow}${levels}${places}${
      source}</nav></details>`;
  }
}

customElements.define('kept-menu', KeptMenu);
