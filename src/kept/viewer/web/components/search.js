// <kept-search>: the Search page (/search?q=...; D095). It draws /api/search, the same search as `kept messages
// search`: how many matched, the query's problems, the filters you can type, and one page of results, each its
// message's card (made on the server, as in the chat, until <kept-message> exists) under how it matched.
// Drawn into the page itself, not a shadow root: the cards need the page's stylesheet and chat.js's handlers.
import { LitElement, html, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';
import { getJSON } from '@kept/base.js';

const HOW = {
  words: ['words', 'matched by its words'],
  meaning: ['meaning', 'matched by meaning'],
  both: ['words + meaning', 'matched by its words and by meaning'],
};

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
  static properties = { data: { state: true }, error: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.params = new URLSearchParams(location.search);
    this.load();
  }

  async load() {
    try {
      this.data = await getJSON(`/api/search?${this.params}`);
      this.error = '';
    } catch (e) {
      this.error = String(e);
    }
  }

  link(page) {  // the same query on another page of results
    const next = new URLSearchParams(this.params);
    if (page) next.set('page', page); else next.delete('page');
    return `/search?${next}`;
  }

  problems(d) {
    return d.problems.map(p => html`<p class="search-problem">⚠ ${p}</p>`);
  }

  result(r) {
    const [label, tip] = HOW[r.how] || [];
    const snippet = this.data.words && r.snippet.length
      ? html`<span class="snippet">${r.snippet.map(([text, marked]) => marked ? html`<mark>${text}</mark>` : text)}</span>`
      : nothing;
    const head = label || snippet !== nothing
      ? html`<div class="result-head">${label ? html`<span class="match-how" title=${tip}>${label}</span>` : nothing}${snippet}</div>`
      : nothing;
    return html`<div class="result">${head}${unsafeHTML(r.card)}</div>`;
  }

  pager(d) {
    const pages = [[d.page - 1, d.words ? '‹ previous' : '‹ newer results'], [d.page + 1, 'more results ›']]
      .filter(([n]) => n >= 0 && n * d.page_size < d.count);
    return pages.length
      ? html`<div class="pagers">${pages.map(([n, label]) => html`<a class="pager" href=${this.link(n)}>${label}</a>`)}</div>`
      : nothing;
  }

  render() {
    if (this.error) return html`<p class="muted">Cannot search: ${this.error}</p>`;
    if (!this.data) return html`<p class="muted">Searching…</p>`;
    const d = this.data;
    if (d.empty) {  // nothing to search for: what was wrong with the query, if anything, and how to write one
      return html`${d.problems.length ? this.problems(d) : html`<p class="muted">Type words, filters, or both.</p>`}${HELP}`;
    }
    if (d.error) return html`<p class="muted">Cannot search for that: ${d.error}</p>${HELP}`;
    const count = d.capped ? `${d.count}+` : `${d.count}`;
    return html`
      <h1>${count} result${d.count === 1 ? '' : 's'} for “${d.query}”${d.date_words ? ` · ${d.date_words}` : ''}</h1>
      ${this.problems(d)}
      ${d.meaning_note ? html`<p class="muted">Words only: ${d.meaning_note}.</p>` : nothing}
      ${HELP}
      ${d.capped && !d.words ? html`<p class="muted">The first ${d.count}, newest first.</p>` : nothing}
      <div id="messages" class="readonly search-results">${d.results.map(r => this.result(r))}</div>
      ${this.pager(d)}`;
  }
}

customElements.define('kept-search', KeptSearch);
