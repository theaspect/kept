// <kept-uninstall>: Remove kept from this PC (D137), at the end of Settings: what goes (the program folder, the Start-menu
// and desktop shortcuts) and what stays (the data folder), a tick that says the user understands, then kept stops and
// a script it leaves behind deletes the program once kept has ended. Shown in the installed app only.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/callout/callout.js';

class KeptUninstall extends LitElement {
  static properties = { data: { state: true }, sure: { state: true }, busy: { state: true }, done: { state: true },
                        error: { state: true } };

  static styles = css`
    :host { display: block; }
    section { background: var(--card); border-radius: 12px; padding: 16px 18px; margin: 18px 0; }
    h2 { margin: 0 0 6px; font-size: 18px; }
    p { margin: 8px 0; }
    code { font-family: ui-monospace, Consolas, monospace; font-size: 13px; }
    label { display: flex; gap: 8px; align-items: center; margin: 10px 0; cursor: pointer; }
    .muted { color: var(--muted); font-size: 13px; }
  `;

  connectedCallback() {
    super.connectedCallback();
    getJSON('/api/uninstall').then(d => { this.data = d; }, () => {});
  }

  async remove() {
    this.busy = true;
    const answer = await post('/api/uninstall', { confirm: true });
    this.busy = false;
    if (answer.error) { this.error = answer.error; return; }
    this.done = answer.removing;
  }

  render() {
    const d = this.data;
    if (!d || d.possible) return nothing;  // the source tree, or not Windows: nothing to remove here
    if (this.done) {
      return html`<section><h2>Removing kept</h2><p>kept has stopped and its program folder is being deleted. Your
        archive stays in <code>${d.data}</code>: delete that folder too if you want it gone. Thank you for using
        kept.</p></section>`;
    }
    const links = [d.shortcuts.start_menu && 'the Start menu', d.shortcuts.desktop && 'the desktop',
                   d.shortcuts.startup && "Windows' Startup folder"].filter(Boolean);
    return html`<section id="remove"><h2>Remove kept from this PC</h2>
      <p>Deletes the program, <code>${d.program}</code>${links.length ? html`, and its shortcuts in ${links.join(' and ')}`
        : nothing}. kept stops first; a job running stops and saves its work.</p>
      <p><b>Your archive stays</b> in <code>${d.data}</code>: messages, files, the secret store and the Telegram login.
        A kept installed again later finds it there. To remove it too, delete that folder yourself afterwards.</p>
      <label><input type="checkbox" .checked=${Boolean(this.sure)} @change=${e => { this.sure = e.target.checked; }}>
        I understand: the program goes, the archive stays</label>
      <wa-button variant="danger" ?disabled=${!this.sure} ?loading=${this.busy} @click=${() => this.remove()}>
        Remove kept</wa-button>
      ${this.error ? html`<wa-callout variant="danger">${this.error}</wa-callout>` : nothing}</section>`;
  }
}

customElements.define('kept-uninstall', KeptUninstall);
