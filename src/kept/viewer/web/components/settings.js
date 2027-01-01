// <kept-settings>: the settings page (Q45, Q46; 60-FRONTEND step 3). It reads every setting from /api/settings (its
// label, help, kind of control, default and state now) and draws a card per section; each change is posted to
// /api/settings at once and the answer (the new state) is drawn in place, no reload. Beside the settings: the files
// under the page's changes (Q83), the data folder and the models (<kept-data-folder>), this PC's health
// (/api/settings/health, asked after the page is drawn: vulkaninfo and the OCR check take a moment), each module's
// check and Test (/api/modules/test, D068) and the mirror tester (/api/mirror-test).
import { LitElement, html, css, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { live } from 'lit/directives/live.js';
import { getJSON, post } from '@kept/base.js';
import { linked } from '@kept/places.js';
import '@kept/data-folder.js';
import '@kept/stop.js';
import '@kept/startup.js';
import '@kept/uninstall.js';
import '@kept/chat-list.js';
import 'webawesome/components/switch/switch.js';
import 'webawesome/components/radio-group/radio-group.js';
import 'webawesome/components/radio/radio.js';
import 'webawesome/components/select/select.js';
import 'webawesome/components/option/option.js';
import 'webawesome/components/input/input.js';
import 'webawesome/components/textarea/textarea.js';
import 'webawesome/components/button/button.js';
import 'webawesome/components/copy-button/copy-button.js';
import { localTime } from '@kept/when.js';

const APPLIES_SAID = { sync: 'applies to the next sync', now: 'applies now', restart: 'applies after a restart' };
const MODULE_MARK = { ok: '✓ ', warn: '⚠ ' };
let rowId = 0;  // list editors' rows keep their element while others are added or removed
const withId = row => ({ ...row, _id: ++rowId });

class KeptSettings extends LitElement {
  static properties = {
    data: { state: true }, health: { state: true }, errors: { state: true }, toast: { state: true },
    modules: { state: true }, testing: { state: true }, drafts: { state: true }, mirrors: { state: true },
    dragging: { state: true }, current: { state: true }, mirrorChecks: { state: true },
    mirrorTesting: { state: true }, query: { state: true }, place: { state: true }, subs: { state: true },
  };

  static styles = css`
    :host { display: block; }
    .layout { display: grid; grid-template-columns: 200px minmax(0, 1fr); gap: 28px; max-width: 1100px; margin: 0 auto;
      padding: 8px 0 80px; }
    .main { container-type: inline-size; min-width: 0; }  /* rows adapt to the cards' own width, not the window's */
    @container (max-width: 640px) {
      .setting { grid-template-columns: 1fr; gap: 10px; } .control { align-items: stretch; }
      .control .error { text-align: left; } }
    /* the search above the sections, at the top left (the user: "like in intellij idea"), both staying in view */
    .side { position: sticky; top: calc(var(--header-height, 56px) + 16px); align-self: start; display: flex;
      flex-direction: column; gap: 10px; max-height: calc(100vh - var(--header-height, 56px) - 32px); overflow-y: auto; }
    nav { display: flex; flex-direction: column; gap: 2px; }
    nav a { display: flex; align-items: center; gap: 10px; padding: 7px 10px; border-radius: 8px; color: var(--text);
      text-decoration: none; font-size: 14px; }
    nav a:hover { background: var(--card); } nav a span:first-child { width: 20px; text-align: center; }
    nav a.current { background: var(--card); color: var(--accent); font-weight: 600;
      box-shadow: inset 3px 0 0 var(--accent); }
    /* the current section's settings and parts under it (the user: "each section and subsection should be
       navigable") */
    nav a.sub { padding: 3px 10px 3px 40px; font-size: 13px; color: var(--muted); }
    nav a.sub.here { color: var(--accent); }
    /* each title's own address, shown on hover */
    .anchor { margin-left: 6px; color: var(--muted); text-decoration: none; font-weight: 400; opacity: 0; }
    h2:hover .anchor, .label:hover .anchor, .anchor:focus { opacity: 1; }
    h1 { margin: 4px 0 4px; font-size: 28px; letter-spacing: -.01em; }
    .muted { color: var(--muted); }
    .find { display: block; width: 100%; }
    .found-none { margin: 18px 0; }
    .layers { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 12px 0 18px; font-size: 13px; }
    .layer { padding: 4px 10px; border-radius: 999px; background: var(--card); border: 1px solid var(--line); }
    .layer.off { color: var(--muted); border-style: dashed; }
    .layer.top { border-color: var(--accent); color: var(--accent); font-weight: 600; }
    .layers .arrow { color: var(--muted); }
    .card { background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 6px 22px 10px;
      margin-bottom: 18px; box-shadow: 0 1px 2px rgba(0,0,0,.04), 0 6px 18px rgba(0,0,0,.04);
      scroll-margin-top: calc(var(--header-height, 56px) + 16px); }
    kept-data-folder, kept-chat-list, .setting, kept-startup, kept-stop, kept-uninstall {
      scroll-margin-top: calc(var(--header-height, 56px) + 16px); }
    .card-head { display: flex; gap: 14px; align-items: flex-start; padding: 14px 0 10px; }
    .card-head .icon { font-size: 24px; line-height: 1; width: 42px; height: 42px; display: grid; place-items: center;
      border-radius: 12px; background: color-mix(in srgb, var(--accent) 12%, var(--card)); flex: none; }
    h2 { margin: 2px 0 2px; font-size: 18px; display: flex; align-items: center; gap: 8px; }
    .card-head p { margin: 0; color: var(--muted); font-size: 13.5px; }
    .count { font-size: 11px; font-weight: 700; background: var(--accent); color: var(--on-accent); border-radius: 999px;
      padding: 1px 7px; }
    details.card > summary { list-style: none; cursor: pointer; display: flex; align-items: center;
      justify-content: space-between; }
    details.card > summary::-webkit-details-marker { display: none; }
    .open-hint { font-size: 12px; color: var(--muted); border: 1px solid var(--line); border-radius: 999px;
      padding: 3px 10px; white-space: nowrap; }
    details.card[open] .open-hint { display: none; }
    .setting { display: grid; grid-template-columns: minmax(0, 1fr) minmax(220px, 360px); gap: 24px; padding: 16px 0;
      border-top: 1px solid var(--line); align-items: start; }
    .setting.changed { box-shadow: inset 3px 0 0 var(--accent); padding-left: 12px; margin-left: -12px; }
    .label { font-weight: 600; font-size: 14.5px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .help { color: var(--muted); font-size: 13px; margin-top: 3px; line-height: 1.45; }
    .meta { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 6px; font-size: 12px; color: var(--muted); }
    .applies { border-radius: 6px; padding: 0 6px; background: var(--bg); } .applies.restart { color: var(--warn); }
    .source { font-size: 11px; font-weight: 600; border-radius: 999px; padding: 1px 8px; }
    .source.page { background: color-mix(in srgb, var(--accent) 14%, var(--card)); color: var(--accent); }
    .source.file { background: var(--bg); color: var(--muted); }
    .reset { font: inherit; font-size: 12px; border: 0; background: none; color: var(--muted);
      text-decoration: underline; cursor: pointer; padding: 0; }
    .reset:hover { color: var(--danger); }
    .control { display: flex; flex-direction: column; align-items: flex-end; gap: 6px; min-width: 0; }
    .control .error { color: var(--danger); font-size: 12.5px; text-align: right; }
    .wide { width: 100%; }
    .mono::part(input), .mono::part(textarea), wa-textarea::part(textarea) { font-family: Consolas, ui-monospace, monospace;
      font-size: 12.5px; }
    .number { display: inline-flex; align-items: center; gap: 8px; }
    .number wa-input { width: 120px; } .number wa-input::part(input) { text-align: right; }
    .unit { color: var(--muted); font-size: 13px; min-width: 56px; }
    .order { list-style: none; margin: 0; padding: 0; width: 100%; display: flex; flex-direction: column; gap: 6px; }
    .order li { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid var(--line);
      border-radius: 10px; background: var(--bg); font-size: 13px; cursor: grab; }
    .order li.dragging { opacity: .5; border-color: var(--accent); }
    .grip { color: var(--muted); } .order-text { color: var(--muted); display: flex; flex-direction: column; min-width: 0; }
    .order-text b { color: var(--text); font-size: 13.5px; }
    .order wa-button { margin-left: auto; flex: none; }
    .module-state { font-size: 12px; } .module-state.ok { color: var(--ok); } .module-state.warn { color: var(--warn); }
    .module-state code { display: block; white-space: pre-wrap; margin-top: 2px; color: var(--text); }
    .samples { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 8px; margin-top: 6px; }
    .sample { border: 1px solid var(--line); border-radius: 8px; padding: 6px; background: var(--card); color: var(--text); }
    .sample img { width: 100%; max-height: 160px; object-fit: contain; display: block; margin-bottom: 4px; }
    .sample pre { white-space: pre-wrap; font: 12px/1.35 inherit; margin: 0 0 4px; max-height: 10em; overflow: auto; }
    .editor { width: 100%; display: flex; flex-direction: column; gap: 8px; }
    .row-item { display: flex; gap: 8px; align-items: center; } .row-item .lang { width: 64px; flex: none; }
    .row-item .text { flex: 1; min-width: 0; }
    .rule { display: flex; flex-direction: column; gap: 6px; padding: 10px; border: 1px solid var(--line);
      border-radius: 12px; min-width: 0; }
    .rule-top { display: flex; gap: 8px; align-items: center; min-width: 0; }
    .rule-top .name { flex: 1; min-width: 0; } .rule-top wa-switch, .remove { flex: none; }
    .rule-top wa-switch { font-size: 12.5px; color: var(--muted); }
    .remove { border: 0; background: none; color: var(--muted); cursor: pointer; font-size: 14px; padding: 4px 6px;
      border-radius: 6px; }
    .remove:hover { color: var(--danger); background: var(--bg); }
    .actions { display: flex; justify-content: space-between; gap: 8px; }
    .test-result { font-size: 12.5px; margin-top: 6px; word-break: break-all; white-space: pre-line; }
    .rule-about { font-size: 12.5px; color: var(--muted); }
    .rule-test { display: flex; flex-direction: column; gap: 4px; }
    .rule-test wa-button { align-self: flex-start; }
    .sample .what { font-size: 12.5px; font-weight: 600; } .sample.warn .what { color: var(--warn); }
    .sample .link { font-size: 11.5px; color: var(--muted); overflow-wrap: anywhere; }
    .known { margin-top: 6px; border-top: 1px solid var(--line); padding-top: 8px; }
    .known > summary { cursor: pointer; font-size: 13px; font-weight: 600; padding: 4px 0; }
    .setting.wide-setting { grid-template-columns: 1fr; gap: 10px; }
    .setting.wide-setting .control { align-items: stretch; }
    .known-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(280px, 1fr)); gap: 8px; margin-top: 6px;
      align-items: start; }
    .known-item { padding: 10px; border: 1px solid var(--line); border-radius: 12px; display: flex; flex-direction: column;
      gap: 4px; min-width: 0; }
    .known-item.gone { opacity: .75; border-style: dashed; }
    .known-top { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
    .known-top b { font-size: 13.5px; } .known-top .site { font-size: 12px; color: var(--muted); }
    .known-top .push { margin-left: auto; display: flex; gap: 6px; align-items: center; }
    .verdict { font-size: 11px; font-weight: 700; border-radius: 999px; padding: 1px 8px; }
    .verdict.works { background: color-mix(in srgb, var(--ok) 16%, var(--card)); color: var(--ok); }
    .verdict.nothing { background: var(--bg); color: var(--danger); }
    .verdict.untried { background: var(--bg); color: var(--muted); }
    .in-use { font-size: 12px; color: var(--ok); font-weight: 600; }
    .health-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 10px;
      padding: 4px 0 12px; align-items: start; }
    .health-item { display: flex; gap: 10px; padding: 10px 12px; border-radius: 12px; background: var(--bg);
      align-items: flex-start; }
    .health-item.fixable { grid-column: 1 / -1; }
    .dot { width: 10px; height: 10px; border-radius: 50%; margin-top: 5px; flex: none; background: var(--line); }
    .ok .dot { background: var(--ok); } .warn .dot { background: #e0a400; }
    .health-text { flex: 1; min-width: 0; } .what { display: block; font-size: 13.5px; }
    .detail { display: block; font-size: 12.5px; color: var(--muted); overflow-wrap: anywhere; }
    .fix { margin-top: 8px; font-size: 12.5px; color: var(--muted); }
    .fix pre { margin: 4px 0 0; padding: 8px 10px; border-radius: 8px; background: var(--card);
      border: 1px solid var(--line); color: var(--text); font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere;
      user-select: all; }
    details.more { border-top: 1px solid var(--line); }
    details.more > summary { cursor: pointer; padding: 12px 0; color: var(--muted); font-size: 13px; }
    .toast { position: fixed; left: 50%; bottom: calc(24px + env(safe-area-inset-bottom, 0px));
      transform: translateX(-50%); background: var(--text); color: var(--bg); padding: 9px 16px; border-radius: 10px;
      font-size: 13.5px; box-shadow: 0 8px 24px rgba(0,0,0,.2); z-index: 20; }
    .toast.error { background: var(--danger); color: #fff; }
    @media (max-width: 900px) { .layout { grid-template-columns: 1fr; } nav { display: none; } .side { position: static; } }
  `;

  constructor() {
    super();
    this.data = null;
    this.health = null;
    this.errors = {};
    this.toast = null;
    this.modules = {};   // 'point/key' -> the module's check or test
    this.testing = '';   // 'point/key' being tested
    this.drafts = {};    // name -> the order, rules or languages being edited, before Save
    this.mirrors = '';   // what the mirror tester found
    this.mirrorLink = '';     // the link typed in the tester: a mirror's Test asks about it instead of the archive's
    this.mirrorChecks = {};   // mirror name -> its Test (/api/mirror-check, D088)
    this.mirrorTesting = '';  // the mirror being tested
    this.dragging = null;
  }

  connectedCallback() {
    super.connectedCallback();
    this.load();
    this.spyFrame = 0;
    this.onScroll = () => { if (!this.spyFrame) this.spyFrame = requestAnimationFrame(() => this.spy()); };
    window.addEventListener('scroll', this.onScroll, { passive: true });
    window.addEventListener('resize', this.onScroll, { passive: true });
    this.onHash = () => {  // a link to a part of this page (D168): lit while the page glides there
      this.spyHold = Date.now() + 1200;
      this.goTo(location.hash.slice(1));
    };
    window.addEventListener('hashchange', this.onHash);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    clearTimeout(this.toastTimer);
    clearTimeout(this.testTimer);
    window.removeEventListener('scroll', this.onScroll);
    window.removeEventListener('resize', this.onScroll);
    window.removeEventListener('hashchange', this.onHash);
  }

  updated() {
    if (this.current === undefined && this.data) this.spy();  // the first paint: which section shows
  }

  /** An element of the page by its id: in the page, or in one of its parts (Data and models, Chats). */
  find(id) {
    if (!id) return null;
    const here = this.renderRoot.getElementById(id);
    if (here) return here;
    for (const part of this.renderRoot.querySelectorAll('.main [id]')) {
      const inside = part.shadowRoot && part.shadowRoot.getElementById(id);
      if (inside) return inside;
    }
    return null;
  }

  /** The section (its key, as the side list names it) a place is in, or is: '' for none. */
  sectionOf(id) {
    const sections = this.data ? this.data.sections : [];
    if (['data', 'chats'].includes(id) || sections.some(s => s.key === id)) return id;
    const holding = sections.find(s => s.settings.some(x => `s-${x.name}` === id));
    if (holding) return holding.key;
    return ['data', 'chats'].find(key => this.placesOf(key).some(p => p.id === id)) || '';
  }

  /** A section's places with an address, in its order: [{id, title}]; a folded one's settings too. */
  placesOf(id) {
    const section = this.data && this.data.sections.find(s => s.key === id);
    if (section) return this.matching(section).map(s => ({ id: `s-${s.name}`, title: s.label }));
    const el = this.find(id);
    const root = el && (el.shadowRoot || el);
    return root ? [...root.querySelectorAll('[data-place]')].map(p => ({ id: p.id, title: p.dataset.place })) : [];
  }

  /** The section being read (the last one whose top has passed under the bar; the last one at the page's end), and
   * the deepest of its places the reader has passed, kept in the address as they scroll (the user: "when i scroll
   * setting url should update automatically"; replaceState: no history entry for each). */
  spy() {
    this.spyFrame = 0;
    if (this.spyHold && Date.now() < this.spyHold) return;
    const ids = [...this.renderRoot.querySelectorAll('nav a.section')].map(a => a.getAttribute('href').slice(1));
    const bar = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--header-height')) || 56;
    const line = Math.max(bar + 40, window.innerHeight / 3);  // a heading in the top third is the one being read
    const passed = (el, at = line) => el && el.getClientRects().length && el.getBoundingClientRect().top <= at;
    const top = bar + 24;  // the place read is the one at the view's top, where a link to it lands (scroll-margin)
    let current = ids[0] || '';
    let place = '';
    for (const id of ids) {
      if (passed(this.find(id))) { current = id; place = id; }
    }
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4) {
      current = ids.at(-1) || current;
      place = current;
    }
    const subs = this.placesOf(current);
    if (place === current) for (const sub of subs) if (passed(this.find(sub.id), top)) place = sub.id;
    if (window.scrollY < 8) place = '';  // the page's top: no place
    this.current = current;
    this.place = place;
    if (subs.map(s => s.id).join() !== (this.subs || []).map(s => s.id).join()) this.subs = subs;
    const hash = place ? `#${place}` : '';
    if (this.arrived && location.hash !== hash) history.replaceState(history.state, '', `${location.pathname}${location.search}${hash}`);
  }

  async load() {
    const found = await getJSON('/api/settings');
    if (found.error) { this.say(found.error, true); return; }
    this.data = found;
    await this.updateComplete;
    if (location.hash) this.spyHold = Date.now() + 1200;  // lit at once, while the page glides there
    this.goTo(location.hash.slice(1));
    this.holdInView(location.hash.slice(1));
    this.arrived = true;  // from here the address follows the scroll: before, it would lose the place opened
    getJSON('/api/settings/health').then(items => { this.health = items.error ? [{ what: 'This PC', state: 'warn',
      detail: items.error }] : items; });
    for (const s of this.all()) {  // each module's local check at once; no site is asked before Test
      if (s.kind !== 'order') continue;
      for (const [key] of s.options) this.check(s.name, key, false);
    }
  }

  all() {
    return this.data ? this.data.sections.flatMap(section => section.settings) : [];
  }

  /** Scroll to a section, setting or part by its id, opening the folds it is in. */
  goTo(id) {
    const target = this.find(id);
    if (!target) return;
    if (target.tagName === 'DETAILS') target.open = true;
    for (let fold = target.parentElement && target.parentElement.closest('details'); fold;
      fold = fold.parentElement && fold.parentElement.closest('details')) fold.open = true;
    const section = this.sectionOf(id);
    if (section) {
      this.current = section;
      this.subs = this.placesOf(section);
    }
    this.place = id;
    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /** Keep the place the page was opened at in view while the parts above it draw (Data and models, Chats, This PC
   * come a moment later and pushed it 2,000 px down), for 4 s or until the reader scrolls themselves. */
  holdInView(id) {
    const main = this.renderRoot.querySelector('.main');
    if (!id || !main || !window.ResizeObserver) return;
    const own = ['wheel', 'keydown', 'touchstart', 'mousedown'];
    const observer = new ResizeObserver(() => {
      const target = this.find(id);
      if (!target) return;
      this.spyHold = Date.now() + 600;
      target.scrollIntoView({ block: 'start' });
    });
    const stop = () => {
      observer.disconnect();
      for (const kind of own) window.removeEventListener(kind, stop);
    };
    observer.observe(main);
    for (const kind of own) window.addEventListener(kind, stop, { passive: true });
    setTimeout(stop, 4000);
  }

  /** A click on a place's link: its address set at once (no history entry), the place lit while the page glides
   * there (the last ones end the page). */
  jump(e, id) {
    e.preventDefault();
    history.replaceState(history.state, '', `${location.pathname}${location.search}#${id}`);
    this.spyHold = Date.now() + 1200;
    this.goTo(id);
  }

  say(text, error = false) {
    this.toast = { text, error };
    clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => { this.toast = null; }, error ? 5000 : 2200);
  }

  /** Post one change (or a reset); draw the setting's new state in place. */
  async save(s, value, reset = false) {
    const answer = await post('/api/settings', reset ? { name: s.name, reset: true } : { name: s.name, value });
    if (answer.error) {
      this.errors = { ...this.errors, [s.name]: answer.error };
      this.say(answer.error, true);
      return false;
    }
    const { applies, ...st } = answer;
    s.state = st;
    const { [s.name]: _, ...errors } = this.errors;
    this.errors = errors;
    if (s.kind !== 'order' || reset) {
      const { [s.name]: __, ...drafts } = this.drafts;
      this.drafts = drafts;
    }
    this.data = { ...this.data };
    this.say(`${reset ? 'Reset' : 'Saved'} · ${APPLIES_SAID[applies]}`);
    return true;
  }

  // ---- modules (D068): each one's check beside it; Test runs it now (one that asks a site asks it now) ----

  async check(point, key, live) {
    const id = `${point}/${key}`;
    if (live) this.testing = id;
    const found = await getJSON(`/api/modules/test?point=${encodeURIComponent(point)}&key=${encodeURIComponent(key)}`
                                + (live ? '&live=1' : ''));
    if (live) this.testing = '';
    this.modules = { ...this.modules, [id]: found.error ? { state: 'warn', detail: found.error } : found };
  }

  renderModule(point, key) {
    const found = this.modules[`${point}/${key}`];
    if (!found) return nothing;
    return html`<span class="module-state ${found.state || ''}">${MODULE_MARK[found.state] || ''}${linked(found.detail) || ''}
      ${(found.commands || []).map(command => html`<code>${command}</code>`)}
      ${found.samples && found.samples.length ? html`<div class="samples">${found.samples.map(sample => html`
        <div class="sample"><img src=${sample.url} loading="lazy" alt="">
          <pre>${sample.text || '(no text)'}</pre>
          <div class="muted">${sample.description ? `${sample.description} · ` : ''}${sample.seconds} s${
            sample.cut === 'limit' ? ' · its text is longer than the answer limit: the rest is not read'
              : sample.cut ? ' · a loop was cut' : ''}</div></div>`)}</div>` : nothing}</span>`;
  }

  // ---- ordered modules: drag to reorder, switch off to skip ----

  savedOrder(s) {  // the ones in use, in their order, then the others
    const on = s.state.value;
    return [...on, ...s.options.map(([key]) => key).filter(key => !on.includes(key))];
  }

  orderOf(s) {
    return this.drafts[s.name] || this.savedOrder(s);
  }

  saveOrder(s, keys, on) {
    this.drafts = { ...this.drafts, [s.name]: keys };
    return this.save(s, keys.filter(key => on.includes(key)));
  }

  dragOver(e, s, key) {
    const from = this.dragging;
    if (!from || from.name !== s.name || from.key === key) return;
    e.preventDefault();
    const box = e.currentTarget.getBoundingClientRect();
    const keys = this.orderOf(s).filter(k => k !== from.key);
    keys.splice(keys.indexOf(key) + (e.clientY < box.top + box.height / 2 ? 0 : 1), 0, from.key);
    this.drafts = { ...this.drafts, [s.name]: keys };
  }

  dragEnd(s) {
    if (!this.dragging) return;
    this.dragging = null;
    const keys = this.orderOf(s);
    if (keys.join() !== this.savedOrder(s).join()) this.saveOrder(s, keys, s.state.value);
  }

  renderOrder(s) {
    const on = s.state.value;
    const names = Object.fromEntries(s.options.map(([key, title, about]) => [key, [title, about]]));
    const keys = this.orderOf(s);
    return html`<ol class="order">${keys.map(key => html`
      <li draggable="true" class=${this.dragging && this.dragging.key === key && this.dragging.name === s.name ? 'dragging' : ''}
        @dragstart=${e => { this.dragging = { name: s.name, key }; e.dataTransfer.effectAllowed = 'move'; }}
        @dragover=${e => this.dragOver(e, s, key)} @dragend=${() => this.dragEnd(s)}>
        <span class="grip">⠿</span>
        <wa-switch size="s" .checked=${live(on.includes(key))} title="use it"
          @change=${e => this.saveOrder(s, keys, e.target.checked ? [...on, key] : on.filter(k => k !== key))}></wa-switch>
        <span class="order-text"><b>${names[key][0]}</b><span>${names[key][1]}</span>${this.renderModule(s.name, key)}</span>
        <wa-button size="s" appearance="outlined" ?loading=${this.testing === `${s.name}/${key}`}
          title="check that it can run here (a module that asks a site asks it now)"
          @click=${() => this.check(s.name, key, true)}>Test</wa-button>
      </li>`)}</ol>`;
  }

  // ---- list editors: translations and mirrors, saved together ----

  draftOf(s) {  // made once from the saved value (kept quietly: no redraw), dropped when saved or reset
    if (!this.drafts[s.name]) this.drafts[s.name] = s.state.value.map(withId);
    return this.drafts[s.name];
  }

  editDraft(s, rows) {
    this.drafts = { ...this.drafts, [s.name]: rows };
  }

  setField(s, row, field, value) {
    row[field] = value;
    this.editDraft(s, [...this.draftOf(s)]);
  }

  saveRows(s) {
    const rows = this.draftOf(s).map(({ _id, ...row }) => row);
    const value = s.kind === 'translations'
      ? rows.map(t => ({ language: t.language.trim(), label: t.label.trim() })).filter(t => t.language)
      : rows.map(r => ({ name: r.name.trim(), match: r.match.trim(), mirror: r.mirror.trim(),
                         refresh_original: !!r.refresh_original })).filter(r => r.name || r.match || r.mirror);
    this.save(s, value);
  }

  renderRows(s) {
    const rows = this.draftOf(s);
    const field = (row, name, extra = {}) => html`<wa-input size="s" class=${extra.cls || ''}
      .value=${live(row[name] || '')} placeholder=${extra.placeholder || ''} maxlength=${extra.max || nothing}
      spellcheck="false" @input=${e => { row[name] = e.target.value; this.editDraft(s, [...rows]); }}></wa-input>`;
    const remove = row => html`<button type="button" class="remove" title="remove"
      @click=${() => this.editDraft(s, rows.filter(r => r !== row))}>✕</button>`;
    const body = s.kind === 'translations'
      ? repeat(rows, r => r._id, row => html`<div class="row-item">
          ${field(row, 'language', { cls: 'lang', placeholder: 'ru', max: 2 })}
          ${field(row, 'label', { cls: 'text', placeholder: '🇷🇺 Russian' })}${remove(row)}</div>`)
      : repeat(rows, r => r._id, row => html`<div class="rule">
          <div class="rule-top">${field(row, 'name', { cls: 'name', placeholder: 'Name' })}
            <wa-switch size="s" .checked=${live(!!row.refresh_original)}
              @change=${e => this.setField(s, row, 'refresh_original', e.target.checked)}>also refresh the original</wa-switch>
            ${remove(row)}</div>
          ${this.aboutRule(s, row)}
          ${field(row, 'match', { cls: 'mono', placeholder: 'pattern with named groups' })}
          ${field(row, 'mirror', { cls: 'mono', placeholder: 'https://mirror.example/{user}/status/{id}' })}
          ${this.renderMirrorTest(s, row.name, this.savedRule(s, row))}</div>`);
    const fresh = s.kind === 'translations' ? { language: '', label: '' }
      : { name: '', match: '', mirror: '', refresh_original: false };
    return html`<div class="editor">${body}
      <div class="actions">
        <wa-button size="s" appearance="outlined" @click=${() => this.editDraft(s, [...rows, withId(fresh)])}>
          + Add ${s.kind === 'translations' ? 'a language' : 'a mirror'}</wa-button>
        <wa-button size="s" variant="brand" @click=${() => this.saveRows(s)}>Save</wa-button></div>
      ${s.kind === 'mirrors' ? html`<div>
        <wa-input size="s" class="mono" placeholder="Try a link: https://x.com/someone/status/1111" spellcheck="false"
          @input=${e => this.testMirror(e.target.value)}></wa-input>
        <div class="test-result muted">${this.mirrors}</div></div>
        ${this.renderKnown(s, rows)}` : nothing}</div>`;
  }

  // ---- copies in Telegram: sets, each a primary chat and the chats to clean (D258) ----

  renderSets(s) {
    const rows = this.draftOf(s);
    const chats = s.chats || [];
    const options = except => chats.filter(([id]) => !except.includes(id))
      .map(([id, title]) => html`<wa-option value=${String(id)}>${title}</wa-option>`);
    const body = repeat(rows, r => r._id, row => html`<div class="rule">
      <div class="rule-top"><wa-input size="s" class="name" .value=${live(row.name || '')} placeholder="Name"
        spellcheck="false" @input=${e => this.setField(s, row, 'name', e.target.value)}></wa-input>
        <button type="button" class="remove" title="remove this set"
          @click=${() => this.editDraft(s, rows.filter(r => r !== row))}>✕</button></div>
      <wa-select size="s" class="wide" label="Primary: its messages stay" placeholder="choose a chat" with-clear
        .value=${live(row.primary ? String(row.primary) : '')}
        @change=${e => this.setField(s, row, 'primary', e.target.value ? Number(e.target.value) : null)}>
        ${options(row.clean || [])}</wa-select>
      <wa-select size="s" class="wide" label="To clean: their copies go" placeholder="choose chats" multiple with-clear
        .value=${live((row.clean || []).map(String))}
        @change=${e => this.setField(s, row, 'clean', (e.target.value || []).map(Number))}>
        ${options(row.primary ? [row.primary] : [])}</wa-select></div>`);
    return html`<div class="editor">${body}
      <div class="actions">
        <wa-button size="s" appearance="outlined"
          @click=${() => this.editDraft(s, [...rows, withId({ name: '', primary: null, clean: [] })])}>+ Add a set</wa-button>
        <wa-button size="s" variant="brand" @click=${() => this.save(s, this.draftOf(s).map(({ _id, ...r }) => r)
          .filter(r => r.name || r.primary || (r.clean || []).length))}>Save</wa-button></div></div>`;
  }

  // ---- your own look: CSS rules, each for what its selector finds (Q317, Q318) ----

  renderStyles(s) {
    const rows = this.draftOf(s);
    const add = preset => this.editDraft(s, [...rows, withId({ on: true, ...preset })]);
    const body = repeat(rows, r => r._id, row => html`<div class="rule">
      <div class="rule-top"><wa-input size="s" class="name" .value=${live(row.name || '')} placeholder="What it is for"
        spellcheck="false" @input=${e => this.setField(s, row, 'name', e.target.value)}></wa-input>
        <wa-switch size="s" .checked=${live(row.on !== false)}
          @change=${e => this.setField(s, row, 'on', e.target.checked)}>on</wa-switch>
        <button type="button" class="remove" title="remove this rule"
          @click=${() => this.editDraft(s, rows.filter(r => r !== row))}>✕</button></div>
      <wa-input size="s" class="mono" .value=${live(row.selector || '')} placeholder='.link-preview[data-site="Example"] .lp-media'
        spellcheck="false" @input=${e => this.setField(s, row, 'selector', e.target.value)}></wa-input>
      <wa-textarea class="mono" rows="3" resize="vertical" .value=${live(row.css || '')} placeholder="display: none;"
        spellcheck="false" @input=${e => this.setField(s, row, 'css', e.target.value)}></wa-textarea></div>`);
    return html`<div class="editor">${body}
      <div class="actions">
        <wa-select size="s" class="wide" placeholder="+ Add a typical rule" .value=${live('')}
          @change=${e => { const p = (s.presets || [])[Number(e.target.value)]; if (p) add({ ...p }); e.target.value = ''; }}>
          ${(s.presets || []).map((p, i) => html`<wa-option value=${String(i)}>${p.name}</wa-option>`)}</wa-select>
        <wa-button size="s" appearance="outlined" @click=${() => add({ name: '', selector: '', css: '' })}>+ Add an empty rule</wa-button>
        <wa-button size="s" variant="brand" @click=${() => this.save(s, this.draftOf(s).map(({ _id, ...r }) => r)
          .filter(r => r.selector || r.css))}>Save</wa-button></div>
      <p class="muted">A page shows the rules when it is opened again.</p></div>`;
  }

  // ---- mirrors: what each known one gives, and a Test through Telegram (D088) ----

  knownOf(s, row) {  // the catalog's entry for a rule: same mirror address
    return (s.known || []).find(k => k.mirror === (row.mirror || '').trim());
  }

  aboutRule(s, row) {
    const known = this.knownOf(s, row);
    return known ? html`<div class="rule-about">${known.site}: ${known.gives}</div>` : nothing;
  }

  savedRule(s, row) {  // a Test asks about the saved list: an edited, unsaved rule is saved first
    return s.state.value.some(r => r.name === row.name && r.match === row.match && r.mirror === row.mirror);
  }

  async checkMirror(name) {
    this.mirrorTesting = name;
    const link = this.mirrorLink.trim();
    const found = await getJSON(`/api/mirror-check?name=${encodeURIComponent(name)}`
                                + (link ? `&url=${encodeURIComponent(link)}` : ''));
    this.mirrorTesting = '';
    this.mirrorChecks = { ...this.mirrorChecks, [name]: found.error ? { state: 'warn', detail: found.error } : found };
  }

  renderMirrorTest(s, name, saved = true) {
    if (!name || !name.trim()) return nothing;
    const found = this.mirrorChecks[name];
    const busy = this.mirrorTesting === name;
    return html`<div class="rule-test">
      <wa-button size="s" appearance="outlined" ?loading=${busy} ?disabled=${!saved || Boolean(this.mirrorTesting)}
        title=${saved ? 'Ask Telegram for this mirror\'s preview of three links from your archive (or of the link '
                        + 'typed below)' : 'Save the list first'}
        @click=${() => this.checkMirror(name)}>Test</wa-button>
      ${busy ? html`<span class="module-state">asking Telegram… a site that does not answer takes two minutes</span>`
        : nothing}
      ${found ? html`<span class="module-state ${found.state || ''}">${MODULE_MARK[found.state] || ''}${linked(found.detail)}</span>
        ${found.samples && found.samples.length ? html`<div class="samples">${found.samples.map(sample => html`
          <div class="sample ${sample.state}">
            ${sample.thumb ? html`<img src=${sample.thumb} alt="">` : nothing}
            <div class="what">${sample.what}</div>
            ${sample.title ? html`<div><b>${sample.title}</b></div>` : nothing}
            ${sample.caption ? html`<pre>${sample.caption}</pre>` : nothing}
            <div class="link">${sample.mirror} · ${sample.seconds} s</div></div>`)}</div>` : nothing}`
        : nothing}</div>`;
  }

  renderKnown(s, rows) {
    const known = s.known || [];
    if (!known.length) return nothing;
    const inUse = k => rows.some(r => (r.mirror || '').trim() === k.mirror);
    const verdict = k => k.works === true ? html`<span class="verdict works">works</span>`
      : k.works === false ? html`<span class="verdict nothing">gives nothing</span>`
      : html`<span class="verdict untried">not tried yet</span>`;
    const add = k => this.editDraft(s, [...rows, withId({ name: k.name, match: k.match, mirror: k.mirror,
                                                         refresh_original: k.refresh_original })]);
    return html`<details class="known" open><summary>Known mirrors (${known.length})</summary>
      <div class="help">Each one as kept found it through Telegram${known.some(k => k.checked)
        ? ' (the day it was tried)' : ''}. Add puts it in the list above; Save keeps it. Test asks Telegram now.</div>
      <div class="known-list">${known.map(k => html`
        <div class="known-item ${k.works === false ? 'gone' : ''}">
          <div class="known-top"><b>${k.name}</b>${verdict(k)}
            <span class="site">${k.site}${k.checked ? ` · ${k.checked}` : ''}</span>
            <span class="push">${inUse(k) ? html`<span class="in-use">✓ in use</span>`
              : k.works === false ? nothing
              : html`<wa-button size="s" appearance="outlined" @click=${() => add(k)}>Add</wa-button>`}</span></div>
          <div class="rule-about">${k.gives}</div>
          <div class="link mono rule-about">${k.mirror}</div>
          ${this.renderMirrorTest(s, k.name)}</div>`)}</div></details>`;
  }

  testMirror(url) {
    this.mirrorLink = url;
    clearTimeout(this.testTimer);
    this.testTimer = setTimeout(async () => {
      if (!url.trim()) { this.mirrors = ''; return; }
      const found = await getJSON(`/api/mirror-test?url=${encodeURIComponent(url.trim())}`);
      this.mirrors = found.error ? found.error : found.length
        ? found.map(f => `${f.rule}: ${f.mirror}`).join('\n') : 'No rule matches this link.';
    }, 250);
  }

  // ---- one setting ----

  renderControl(s) {
    const value = s.state.value;
    const set = v => this.save(s, v);
    switch (s.kind) {
      case 'bool':
        return html`<wa-switch .checked=${live(value)} @change=${e => set(e.target.checked)}></wa-switch>`;
      case 'choice':
        if (s.choices.length <= 3) {
          return html`<wa-radio-group orientation="horizontal" size="s" .value=${live(value)}
            @change=${e => set(e.target.value)}>${s.choices.map(([key, label]) => html`
            <wa-radio appearance="button" value=${key}>${label}</wa-radio>`)}</wa-radio-group>`;
        }
      // falls through: a longer list is a select
      case 'gpu':
        return html`<wa-select size="s" class="wide" .value=${live(String(value))}
          @change=${e => set(s.kind === 'gpu' ? parseInt(e.target.value, 10) : e.target.value)}>
          ${s.choices.map(([key, label]) => html`<wa-option value=${String(key)}>${label}</wa-option>`)}</wa-select>`;
      case 'int': case 'float': case 'bytes': {
        const scale = s.scale || 1;
        const shown = n => String(Number((n / scale).toPrecision(12)));
        return html`<span class="number"><wa-input size="s" type="number" .value=${live(shown(value))}
          min=${shown(s.min ?? 0)} max=${shown(s.max ?? 1e12)} step=${s.step ?? (s.kind === 'bytes' ? 'any' : 1)}
          @change=${e => { const n = parseFloat(e.target.value) * scale;
                           set(s.kind === 'float' ? n : Math.round(n)); }}></wa-input>
          <span class="unit">${s.unit || ''}</span></span>`;
      }
      case 'text':
        return html`<wa-input size="s" class="wide" .value=${live(value)} placeholder=${s.placeholder || ''}
          spellcheck="false" @change=${e => set(e.target.value)}></wa-input>`;
      case 'prompt':
        return html`<wa-textarea class="wide" rows=${s.rows || 3} resize="vertical" .value=${live(value)} spellcheck="false"
          @change=${e => set(e.target.value)}></wa-textarea>`;
      case 'list':
        return html`<wa-input size="s" class="wide" .value=${live(value.join(', '))} placeholder=${s.placeholder || ''}
          spellcheck="false" @change=${e => set(e.target.value.split(',').map(v => v.trim()).filter(Boolean))}></wa-input>`;
      case 'order':
        return this.renderOrder(s);
      case 'translations': case 'mirrors':
        return this.renderRows(s);
      case 'copy_sets':
        return this.renderSets(s);
      case 'styles':
        return this.renderStyles(s);
      default:
        return html`${JSON.stringify(value)}`;
    }
  }

  renderBadge(s) {
    const st = s.state;
    const fileName = (this.data.files.find(f => f.key === st.file) || {}).label || 'settings.toml';
    if (st.source === 'page') {
      return html`<span class="source page" title="changed in this page on ${localTime(st.set_at)}"
        >changed</span><button type="button" class="reset" title="drop this change: back to ${
        st.in_file ? fileName : 'the default'}" @click=${() => this.save(s, null, true)}>Reset</button>`;
    }
    if (st.source === 'file') return html`<span class="source file" title="set in ${fileName}">from ${fileName}</span>`;
    return nothing;
  }

  renderSetting(s) {
    const error = this.errors[s.name];
    const wide = ['mirrors', 'copy_sets', 'styles'].includes(s.kind) ? 'wide-setting' : '';  // the rules and the known mirrors need the width
    return html`<div class="setting ${s.state.source === 'page' ? 'changed' : ''} ${wide}" id="s-${s.name}"
      data-name=${s.name}>
      <div class="about"><div class="label">${s.label}<a class="anchor" href="#s-${s.name}"
        title="this setting's address" @click=${e => this.jump(e, `s-${s.name}`)}>#</a>${this.renderBadge(s)}</div>
        <div class="help">${linked(s.help)}</div>
        <div class="meta"><span>default: ${s.default_text}</span>
          <span class="applies ${s.applies}">${this.data.applies[s.applies]}</span></div></div>
      <div class="control">${this.renderControl(s)}${error ? html`<div class="error">${error}</div>` : nothing}</div>
    </div>`;
  }

  // ---- the page ----

  changedIn(section) {
    return section.settings.filter(s => s.state.source === 'page').length;
  }

  // ---- search (the user, 2026-12-23: "you should have search in configs"): every word of it in a setting's name,
  // help, key, default or choices; a section's own title or description matching shows all of it

  words() {
    return (this.query || '').toLowerCase().split(/\s+/).filter(Boolean);
  }

  matching(section) {
    const words = this.words();
    if (!words.length) return section.settings;
    const has = text => words.every(w => text.toLowerCase().includes(w));
    if (has(`${section.title} ${section.about}`)) return section.settings;
    return section.settings.filter(s => has([s.label, s.help, s.name, s.default_text,
      ...(s.options || []).map(o => (Array.isArray(o) ? o.join(' ') : String(o))),
      ...Object.values(s.choices || {})].join(' ')));
  }

  renderSection(section) {
    const shown = this.matching(section);
    if (!shown.length) return nothing;
    const searching = this.words().length > 0;
    const count = this.changedIn(section);
    const badge = count ? html`<span class="count" title="changed in this page">${count}</span>` : nothing;
    const head = html`<div class="card-head"><span class="icon">${section.icon}</span>
      <div><h2>${section.title}<a class="anchor" href="#${section.key}" title="this section's address"
        @click=${e => this.jump(e, section.key)}>#</a>${badge}</h2><p>${linked(section.about)}</p></div></div>`;
    const plain = shown.filter(s => searching || !s.advanced);  // a search shows the rarely changed ones it finds
    const folded = shown.filter(s => !searching && s.advanced);
    const rows = html`${plain.map(s => this.renderSetting(s))}${folded.length ? html`<details class="more">
      <summary>More: ${folded.length} rarely changed</summary>${folded.map(s => this.renderSetting(s))}</details>` : nothing}`;
    if (section.advanced) {  // folded until opened (opened when it holds a change, or a search finds in it)
      return html`<details class="card" id=${section.key} ?open=${count > 0 || searching}><summary>${head}
        <span class="open-hint">Advanced · show</span></summary>${rows}</details>`;
    }
    return html`<section class="card" id=${section.key}>${head}${rows}</section>`;
  }

  renderHealth() {
    if (!this.health) return html`<div class="muted">checking…</div>`;
    return this.health.map(item => {
      const fixable = item.commands && item.commands.length;
      return html`<div class="health-item ${item.state} ${fixable ? 'fixable' : ''}"><span class="dot"></span>
        <div class="health-text"><b class="what">${item.what}</b><span class="detail">${linked(item.detail)}</span>
          ${fixable ? html`<div class="fix">To fix it, run in ${item.where}:<pre>${item.commands.join('\n')}</pre>
            <wa-copy-button .value=${item.commands.join('\n')} copy-label="Copy the lines"></wa-copy-button></div>` : nothing}
        </div></div>`;
    });
  }

  render() {
    if (!this.data) {
      return this.toast ? html`<p class="toast error">${this.toast.text}</p>` : html`<p class="muted">Loading the settings…</p>`;
    }
    const changes = this.all().filter(s => s.state.source === 'page').length;
    const searching = this.words().length > 0;
    const found = this.data.sections.filter(section => this.matching(section).length);
    const jump = (e, id) => this.jump(e, id);
    const subs = searching ? [] : this.subs || [];
    const under = key => key === this.current ? subs.map(p => html`<a class="sub ${p.id === this.place ? 'here' : ''}"
      href="#${p.id}" @click=${e => jump(e, p.id)}>${p.title}</a>`) : nothing;
    return html`<div class="layout">
      <div class="side">
      <wa-input class="find" type="search" size="s" placeholder="Search the settings" with-clear
        .value=${this.query || ''} @input=${e => { this.query = e.target.value; }}
        @wa-clear=${() => { this.query = ''; }}></wa-input>
      <nav>${searching ? nothing : html`<a href="#data" class="section ${this.current === 'data' ? 'current' : ''}"
          @click=${e => jump(e, 'data')} aria-current=${this.current === 'data' ? 'true' : 'false'}><span>🗂</span>Data and
          models</a>${under('data')}
        <a href="#chats" class="section ${this.current === 'chats' ? 'current' : ''}" @click=${e => jump(e, 'chats')}
          aria-current=${this.current === 'chats' ? 'true' : 'false'}><span>💬</span>Chats</a>${under('chats')}`}
        ${found.map(section => {
          const count = this.changedIn(section);
          return html`<a href="#${section.key}" class="section ${this.current === section.key ? 'current' : ''}"
            aria-current=${this.current === section.key ? 'true' : 'false'}
            @click=${e => jump(e, section.key)}><span>${section.icon}</span>${section.title}${
            count ? html`<span class="count" title="changed in this page">${count}</span>` : nothing}</a>${
            under(section.key)}`;
        })}</nav></div>
      <div class="main">
        <h1>Settings</h1>
        <p class="muted">Changes save as you make them and are kept in the archive; the settings files are never
          written. Each value says when it takes effect. New to kept? The <a href="/setup">setup guide</a> walks
          through the essentials.</p>
        <div class="layers"><span class="layer">Built-in defaults</span><span class="arrow">›</span>
          ${this.data.files.map(f => html`<span class="layer ${f.exists ? '' : 'off'}" title=${f.path}>${f.label}${
            f.exists ? '' : ' (none: optional)'}</span><span class="arrow">›</span>`)}
          <span class="layer top">this page · ${changes} change${changes === 1 ? '' : 's'}</span></div>
        <div ?hidden=${searching}>  <!-- while searching, only the settings that match -->
        <section class="card" id="health"><div class="card-head"><span class="icon">🩺</span>
          <div><h2>This PC</h2><p>What the settings depend on.</p></div></div>
          <div class="health-list">${this.renderHealth()}</div></section>
        <kept-data-folder id="data"></kept-data-folder>
        <kept-chat-list id="chats"></kept-chat-list></div>
        ${this.data.sections.map(section => this.renderSection(section))}
        ${searching && !found.length ? html`<p class="muted found-none">No setting matches “${this.query}”.</p>` : nothing}
        <div ?hidden=${searching}><kept-startup id="startup"></kept-startup><kept-stop id="stop"></kept-stop><kept-uninstall
          id="remove"></kept-uninstall></div>
      </div></div>
      ${this.toast ? html`<div class="toast ${this.toast.error ? 'error' : ''}" role="status">${this.toast.text}</div>` : nothing}`;
  }
}

customElements.define('kept-settings', KeptSettings);
