// <kept-startup>: Start kept when you sign in to Windows (D209), near the end of Settings, as `kept setup startup`: a
// switch for the shortcut in Windows' Startup folder, which starts kept in the tray without a browser tab. Shown in the
// installed app only.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/switch/switch.js';
import 'webawesome/components/callout/callout.js';

class KeptStartup extends LitElement {
  static properties = { data: { state: true }, busy: { state: true }, error: { state: true } };

  static styles = css`
    :host { display: block; }
    section { background: var(--card); border-radius: 12px; padding: 16px 18px; margin: 18px 0; }
    h2 { margin: 0 0 6px; font-size: 18px; }
    p { margin: 8px 0; }
    code { font-family: ui-monospace, Consolas, monospace; font-size: 13px; white-space: nowrap; }
  `;

  connectedCallback() {
    super.connectedCallback();
    getJSON('/api/startup').then(d => { this.data = d; }, () => {});
  }

  async change(on) {
    this.busy = true;
    this.error = '';
    const answer = await post('/api/startup', { on });
    this.busy = false;
    if (answer.error) { this.error = answer.error; return; }
    this.data = answer;
  }

  render() {
    const d = this.data;
    if (!d || d.possible) return nothing;  // the source tree, or not Windows: nothing to start
    return html`<section id="startup"><h2>Start with Windows</h2>
      <wa-switch .checked=${d.on} ?disabled=${this.busy} @change=${e => this.change(e.target.checked)}>
        Start kept when I sign in to Windows</wa-switch>
      <p>kept starts in the tray, without opening the browser, and the background run goes on from there (also
        the tray icon's menu, or <code>kept setup startup --on</code> or <code>--off</code>).</p>
      ${this.error ? html`<wa-callout variant="danger">${this.error}</wa-callout>` : nothing}</section>`;
  }
}

customElements.define('kept-startup', KeptStartup);
