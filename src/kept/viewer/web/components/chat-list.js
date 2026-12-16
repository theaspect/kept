// <kept-chat-list>: every archived chat with its own settings (D080), on the settings page: the same controls as the
// chat's header (<kept-chat-settings>), one row per chat, most messages first, with a filter by title.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON } from '@kept/base.js';
import { chatControl, saveChatSetting, controlStyles } from '@kept/chat-settings.js';
import 'webawesome/components/input/input.js';

// the table's columns, with short headers (each header's tip has the full label and its help)
const COLUMNS = { in_all: 'In all', sync_mode: 'Sync', files: 'Files', ocr: 'Text in pictures', transcripts: 'Transcripts',
                  mcp: 'AI' };

class KeptChatList extends LitElement {
  static properties = { data: { state: true }, filter: { state: true }, errors: { state: true } };

  static styles = [controlStyles, css`
    :host { display: block; scroll-margin-top: calc(var(--header-height, 56px) + 16px); }
    .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 6px 22px 14px;
      margin-bottom: 18px; box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 6px 18px rgba(0,0,0,.04); }
    .head { display: flex; gap: 14px; align-items: flex-start; padding: 14px 0 10px; }
    .icon { font-size: 24px; line-height: 1; width: 42px; height: 42px; display: grid; place-items: center;
      border-radius: 12px; background: color-mix(in srgb, var(--accent) 12%, var(--card)); flex: none; }
    h2 { margin: 2px 0 2px; font-size: 18px; }
    p { margin: 0; color: var(--muted); font-size: 13.5px; }
    .filter { margin: 4px 0 10px; max-width: 320px; }
    .scroll { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: middle; }
    th { color: var(--muted); font-weight: 600; white-space: nowrap; }
    td.title { min-width: 160px; } td.title a { color: var(--text); text-decoration: none; font-weight: 600; }
    td.title a:hover { color: var(--accent); } .count { color: var(--muted); font-size: 12px; }
    .files { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
    wa-select { min-width: 150px; }
    th.switch, td.switch { text-align: center; width: 1%; }
  `];

  constructor() {
    super();
    this.data = null;
    this.filter = '';
    this.errors = {};
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
  }

  async load() {
    const found = await getJSON('/api/chat-settings');
    if (found.error) { this.errors = { '': found.error }; return; }
    this.data = found;
  }

  async set(chat, name, value) {
    const answer = await saveChatSetting(chat.chat_id, name, value);
    this.errors = { ...this.errors, [chat.chat_id]: answer.error || '' };
    if (!answer.error) chat.values = answer.values;
    this.requestUpdate();
  }

  render() {
    const head = html`<div class="head"><span class="icon">💬</span><div><h2>Chats</h2>
      <p>Each archived chat's own settings: in "all chats", incremental or full sync, which files, text in pictures,
        transcripts, shared with AI assistants. The same as ⚙ in the chat's header.</p></div></div>`;
    if (!this.data) {
      return html`<div class="card">${head}<p>${this.errors[''] || 'Loading the chats…'}</p></div>`;
    }
    const specs = Object.fromEntries(this.data.declared.map(spec => [spec.name, spec]));
    const words = this.filter.trim().toLowerCase();
    const chats = this.data.chats.filter(c => !words || c.title.toLowerCase().includes(words));
    const cell = (chat, name) => chatControl(specs[name], chat.values, v => this.set(chat, name, v));
    return html`<div class="card">${head}
      <wa-input class="filter" size="s" placeholder="Filter by title" with-clear
        @input=${e => { this.filter = e.target.value || ''; }}></wa-input>
      <div class="scroll"><table>
        <thead><tr><th>Chat</th>${Object.entries(COLUMNS).map(([name, short]) => html`
          <th class=${specs[name].kind === 'bool' ? 'switch' : ''} title="${specs[name].label}: ${specs[name].help}"
            >${short}</th>`)}</tr></thead>
        <tbody>${chats.map(chat => html`<tr data-chat=${chat.chat_id}>
          <td class="title"><a href="/chat/${chat.container}">${chat.title}</a>
            <div class="count">${chat.messages.toLocaleString('en-US')} message${chat.messages === 1 ? '' : 's'}</div>
            ${this.errors[chat.chat_id] ? html`<div class="error">${this.errors[chat.chat_id]}</div>` : nothing}</td>
          <td class="switch">${cell(chat, 'in_all')}</td><td>${cell(chat, 'sync_mode')}</td>
          <td><div class="files">${cell(chat, 'files')}${cell(chat, 'files_max_mb')}</div></td>
          <td class="switch">${cell(chat, 'ocr')}</td><td class="switch">${cell(chat, 'transcripts')}</td>
          <td class="switch">${cell(chat, 'mcp')}</td>
        </tr>`)}</tbody></table></div>
      ${chats.length ? nothing : html`<p>No chat ${words ? 'has that in its title' : 'is archived yet'}.</p>`}
    </div>`;
  }
}

customElements.define('kept-chat-list', KeptChatList);
