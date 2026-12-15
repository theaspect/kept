// <kept-progress>: what a running sync or step is doing, as a bar and one sentence (D052, D061). The server's view of a
// live state is {percent, text}: no percent (nothing to measure against) shows the sentence alone, no view hides it.
//   <kept-progress key="all" data-view='{"percent": 21, "text": "..."}'>   on the older pages: the first paint from the
//       server; then the page's status poll sends each new reading (the `kept-status` event) and the bar takes the
//       view of its key ("all", or a chat id)
//   <kept-progress .view=${view}>   inside a component (the Jobs page's runs)
import { LitElement, html, css, nothing } from 'lit';

class KeptProgress extends LitElement {
  static properties = { key: { type: String }, view: { attribute: false } };

  static styles = css`
    :host { display: block; width: 100%; }
    :host([hidden]) { display: none; }
    .bar { height: 6px; border-radius: 3px; overflow: hidden; margin: 6px 0 3px;
      background: color-mix(in srgb, var(--accent, var(--wa-color-brand-fill-loud)) 15%, transparent); }
    .bar > span { display: block; height: 100%; border-radius: 3px; transition: width .6s ease;
      background: var(--accent, var(--wa-color-brand-fill-loud)); }
    .text { font-size: 12.5px; color: var(--muted, var(--wa-color-text-quiet)); overflow-wrap: anywhere; }
  `;

  constructor() {
    super();
    this.key = '';
    this.view = null;
    this.onStatus = event => this.take(event.detail);
  }

  connectedCallback() {
    super.connectedCallback();
    if (this.view === null && this.dataset.view) {
      try { this.view = JSON.parse(this.dataset.view); } catch (err) { this.view = null; }
    }
    if (this.key) document.addEventListener('kept-status', this.onStatus);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    document.removeEventListener('kept-status', this.onStatus);
  }

  take(data) {
    const found = this.key === 'all' ? data.totals.progress
      : (data.chats.find(chat => String(chat.chat_id) === this.key) || {}).progress;
    this.view = found || null;
  }

  updated() {
    this.hidden = !this.view;
  }

  render() {
    const view = this.view;
    if (!view) return nothing;
    return html`
      ${view.percent === null || view.percent === undefined ? nothing
        : html`<div class="bar"><span style="width: ${view.percent.toFixed(1)}%"></span></div>`}
      <div class="text">${view.text}</div>`;
  }
}

customElements.define('kept-progress', KeptProgress);
