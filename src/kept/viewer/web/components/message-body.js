// What a message holds, drawn from its data (viewer/message_data.py, D100): the same `body` that
// `kept messages get --output json` prints. Telegram's formatting (entities over UTF-16 offsets, which JavaScript
// strings count in natively), the message's own file by type, its caption above or below, Telegram's transcript.
import { html, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';

const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[c]);

// Links: http(s), tg, mailto and tel only; a bare "example.com/x" becomes https; anything else (javascript:) none
const SAFE = /^(https?:|tg:|mailto:|tel:)/i;
export const safeUrl = url => {
  url = String(url || '').trim();
  if (!url) return null;
  if (SAFE.test(url)) return url;
  if (/^[a-zA-Z][a-zA-Z0-9+\-]*:/.test(url)) return null;
  return 'https://' + url;
};

const SIMPLE = {
  Bold: ['<strong>', '</strong>'], Italic: ['<em>', '</em>'], Underline: ['<u>', '</u>'],
  Strikethrough: ['<s>', '</s>'], Spoiler: ['<span class="spoiler" title="spoiler: click to show">', '</span>'],
  Code: ['<code>', '</code>'], Pre: ['<pre>', '</pre>'], BlockQuote: ['<blockquote>', '</blockquote>'],
  ExpandableBlockQuote: ['<blockquote class="expandable">', '</blockquote>'], Cashtag: ['<span class="tag">', '</span>'],
  BotCommand: ['<span class="tag">', '</span>'], MentionName: ['<span class="mention">', '</span>'],
};
const LINKS = new Set(['Url', 'TextUrl', 'EmailAddress', 'Mention', 'MentionName', 'Code', 'Pre', 'PreCode']);
// An http(s) address in plain text, without the punctuation that usually ends a sentence after it
const BARE_URL = /https?:\/\/[^\s<>"'«»]+[^\s<>"'«».,;:!?)\]]/g;

// One entity's opening and closing HTML; `segment` is the text it covers (for addresses and mentions)
function tags(e, segment, hashtag) {
  if (SIMPLE[e.type]) return SIMPLE[e.type];
  if (e.type === 'PreCode') return [`<pre><code class="language-${esc(e.language || '')}">`, '</code></pre>'];
  let link = null;
  if (e.type === 'TextUrl') link = safeUrl(e.url);
  else if (e.type === 'Url') link = safeUrl(segment);
  else if (e.type === 'EmailAddress') link = 'mailto:' + segment;
  else if (e.type === 'PhoneNumber') link = 'tel:' + segment;
  else if (e.type === 'Mention' && segment.startsWith('@')) link = 'https://t.me/' + encodeURIComponent(segment.slice(1));
  else if (e.type === 'Hashtag') {  // a filter in the archive, not a link out
    const href = hashtag + encodeURIComponent(segment.replace(/^#+/, '').toLowerCase());
    return [`<a class="hashtag" href="${esc(href)}" title="show the messages with this hashtag">`, '</a>'];
  }
  if (link) return [`<a href="${esc(link)}" target="_blank" rel="noopener noreferrer">`, '</a>'];
  return ['', ''];  // custom emoji (its text is the fallback emoji), timestamps, card numbers: plain text
}

// Addresses Telegram left unmarked (some forwards have none), none inside a link, mention or code already
function bareUrls(text, entities) {
  const taken = entities.filter(e => LINKS.has(e.type)).map(e => [e.offset, e.offset + e.length]);
  const found = [];
  for (const m of text.matchAll(BARE_URL)) {
    const start = m.index, end = m.index + m[0].length;
    if (!taken.some(([a, b]) => start < b && end > a)) found.push({offset: start, length: m[0].length, type: 'Url'});
  }
  return found;
}

// Telegram's formatted text as HTML; newlines stay characters (the stylesheet keeps them). Overlapping entities are
// closed and opened again around each other.
export function formattedHtml(t, hashtag = '/search?q=%23') {
  if (!t || !t.text) return '';
  const text = t.text, length = text.length, marked = t.entities || [];
  const entities = [];
  for (const e of [...marked, ...bareUrls(text, marked)]) {
    const start = Math.max(0, Math.min(e.offset, length)), end = Math.max(start, Math.min(start + e.length, length));
    if (end <= start) continue;
    const [open, close] = tags(e, text.slice(start, end), hashtag);
    if (open) entities.push([start, end, open, close]);
  }
  if (!entities.length) return esc(text);
  const points = [...new Set([0, length, ...entities.map(e => e[0]), ...entities.map(e => e[1])])].sort((a, b) => a - b);
  const out = [], stack = [];
  points.forEach((point, i) => {
    if (stack.some(e => e[1] === point)) {
      const reopen = [];
      while (stack.some(e => e[1] === point)) {
        const e = stack.pop();
        out.push(e[3]);
        if (e[1] !== point) reopen.push(e);
      }
      for (const e of reopen.reverse()) { out.push(e[2]); stack.push(e); }
    }
    for (const e of entities.filter(x => x[0] === point).sort((a, b) => b[1] - a[1])) {  // outer (longer) first
      out.push(e[2]);
      stack.push(e);
    }
    if (i + 1 < points.length) out.push(esc(text.slice(point, points[i + 1])));
  });
  while (stack.length) out.push(stack.pop()[3]);
  return out.join('');
}

export const formatted = (t, hashtag) => unsafeHTML(formattedHtml(t, hashtag));

const MAX_HEIGHT = 520;  // px; the same cap as .media in the stylesheet
// Sized from Telegram's dimensions: the exact aspect ratio, a width keeping the height within the cap, the space
// reserved before the file arrives (no jumping)
const sized = f => f.width && f.height
  ? {width: f.width, height: f.height, style: `aspect-ratio:${f.width}/${f.height};width:min(100%,${Math.round(MAX_HEIGHT * f.width / f.height)}px);height:auto`}
  : {};

// A file that is not there: why, in its place
function missing(f, what) {
  if (f.gone !== undefined) return html`<div class="missing gone">🚫 ${what} gone: ${f.gone}</div>`;
  if (f.failed !== undefined) return html`<div class="missing failed">⚠ ${what} download failed: ${f.failed} · retried on the next sync</div>`;
  return f.url ? null : html`<div class="missing">${what} not downloaded</div>`;
}

// Under a file: its codec line, and the text read in it (made on the server until its slice)
const under = (url, extras) => {
  const e = (extras || {})[url] || {};
  return html`${e.meta ? html`<div class="media-meta">${e.meta}</div>` : nothing}${e.read_html ? unsafeHTML(e.read_html) : nothing}`;
};

export function image(f, alt, extras, cls = 'media') {
  const absent = missing(f, alt || 'image');
  if (absent) return absent;
  const s = sized(f);
  return html`<a class="zoom" href=${f.url} target="_blank"><img class=${cls} src=${f.url} alt=${alt}
    width=${s.width ?? nothing} height=${s.height ?? nothing} style=${s.style ?? nothing} loading="lazy"></a>${
    cls === 'media' ? under(f.url, extras) : nothing}`;
}

export function video(f, extras, loop = false, cls = 'media') {
  const absent = missing(f, 'video');
  if (absent) return absent;
  const s = sized(f);
  return html`${loop
    ? html`<video class=${cls} src=${f.url} width=${s.width ?? nothing} height=${s.height ?? nothing} style=${s.style ?? nothing} autoplay muted loop playsinline></video>`
    : html`<video class=${cls} src=${f.url} width=${s.width ?? nothing} height=${s.height ?? nothing} style=${s.style ?? nothing} controls preload="metadata"></video>`}${
    under(f.url, extras)}`;
}

const transcript = t => t.pending
  ? html`<div class="transcript pending">📝 ${t.text}…</div>`
  : html`<div class="transcript" title="Telegram's transcript">📝 ${t.text}</div>`;

function file(f, b, extras) {
  switch (f.type) {
    case 'photo': return image(f, 'photo', extras);
    case 'video': return video(f, extras);
    case 'animation': return video(f, extras, true);
    case 'round': return video(f, extras, false, 'media round');
    case 'audio': case 'voice': {
      const title = f.name || (f.type === 'voice' ? 'voice message' : 'audio');
      return f.url ? html`<div class="file-name">${title}</div><audio controls preload="none" src=${f.url}></audio>`
        : html`<div class="missing">${title} not downloaded</div>`;
    }
    case 'document':
      return f.url ? html`<a class="document" href=${f.url} download=${f.name}>📄 ${f.name}</a>`
        : html`<div class="missing">📄 ${f.name} not downloaded</div>`;
    case 'sticker':
      if (f.url && f.format === 'webm') return video(f, extras, true, 'sticker');
      if (f.url && f.format === 'webp') return image(f, f.emoji || 'sticker', extras, 'sticker');
      return html`<div class="sticker-emoji">${f.emoji}</div>`;
    default: return nothing;
  }
}

// The body: a text and its link preview, or a file and its caption, in the order the sender chose
export function body(b, card) {
  if (b.kind === 'SelfDestructing') {
    return html`<div class="text self-destructing">⏱ Self-destructing ${b.was}: its content is not archived (Telegram's API terms).</div>`;
  }
  const text = html`<div class="text">${formatted(b.text, card.hashtag)}</div>`;
  if (b.kind === 'Text') {
    const preview = b.preview_html ? unsafeHTML(b.preview_html) : nothing;
    return b.above ? html`${preview}${text}` : html`${text}${preview}`;
  }
  let shown;
  if (b.kind === 'Story') shown = html`<div class="story-ref">📖 A story shared into the chat</div>`;
  else if (b.file) shown = html`${file(b.file, b, card.files)}${b.transcript ? transcript(b.transcript) : nothing}`;
  else shown = html`<div class="unsupported">[${b.kind}]</div>`;
  const caption = b.text ? text : nothing;
  return b.above ? html`${caption}${shown}` : html`${shown}${caption}`;
}

// A message's versions as tabs, the newest selected (chat.js switches them)
export const versions = (list, card) => html`<div class="tabs version-tabs"><div class="tab-bar">${list.map((v, i) =>
  html`<button type="button" class="tab-button${i === list.length - 1 ? ' active' : ''}" title=${v.tip}>${v.label}</button>`)}</div>${
  list.map((v, i) => html`<div class="tab-panel${i === list.length - 1 ? ' active' : ''}">${body(v.body, card)}</div>`)}</div>`;
