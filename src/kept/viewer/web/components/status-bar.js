// <kept-status-bar [chat=<id> container=<its container>] data-view=<the server's first reading>>: the archive's line on
// the main page, or a chat's own under its title (2026-12-19, from chat.js). It owns the status poll: /status.json
// every 2 s while a sync runs, every 15 s otherwise, draws its own line, links and bar from each reading, and says the
// reading to the page (`kept-status`): the progress bars, the main page's rows, the message list's ends and tints, and
// a chat's rail each take their own from it (bug pattern 5c: nothing writes into another's part).
import { LitElement, html, nothing } from 'lit';

const count = n => (n || 0).toLocaleString('en-US');
const short = n => n >= 1e6 ? `${+(n / 1e6).toFixed(n < 1e7 ? 1 : 0)}M`  // '1.6k', '47k': at a glance (D197)
  : n >= 1e3 ? `${+(n / 1e3).toFixed(n < 1e4 ? 1 : 0)}k` : count(n);
const NBSP = ' ';

// Each running job's log: "log" alone (the user, 2026-12-23: "just log could be enough and it won't wrap"), its run's
// number beside it when several run at once (D150); the tip names the job, its chats, whether it still asks Telegram
const runs = list => (list || []).map(r => html` <a class="run-log" href="/jobs/${r.run}/log"
  title="${r.title}${r.what ? ` (${r.what})` : ''}: what run ${r.run} is doing, as it writes">log${
  list.length > 1 ? `${NBSP}${r.run}` : ''}</a>`);

const bar = (key, progress) => html`<kept-progress class="sync-progress" key=${key}
  data-view=${JSON.stringify(progress ?? null)} ?hidden=${!progress}></kept-progress>`;

class KeptStatusBar extends LitElement {
  static properties = { view: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {}; }
    this.timer = setTimeout(() => this.poll(), this.view.syncing ? 2000 : 15000);
  }

  disconnectedCallback() {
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

  render() {
    const v = this.view || {};
    const chat = this.getAttribute('chat');
    if (chat) {  // a chat's head: its numbers, its failed files as a link, what runs on it
      return html`<span id="status-line">${v.line || ''}</span> <a class="failed-link"
        href="/chat/${this.getAttribute('container')}?tags=failed" title="show the messages whose files failed to download"
        ?hidden=${!v.failed}>⚠${NBSP}${count(v.failed)}${NBSP}failed</a> <span class="syncing">${
        v.syncing ? (v.live_word || '● syncing now') : ''}</span>${runs(v.runs)}${bar(chat, v.progress)}`;
    }
    // with the run's circles shown, the numbers are under them and in their tips (D197: "numbers are too big and
    // hard to read"); else the line
    const circles = Boolean(v.progress && v.progress.pipeline);
    // one row that wraps between its items, each whole and evenly spaced: the log's link wrapped indented under the
    // numbers (the user, 2026-12-22: "wrapping log link looks bad")
    return html`<span class="bar-line">${circles ? nothing : html`<a href="/status" class="status-link"
      title="every number, by chat"><span id="status-line">${v.short || 'nothing pending'}</span></a>`}${
      v.syncing ? html`<span class="syncing">● syncing now</span>` : nothing}${
      v.problems ? html`<a class="errors-link" href="/errors" title=${`${count(v.problems)} downloads and links the next sync tries again`}>↻ ${
        short(v.problems)} to retry</a>` : nothing}${runs(v.runs)}</span>${bar('all', v.progress)}`;
  }
}

customElements.define('kept-status-bar', KeptStatusBar);
