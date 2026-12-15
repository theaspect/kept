// <kept-passphrase>: a passphrase like a password manager's (the user: "Abcd xyz bnbnb!"): three pronounceable words, one
// capitalised, spaces between, one symbol every phone keyboard has; made in this browser with crypto.getRandomValues
// (the server never picks it), editable by hand, with Regenerate and Copy. The parent reads `.value` and calls
// `.clear()` once it was sent, so it is gone from the page.
import { LitElement, html, css } from 'lit';
import 'webawesome/components/input/input.js';
import 'webawesome/components/button/button.js';

const CONSONANTS = 'bdfghjklmnprstvz', VOWELS = 'aeiou', CLOSING = ['', ...'nrstlmkd'], SYMBOLS = '!?.,-@#$%&*+=';

function pick(chars, n) {
  const out = new Uint32Array(n);
  crypto.getRandomValues(out);
  return [...out].map(v => chars[v % chars.length]);  // 32-bit draws: the modulo bias is under 1 in 300 million
}

// Each word: two or three consonant-vowel syllables, then a closing consonant or none (4 to 7 letters).
function word() {
  const syllables = 2 + +pick('01', 1)[0];
  const consonants = pick(CONSONANTS, syllables), vowels = pick(VOWELS, syllables);
  return consonants.map((c, i) => c + vowels[i]).join('') + pick(CLOSING, 1)[0];
}

// Per word: which length (1 bit), the syllables (on average 2.5 of 80 choices each), the closing (9 choices).
const WORD_BITS = 1 + 2.5 * Math.log2(16 * 5) + Math.log2(CLOSING.length);
export const BITS = Math.round(3 * WORD_BITS + Math.log2(3) + Math.log2(SYMBOLS.length));

export function passphrase() {
  const words = [word(), word(), word()];
  const which = +pick('012', 1)[0];
  words[which] = words[which][0].toUpperCase() + words[which].slice(1);
  return words.join(' ') + pick(SYMBOLS, 1)[0];
}

class KeptPassphrase extends LitElement {
  static properties = {
    heading: { type: String },
    value: { type: String },
    generated: { state: true },
    copied: { state: true },
  };

  static styles = css`
    :host { display: block; margin: 8px 0; }
    wa-input::part(input) { font-family: ui-monospace, Consolas, monospace; font-size: 15px; letter-spacing: .02em; }
    .tools { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 6px; }
    .note { color: var(--muted, var(--wa-color-text-quiet)); font-size: 13px; }
  `;

  constructor() {
    super();
    this.heading = 'Passphrase';
    this.value = '';
    this.generated = '';
    this.copied = '';
  }

  connectedCallback() {
    super.connectedCallback();
    if (!this.value) this.regenerate();
  }

  regenerate() {
    this.value = passphrase();
    this.generated = this.value;
  }

  clear() {
    this.value = '';
    this.generated = '';
  }

  note() {
    const length = [...this.value].length;
    if (this.value && this.value === this.generated) return `about ${BITS} bits, made in this browser`;
    if (length < 10) return `your own: ${length} characters (10 at least)`;
    return `your own: ${length} characters` + (length < 16 ? ' (longer is safer: 16 or more, or Regenerate)' : '');
  }

  async copy() {
    try {
      await navigator.clipboard.writeText(this.value);
      this.copied = 'Copied';
    } catch (err) {
      this.renderRoot.querySelector('wa-input')?.select();
      this.copied = 'Press Ctrl+C';
    }
    setTimeout(() => { this.copied = ''; }, 2000);
  }

  render() {
    return html`
      <wa-input label=${this.heading} .value=${this.value} autocomplete="new-password" spellcheck="false"
        @input=${e => { this.value = e.target.value; }}></wa-input>
      <div class="tools">
        <wa-button size="s" appearance="outlined" @click=${this.regenerate}>Regenerate</wa-button>
        <wa-button size="s" appearance="outlined" @click=${this.copy}>${this.copied || 'Copy'}</wa-button>
        <span class="note">${this.note()}</span>
      </div>`;
  }
}

customElements.define('kept-passphrase', KeptPassphrase);
