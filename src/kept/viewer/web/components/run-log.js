// <kept-run-log run=<id> data-view={text, running}>: a run's log page (2026-12-19, from an inline script in
// jobs_page.log_html): the last 200 lines; while the run goes on it follows them, asking /jobs/<id>/log.json every
// 3 s, and keeps the page at its end when the reader was there.
import { LitElement, html } from 'lit';

class KeptRunLog extends LitElement {
  static properties = { view: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {}; }
    if (this.view.running) this.timer = setTimeout(() => this.look(), 3000);
  }

  disconnectedCallback() {
    clearTimeout(this.timer);
    super.disconnectedCallback();
  }

  firstUpdated() { scrollTo(0, document.body.scrollHeight); }

  async look() {
    let wait = 5000;
    try {
      const found = await (await fetch(`/jobs/${this.getAttribute('run')}/log.json`)).json();
      const atEnd = innerHeight + scrollY >= document.body.scrollHeight - 40;
      this.view = found;
      await this.updateComplete;
      if (atEnd) scrollTo(0, document.body.scrollHeight);
      wait = found.running ? 3000 : 0;
    } catch (err) {
      // the viewer busy or gone: asked again a little later
    }
    if (wait) this.timer = setTimeout(() => this.look(), wait);
  }

  render() {
    const v = this.view || {};
    return html`<p class="muted">${this.getAttribute('started') || ''} · the last 200 lines · <span id="log-state"
      class=${v.running ? 'live-state' : ''}>${v.running ? '● running: follows the log' : 'ended'}</span></p><pre
      class="job-log">${v.text || '(empty)'}</pre>`;
  }
}

customElements.define('kept-run-log', KeptRunLog);
