// The filters a search understands (smart.py), said once: folded on the Search page (HELP), and under the top bar's
// box once the user clicks or types in it (<kept-search-tips>; not when the page focuses the box on load), where a
// click on a filter adds it to the query. Escape folds them; they fold when the focus leaves the box.
import { LitElement, html } from 'lit';

// seen: where the words are, one kind of text each: the message's own, and each module's (D216), as the page says
const SEEN = window.KEPT_SEEN || [['text', "the message's own text"]];
const seenRow = html`<tr><td>${SEEN.map(([kind]) => html`<code>seen:${kind}</code> `)}</td>
    <td>where the words are: ${SEEN.map(([, words]) => words).filter(Boolean).join(', ')} (with words;
    <code>-seen:${SEEN[SEEN.length - 1][0]}</code> leaves one out)</td></tr>`;

const FILTERS = html`<table>
  <tr><td><code>has:video</code> <code>has:photo</code> <code>has:voice</code> <code>has:audio</code>
    <code>has:document</code> <code>has:file</code> <code>has:link</code> <code>has:preview</code> <code>has:iv</code></td>
    <td>what the message holds (file: any file; iv: an archived Instant View)</td></tr>
  <tr><td><code>type:pdf</code> <code>type:zip</code> <code>type:mp3</code></td><td>a file of this type, in the message or
    its link previews</td></tr>
  <tr><td><code>site:twitter</code> <code>site:youtube</code></td><td>links to the site, any of its hosts and mirrors</td></tr>
  <tr><td><code>site:threadreader</code> <code>site:threads.net</code></td><td>links to any other site, by part of its address</td></tr>
  <tr><td><code>is:edited</code> <code>is:deleted</code> <code>is:failed</code> <code>is:pending</code> <code>is:broken</code>
    <code>is:direct</code> <code>is:forwarded</code> <code>is:imported</code></td><td>state: deleted in Telegram, a download failed or
    waits, a link Telegram has no preview for, written in the chat or forwarded, added from a Telegram Desktop export</td></tr>
  <tr><td><code>from:"News"</code> <code>from:-1001234</code></td><td>written by a chat or person, or forwarded from them (name or id)</td></tr>
  <tr><td><code>is:mine</code> <code>is:editable</code></td><td>sent by you; sent by you and Telegram would still let you
    edit it (not a forward; in Saved Messages or your channels any time, elsewhere for 2 days)</td></tr>
  <tr><td><code>in:"Saved Messages"</code></td><td>only this chat</td></tr>
  <tr><td><code>source:telegram</code> <code>source:x</code> <code>source:pictures</code></td><td>only Telegram's chats,
    only your X archives', only the pictures imported from folders</td></tr>
  <tr><td><code>folder:Trips</code> <code>folder:"Trips/2019"</code></td><td>pictures imported from that folder or any
    folder under it</td></tr>
  <tr><td><code>#hashtag</code></td><td>messages Telegram marked with it (their own text, not previews)</td></tr>
  <tr><td><code>after:2026-01-01</code> <code>before:2026-02-01</code></td><td>sent on or after, before a day</td></tr>
  <tr><td><code>after:1M</code> <code>after:7d/d</code> <code>after:1M/M before:1M/M</code> <code>before:1w/w</code></td>
    <td>relative, as in Grafana (now-1M; now and the minus may be left out): the last month, the last 7 days from
    midnight, last month (from its first to its last day), before this week (s m h d w M y: m minutes, M months;
    /unit rounds to its start, in before: to its end)</td></tr>
  ${seenRow}
  <tr><td><code>-is:deleted</code> <code>-cats</code></td><td>a minus excludes a filter or a word</td></tr>
  </table><p class="muted">Words search texts, captions and link previews; the last word may be a prefix. Everything must
  match.</p>`;

export const HELP = html`<details class="search-help"><summary>Filters you can type</summary>${FILTERS}</details>`;

class KeptSearchTips extends LitElement {
  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    const form = this.closest('form');
    const box = form?.querySelector('input[name="q"]');
    if (box) {  // the page's autofocus opens nothing; the user's click or key does
      box.setSelectionRange(box.value.length, box.value.length);  // a chat's in:"..." filled in: words go after it
      box.addEventListener('pointerdown', () => { this.toggleAttribute('open', true); });
      box.addEventListener('keydown', e => { this.toggleAttribute('open', e.key !== 'Escape'); });
      form.addEventListener('focusout', e => { if (!form.contains(e.relatedTarget)) this.removeAttribute('open'); });
    }
    this.addEventListener('mousedown', e => e.preventDefault());  // the box keeps its focus: the tips stay open
    this.addEventListener('click', e => {
      const code = e.target.closest('code');
      const box = this.closest('form')?.querySelector('input[name="q"]');
      if (!code || !box) return;
      const typed = box.value.trimEnd();
      box.value = `${typed ? `${typed} ` : ''}${code.textContent} `;
      box.focus();
      box.setSelectionRange(box.value.length, box.value.length);
    });
  }

  render() {
    return html`<div class="search-tips-title">Filters you can type: click one to add it, then edit it</div>${FILTERS}`;
  }
}
customElements.define('kept-search-tips', KeptSearchTips);
