// <kept-chat-settings chat="id">: a chat's own settings (D080), in the chat's header: a button opening a dialog with
// each setting (in all chats, incremental or full sync, files, text in pictures, transcripts, shared with AI). Read
// from /api/chat-settings?chat=, each change posted to /api/chat-settings and drawn from the answer. The controls are
// shared with <kept-chat-list> (the settings page's Chats card): chatControl() below. At the bottom, the chat in kept:
// Remove from kept (Q217: hidden, its jobs stopped), then for a removed one Delete its data (Q319, D266: a job, the
// archive copied first, its files no other chat holds to the Recycle Bin), each asked twice.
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

/** Keep one change; the chat's settings after it, or {error}. */
export async function saveChatSetting(chatId, name, value) {
  return post('/api/chat-settings', { chat_id: chatId, name, value });
}

export const controlStyles = css`
  .number { display: inline-flex; align-items: center; gap: 6px; }
  .number wa-input { width: 96px; } .number wa-input::part(input) { text-align: right; }
  .unit { color: var(--muted); font-size: 12.5px; }
  .error { color: var(--danger); font-size: 12.5px; }
`;

class KeptChatSettings extends LitElement {
  static properties = { chat: {}, data: { state: true }, error: { state: true }, plan: { state: true },
    asking: { state: true }, done: { state: true } };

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
    .in-kept { border-top: 1px solid var(--line); margin-top: 6px; padding-top: 10px; }
    button.danger { font: inherit; font-size: 13px; border: 1px solid var(--danger); color: var(--danger);
      background: var(--card); border-radius: 12px; padding: 3px 12px; cursor: pointer; }
    button.danger.really { background: var(--danger); color: white; }
    .done { color: var(--muted); font-size: 12.5px; margin-top: 6px; }
  `];

  constructor() {
    super();
    this.data = null;
    this.error = '';
    this.plan = null;
    this.asking = '';
    this.done = '';
  }

  async open() {
    const found = await getJSON(`/api/chat-settings?chat=${encodeURIComponent(this.chat)}`);
    this.error = found.error || '';
    if (!found.error) this.data = found;
    this.asking = '';
    this.done = '';
    await this.readPlan();
    this.renderRoot.querySelector('wa-dialog').open = true;
  }

  removed() {
    const chat = this.data && this.data.chats[0];
    return Boolean(chat && chat.values.kept === false);
  }

  async readPlan() {  // what deleting its data would delete, once it is removed from kept
    this.plan = this.removed() ? await getJSON(`/api/chats/delete-plan?chat=${encodeURIComponent(this.chat)}`) : null;
  }

  // each asked twice: the first click turns the button into "Really …?"
  async act(what) {
    if (this.asking !== what) { this.asking = what; return; }
    this.asking = '';
    const answer = await post(`/api/jobs/${what}`, { chat: Number(this.chat) });
    if (answer.error) { this.error = answer.error; return; }
    if (what === 'remove-chat') {
      const found = await getJSON(`/api/chat-settings?chat=${encodeURIComponent(this.chat)}`);
      if (!found.error) this.data = found;
      this.done = 'Removed from kept: hidden everywhere, nothing synced or worked on. Its data is still here.';
      await this.readPlan();
      return;
    }
    this.done = answer.run ? `Deleting its data: run ${answer.run}, on the Jobs page.`
      : `Deleting its data is queued (#${answer.queued}${answer.why ? `: ${answer.why}` : ''}).`;
  }

  inKept() {
    if (!this.data) return nothing;
    if (!this.removed()) {
      return html`<div class="in-kept"><div class="label">In kept</div>
        <div class="help">Remove from kept hides it everywhere and stops its jobs; nothing is deleted, and Keep in All
          chats brings it back.</div>
        <p><button type="button" class="danger ${this.asking === 'remove-chat' ? 'really' : ''}"
          @click=${() => this.act('remove-chat')}>${this.asking === 'remove-chat' ? 'Really remove?' : 'Remove from kept'}</button></p></div>`;
    }
    const p = this.plan && !this.plan.error ? this.plan : null;
    return html`<div class="in-kept"><div class="label">Removed from kept</div>
      <div class="help">Hidden everywhere, nothing synced. Delete its data deletes ${p ? p.said : 'its messages and files'}
        from kept: the archive is copied first, and its files go to the Recycle Bin. Files other chats hold stay.</div>
      ${p && (p.messages || p.files) ? html`<p><button type="button" class="danger ${this.asking === 'delete-chat' ? 'really' : ''}"
        @click=${() => this.act('delete-chat')}>${this.asking === 'delete-chat' ? 'Really delete its data?' : 'Delete its data'}</button></p>`
        : html`<div class="done">Nothing of it is left in kept.</div>`}</div>`;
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
        ${this.inKept()}
        ${this.done ? html`<div class="done">${this.done}</div>` : nothing}
        ${this.error ? html`<p class="error">${this.error}</p>` : nothing}
        <p class="note">Each change is kept at once and applies from the next sync. Every chat's settings are also in
          <a href="/settings#chats">Settings > Chats</a>.</p>
      </wa-dialog>`;
  }
}

customElements.define('kept-chat-settings', KeptChatSettings);
