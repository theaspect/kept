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

// The text read in a picture or a video's frames: the best reading, the other engines' folded inside (D090, D094)
export const pictureText = r => html`<details class="picture-text"><summary>📝 Text in the ${r.where}${
  r.by ? ` · ${r.by}` : ''}${r.others.length ? ` · ${r.others.length} more reading${r.others.length > 1 ? 's' : ''}` : ''}</summary>${
  r.text ? html`<div class="text">${r.text}</div>` : html`<div class="muted">${r.by || 'the best engine'} found no text</div>`}${
  r.others.map(o => html`<details class="other"><summary>also read by ${o.by}</summary><div class="text">${o.text}</div></details>`)}</details>`;

// Under a file: its codec line, and the text read in it
const under = (url, extras) => {
  const e = (extras || {})[url] || {};
  return html`${e.meta ? html`<div class="media-meta">${e.meta}</div>` : nothing}${e.read ? pictureText(e.read) : nothing}`;
};

export function image(f, alt, extras, cls = 'media') {
  const absent = missing(f, alt || 'image');
  if (absent) return absent;
  const s = sized(f);
  return html`<a class="zoom" href=${f.url} target="_blank"><img class=${cls} src=${f.url} alt=${alt}
    width=${s.width ?? nothing} height=${s.height ?? nothing} style=${s.style ?? nothing} loading="lazy"></a>${
    cls === 'media' ? under(f.url, extras) : nothing}`;
}

// A video is sized from Telegram's dimensions up front; once the browser knows the real ones, it takes those
// (Telegram can report wrong sizes, e.g. 320x320 for a portrait clip), keeping the same height cap
export function fitVideo(e) {
  const v = e.target;
  if (!v.classList.contains('media') || !v.videoWidth || !v.videoHeight) return;
  const shown = v.getAttribute('width') && v.getAttribute('height') ? v.getAttribute('width') / v.getAttribute('height') : 0;
  const real = v.videoWidth / v.videoHeight;
  if (shown && Math.abs(shown - real) < 0.02) return;
  v.style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`;
  v.style.width = `min(100%, ${Math.round(520 * real)}px)`;
  v.style.height = 'auto';
}

export function video(f, extras, loop = false, cls = 'media') {
  const absent = missing(f, 'video');
  if (absent) return absent;
  const s = sized(f);
  return html`${loop
    ? html`<video class=${cls} src=${f.url} width=${s.width ?? nothing} height=${s.height ?? nothing} style=${s.style ?? nothing} autoplay muted loop playsinline @loadedmetadata=${fitVideo}></video>`
    : html`<video class=${cls} src=${f.url} width=${s.width ?? nothing} height=${s.height ?? nothing} style=${s.style ?? nothing} controls preload="metadata" @loadedmetadata=${fitVideo}></video>`}${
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

// ---- link previews (D100 slice 3): Telegram's card of a link, with its file, and the link's other renderings as tabs

const SAME = what => html`<div class="lp-same">▲ the same ${what} as the message's own, shown above</div>`;

function previewFile(f, extras) {
  if (f.same) return SAME(f.type === 'photo' || f.type === 'picture' ? 'picture' : 'video');
  if (f.type === 'video' || f.type === 'animation') return video(f, extras, f.type === 'animation');
  if (f.type === 'document') {
    const said = `📄 ${f.name}` + (f.size ? ` · ${size(f.size)}` : '');
    return f.url ? html`<a class="document" href=${f.url} target="_blank" rel="noopener" title="open the file as archived">${said}</a>`
      : html`<div class="missing">${said} · not downloaded</div>`;
  }
  return image(f, f.title || '', extras);
}

const size = bytes => {
  for (const [unit, n] of [['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) if (bytes >= n) return `${(bytes / n).toFixed(1)} ${unit}`;
  return `${bytes} B`;
};

export function linkPreview(p, card) {
  if (!p || !Object.keys(p).length) return nothing;
  const media = p.files && p.files.length  // an album: each picture or video with its own reading under it
    ? html`<div class="lp-media lp-album large">${p.files.map(f => html`<div class="lp-album-item">${
        previewFile({...f, title: p.title}, card.files)}</div>`)}</div>`
    : p.file
    ? html`<div class="lp-media ${p.large ? 'large' : 'small'}">${previewFile({...p.file, title: p.title}, card.files)}</div>`
    : nothing;
  const url = safeUrl(p.url || '');
  const parts = html`${p.site ? html`<div class="lp-site">${p.site}</div>` : nothing}${
    p.title ? (url ? html`<a class="lp-title" href=${url} target="_blank" rel="noopener noreferrer">${p.title}</a>`
                   : html`<div class="lp-title">${p.title}</div>`) : nothing}${
    p.author ? html`<div class="lp-author">${p.author}</div>` : nothing}${
    p.description ? html`<div class="lp-desc text">${formatted(p.description, card.hashtag)}</div>` : nothing}${
    p.iv && p.iv_href ? html`<a class="lp-iv" href=${p.iv_href}>📖 Instant View archived · read</a>`
      : p.iv ? html`<div class="lp-iv" title="Telegram has a full-article version of this page (the INSTANT VIEW button in Telegram). Archiving it comes with the page-capture step.">Instant View exists in Telegram · not archived yet</div>`
      : nothing}`;
  const inner = p.media_above ? html`${media}${parts}` : html`${parts}${media}`;
  if (p.compact) {  // a channel's or a person's card: one line, its picture small; opens in full
    const face = p.file && p.file.url ? html`<img class="lp-face" src=${p.file.url} alt="" loading="lazy">` : nothing;
    return html`<details class="link-preview lp-compact" data-type="linkPreviewType${p.type}"><summary
      title="a Telegram ${p.compact}: open for its card">${face}<span class="lp-name">${p.title || p.site || p.url || ''}</span><span
      class="lp-kind">${p.compact}</span></summary>${inner}</details>`;
  }
  return html`<div class="link-preview" data-type=${p.type ? `linkPreviewType${p.type}` : ''}>${inner}</div>`;
}

// Tabs over panels: [{name, tip, panel}]; one alone is shown plainly, without a bar (chat.js switches them)
export function tabs(items, active = 0, cls = '') {
  if (items.length === 1) return items[0].panel;
  active = Math.max(0, Math.min(active, items.length - 1));
  return html`<div class="tabs ${cls}"><div class="tab-bar">${items.map((t, i) =>
    html`<button type="button" class="tab-button${i === active ? ' active' : ''}" title=${t.tip || nothing}>${t.name}</button>`)}</div>${
    items.map((t, i) => html`<div class="tab-panel${i === active ? ' active' : ''}">${t.panel}</div>`)}</div>`;
}

// A text's preview with the link's other renderings (mirrors, later previews, translations) as tabs
function previewPart(b, card) {
  const own = b.preview ? linkPreview(b.preview, card) : null;
  if (!b.variants || !b.variants.length) return own || nothing;
  const items = [...(own ? [{name: 'Telegram', tip: 'the preview as the message was sent', panel: own}] : []),
                 ...b.variants.map(v => ({name: v.name, tip: v.tip, panel: linkPreview(v.preview, card)}))];
  return tabs(items, b.best || 0, 'preview-tabs');
}

// The post's further links, each under its address with its own tabs
export const moreLinks = (list, card) => (list || []).map(l => {
  let shown;
  try { shown = new URL(l.link); } catch (e) { shown = {hostname: '', pathname: l.link}; }
  const path = shown.pathname.length <= 60 ? shown.pathname : shown.pathname.slice(0, 59) + '…';
  return html`<div class="link-more"><a class="link-more-head" href=${safeUrl(l.link) || ''} target="_blank"
    rel="noopener noreferrer" title=${l.link}>🔗 ${shown.hostname}${path}</a>${
    tabs(l.tabs.map(t => ({name: t.name, tip: t.tip, panel: linkPreview(t.preview, card)})), 0, 'link-more-tabs')}</div>`;
});

// The body: a text and its link preview, or a file and its caption, in the order the sender chose
export function body(b, card) {
  if (b.kind === 'SelfDestructing') {
    return html`<div class="text self-destructing">⏱ Self-destructing ${b.was}: its content is not archived (Telegram's API terms).</div>`;
  }
  const own = html`<div class="text">${formatted(b.text, card.hashtag)}</div>`;
  // its translations (an X post's, D141): tabs beside the text, the original open
  const text = b.translations && b.translations.length
    ? tabs([{name: 'Original', tip: 'as it was written', panel: own},
            ...b.translations.map(t => ({name: t.name, tip: t.tip,
              panel: html`<div class="text">${formatted({text: t.text, entities: []}, card.hashtag)}</div>`}))],
           0, 'translation-tabs')
    : own;
  if (b.kind === 'Text') {
    const preview = previewPart(b, card);
    return b.above ? html`${preview}${text}` : html`${text}${preview}`;
  }
  let shown;
  if (b.kind === 'Story') shown = html`<div class="story-ref">📖 A story shared into the chat</div>`;
  else if (b.kind === 'RichMessage') {  // a post of blocks, drawn as an Instant View (D199)
    shown = html`<div class="rich-message" dir=${b.rtl ? 'rtl' : 'auto'}>${unsafeHTML(b.page)}</div>${b.part
      ? html`<div class="missing">Telegram gave only the start of this message</div>` : nothing}`;
  }
  else if (b.file) shown = html`${file(b.file, b, card.files)}${b.transcript ? transcript(b.transcript) : nothing}`;
  else if (b.files) {  // several in one message (an X post's pictures, D115): each with its own reading under it
    shown = html`<div class="lp-album">${b.files.map(f => html`<div class="lp-album-item">${file(f, b, card.files)}</div>`)}</div>`;
  }
  else shown = html`<div class="unsupported">[${b.kind}]</div>`;
  const caption = b.text ? text : nothing;
  return b.above ? html`${caption}${shown}` : html`${shown}${caption}`;
}

// A message's versions as tabs, the newest selected (chat.js switches them)
export const versions = (list, card) =>
  tabs(list.map(v => ({name: v.label, tip: v.tip, panel: body(v.body, card)})), list.length - 1, 'version-tabs');


// ---- what was captured about the message's links (D100 slice 4): typed parts (D101), each drawn by its renderer.
// A module contributing a new kind of part adds its renderer here: PARTS[type] = (part, card) => template.
const ICON = {Photo: '🖼 ', Video: '🎬 ', Animation: '🎬 ', Document: '📄 ', VoiceNote: '🎙 ', Audio: '🎵 '};
// a length: '4:05', '1:02:09'
const clock = s => (s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}` : `${Math.floor(s / 60)}`)
  + `:${String(s % 60).padStart(2, '0')}`;

export const PARTS = {
  'capture:none': p => p.what === 'linked post'
    ? html`<div class="capture none">Linked post not available: ${p.why} (checked on ${p.day})</div>`
    : html`<div class="capture none">No ${p.what}: Telegram has none for ${p.url || 'this link'} (checked on ${p.day})</div>`,
  'capture:story-gone': p => html`<div class="capture none">🚫 The story is gone: Telegram no longer has it (checked on ${p.day})</div>`,
  'capture:iv-gone': p => html`<div class="capture gone">Instant View no longer available (checked on ${p.day})</div>`,
  'capture:caption-preview': (p, card) => html`<div class="caption-preview"
    title="Telegram shows no preview for a link in a caption; this one was asked for on ${p.day}">${linkPreview(p.preview, card)}</div>`,
  'capture:thread': (p, card) => html`<details class="thread" open><summary>🧵 Thread · ${p.posts.length} posts by @${p.who}</summary>${
    p.posts.map(post => post.this
      ? html`<div class="thread-post this"><div class="linked-head">${post.when} · this post</div></div>`
      : html`<div class="thread-post"><div class="linked-head"><a href=${post.url} target="_blank" rel="noopener">${post.when}</a></div>${
        post.preview ? linkPreview(post.preview, card) : html`<div class="text">${post.text}</div>`}</div>`)}</details>`,
  // a linked YouTube video, downloaded with yt-dlp (D202): the player under its title, channel, length and height
  'capture:youtube': (p, card) => html`<div class="linked-post youtube" title="downloaded from YouTube on ${p.day}"><div class="linked-head">▶️ <a
    href=${p.url} target="_blank" rel="noopener noreferrer" title="open it on YouTube">${p.title || 'YouTube video'}</a>${
    [p.channel, p.seconds ? clock(p.seconds) : '', p.height ? `${p.height}p` : ''].filter(Boolean).map(w => ` · ${w}`).join('')}</div>${
    video({url: p.file, width: p.width || undefined, height: p.height || undefined}, card && card.files)}</div>`,
  'capture:youtube-gone': p => html`<div class="capture none" title=${p.url}>▶️ The YouTube video cannot be had: ${p.why} (checked on ${p.day})</div>`,
  'capture:captions': p => p.tracks.map(t => html`<details class="picture-text"><summary>💬 Captions · ${t.label}</summary><div class="text">${t.text}</div></details>`),
  'capture:story': (p, card) => html`<div class="linked-post story" title="the story, loaded on ${p.day}"><div class="linked-head">📖 Story of ${p.where} · ${p.when}</div>${body(p.body, card)}</div>`,
  'capture:post': (p, card) => html`<details class="linked-post" title="the linked post, loaded on ${p.day}"><summary><span class="linked-head">↪ <a
    href=${p.url} target="_blank" rel="noopener" title="open it in Telegram">${p.where}</a> · ${p.when}${p.jump
    ? html` <a class="jump linked-jump" data-target="m${p.jump.id}" href="/chat/${p.jump.container}?before=${p.jump.id + 1}#m${p.jump.id}" title="go to it in the archive">go to it ↪</a>`
    : nothing}</span> <span class="linked-words">${ICON[p.body.kind] || ''}${p.words}</span></summary>${body(p.body, card)}</details>`,
};

export const parts = (list, card) => (list || []).map(p => PARTS[p.type] ? PARTS[p.type](p, card) : nothing);


// ---- around the body (D100 slice 5): where a forward comes from, the quote a reply answers, what Whisper heard

export function forward(f) {
  if (!f) return nothing;
  let label = html`<b>${f.name}</b> · ${f.when}`;
  if (f.local) label = html`<a class="forward-link" href=${f.local} title="open the original in the archive">${label}</a>`;
  else if (f.telegram) label = html`<a class="forward-link" href=${f.telegram} target="_blank" rel="noopener noreferrer" title="open the original in Telegram">${label}</a>`;
  return html`<div class="forward">Forwarded from ${unsafeHTML(f.avatar || '')}${label}${
    f.local && f.telegram ? html` <a class="tg-link" href=${f.telegram} target="_blank" rel="noopener noreferrer" title="open the original in Telegram">↗ Telegram</a>` : nothing}${
    f.deleted ? html` <span class="gone-icon" title="the Telegram post this was forwarded from no longer exists in ${f.deleted.source} (checked on ${f.deleted.day}); this archived copy is kept">🗑 deleted in ${f.deleted.source}</span>` : nothing}${
    f.stats ? html` <span class="orig-stats" title="the original, as of ${f.stats.day}">original: ${f.stats.parts.join(' · ')}</span>` : nothing}</div>`;
}

export const quote = (q, card) => q
  ? html`<blockquote class="reply-quote" title="quoted from the message it answers">${formatted(q, card.hashtag)}</blockquote>`
  : nothing;

export const heard = list => (list || []).map(h => html`<details class="picture-text"><summary>🗣 What is said${
  h.language ? ` · ${h.language}` : ''} (Whisper)</summary><div class="text">${h.text}</div></details>`);
