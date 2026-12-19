// <kept-tags data-view={sections, clear}>: a chat's tag sidebar (2026-12-19, from chat.js and viewer.tag_sidebar):
// the generated tags as quick filters with their counts, by section. Typing filters them by name (sections left
// empty fold away), Enter opens the first match, Esc clears; « shows only the icons (remembered in this browser, set
// on the page before it is drawn, so it never jumps). "My tags" follows the cards' own tags without a reload (each
// card says its change: kept-tag, with the tag's new count across the chat).
import { LitElement, html, nothing } from 'lit';
import { unsafeHTML } from 'lit/directives/unsafe-html.js';

const MINE = 'My tags';

class KeptTags extends LitElement {
  static properties = { view: { state: true }, wanted: { state: true }, narrow: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {sections: []}; }
    this.wanted = '';
    this.narrow = document.documentElement.classList.contains('tags-narrow');
    this.onTag = e => this.takeTag(e.detail);
    document.addEventListener('kept-tag', this.onTag);
  }

  disconnectedCallback() {
    document.removeEventListener('kept-tag', this.onTag);
    super.disconnectedCallback();
  }

  /** A card's tag added or removed: its row in "My tags" (made first when it is the first), its count, or gone. */
  takeTag(data) {
    if (!data || !data.key) return;
    const sections = (this.view.sections || []).map(s => ({...s, tags: s.tags.filter(t => t.key !== data.key || data.count)
      .map(t => t.key === data.key ? {...t, count: data.count} : t)}));
    if (data.count && !sections.some(s => s.tags.some(t => t.key === data.key))) {
      let mine = sections.find(s => s.title === MINE);
      if (!mine) { mine = {title: MINE, tags: []}; sections.unshift(mine); }
      mine.tags.push({key: data.key, href: data.href, tip: data.label, name: (data.name || '').toLowerCase(),
                      label: `<span class="tag-icon">🏷</span><span class="tag-text">${(data.name || '')
                        .replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c])}</span>`,
                      count: data.count, on: false});
    }
    this.view = {...this.view, sections: sections.filter(s => s.tags.length)};
  }

  shown(t) { return !this.wanted || (t.name || '').includes(this.wanted); }

  keydown(e) {
    if (e.key === 'Escape') { e.target.value = ''; this.wanted = ''; return; }
    if (e.key !== 'Enter') return;
    const first = (this.view.sections || []).flatMap(s => s.tags).find(t => this.shown(t));
    if (first) location.href = first.href;
  }

  toggle() {
    this.narrow = document.documentElement.classList.toggle('tags-narrow');
    try { localStorage.setItem('kept-tags-narrow', this.narrow ? '1' : '0'); } catch (err) { /* private window */ }
  }

  render() {
    const v = this.view || {sections: []};
    return html`<nav id="tags" aria-label="Filters"><div class="tags-top"><input type="search" class="tags-filter"
      placeholder="Filter tags" aria-label="filter the tags by name"
      title="type part of a name; Enter opens the first match, Esc clears"
      @input=${e => { this.wanted = e.target.value.trim().toLowerCase(); }} @keydown=${e => this.keydown(e)}><button
      type="button" class="tags-toggle" title="show only the icons, or the names too"
      @click=${() => this.toggle()}>${this.narrow ? '»' : '«'}</button></div>${v.clear ? html`<a class="tag-clear"
      href=${v.clear} title="clear filters">✕<span class="tag-clear-text"> clear filters</span></a>` : nothing}${
      (v.sections || []).map(s => html`<div class="tag-section" ?hidden=${!s.tags.some(t => this.shown(t))}><div
        class="tag-title">${s.title}</div>${s.tags.map(t => html`<a class="tag ${t.on ? 'on' : ''}" href=${t.href}
        title=${t.tip} data-key=${t.key} data-name=${t.name} ?hidden=${!this.shown(t)}><span class="tag-name">${
        unsafeHTML(t.label)}</span><span class="tag-count">${t.count.toLocaleString('en-US')}</span></a>`)}</div>`)}</nav>`;
  }
}

customElements.define('kept-tags', KeptTags);
