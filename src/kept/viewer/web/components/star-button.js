// <kept-star chat="id" [on]>: the chat's ★ (D130): on the main page in the user's order, or off it (under Hidden chats
// there, or only in All chats when not archived). A click switches it (POST /api/home/star): ★ goes to the bottom of the
// ★ list, ☆ to the top of the hidden one. It fires `kept-star` with {chat, on}; inside a link it neither follows the
// link nor lets the row's click through.
import { LitElement, html, css } from 'lit';
import { post } from '@kept/base.js';

class KeptStar extends LitElement {
  static properties = { chat: {}, on: { type: Boolean, reflect: true }, busy: { state: true }, error: { state: true } };

  static styles = css`
    :host { display: inline-flex; align-items: center; }
    button { font: inherit; font-size: 18px; line-height: 1; border: 0; background: none; cursor: pointer; padding: 2px 4px;
      color: var(--muted); }
    :host([on]) button { color: #e3a008; }
    button:hover { color: #e3a008; }
    button[disabled] { opacity: .5; cursor: progress; }
    .error { color: var(--danger); font-size: 12px; }
  `;

  async toggle(e) {
    e.preventDefault();
    e.stopPropagation();
    this.busy = true;
    const answer = await post('/api/home/star', { chat_id: Number(this.chat), on: !this.on });
    this.busy = false;
    if (answer.error) { this.error = answer.error; return; }
    this.error = '';
    this.on = !this.on;
    this.dispatchEvent(new CustomEvent('kept-star', { detail: { chat: Number(this.chat), on: this.on },
                                                      bubbles: true, composed: true }));
  }

  render() {
    const tip = this.on ? 'On the main page: click to take it off (it goes under Hidden chats)'
      : 'Show on the main page (at the end of the ★ list)';
    return html`<button type="button" title=${tip} aria-label=${tip} aria-pressed=${this.on ? 'true' : 'false'}
      ?disabled=${this.busy} @click=${this.toggle}>${this.on ? '★' : '☆'}</button>
      ${this.error ? html`<span class="error">${this.error}</span>` : ''}`;
  }
}

customElements.define('kept-star', KeptStar);
