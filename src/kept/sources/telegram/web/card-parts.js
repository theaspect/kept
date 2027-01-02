// Telegram's parts of a message card (D214): what was captured about a message's links (a linked post, a story, an
// Instant View gone, no preview), drawn by their types. message-body.js loads this file as the page says
// (window.KEPT_CARD_PARTS) and hands it the card's helpers; it imports nothing of the card's, so no import goes round.
export const parts = ({ html, nothing, linkPreview, body, ICON }) => ({
  'capture:none': p => p.why  // a linked post, a liked post: why it is not there
    ? html`<div class="capture none">${p.what[0].toUpperCase()}${p.what.slice(1)} not available: ${p.why} (checked on ${p.day})</div>`
    : html`<div class="capture none">No ${p.what}: Telegram has none for ${p.url || 'this link'} (checked on ${p.day})</div>`,
  'capture:story-gone': p => html`<div class="capture none">🚫 The story is gone: Telegram no longer has it (checked on ${p.day})</div>`,
  'capture:iv-gone': p => html`<div class="capture gone">Instant View no longer available (checked on ${p.day})</div>`,
  'capture:caption-preview': (p, card) => html`<div class="caption-preview"
    title="Telegram shows no preview for a link in a caption; this one was asked for on ${p.day}">${linkPreview(p.preview, card)}</div>`,
  'capture:story': (p, card) => html`<div class="linked-post story" title="the story, loaded on ${p.day}"><div class="linked-head">📖 Story of ${p.where} · ${p.when}</div>${body(p.body, card)}</div>`,
  'capture:post': (p, card) => html`<details class="linked-post" title="the linked post, loaded on ${p.day}"><summary><span class="linked-head">↪ <a
    href=${p.url} target="_blank" rel="noopener" title="open it in Telegram">${p.where}</a> · ${p.when}${p.jump
    ? html` <a class="jump linked-jump" data-target="m${p.jump.id}" href="/chat/${p.jump.container}?before=${p.jump.id + 1}#m${p.jump.id}" title="go to it in the archive">go to it ↪</a>`
    : nothing}</span> <span class="linked-words">${ICON[p.body.kind] || ''}${p.words}</span></summary>${body(p.body, card)}</details>`,
});
