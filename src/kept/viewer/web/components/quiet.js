// Quieter runs of messages (D163, the user: "very distractive: if the user is the same we could hide the title
// information but allow to see it on hover"): in a list, each card says only what changed since the card above it.
// The date once a day (then only the time), the number when it is not the previous one + 1, the sender once for
// consecutive messages by one person, "Forwarded from X" once for a run from one origin, the Timeline's chat once for
// a run of one chat within a day and a block: said again at a block's first card, after one, and on a new day (Q320
// "a": a run read from its middle named no chat anywhere). What is folded stays in the header's tooltip. Classes on
// the card (same-day, next-no, same-sender, same-origin, same-chat); the stylesheet hides what they name.
//
// The list calls fold() right after cards land, before it measures the page (a page landing above keeps the view
// still). The list's first card keeps the marks it has: a page trimmed above it would otherwise make it grow out of
// sight and move the view.
const number = id => Math.floor(id / 1048576);  // a message's number in its source (its id is that shifted by 20 bits)
const headOf = (card, t) => (card.head || []).find(h => h.t === t);
const dayOf = card => (headOf(card, 'date')?.when || '').slice(0, 10);

function marks(c, p, sameBlock = true) {
  const sameChat = c.chat === p.chat;
  const sameDay = Boolean(dayOf(c)) && dayOf(c) === dayOf(p);
  const sender = headOf(c, 'sender');
  return {
    'same-chat': sameChat && sameDay && sameBlock,
    'same-day': sameDay,
    'next-no': sameChat && number(c.id) === number(p.id) + 1,
    'same-sender': sameChat && Boolean(sender) && sender.key === headOf(p, 'sender')?.key,
    'same-origin': Boolean(c.forward && p.forward) && c.forward.key === p.forward.key,
  };
}

function said(c, on) {  // what the header no longer shows, for its tooltip
  const date = headOf(c, 'date') || {};
  return [
    on['same-chat'] && headOf(c, 'in_chat') ? `in ${headOf(c, 'in_chat').where}` : '',
    on['same-sender'] ? headOf(c, 'sender').name : '',
    on['same-day'] ? date.when : '',
    on['next-no'] && date.no ? `#${date.no}` : '',
    on['same-origin'] ? `forwarded from ${c.forward.name}${c.forward.when ? ` · ${c.forward.when}` : ''}` : '',
  ].filter(Boolean).join(' · ');
}

export function fold(list) {
  const cards = [...list.querySelectorAll('kept-message')]
    .filter(el => el.data && !el.classList.contains('hidden-part') && !el.classList.contains('opened-copy'));
  for (let i = 1; i < cards.length; i++) {
    const el = cards[i];
    // a search result stands alone, under its own snippet: nothing folds from the result above it. Its chat's link
    // was folded away after a result from the same chat, and the card had no way into its chat (the user,
    // 2026-12-23: "why i can't navigate?")
    const apart = el.closest('.result') !== cards[i - 1].closest('.result');
    const on = apart ? Object.fromEntries(Object.keys(marks(el.data, el.data)).map(k => [k, false]))
      : marks(el.data, cards[i - 1].data, el.closest('.block') === cards[i - 1].closest('.block'));
    for (const [name, value] of Object.entries(on)) el.classList.toggle(name, value);
    const head = el.querySelector(':scope > .msg-top > .msg-head');
    const folded = said(el.data, on);
    if (!head) continue;
    if (folded) head.title = `${folded} (said once above)`;
    else head.removeAttribute('title');
  }
}
