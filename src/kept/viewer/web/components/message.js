// <kept-message class="msg ..." id="m<id>" data-day="...">: one message's card (D100), drawn from its view model,
// which the server builds (viewer.message_part): set as its `card` by the list (message-parts.js), or in data-card on
// a page made on the server. It draws the header and its marks, the handle and tools of a chat's page, the footer's
// numbers and tags, and every part of the message between.
// The element is the card itself (class "msg", the message's id), so the stylesheet, chat.js and the message list find
// it as before. Drawn synchronously when it lands on the page (lit-html's render), so the list measures real
// heights; a card moved in the page is not drawn again. Its own tags (D056) are its own: "+ tag" opens a field
// suggesting the tags already used, Enter adds, Esc cancels, × removes; the card draws itself again with the change
// and says it (`kept-tag`, the tag's new count) for the chat's sidebar. Nothing else writes into a card (bug pattern
// 5c: chat.js used to insert and remove its chips).
import { html, render, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { body, versions, moreLinks, parts, forward, quote, heard, pictureText } from '@kept/message-body.js';
import { localDay, localTime } from '@kept/when.js';

const number = id => Math.floor(id / 1048576);  // a message's number in Telegram (its id is that shifted by 20 bits)
const HINT = 'drag onto another message to join them, out of a block to detach; Shift+click selects a range, ' +
  'Ctrl+click one more';

// The header's marks, one kind each
// The date in two parts: a run of one day shows it once, then only the time (quiet.js, D163)
const when = w => html`<span class="when-day">${w.slice(0, 10)} </span><span class="when-time">${w.slice(11)}</span>`;
const HEAD = {
  sender: h => html`<span class="msg-sender">${unsafeHTML(h.avatar || '')}<b>${h.name}</b></span>`,
  date: (h, c) => {
    const site = h.site || 'its source', no = h.no || '';  // the number and its link: the source's own
    // a forward standing at its original's time says when it was forwarded (D165)
    const at = h.moved ? html`<a href=${h.href} class="moved-at" title="forwarded then; it stands at its original's time (Settings, Copies)">forwarded ${when(h.when)}</a>`
      : html`<a href=${h.href}>${when(h.when)}</a>`;
    if (!no) return at;
    return html`${at}${h.no_href
      ? html`<a class="msg-no" href=${h.no_href} target="_blank" rel="noopener noreferrer" title="open it in ${site}">#${no}</a>`
      : html`<span class="msg-no" title="message number in ${site}">#${no}</span>`}`;
  },
  in_chat: (h, c) => html`<a class="in-chat" href="/chat/${h.container}?before=${c.id + 1}#m${c.id}" title="open it in ${h.where}">${unsafeHTML(h.avatar)}${h.where}</a>`,
  web: h => html`<a class="tg-link" href=${h.href} target="_blank" rel="noopener noreferrer" title=${h.tip || `open it on ${h.site}`}>↗ ${h.label || h.site}</a>`,
  edited: h => html`<span>edited ${h.when}</span>`,
  dead: h => html`<span class="dead-post" title=${'Deleted (or its account went private or was suspended): these sites ' +
    'show any post that exists. It cannot be recovered; what kept has is all there is, and it is not asked ' +
    'about again.\n\n' + h.posts.map(p => `${p.post}: ${p.host} had nothing for it on ${p.day}`).join('\n')}>🚫 ${
    h.n === 1 ? 'post deleted' : `${h.n} posts deleted`}</span>`,
  story_gone: () => html`<span class="dead-post" title="the story shared here expired or was deleted: Telegram no longer has it, and it is not asked about again">🚫 story gone</span>`,
  versions: (h, c) => html`<a class="badge" href="/message/${c.item}">${h.n} versions</a>`,
  original: h => html`<a class="reply-to" href="/chat/${h.container}?before=${h.id + 1}#m${h.id}" title="the original post is archived in ${h.where} too">↪ original in ${h.where}</a>`,
  // the same post in other chats (D235): another forward of it, or the same picture under the same words
  also: h => html`<span class="also-in" title="the same post is kept in other chats too">⇄ also in ${h.where.map((w, i) => html`${
    i ? ', ' : ''}<a href="/chat/${w.container}?before=${w.id + 1}#m${w.id}" title="open it in ${w.where}">${w.where} #${number(w.id)}</a>`)}${
    h.more ? ` and ${h.more} more` : ''}</span>`,
  reply_to: h => html`<a class="reply-to" href="#m${h.id}" title="a reply to #${number(h.id)}, joined with it">↩ reply to #${number(h.id)}</a>`,
  reply_elsewhere: h => html`<span class="reply-to" title="a reply to a message of another chat">↩ reply to ${h.where}</span>`,
  copy_of: h => html`<a class="copy-of" href="#m${h.id}" title="why it was joined: ${h.why || 'a copy'}">copy of #${number(h.id)}${h.why ? `: ${h.why}` : ''}</a>`,
  similar_to: (h, c) => html`<a class="similar-to" href="/chat/${c.container}?before=${h.id + 1}#m${h.id}" title="the pictures look alike; drag one onto the other to join them">similar to #${number(h.id)}?</a>`,
};

// A chat page's tools in the header: fold to one line, hide inside the group, the way back from a split
const tools = (t, id) => html`<span class="msg-tools"><button type="button" class="msg-collapse" data-id=${id}
  title="${t.collapsed ? 'expand' : 'collapse to one line'} (remembered; undo with Ctrl+Z)">${t.collapsed ? '▸' : '▾'}</button>${
  t.in_group ? html`<button type="button" class="msg-hide" data-id=${id} title=${t.hidden ? 'show again' : 'hide inside this group'}>${t.hidden ? '👁' : '🙈'}</button>` : nothing}${
  t.separated ? html`<span class="separated-flag" title="you split this message off its group">⛓️‍💥 separated by you <button type="button" class="rejoin" data-id=${id} data-scope="message">rejoin</button> <button type="button" class="rejoin" data-id=${id} data-scope="group">rejoin group</button></span>` : nothing}</span>`;

const grip = (g, id) => html`<span class="handle" draggable="true" data-id=${id}
  title=${(g.why ? `${g.why}\n\n` : '') + HINT}></span><button type="button" class="part-cut" data-id=${id} title="cut this message out of the block">✂</button>`;

// a copy removed by Remove copies names the copy that stays, a link to it (D258)
const deletion = ([event, at, copy]) => copy
  ? html`<div class="deletion cleanup">📦 Removed from Telegram by kept as a copy on ${localDay(at)}: the copy in
      ${copy.href ? html`<a href=${copy.href}>${copy.where}</a>` : copy.where} stays. The archived message is kept.</div>`
  : event === 'deleted_by_cleanup'
  ? html`<div class="deletion cleanup">📦 Removed from Telegram by archive cleanup on ${localDay(at)}. The archived copy is kept.</div>`
  : html`<div class="deletion elsewhere">🗑 Deleted in Telegram, not by this archive. Noticed on ${localDay(at)} while syncing. The archived copy is kept.</div>`;

// ---- a card's own tags (D056): the names to suggest, asked once per page and shared by every card
let tagNames = null;
const tagOptions = () => document.getElementById('tag-options') ||
  document.body.appendChild(Object.assign(document.createElement('datalist'), {id: 'tag-options'}));
const fillOptions = () => tagOptions().replaceChildren(
  ...(tagNames || []).map(n => Object.assign(document.createElement('option'), {value: n})));
async function suggestTags() {
  if (tagNames) return;
  try { tagNames = (await (await fetch('/api/tag-names')).json()).names || []; } catch (err) { tagNames = []; }
  fillOptions();
}
async function sendTag(c, tag, add) {
  const token = document.querySelector('meta[name="kept-token"]')?.content || '';
  try {
    const response = await fetch('/api/tags', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Token': token},
      body: JSON.stringify({chat_id: +c.chat, message_id: +c.id, tag, add})});
    const data = await response.json();
    return response.ok ? data : {error: data.error || String(response.status)};
  } catch (err) { return {error: 'the viewer did not answer'}; }
}

const tags = (list, c, el) => html`<div class="msg-tags" data-chat=${c.chat} data-id=${c.id}>${list.map(t => html`<span class="mtag ${t.kind}" data-key=${t.key}><a class="mtag-link" href=${t.href} title="show only the messages tagged ${t.label}">${t.label}</a>${
  t.kind === 'custom' ? html`<button type="button" class="mtag-remove" title=${el?.tagErrors?.[t.key] ? `⚠ ${el.tagErrors[t.key]}` : `remove the tag ${t.key.slice(4)}`}
    @click=${e => el?.removeTag(e, t)}>×</button>` : nothing}</span>`)}<button type="button" class="mtag-add" ?hidden=${Boolean(el?.tagging)}
    title="add a tag of your own: existing tags are suggested, a new one is made as you type it" @click=${e => el?.startTag(e)}>+ tag</button>${
  el?.tagging ? html`<input type="text" class="mtag-input" placeholder="new or existing tag" list="tag-options"
    aria-label="a tag for this message" @input=${e => e.target.setCustomValidity('')} @keydown=${e => el.tagKey(e)}
    @blur=${() => el.tagBlur()}>` : nothing}</div>`;

// a message holding several files not here: all of them at once (download on demand, 30-TODO)
const fetchAll = c => (c.fetch || []).length > 1
  ? html`<button type="button" class="download-now download-all" title="download every file of this message that is not here, now, ahead of the jobs waiting">Download all ${c.fetch.length}</button>`
  : nothing;

const foot = (c, el) => c.stats || c.tags || (c.fetch || []).length > 1
  ? html`<div class="msg-foot">${fetchAll(c)}${c.stats ? html`<div class="stats" title=${c.stats.at ? `as of ${localTime(c.stats.at)}` : nothing}>${c.stats.parts.join(' · ')}</div>` : nothing}${
    c.tags ? tags(c.tags, c, el) : nothing}</div>`
  : nothing;

// Download on demand: the files asked for, queued first (POST /api/files/download); the button says what happened
async function sendDownload(c, keys) {
  const token = document.querySelector('meta[name="kept-token"]')?.content || '';
  try {
    const response = await fetch('/api/files/download', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Token': token},
      body: JSON.stringify({chat: +c.chat, message: +c.id, files: keys})});
    const data = await response.json();
    return response.ok ? data : {error: data.error || String(response.status)};
  } catch (err) { return {error: 'the viewer did not answer'}; }
}

export const card = (c, el) => {
  const shown = c.versions ? versions(c.versions, c) : c.body ? body(c.body, c) : nothing;
  const rest = html`${shown}${(c.read || []).map(pictureText)}${heard(c.heard)}${parts(c.notes, c)}${moreLinks(c.more, c)}${foot(c, el)}`;
  return html`${c.grip ? grip(c.grip, c.id) : nothing}<div class="msg-top"><div class="msg-head">${
    c.head.map(h => HEAD[h.t] ? HEAD[h.t](h, c) : nothing)}${c.tools ? tools(c.tools, c.id) : nothing}</div>${
    c.deletion ? deletion(c.deletion) : nothing}${quote(c.quote, c)}${forward(c.forward)}</div>${
    c.collapsed === null || c.collapsed === undefined ? rest
      : html`<div class="collapsed-line" title="click to look; ▸ in the header opens it for good">${c.collapsed}</div><div class="msg-body">${rest}</div>`}`;
};

class KeptMessage extends HTMLElement {
  connectedCallback() {
    const data = this.card || (this.dataset.card && JSON.parse(this.dataset.card));  // the list's, or the tag's
    if (this.drawn || !data) return;
    this.drawn = true;
    this.data = data;
    this.draw();
    this.addEventListener('click', e => this.download(e));
  }

  async download(e) {
    const button = e.target.closest?.('.download-now');
    if (!button || button.disabled) return;
    e.preventDefault();
    e.stopPropagation();  // not the card's own link
    const keys = button.dataset.key ? [button.dataset.key] : (this.data.fetch || []);
    button.disabled = true;
    button.textContent = 'asking…';
    const answer = await sendDownload(this.data, keys);
    button.textContent = answer.error ? `⚠ ${answer.error}`
      : answer.run ? 'downloading now…' : `queued first${answer.why ? ` (${answer.why})` : ''}`;
    button.title = answer.run ? `run ${answer.run} on the Jobs page` : answer.queued ? `job ${answer.queued} on the Jobs page` : button.title;
    if (answer.error) button.disabled = false;
  }

  draw() { render(card(this.data, this), this); }

  startTag(e) {
    e.preventDefault();
    e.stopPropagation();
    this.tagging = true;
    this.draw();
    this.querySelector('.mtag-input')?.focus();
    suggestTags();
  }

  stopTag() {
    if (!this.tagging) return;
    this.tagging = false;
    this.draw();
  }

  tagBlur() {  // a pick from the suggestions blurs the field first: closed only if the focus did not come back
    setTimeout(() => { if (document.activeElement !== this.querySelector('.mtag-input')) this.stopTag(); }, 200);
  }

  async tagKey(e) {
    const input = e.target;
    if (e.key === 'Escape') { e.preventDefault(); this.stopTag(); return; }
    if (e.key !== 'Enter' || !input.value.trim()) return;
    e.preventDefault();
    const data = await sendTag(this.data, input.value, true);
    if (data.error) { input.setCustomValidity(data.error); input.reportValidity(); return; }
    const list = this.data.tags || [];
    if (!list.some(t => t.key === data.key)) {  // yours before the hashtags, as the server orders them
      const at = list.findIndex(t => t.kind !== 'custom');
      const chip = {kind: 'custom', key: data.key, href: data.href, label: data.label};
      this.data = {...this.data, tags: at < 0 ? [...list, chip] : [...list.slice(0, at), chip, ...list.slice(at)]};
    }
    if (tagNames && !tagNames.includes(data.name)) { tagNames.unshift(data.name); fillOptions(); }
    this.tagging = false;
    this.draw();
    document.dispatchEvent(new CustomEvent('kept-tag', {detail: data}));
  }

  async removeTag(e, t) {
    e.preventDefault();
    e.stopPropagation();
    const data = await sendTag(this.data, t.key.slice(4), false);
    if (data.error) {
      this.tagErrors = {...this.tagErrors, [t.key]: data.error};
      this.draw();
      return;
    }
    this.data = {...this.data, tags: (this.data.tags || []).filter(x => x.key !== t.key)};
    this.draw();
    document.dispatchEvent(new CustomEvent('kept-tag', {detail: data}));
  }
}

customElements.define('kept-message', KeptMessage);
