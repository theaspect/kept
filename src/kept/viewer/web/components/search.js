// <kept-search>: the Search page's heading (/search?q=...; D095, D099): how many matched, the query's problems and the
// filters you can type. The results themselves are the message list under it (<kept-message-list kind="search">),
// which loads /api/search page by page, the same search as `kept messages search`; this draws its first page's
// numbers. Drawn into the page itself, as the list is.
import { LitElement, html, nothing } from 'lit';

const HELP = html`<details class="search-help"><summary>Filters you can type</summary><table>
  <tr><td><code>has:video</code> <code>has:photo</code> <code>has:link</code> <code>has:preview</code> <code>has:iv</code></td>
    <td>what the message holds (iv: an archived Instant View)</td></tr>
  <tr><td><code>site:twitter</code> <code>site:youtube</code></td><td>links to the site, any of its hosts and mirrors</td></tr>
  <tr><td><code>site:threadreader</code> <code>site:threads.net</code></td><td>links to any other site, by part of its address</td></tr>
  <tr><td><code>is:edited</code> <code>is:deleted</code> <code>is:failed</code> <code>is:pending</code> <code>is:broken</code>
    <code>is:direct</code> <code>is:forwarded</code></td><td>state: deleted in Telegram, a download failed or waits, a link
    Telegram has no preview for, written in the chat or forwarded</td></tr>
  <tr><td><code>from:"News"</code> <code>from:-1001234</code></td><td>forwarded from a chat or person (name or id)</td></tr>
  <tr><td><code>in:"Saved Messages"</code></td><td>only this chat</td></tr>
  <tr><td><code>#hashtag</code></td><td>messages Telegram marked with it (their own text, not previews)</td></tr>
  <tr><td><code>after:2026-01-01</code> <code>before:2026-02-01</code></td><td>sent on or after, before a day</td></tr>
  <tr><td><code>-is:deleted</code> <code>-cats</code></td><td>a minus excludes a filter or a word</td></tr>
  </table><p class="muted">Words search texts, captions and link previews; the last word may be a prefix. Everything must
  match.</p></details>`;

class KeptSearch extends LitElement {
  static properties = { data: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    // The results' list (<kept-message-list kind="search">, after this element) loads the pages; its first page
    // carries what the heading says
    document.addEventListener('kept-list-page', e => {
      if (e.target.getAttribute('kind') === 'search' && !this.data) this.data = e.detail;
    });
  }

  render() {
    if (!this.data) return html`<p class="muted">Searching…</p>`;
    const d = this.data;
    const problems = d.problems.map(p => html`<p class="search-problem">⚠ ${p}</p>`);
    if (d.empty) {  // nothing to search for: what was wrong with the query, if anything, and how to write one
      return html`${problems.length ? problems : html`<p class="muted">Type words, filters, or both.</p>`}${HELP}`;
    }
    if (d.error) return html`<p class="muted">Cannot search for that: ${d.error}</p>${HELP}`;
    const count = d.capped ? `${d.count}+` : `${d.count}`;
    return html`
      <h1>${count} result${d.count === 1 ? '' : 's'} for “${d.query}”${d.date_words ? ` · ${d.date_words}` : ''}</h1>
      ${problems}
      ${d.meaning_note ? html`<p class="muted">Words only: ${d.meaning_note}.</p>` : nothing}
      ${HELP}
      ${d.capped ? html`<p class="muted">The best ${d.count}${d.words ? '' : ', newest first'}; narrow the query to
        see others.</p>` : nothing}`;
  }
}

customElements.define('kept-search', KeptSearch);
