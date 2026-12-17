// <kept-message class="msg ..." id="m<id>" data-day="...">: one message's card (D100), drawn from its view model,
// which the server builds (viewer.message_part): set as its `card` by the list (message-parts.js), or in data-card on
// a page made on the server. It draws the header and its marks, the handle and tools of a chat's page, the footer's
// numbers and tags, and every part of the message between.
// The element is the card itself (class "msg", the message's id), so the stylesheet, chat.js and the message list find
// it as before. Drawn once, synchronously when it lands on the page (lit-html's render), so the list measures real
// heights; a card moved in the page is not drawn again (chat.js adds tags to it in place).
import { html, render, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { body, versions, moreLinks, parts, forward, quote, heard, pictureText } from '@kept/message-body.js';

const number = id => Math.floor(id / 1048576);  // a message's number in Telegram (its id is that shifted by 20 bits)
const HINT = 'drag onto another message to join them, out of a block to detach; Shift+click selects a range, ' +
  'Ctrl+click one more';

// The header's marks, one kind each
const HEAD = {
  date: (h, c) => {
    const site = h.site || 'its source', no = h.no || '';  // the number and its link: the source's own
    if (!no) return html`<a href=${h.href}>${h.when}</a>`;
    return html`<a href=${h.href}>${h.when}</a>${h.no_href
      ? html`<a class="msg-no" href=${h.no_href} target="_blank" rel="noopener noreferrer" title="open it in ${site}">#${no}</a>`
      : html`<span class="msg-no" title="message number in ${site}">#${no}</span>`}`;
  },
  in_chat: (h, c) => html`<a class="in-chat" href="/chat/${h.container}?before=${c.id + 1}#m${c.id}" title="open it in ${h.where}">${unsafeHTML(h.avatar)}${h.where}</a>`,
  web: h => html`<a class="tg-link" href=${h.href} target="_blank" rel="noopener noreferrer" title="open it on ${h.site}">↗ ${h.site}</a>`,
  edited: h => html`<span>edited ${h.when}</span>`,
  dead: h => html`<span class="dead-post" title=${'Deleted (or its account went private or was suspended): these sites ' +
    'show any post that exists. It cannot be recovered; what is archived here is all there is, and it is not asked ' +
    'about again.\n\n' + h.posts.map(p => `${p.post}: ${p.host} had nothing for it on ${p.day}`).join('\n')}>🚫 ${
    h.n === 1 ? 'post deleted' : `${h.n} posts deleted`}</span>`,
  story_gone: () => html`<span class="dead-post" title="the story shared here expired or was deleted: Telegram no longer has it, and it is not asked about again">🚫 story gone</span>`,
  versions: (h, c) => html`<a class="badge" href="/message/${c.item}">${h.n} versions</a>`,
  original: h => html`<a class="reply-to" href="/chat/${h.container}?before=${h.id + 1}#m${h.id}" title="the original post is archived in ${h.where} too">↪ original in ${h.where}</a>`,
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

const deletion = ([event, at]) => event === 'deleted_by_cleanup'
  ? html`<div class="deletion cleanup">📦 Removed from Telegram by archive cleanup on ${at.slice(0, 10)}. The archived copy is kept.</div>`
  : html`<div class="deletion elsewhere">🗑 Deleted in Telegram, not by this archive. Noticed on ${at.slice(0, 10)} while syncing. The archived copy is kept.</div>`;

const tags = (list, c) => html`<div class="msg-tags" data-chat=${c.chat} data-id=${c.id}>${list.map(t => html`<span class="mtag ${t.kind}" data-key=${t.key}><a class="mtag-link" href=${t.href} title="show only the messages tagged ${t.label}">${t.label}</a>${
  t.kind === 'custom' ? html`<button type="button" class="mtag-remove" title="remove the tag ${t.key.slice(4)}">×</button>` : nothing}</span>`)}<button type="button" class="mtag-add" title="add a tag of your own: existing tags are suggested, a new one is made as you type it">+ tag</button></div>`;

const foot = c => c.stats || c.tags
  ? html`<div class="msg-foot">${c.stats ? html`<div class="stats" title=${c.stats.at ? `as of ${c.stats.at.slice(0, 16).replace('T', ' ')}` : nothing}>${c.stats.parts.join(' · ')}</div>` : nothing}${
    c.tags ? tags(c.tags, c) : nothing}</div>`
  : nothing;

export const card = c => {
  const shown = c.versions ? versions(c.versions, c) : c.body ? body(c.body, c) : nothing;
  const rest = html`${shown}${(c.read || []).map(pictureText)}${heard(c.heard)}${parts(c.notes, c)}${moreLinks(c.more, c)}${foot(c)}`;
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
    render(card(data), this);
  }
}

customElements.define('kept-message', KeptMessage);
