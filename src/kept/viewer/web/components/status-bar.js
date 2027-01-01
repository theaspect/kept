// <kept-status-bar [chat=<id> container=<its container>] data-view=<the server's first reading>>: the archive's line on
// the main page, or a chat's own under its title (2026-12-19, from chat.js). It owns the status poll: /status.json
// every 2 s while a sync runs, every 15 s otherwise, draws its own line, links and bar from each reading, and says the
// reading to the page (`kept-status`): the progress bars, the main page's rows, the message list's ends and tints, and
// a chat's rail each take their own from it (bug pattern 5c: nothing writes into another's part).
import { LitElement, html, nothing } from 'lit';
import { exact, exactly, short } from '@kept/numbers.js';
import { on } from '@kept/events.js';

const NBSP = ' ';

// What runs, as its "now" mark, one link (the user, 2026-12-23: "make syncing now opens log instead of separate log
// link"; three runs drew three "log N"): one run, its log; several at once (D150), the Jobs page, which lists each
// with its log. A chat's own runs come before a run of every chat. The tip names each job, its chats, whether it
// still asks Telegram.
const tipOf = r => `run ${r.run}, ${r.title}${r.what ? ` (${r.what})` : ''}`;
export const runTarget = (list = []) => {
  const own = list.filter(r => r.own);
  const shown = own.length ? own : list;
  if (!shown.length) return null;
  return shown.length === 1
    ? { href: `/jobs/${shown[0].run}/log`, tip: `${tipOf(shown[0])}: open its log, what it is doing, as it writes` }
    : { href: '/jobs', tip: `${shown.map(tipOf).join('; ')}: open the Jobs page, each run with its log` };
};
const mark = (word, list) => {
  const target = runTarget(list || []);
  return target ? html`<a class="syncing run-log" href=${target.href} title=${target.tip}>${word}</a>`
    : html`<span class="syncing">${word}</span>`;
};

const bar = (key, progress) => html`<kept-progress class="sync-progress" key=${key}
  data-view=${JSON.stringify(progress ?? null)} ?hidden=${!progress}></kept-progress>`;

class KeptStatusBar extends LitElement {
  static properties = { view: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {}; }
    this.timer = setTimeout(() => this.poll(), this.view.syncing ? 2000 : 15000);
    // a chat hidden or kept, a run started or ended, on any page or by a command: the totals at once (D262)
    this.unlisten = on(['kept/chat/*', 'kept/run/*'], () => { clearTimeout(this.timer); this.poll(); });
  }

  disconnectedCallback() {
    this.unlisten?.();
    clearTimeout(this.timer);
    super.disconnectedCallback();
  }

  async poll() {
    let syncing = false;
    try {
      const data = await (await fetch('/status.json')).json();
      const chat = this.getAttribute('chat');
      const own = chat ? data.chats.find(c => String(c.chat_id) === chat) : data.totals;
      if (own) this.view = own;
      syncing = Boolean((own && own.syncing) || data.totals.syncing);
      document.dispatchEvent(new CustomEvent('kept-status', {detail: data}));
    } catch (err) {
      // the viewer busy or gone: asked again later
    }
    this.timer = setTimeout(() => this.poll(), syncing ? 2000 : 15000);
  }

  updated() {  // the main page with a Timeline row: that row says it all (Q204); this element only polls
    this.hidden = this.getAttribute('strip') === 'timeline';
  }

  render() {
    const v = this.view || {};
    if (this.getAttribute('strip') === 'timeline') return nothing;
    const chat = this.getAttribute('chat');
    if (chat) {  // a chat's head: its numbers, its failed files as a link, what runs on it
      // marked while kept adds to it, or while a run of this chat alone works on it (its offline steps)
      const own = (v.runs || []).filter(r => r.own);
      const now = v.syncing ? mark(v.live_word || '● syncing now', v.runs) : own.length ? mark('● working now', own)
        : nothing;
      // the mark first, as on the main page's bar and its rows (the user, 2026-12-23: "syncing now in the left and
      // there in the right")
      // the exact counts in its tip, from the numbers the reading has (a line of its own for each chat grew each poll)
      const whole = [[v.messages, 'message'], [v.images, 'image'], [v.videos, 'video'], [v.files, 'file']]
        .filter(([n], i) => i === 0 || n).map(([n, w]) => exactly(n || 0, w))
        .concat(v.pending ? [`${exactly(v.pending, 'file')} to download`] : []).join(' · ');
      return html`${now}${now === nothing ? '' : ' '}<span id="status-line" title=${v.messages !== undefined ? whole : nothing}>${
        v.line || ''}</span> <a class="failed-link" href="/chat/${this.getAttribute('container')}?tags=failed"
        title="${exact(v.failed)} files failed: show the messages whose files failed to download"
        ?hidden=${!v.failed}>⚠${NBSP}${short(v.failed)}${NBSP}failed</a>${bar(chat, v.progress)}`;
    }
    // the whole run's circles: on the Timeline's row when the page has one (Q204), else here; with them here, the
    // numbers are under them and in their tips (D197: "numbers are too big and hard to read"); else the line
    const onTimeline = this.getAttribute('strip') === 'timeline';
    const circles = !onTimeline && Boolean(v.progress && v.progress.pipeline);
    // one row that wraps between its items, each whole and evenly spaced: the log's link wrapped indented under the
    // numbers (the user, 2026-12-22: "wrapping log link looks bad")
    // marked while kept adds to the archive, or while any run works (reading pictures adds no message)
    const now = v.syncing ? mark('● syncing now', v.runs) : (v.runs || []).length ? mark('● working now', v.runs)
      : nothing;
    return html`<span class="bar-line">${now}${circles ? nothing : html`<a href="/status" class="status-link"
      title="${v.exact ? `${v.exact} · ` : ''}Statistics: every number, by source and by chat"><span id="status-line">${
      v.short || 'nothing pending'}</span></a>`}${
      v.problems ? html`<a class="errors-link" href="/errors" title=${`${exact(v.problems)} downloads and links the next sync tries again`}>↻ ${
        short(v.problems)} to retry</a>` : nothing}</span>${onTimeline ? nothing : bar('all', v.progress)}`;
  }
}

customElements.define('kept-status-bar', KeptStatusBar);
