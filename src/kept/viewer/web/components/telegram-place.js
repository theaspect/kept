// Where a chat stands in your Telegram (Q215; the user, 2026-12-25: "mark somehow reference level: active, archived,
// deleted, not in telegram"), as viewer.telegram_place says it; and your own Telegram folders. Telegram's Archived is
// never kept's: two different sets (the user: "kept archived and telegram archived. two different sets").
import { html, nothing } from 'lit';

export const PLACES = {
  active: ['active', 'in your main list'],
  archived: ["Telegram's Archived", "in Telegram's own Archived folder"],
  deleted: ['deleted in Telegram', 'kept has it; it is in none of your Telegram lists any more'],
  none: ['not in your Telegram', 'never in your chat lists as far as kept can tell: a channel or group seen as the origin '
    + 'of forwarded messages (one you left looks the same)'],
  gone: ['account deleted', 'the other person deleted their Telegram account; Telegram keeps the chat without a name'],
};

// Shown only when picked (the user: "hide by default but possible to see")
export const HIDDEN_PLACES = ['none', 'gone'];

/** A chat's place and folders as chips; `quiet`: an active chat's place unsaid (the main page: most are active). */
export const placeChips = (c, quiet = false) => {
  const [label, tip] = PLACES[c.telegram] || [];
  const place = label && !(quiet && c.telegram === 'active')
    ? html`<span class="list-chip place-${c.telegram}" title=${tip}>${label}</span>` : nothing;
  return html`${place}${(c.folders || []).map(n => html`<span class="list-chip folder" title="your Telegram folder"
    >${n}</span>`)}`;
};
