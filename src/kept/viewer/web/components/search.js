// <kept-search>: the Search page's heading (/search?q=...; D095, D099): how many matched, the query's problems and the
// filters you can type. The results themselves are the message list under it (<kept-message-list kind="search">),
// which loads /api/search page by page, the same search as `kept messages search`; this draws its first page's
// numbers. Drawn into the page itself, as the list is.
import { LitElement, html, nothing } from 'lit';
import { HELP } from '@kept/search-help.js';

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
      ${this.sorting(d.sort || 'relevance')}
      ${problems}
      ${d.meaning_note ? html`<p class="muted">Words only: ${d.meaning_note}.</p>` : nothing}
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
