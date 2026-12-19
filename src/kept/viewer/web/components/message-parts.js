// The message list's parts (D100 slice 7), drawn from the data the server sends (viewer.cards): a message's card
// (<kept-message>, which draws itself from its view model), an album, a block of messages (yours, copies, replies, or
// joined automatically) under its bar, the placeholder where a message moved into a block used to stand, and the
// note where the archive has a hole. The markup is what chat.js's handlers look for (.block-handle, .block-break,
// .block-hidden, .moved's jump, .gap) and what the stylesheet draws. The placeholder is an element of its own
// (<kept-moved>): its "open it right here" draws the message's card under it from /api/card (JSON), itself.
import { html, render, nothing } from 'lit';
import '@kept/message.js';  // <kept-message> defined before any card lands

const number = id => Math.floor(id / 1048576);  // a message's number in Telegram (its id is that shifted by 20 bits)

const BLOCK_TIP = {
  auto: 'joined automatically: sent together by the same sender, or forwarded one by one from the same source',
  dup: 'copies of the same thing, joined automatically; the first one open, later ones collapsed',
  reply: 'a message and the replies to it (comments, quotes), joined automatically; break it with ✂',
};
const MOVED_TO = {dup: 'a copy, shown with the first one at', reply: 'a reply, shown with the message it answers at'};

// A message: the card element with its attributes (class, id, day, its block's place, a download's tip) and its data
function message(part) {
  const card = document.createElement('kept-message');
  for (const [name, value] of Object.entries(part.attrs)) card.setAttribute(name, value);
  card.card = part.card;  // drawn from it once on the page (message.js)
  return card;
}

const block = b => html`<div class="block ${b.kind}" data-members=${b.members.join(',')} data-first=${b.first}
  data-last=${b.last}><div class="block-bar" title=${BLOCK_TIP[b.kind] || 'a block you made'}>${
  b.why ? html`<span class="block-why" title=${b.full}>${b.why}</span>` : nothing}${
  b.tags.length ? html`<span class="block-tags">${b.tags.map(t => html`<a class="hashtag" href=${t.href}>#${t.tag}</a>`)}</span>` : nothing}${
  b.hidden ? html`<button type="button" class="block-hidden" title="show or hide the parts hidden in this group">${b.hidden} hidden</button>` : nothing}<span
  class="block-handle" draggable="true" title="drag the whole block onto another message; click to go to its top">⠿ ${
  b.members.length}</span><button type="button" class="block-break" title="break into single messages (you can undo it)">✂</button></div>${
  b.parts.map(one)}</div>`;

// The card opened under a placeholder: a copy, without its id (the message is on the page in its block: one id,
// one place)
const openedCard = part => html`<kept-message class="${part.attrs.class} opened-copy" data-day=${part.attrs['data-day'] ?? nothing}
  .card=${part.card}></kept-message>`;

const movedInside = (m, el) => html`<button type="button" class="open-here" aria-expanded=${el.open ? 'true' : 'false'}
  title="open it right here; again to close" @click=${e => el.toggle(e)}><span class="arrow">${el.open ? '▾' : '▸'}</span> #${
  number(m.id)} · ${m.when} · ${MOVED_TO[m.kind] || 'moved into the block at'} ${m.there}</button> <a class="jump"
  data-target="m${m.anchor}" href="/chat/${m.container}?before=${m.anchor + 1}#m${m.anchor}"
  title="go to it where it is shown">go there ↪</a>${el.open ? html`<div class="opened">${
  !el.found ? 'loading…' : el.found.error ? el.found.error : openedCard(el.found)}</div>` : nothing}`;

// The placeholder where a message moved into a block used to stand; the element is the .moved itself
class KeptMoved extends HTMLElement {
  connectedCallback() {
    if (this.drawn || !this.data) return;
    this.drawn = true;
    this.draw();
  }

  draw() { render(movedInside(this.data, this), this); }

  async toggle(e) {
    e.preventDefault();
    e.stopPropagation();
    this.open = !this.open;
    this.draw();
    if (!this.open || this.found) return;
    try {
      const response = await fetch(`/api/card/${this.data.chat}/${this.data.id}`);
      this.found = response.ok ? await response.json() : {error: 'not in the archive'};
    } catch (err) {
      this.found = {error: 'the viewer cannot be reached'};
    }
    this.draw();
  }
}

customElements.define('kept-moved', KeptMoved);

function moved(m) {
  const el = document.createElement('kept-moved');
  el.className = 'moved';
  el.id = `p${m.id}`;
  Object.assign(el.dataset, {first: m.id, last: m.id, day: m.when.slice(0, 10)});
  el.data = m;
  return el;
}

const gap = g => html`<div class="gap" data-first=${g.first} data-last=${g.first}>${g.from === null
  ? html`⋯ Older messages were never loaded: the archive starts at ${g.to}. To load them:
    <code>kept telegram sync --chat ${g.chat} --to ${g.to.slice(0, 10)}</code>`
  : html`⋯ Not loaded: a sync stopped before reading the messages between ${g.from} and ${g.to}. To fill it:
    <code>kept telegram sync --chat ${g.chat} --from ${g.from.slice(0, 10)} --to ${g.to.slice(0, 10)}</code>`}</div>`;

// A template drawn into a fragment: its element, ready to be put in the list
function element(template) {
  const holder = document.createDocumentFragment();
  render(template, holder);
  return holder.firstElementChild;
}

const DRAW = {
  message,
  album: a => element(html`<div class="album">${a.parts.map(one)}</div>`),
  block: b => element(block(b)),
  moved,
  gap: g => element(gap(g)),
};

function one(part) {
  const draw = DRAW[part.t];
  return draw ? draw(part) : document.createComment(`a part this page cannot draw: ${part.t}`);
}

// The parts as elements, in order
export const draw = parts => (parts || []).map(one);
