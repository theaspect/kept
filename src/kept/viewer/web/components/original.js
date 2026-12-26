// <kept-original>: a picture's original (D224), under the picture on its card: a bigger copy taken in from a folder on
// this PC (the Compare page), opened by its mark. "has location" when the camera wrote where it was taken. Removing it
// asks in place first; its file then goes to the Recycle Bin.
import { LitElement, html, css, nothing } from 'lit';
import { post } from '@kept/base.js';

class KeptOriginal extends LitElement {
  static properties = {
    picture: { type: String },  // kept's copy's SHA-256
    info: { attribute: false },  // {url, width, height, location}
    asking: { state: true }, gone: { state: true }, error: { state: true },
  };

  static styles = css`
    :host { display: block; font-size: 12.5px; color: var(--muted); margin: -2px 0 6px; }
    a { color: inherit; }
    button { font: inherit; color: inherit; background: none; border: 0; padding: 0 0 0 8px; cursor: pointer;
      text-decoration: underline dotted; }
    .error { color: var(--danger, #b3261e); }
  `;

  async remove() {
    this.error = '';
    const answer = await post('/api/original/remove', { picture: this.picture });
    if (answer.error) { this.error = answer.error; return; }
    this.gone = true;
  }

  render() {
    const o = this.info;
    if (!o) return nothing;
    if (this.gone) return html`Original removed: its file is in the Recycle Bin.`;
    const mark = html`<a href=${o.url} target="_blank" title="The bigger copy taken in from a folder on this PC"
      >🖼 Original · ${o.width}×${o.height}${o.location ? ' · has location' : ''}</a>`;
    if (this.asking) {
      return html`${mark} · Remove the original? Its file goes to the Recycle Bin.
        <button @click=${() => this.remove()}>Remove</button><button @click=${() => { this.asking = false; }}
        >Keep</button>${this.error ? html` <span class="error">${this.error}</span>` : nothing}`;
    }
    return html`${mark}<button @click=${() => { this.asking = true; }} title="Forget this original">Remove…</button>`;
  }
}

customElements.define('kept-original', KeptOriginal);
