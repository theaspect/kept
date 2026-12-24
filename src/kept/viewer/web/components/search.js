// <kept-search>: the Search page's heading (/search?q=...; D095, D099): how many matched, the query's problems and the
// filters you can type. The results themselves are the message list under it (<kept-message-list kind="search">),
// which loads /api/search page by page, the same search as `kept messages search`; this draws its first page's
// numbers. Drawn into the page itself, as the list is.
import { LitElement, html, nothing } from 'lit';
import { HELP } from '@kept/search-help.js';
import { getJSON } from '@kept/base.js';

const key = item => `${item.chat_id}:${item.message_id}`;

class KeptSearch extends LitElement {
  static properties = { data: { state: true }, whole: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    // The results' list (<kept-message-list kind="search">, after this element) loads the pages; its first page
    // carries what the heading says
    document.addEventListener('kept-list-page', e => {
      if (e.target.getAttribute('kind') !== 'search' || this.data) return;
      this.data = e.detail;
      if (this.data.approximate) this.checkEveryBucket();
    });
  }

  // By meaning, the first answer came from the index's nearest buckets; the whole one, from every bucket, follows here
  // (Q213, the user: "can we do a immediately and then run b in background?"). The list never moves under the reader:
  // what the whole answer adds is said, and shown when asked.
  async checkEveryBucket() {
    this.whole = { checking: true };
    const asked = new URLSearchParams(location.search);
    asked.set('exhaustive', '1');
    const found = await getJSON(`/api/search?${asked}`, 'Search: every bucket');
    if (found.error) { this.whole = null; return; }
    const shown = new Set((this.data.items || []).map(key));
    const more = (found.items || []).filter(item => !shown.has(key(item)));
    this.whole = { more: more.length, href: `${location.pathname}?${asked}` };
  }

  wholeLine() {
    const w = this.whole;
    if (!w) return nothing;
    if (w.checking) return html`<p class="muted search-whole">Checking every part of the index for closer matches…</p>`;
    if (!w.more) return html`<p class="muted search-whole">Every part of the index checked: nothing closer.</p>`;
    return html`<p class="search-whole">${w.more} closer match${w.more === 1 ? '' : 'es'} found by checking every part
      of the index. <a href=${w.href}>Show them</a></p>`;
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
      ${this.sorting(d.sort || 'relevance')}
      ${problems}
      ${d.meaning_note ? html`<p class="muted">Words only: ${d.meaning_note}.</p>` : nothing}
      ${this.wholeLine()}
      ${HELP}
      ${d.capped ? html`<p class="muted">${d.sort === 'relevance' && d.words ? `The best ${d.count}`
        : `The ${d.sort === 'oldest' ? 'oldest' : 'newest'} ${d.count}`}; narrow the query to see others.</p>` : nothing}`;
  }

  // Relevance or date: the page again with ?sort= (the list loads its pages with it)
  sorting(current) {
    const go = sort => {
      const url = new URL(location.href);
      if (sort === 'relevance') url.searchParams.delete('sort'); else url.searchParams.set('sort', sort);
      location.href = url.pathname + url.search;
    };
    const choices = [['relevance', 'Best match'], ['newest', 'Newest'], ['oldest', 'Oldest']];
    return html`<div class="search-sort" role="group" aria-label="Sort the results">Sort: ${choices.map(([value, label]) =>
      html`<button type="button" class=${value === current ? 'on' : ''} aria-pressed=${value === current}
        @click=${() => value !== current && go(value)}>${label}</button>`)}</div>`;
  }
}

customElements.define('kept-search', KeptSearch);
