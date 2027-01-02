// <kept-people>: the faces in the stored pictures, grouped into people (/people, D144; the user: "identify person
// faces like Synology does, so I could merge photos into one person or extract"). The list: each person seen in two
// pictures or more, the most seen first; tick two or more to merge them. A person (?p=KEY): its faces, its name,
// Hide, and a face taken out of it or moved to a named person. Each face links to its message.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { linked } from '@kept/places.js';
import { followRows, openAt } from '@kept/address.js';

const count = n => (n || 0).toLocaleString('en-US');
const plural = (n, one, many) => `${count(n)} ${n === 1 ? one : many}`;

// A face's square cut out of its picture by CSS alone: the picture as a background, sized and placed so the
// square (fractions of the picture) fills the box
function faceStyle(c) {
  const w = Math.max(c.w, 0.0001), h = Math.max(c.h, 0.0001);
  const px = w >= 1 ? 0 : (c.x / (1 - w)) * 100, py = h >= 1 ? 0 : (c.y / (1 - h)) * 100;
  return `background-image:url(/media/${c.sha});background-size:${100 / w}% ${100 / h}%;` +
         `background-position:${px}% ${py}%`;
}

class KeptPeople extends LitElement {
  static properties = { data: { state: true }, person: { state: true }, ticked: { state: true },
                        note: { state: true }, busy: { state: true }, showHidden: { state: true } };

  static styles = css`
    :host { display: block; max-width: 1200px; }
    h1 { margin: 4px 0 6px; font-size: 26px; }
    a { color: var(--accent); } .muted { color: var(--muted); } .err { color: var(--danger); }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 6px 0; }
    input[type=text] { min-width: 240px; font: inherit; font-size: 14px; padding: 5px 8px;
      border: 1px solid var(--line); border-radius: 6px; background: var(--bg); color: var(--text); }
    select { font: inherit; font-size: 13px; padding: 4px 6px; border: 1px solid var(--line); border-radius: 6px;
      background: var(--bg); color: var(--text); }
    button { font: inherit; font-size: 13px; border: 1px solid var(--line); background: var(--card); color: var(--text);
      border-radius: 6px; padding: 4px 12px; cursor: pointer; }
    button.main { background: var(--accent); color: var(--on-accent); border-color: var(--accent); }
    button:disabled { opacity: .5; cursor: default; }
    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(132px, 1fr)); gap: 14px; margin: 10px 0; }
    .card { position: relative; text-align: center; border-radius: 10px; padding: 8px 6px; cursor: pointer;
      border: 2px solid transparent; }
    .card:hover { background: var(--card); }
    .card.on { border-color: var(--accent); background: var(--card); }
    .face { width: 112px; height: 112px; margin: 0 auto; border-radius: 50%; background-color: var(--line);
      background-repeat: no-repeat; display: block; }
    .faces .face { border-radius: 8px; width: 120px; height: 120px; }
    .name { margin-top: 6px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .name.none { color: var(--muted); font-weight: 400; font-style: italic; }
    .n { color: var(--muted); font-size: 12px; }
    .tick { position: absolute; top: 6px; left: 8px; }
    .bar { position: sticky; top: var(--header-height, 57px); background: var(--bg); padding: 6px 0; z-index: 2;
      border-bottom: 1px solid var(--line); }
    .tile { text-align: center; font-size: 12px; }
    .tile .acts { display: flex; gap: 4px; justify-content: center; margin-top: 4px; }
    .tile button, .tile select { font-size: 11px; padding: 1px 6px; max-width: 120px; }
    details { margin-top: 18px; }
  `;

  constructor() {
    super();
    this.ticked = new Set();
    this.note = '';
    this.showHidden = false;
    window.addEventListener('popstate', () => this.route());
  }

  connectedCallback() {
    super.connectedCallback();
    this.route();
  }

  key() { return new URLSearchParams(location.search).get('p') || ''; }

  // the address holds the place (60-FRONTEND): the person or face at the top of the window, as ?at=, and back there
  firstUpdated() { followRows(this.renderRoot, '[data-at]', 'at'); }

  updated() {
    if (!this.opened && (this.data || this.person)) this.opened = openAt(this.renderRoot, '[data-at]', 'at');
  }

  async route() {
    this.opened = false;  // drawn anew: back to the place its address names, once drawn
    const key = this.key();
    if (key) {
      const found = await getJSON(`/api/people/person?key=${encodeURIComponent(key)}`, 'People: one person');
      this.person = found;
      return;
    }
    this.person = null;
    this.data = await getJSON('/api/people', 'People');
  }

  // `same`: the same person under its lasting key (named or hidden, an unnamed group's key is gone): the address is
  // replaced, so Back goes where it came from, not to the key no longer there (2027-01-02: Back showed an error)
  go(key, same = false) {
    history[same ? 'replaceState' : 'pushState'](null, '', key ? `/people?p=${encodeURIComponent(key)}` : '/people');
    this.note = '';
    this.route();
  }

  async act(path, body, then) {
    this.busy = true;
    const found = await post(path, body);
    this.busy = false;
    if (found.error) {
      this.note = found.error;
      return;
    }
    this.note = '';
    then(found);
  }

  tick(key, event) {
    event.stopPropagation();
    const next = new Set(this.ticked);
    next.has(key) ? next.delete(key) : next.add(key);
    this.ticked = next;
  }

  merge() {
    const keys = [...this.ticked];
    const people = this.data.people.filter(p => keys.includes(p.key));
    const into = (people.find(p => p.name) || people.sort((a, b) => b.pictures - a.pictures)[0]).key;
    this.act('/api/people/merge', { keys, into }, () => { this.ticked = new Set(); this.route(); });
  }

  render() {
    if (this.person !== null && this.person !== undefined) return this.renderPerson(this.person);
    const d = this.data;
    if (!d) return html`<p class="muted">Loading…</p>`;
    if (d.error) return html`<p class="err">${d.error}</p>`;
    const shown = d.people.filter(p => !p.hidden), hidden = d.people.filter(p => p.hidden);
    return html`
      <h1>People</h1>
      <p class="muted">${this.state(d)}</p>
      ${this.ticked.size ? html`<div class="row bar">
          <span>${plural(this.ticked.size, 'person', 'people')} ticked</span>
          <button class="main" ?disabled=${this.busy || this.ticked.size < 2} @click=${() => this.merge()}
                  title="the ticked people become one: a name among them is kept">Merge into one</button>
          <button @click=${() => { this.ticked = new Set(); }}>Untick</button></div>` : nothing}
      ${this.note ? html`<p class="err">${this.note}</p>` : nothing}
      <div class="grid">${shown.map(p => this.renderCard(p))}</div>
      ${d.once ? html`<p class="muted">${plural(d.once, 'more face is', 'more faces are')} seen in one picture only:
          not listed.</p>` : nothing}
      ${hidden.length ? html`<details ?open=${this.showHidden} @toggle=${e => { this.showHidden = e.target.open; }}>
          <summary>Hidden (${count(hidden.length)})</summary>
          <div class="grid">${hidden.map(p => this.renderCard(p))}</div></details>` : nothing}`;
  }

  state(d) {
    const found = `${plural(d.faces, 'face', 'faces')} in ${plural(d.pictures_read, 'picture', 'pictures')} looked at`;
    if (!d.enabled) {  // a text, its places as links (D168)
      return linked(d.pictures_read
        ? `${found}. Finding people is off: Settings > People turns it on again.`
        : 'Finding people is off: turn it on in Settings > People (the Faces models download from Data and models).');
    }
    return `${found}; the offline steps look at the rest.`;
  }

  renderCard(p) {
    const on = this.ticked.has(p.key);
    return html`<div class="card ${on ? 'on' : ''}" data-at=${p.key} @click=${() => this.go(p.key)}
        title="${p.name || 'not named yet'}: ${plural(p.pictures, 'picture', 'pictures')}">
      <input class="tick" type="checkbox" .checked=${on} @click=${e => this.tick(p.key, e)}
             title="tick two or more to merge them into one person">
      <span class="face" style=${faceStyle(p.cover)}></span>
      <div class="name ${p.name ? '' : 'none'}">${p.name || 'Unnamed'}</div>
      <div class="n">${plural(p.pictures, 'picture', 'pictures')}</div></div>`;
  }

  renderPerson(p) {
    if (p.error) return html`<p><a href="/people" @click=${e => { e.preventDefault(); this.go(''); }}>← People</a></p>
      <p class="err">${p.error}</p>`;
    const save = () => {
      const name = this.renderRoot.querySelector('#name').value;
      this.act('/api/people/name', { key: p.key, name }, found => this.go(found.key, true));
    };
    return html`
      <p><a href="/people" @click=${e => { e.preventDefault(); this.go(''); }}>← People</a></p>
      <div class="row">
        <input id="name" type="text" .value=${p.name} placeholder="Who is this?"
               @keydown=${e => { if (e.key === 'Enter') save(); }}>
        <button class="main" ?disabled=${this.busy} @click=${save}>Save the name</button>
        <button ?disabled=${this.busy} title=${p.hidden ? 'list this person with the others again' : 'list this person under Hidden'}
                @click=${() => this.act('/api/people/hide', { key: p.key, hidden: !p.hidden }, f => this.go(f.key, true))}>
          ${p.hidden ? 'Show' : 'Hide'}</button>
        <span class="muted">${plural(p.pictures, 'picture', 'pictures')}${p.total > p.faces.length
          ? `, the ${count(p.faces.length)} largest faces shown` : ''}</span>
      </div>
      ${this.note ? html`<p class="err">${this.note}</p>` : nothing}
      <div class="grid faces">${p.faces.map(f => this.renderFace(p, f))}</div>`;
  }

  renderFace(p, f) {
    const out = () => this.act('/api/people/move', { sha: f.sha, n: f.n, to: null }, () => this.route());
    const to = e => {
      const key = e.target.value;
      if (key) this.act('/api/people/move', { sha: f.sha, n: f.n, to: key }, () => this.route());
    };
    return html`<div class="tile" data-at="${f.sha.slice(0, 12)}-${f.n}">
      <a href=${f.href} title="open its message${f.date ? ` (${f.date})` : ''}"><span class="face"
         style=${faceStyle(f.crop)}></span></a>
      <div class="muted">${f.date}</div>
      <div class="acts">
        <button ?disabled=${this.busy} @click=${out} title="this face is not ${p.name || 'this person'}: take it out">
          Not them</button>
        ${p.named.length ? html`<select @change=${to} title="put this face with a named person">
          <option value="">Move to…</option>
          ${p.named.map(o => html`<option value=${o.key}>${o.name}</option>`)}</select>` : nothing}
      </div></div>`;
  }
}

customElements.define('kept-people', KeptPeople);
