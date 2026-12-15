// <kept-chat-settings chat="id">: a chat's own settings (D080), in the chat's header: a button opening a dialog with
// each setting (in all chats, incremental or full sync, files, text in pictures, transcripts, shared with AI). Read
// from /api/chat-settings?chat=, each change posted to /api/chat-settings and drawn from the answer. The controls are
// shared with <kept-chat-list> (the settings page's Chats card): chatControl() below.
import { LitElement, html, css, nothing } from 'lit';
import { live } from 'lit/directives/live.js';
import { getJSON, post } from '@kept/base.js';
import 'webawesome/components/dialog/dialog.js';
import 'webawesome/components/switch/switch.js';
import 'webawesome/components/select/select.js';
import 'webawesome/components/option/option.js';
import 'webawesome/components/input/input.js';

/** One chat setting's control; `set(value)` keeps a change. The size cap shows only with "up to a size". */
export function chatControl(spec, values, set) {
  const value = values[spec.name];
  if (spec.name === 'files_max_mb' && values.files !== 'small') return nothing;
  if (spec.kind === 'bool') {
    return html`<wa-switch size="s" .checked=${live(value)} title=${spec.help}
      @change=${e => set(e.target.checked)}></wa-switch>`;
  }
  if (spec.kind === 'choice') {
    return html`<wa-select size="s" .value=${live(value)} title=${spec.help} @change=${e => set(e.target.value)}>
      ${spec.choices.map(([key, label]) => html`<wa-option value=${key}>${label}</wa-option>`)}</wa-select>`;
  }
  return html`<span class="number"><wa-input size="s" type="number" min=${spec.min} max=${spec.max}
    .value=${live(String(value))} title=${spec.help}
    @change=${e => set(Math.round(parseFloat(e.target.value)))}></wa-input><span class="unit">${spec.unit}</span></span>`;
}

/** Keep one change; the chat's settings after it, or {error}. The header's AI switch follows a change of "mcp". */
export async function saveChatSetting(chatId, name, value) {
  const answer = await post('/api/chat-settings', { chat_id: chatId, name, value });
  if (!answer.error && name === 'mcp') {
    const button = document.querySelector(`.share-switch[data-chat="${chatId}"]`);
    if (button) {
      button.dataset.on = value ? '1' : '0';
      button.classList.toggle('on', value);
      button.textContent = `🤖 ${value ? 'shared with AI' : 'not shared with AI'}`;
    }
  }
  return answer;
}

export const controlStyles = css`
  .number { display: inline-flex; align-items: center; gap: 6px; }
  .number wa-input { width: 96px; } .number wa-input::part(input) { text-align: right; }
  .unit { color: var(--muted); font-size: 12.5px; }
  .error { color: var(--danger); font-size: 12.5px; }
`;

class KeptChatSettings extends LitElement {
  static properties = { chat: {}, data: { state: true }, error: { state: true } };

  static styles = [controlStyles, css`
    :host { display: inline-block; font-size: 14px; font-weight: 400; }
    button.open { font: inherit; font-size: 12px; border: 1px solid var(--line); border-radius: 12px;
      background: var(--card); color: var(--muted); padding: 2px 10px; cursor: pointer; white-space: nowrap; }
    button.open:hover { border-color: var(--accent); color: var(--text); }
    .row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 16px; padding: 10px 0;
      border-top: 1px solid var(--line); align-items: center; }
    .row:first-of-type { border-top: 0; }
    .label { font-weight: 600; } .help { color: var(--muted); font-size: 12.5px; margin-top: 2px; }
    .note { color: var(--muted); font-size: 12.5px; margin: 10px 0 0; }
  `];

  constructor() {
    super();
    this.data = null;
    this.error = '';
  }

  async open() {
    const found = await getJSON(`/api/chat-settings?chat=${encodeURIComponent(this.chat)}`);
    this.error = found.error || '';
    if (!found.error) this.data = found;
    this.renderRoot.querySelector('wa-dialog').open = true;
  }

  async set(name, value) {
    const answer = await saveChatSetting(Number(this.chat), name, value);
    this.error = answer.error || '';
    if (!answer.error) this.data = { ...this.data, chats: [{ ...this.data.chats[0], values: answer.values }] };
  }

  render() {
    const chat = this.data && this.data.chats[0];
    return html`<button type="button" class="open" title="this chat's own settings: sync, files, text in pictures, transcripts"
        @click=${() => this.open()}>⚙ Chat settings</button>
      <wa-dialog label=${chat ? `Settings of ${chat.title}` : 'Chat settings'}>
        ${chat ? this.data.declared.map(spec => {
          const control = chatControl(spec, chat.values, v => this.set(spec.name, v));
          return control === nothing ? nothing : html`<div class="row" data-name=${spec.name}>
            <div><div class="label">${spec.label}</div><div class="help">${spec.help}</div></div>${control}</div>`;
        }) : nothing}
        ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
        <p class="note">Each change is kept at once and applies from the next sync. Every chat's settings are also in
          Settings, Chats.</p>
      </wa-dialog>`;
  }
}

customElements.define('kept-chat-settings', KeptChatSettings);
