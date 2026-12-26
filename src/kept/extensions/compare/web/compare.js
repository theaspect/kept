// <kept-compare>: a folder on this PC against the archive, as a tree (/compare, D116; the user: "a tree-like list of
// files so I can remove them from the folder and keep them in kept; think of GitHub's diff"). Each file: in kept (the
// same bytes), similar to a picture in kept, or not in kept. It is for removing what kept has (the user, 2026-12-24:
// "it's not about comparison between the files, it's about removing what [is] kept", Q209): copies inside the folder
// are not a kind of their own. Ticked files go to the Recycle Bin, checked again by the viewer first; a file not in
// kept never goes.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';
import { localDay, localTime } from '@kept/when.js';
import { exact, short } from '@kept/numbers.js';

const size = bytes => {  // as units.size says it: one decimal below 100, none above (885 KB, 15.5 GB)
  for (const [unit, n] of [['TB', 1e12], ['GB', 1e9], ['MB', 1e6], ['KB', 1e3]]) {
    if (bytes >= n) return `${(bytes / n).toFixed(bytes / n < 100 ? 1 : 0)} ${unit}`;
  }
  return `${bytes || 0} B`;
};
const count = n => (n || 0).toLocaleString('en-US');
const STATES = {
  // what each means for the file in the folder (Q205; the user: "naming is unclear")
  // facts about each file, nothing implying the folder is meant for kept (the user: "be clear in wording. i put a
  // folder downloads that isn't related to kept and not meant to be archived")
  kept: ['✓', 'in kept', 'the same file is in kept too: safe to delete here'],
  looks: ['≈', 'similar', 'a resized or re-saved copy of a picture in kept: look before deleting'],
  only: ['•', 'not in kept', 'kept has no copy: never moved to the Recycle Bin'],
};
// a file's preview, by its name: kept's copy of it (the same bytes), or the picture in kept it looks like (the user:
// "i want to be able to preview in-place")
const KINDS = [['image', /\.(jpe?g|png|gif|webp|bmp|heic)$/i], ['video', /\.(mp4|mov|m4v|webm|mkv|avi)$/i],
  ['audio', /\.(mp3|m4a|ogg|oga|opus|wav|flac)$/i]];
const kindOf = name => (KINDS.find(([, re]) => re.test(name)) || [''])[0];
const SAVED = 'kept-compare-folder';
// the folders compared before, newest first, offered under the box by the browser's own <datalist> (the user:
// "this field should remember previous inputs for fast run. can we use standard browser capability"; its form
// history is saved only when a form is submitted and the page moves on, which this page never does)
const RECENT = 'kept-compare-recent';
const RECENT_KEPT = 10;
const ORDER = 'kept-compare-order';
const SMALLEST = 'kept-compare-smallest';
// What the list leaves out, by size (the user, 2026-12-24: "fast and simple identification of what could be deleted
// ... top down from the biggest ... i don't care about small files"; "let's start with 100mb", then "change to 10 mb")
// a slider's steps (the user: "instead of radio buttons i want a slider")
const SMALL = [[0, 'All'], [1e6, '1 MB'], [1e7, '10 MB'], [1e8, '100 MB'], [1e9, '1 GB']];

// How the files are listed: in their folders, or one list across them, the biggest or the newest first (so the
// biggest copies go to the Recycle Bin first, the user, 2026-12-19)
// in this order (the user: "biggest > newest > tree")
const ORDERS = [['size', 'Biggest first', 'every file in one list, the biggest first'],
                ['date', 'Newest first', 'every file in one list, the most recently changed first'],
                ['folders', 'Folders', 'in their folders, by name']];
const day = unix => (unix ? localDay(unix) : '');  // local, as every date shown

// The flat list as a tree: {name, files: [...], folders: {name: node}}
function tree(files) {
  const root = { name: '', files: [], folders: {}, path: '' };
  for (const f of files) {
    const parts = f.path.split('/');
    let node = root;
    parts.slice(0, -1).forEach((part, i) => {
      node.folders[part] ||= { name: part, files: [], folders: {}, path: parts.slice(0, i + 1).join('/') };
      node = node.folders[part];
    });
    node.files.push(f);
  }
  return root;
}

function tally(node, out = { kept: 0, looks: 0, only: 0, bytes: 0 }) {
  node.files.forEach(f => { out[f.state] += 1; });
  Object.values(node.folders).forEach(child => tally(child, out));
  return out;
}

function filesUnder(node) {
  return [...node.files, ...Object.values(node.folders).flatMap(filesUnder)];
}

class KeptCompare extends LitElement {
  static properties = { folder: { state: true }, found: { state: true }, ticked: { state: true },
                        open: { state: true }, shown: { state: true }, busy: { state: true }, note: { state: true },
                        confirm: { state: true }, confirmTake: { state: true }, order: { state: true }, run: { state: true },
                        smallest: { state: true }, places: { state: true }, copied: { state: true },
                        recent: { state: true },
                        previewing: { state: true } };

  static styles = css`
    .run { margin: 10px 0 4px; } .run p { margin: 0 0 4px; }
    .run.failed p, .run.ended p { color: var(--danger, #c33); }  /* how a comparison ended, when badly */
    :host { display: block; max-width: 1100px; }
    h1 { margin: 4px 0 6px; font-size: 26px; }
    a { color: var(--accent); } .muted { color: var(--muted); } .err { color: var(--danger); }
    .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin: 6px 0; }
    input[type=text] { flex: 1; min-width: 260px; font: inherit; font-size: 13px; padding: 5px 8px;
      border: 1px solid var(--line); border-radius: 6px; background: var(--bg); color: var(--text); }
    button { font: inherit; font-size: 13px; border: 1px solid var(--line); background: var(--card); color: var(--text);
      border-radius: 6px; padding: 4px 12px; cursor: pointer; }
    button.main { background: var(--accent); color: var(--on-accent); border-color: var(--accent); }
    button.danger { background: var(--danger); color: #fff; border-color: var(--danger); }
    button:disabled { opacity: .5; cursor: default; }
    /* which kinds the list shows: checkboxes, plainly on or off (the user, 2026-12-24: "is it toggles? should be
       checkboxes"); they were pills that only faded when off */
    .nobox { width: 13px; flex: none; margin: 3px 3px 0; }  /* where a box would be: the names stay in line */
    button.copy { border: 0; background: none; padding: 0 4px; margin-left: 4px; color: var(--muted); cursor: pointer;
      font-size: 12px; opacity: .5; } button.copy:hover { opacity: 1; color: var(--accent); }
    .slider-box { position: relative; display: inline-block; width: 260px; padding-bottom: 16px; }
    .slider { width: 100%; margin: 0; accent-color: var(--accent); }
    .ticks { position: absolute; left: 0; right: 0; bottom: 0; height: 14px; font-size: 11px; color: var(--muted); }
    .ticks span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
    .ticks span.on { color: var(--text); font-weight: 600; }  /* the size chosen */
    .hidden-count { min-width: 12em; }
    .eye { border: 0; background: none; padding: 0 4px 0 0; cursor: pointer; color: var(--muted); font: inherit; }
    .preview { margin: 6px 0 2px; }
    .preview img, .preview video { display: block; max-width: 100%; max-height: 420px; border-radius: 6px; }
    .preview audio { width: 100%; max-width: 420px; }
    .empty { margin: 12px 0; } .empty button { margin-left: 6px; }
    .places button.on { border-color: var(--accent); color: var(--accent); }
    .line.set { background: color-mix(in srgb, var(--accent) 6%, transparent); font-weight: 600; }
    .line.set button.small { padding: 0 8px; font-size: 12px; font-weight: 400; }
    .shown { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; cursor: pointer; }
    .shown input { margin: 0; cursor: pointer; }
    /* each file in full on two lines, in the page's own font (the user, 2026-12-24: "not fit and it's hard to
       decide"): its name, then where it is, which chats hold its copy and its date; the size at the right */
    .tree { border: 1px solid var(--line); border-radius: 8px; background: var(--card); font-size: 14px; }
    .line { display: flex; align-items: flex-start; gap: 8px; padding: 6px 10px; border-bottom: 1px solid var(--line); }
    .line input { margin-top: 3px; }
    .line .body { flex: 1; min-width: 0; }
    .line .sub { color: var(--muted); font-size: 12px; margin-top: 1px; }
    .line .sub a { color: inherit; }
    .line:last-child { border-bottom: 0; }
    .line.folder { background: color-mix(in srgb, var(--card), var(--line) 40%); font-weight: 600; cursor: pointer; }
    .line.kept { background: color-mix(in srgb, var(--card), #2da44e 10%); }
    .line.looks { background: color-mix(in srgb, var(--card), #d4a72c 12%); }
    .mark { width: 1.2em; text-align: center; }
    .kept .mark { color: #2da44e; } .looks .mark { color: #bf8700; }
    .only .mark { color: var(--muted); }
    .name { overflow-wrap: anywhere; }
    .size { color: var(--muted); margin-left: auto; font-variant-numeric: tabular-nums; }
    .why { color: inherit; }
    .counts span { margin-left: 8px; font-weight: 400; font-size: 12px; }
    .size { width: 6.5em; text-align: right; flex: none; margin-left: 0; }  /* one column at the right end */
    .where { color: var(--muted); }
    .order { display: inline-flex; border: 1px solid var(--line); border-radius: 6px; overflow: hidden; }
    .order button { border: 0; border-radius: 0; border-left: 1px solid var(--line); }
    .order button:first-child { border-left: 0; }
    .order button.on { background: var(--accent); color: var(--on-accent); }
    .bar { position: sticky; top: var(--header-height, 57px); background: var(--bg); padding: 6px 0; z-index: 2; }
  `;

  constructor() {
    super();
    this.folder = '~';  // the home folder unless another was chosen (the user: "by default home")
    this.recent = [];
    try {
      this.folder = localStorage.getItem(SAVED) || '~';
      this.recent = JSON.parse(localStorage.getItem(RECENT) || '[]').filter(f => typeof f === 'string');
    } catch (e) { /* no storage: home, nothing remembered */ }
    this.ticked = new Set();
    this.previewing = new Set();
    this.open = new Set(['']);
    // the kinds there is something to do about; the files found nowhere else stay unticked and off the list until
    // asked for (the user: "not archived should be off by default then"; named "not in kept")
    this.shown = new Set(['kept', 'looks']);
    this.order = 'size';  // biggest first unless chosen otherwise (Q206)
    this.smallest = 1e7;
    try {
      this.order = localStorage.getItem(ORDER) || 'size';
      const kept = localStorage.getItem(SMALLEST);
      if (kept !== null && SMALL.some(([n]) => String(n) === kept)) this.smallest = Number(kept);
    } catch (e) { /* no storage: the defaults */ }
    this.fromAddress();
  }

  // ---- the address: what is shown and where (the user, 2026-12-24: "compare should also update url"). The folder,
  // the kinds, the size, the order and the file being read, so reloading, going back or sharing opens it right there.
  // The address wins over what this browser remembers.

  fromAddress() {
    const asked = new URLSearchParams(location.search);
    if (asked.get('folder')) this.folder = asked.get('folder');
    const show = (asked.get('show') || '').split(',').filter(k => k in STATES);
    if (asked.has('show')) this.shown = new Set(show);
    const min = asked.get('min');
    if (min !== null && SMALL.some(([n]) => String(n) === min)) this.smallest = Number(min);
    if (ORDERS.some(([key]) => key === asked.get('order'))) this.order = asked.get('order');
    this.at = asked.get('at') || '';  // a file to open the list at, once it is drawn
  }

  toAddress() {
    const url = new URL(location.href);
    const set = (key, value) => (value ? url.searchParams.set(key, value) : url.searchParams.delete(key));
    set('folder', this.folder);
    set('show', [...this.shown].join(',') || 'none');
    set('min', String(this.smallest));
    set('order', this.order);
    set('at', this.reading || '');
    history.replaceState(null, '', url.pathname + url.search + url.hash);  // no reload, no extra history entries
  }

  // The first file under the sticky controls names the place: openAt puts it back there, so a reload never creeps
  followScrolling() {
    let ticking = false;
    const follow = () => {
      ticking = false;
      if (this.at) return;  // still opening at the address's file
      const probe = this.controlsBottom() + 1;
      const line = [...this.renderRoot.querySelectorAll('.line[data-path]')]
        .find(l => l.getBoundingClientRect().bottom > probe);
      const reading = line ? line.dataset.path : '';
      if (reading === this.reading) return;
      this.reading = reading;
      this.toAddress();
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(follow); } });
  }

  // Where the sticky controls end on the screen (the top bar, then the list's own controls)
  controlsBottom() {
    const bar = this.renderRoot.querySelector('.bar');
    return bar ? bar.getBoundingClientRect().bottom : 0;
  }

  // Opened with ?at=: its folders opened, the list scrolled to it under the sticky controls
  async openAt() {
    const at = this.at;
    if (!at || !this.found) return;
    const parts = at.split('/');
    this.open = new Set([...this.open, ...parts.slice(1).map((_, i) => parts.slice(0, i + 1).join('/'))]);
    await this.updateComplete;
    const line = this.renderRoot.querySelector(`.line[data-path="${CSS.escape(at)}"]`);
    if (line) {
      window.scrollTo({ top: window.scrollY + line.getBoundingClientRect().top - this.controlsBottom() });
      this.reading = at;
    }
    this.at = '';
  }

  setSmallest(n) {
    this.smallest = n;
    try { localStorage.setItem(SMALLEST, String(n)); } catch (e) { /* not remembered */ }
    this.toAddress();
    if (this.shown.has('only')) this.load();  // files not in kept come from the viewer by size: asked again
  }

  setShown(key, on) {
    const next = new Set(this.shown);
    on ? next.add(key) : next.delete(key);
    this.shown = next;
    this.toAddress();
    if (key === 'only') this.load();  // sent only when shown: 1.1 million of them in a home folder
  }

  setOrder(order) {
    this.order = order;
    try { localStorage.setItem(ORDER, order); } catch (e) { /* not remembered */ }
    this.toAddress();
  }

  connectedCallback() {
    super.connectedCallback();
    if (this.folder) this.load().then(() => this.openAt()).then(() => this.follow());  // a comparison going: followed
    getJSON('/api/compare/places').then(found => { this.places = found.places || []; });
    this.toAddress();
    this.followScrolling();
  }

  // A suggested folder (the user: "propose some default folders like desktop and downloads, documents whole home"):
  // in the box as ~\\..., its last comparison shown if there is one
  pick(folder) {
    this.folder = folder;
    this.found = null;
    this.run = null;
    this.ticked = new Set();
    this.reading = '';
    this.toAddress();
    this.load().then(() => this.follow());
  }

  // Typed, or one of the folders compared before taken from the list: that one's last comparison shown at once
  typed(e) {
    const value = e.target.value;
    if (e.inputType !== 'insertReplacementText' && !(e.inputType === undefined && this.recent.includes(value))) {
      this.folder = value;
      return;
    }
    this.pick(value);
  }

  async load() {
    const only = this.shown.has('only') ? this.smallest : '';
    const found = await getJSON(`/api/compare/result?folder=${encodeURIComponent(this.folder)}&only=${only}`,
      `Compare: ${this.folder}`);
    this.found = found && found.files ? found : null;
  }

  async compare() {
    if (!this.folder) return;
    this.recent = [this.folder, ...this.recent.filter(f => f !== this.folder)].slice(0, RECENT_KEPT);
    this.toAddress();
    try {
      localStorage.setItem(SAVED, this.folder);
      localStorage.setItem(RECENT, JSON.stringify(this.recent));
    } catch (e) { /* the folder is not remembered */ }
    this.note = '';
    const before = this.found?.compared_at;
    const answer = await post('/api/compare/start', { folder: this.folder });
    if (answer.error) { this.note = `⚠ ${answer.error}`; return; }
    this.run = { state: answer.queued ? 'queued' : 'starting', why: answer.why || '' };
    this.follow(before);
  }

  // The comparison as it goes, every 2 s until it ends (the user, 2026-12-24: "i want to see some progress"):
  // waiting and why, its bar while it runs, and how it ended, its log a click away
  async follow(before = this.found?.compared_at) {
    const run = await getJSON(`/api/compare/run?folder=${encodeURIComponent(this.folder)}`);
    if (run.error) { this.note = `⚠ ${run.error}`; return; }
    const going = ['queued', 'starting', 'running', 'stopping'].includes(run.state)
      || (this.run && this.run.state === 'starting' && !run.state);  // started, not listed yet
    if (going) {
      this.busy = true;
      this.run = run.state ? run : this.run;
      setTimeout(() => this.follow(before), 2000);
      return;
    }
    this.busy = false;
    if (this.run && run.state === 'done') {
      await this.load();
      if (this.found && this.found.compared_at !== before) this.ticked = new Set();
    }
    this.run = this.run ? run : null;  // how it ended, when this page saw it run
  }

  runLine() {  // what the comparison is doing, in words, with its bar
    const r = this.run;
    if (!r || !r.state) return nothing;
    const log = r.log ? html` · <a href=${r.log}>log</a>` : nothing;
    const said = {
      queued: html`Waiting to start${r.why ? html`: ${r.why}` : ''}.`,
      starting: html`Starting…`,
      running: html`Comparing${log}. A big folder takes a while the first time: each file is read once.`,
      stopping: html`Stopping${log}.`,
      done: html`Compared${log}.`,
      stopped: html`Stopped before the end${log}.`,
      failed: html`⚠ The comparison failed (exit ${r.exit})${log}.`,
      ended: html`⚠ The comparison ended without saying how${log}.`,
    }[r.state] || html`${r.state}${log}`;
    return html`<div class="run ${r.state}"><p>${said}</p>${r.view
      ? html`<kept-progress .view=${r.view}></kept-progress>` : nothing}</div>`;
  }

  // A box clicked; with Shift, every file from the one clicked last to this one takes its state, in the order the
  // list shows them (the user, 2026-12-24: "multiple checkboxes should work with shift + click")
  clicked(e, f) {
    const on = e.target.checked;
    const lines = [...this.renderRoot.querySelectorAll('.line[data-path]')].map(line => line.dataset.path);
    const from = e.shiftKey && this.lastClicked ? lines.indexOf(this.lastClicked) : -1;
    const to = lines.indexOf(f.path);
    if (from !== -1 && to !== -1) {
      const byPath = new Map(this.found.files.map(x => [x.path, x]));
      const range = lines.slice(Math.min(from, to), Math.max(from, to) + 1);
      this.tick(range.map(path => byPath.get(path)).filter(Boolean), on);
    } else {
      this.tick([f], on);
    }
    this.lastClicked = f.path;
  }

  tick(files, on) {
    const next = new Set(this.ticked);
    files.filter(f => f.state !== 'only').forEach(f => (on ? next.add(f.path) : next.delete(f.path)));
    this.ticked = next;
    this.confirm = false;
  }

  // a similar picture bigger than kept's, by pixels: what it could become, the original of kept's picture (D224)
  bigger(f) {
    return f.state === 'looks' ? (f.looks || []).find(k => k.bigger) : undefined;
  }

  async takeOriginals(paths, ask = true) {
    if (ask && !this.confirmTake) { this.confirmTake = true; return; }
    this.confirmTake = false;
    this.busy = true;
    const answer = await post('/api/compare/original', { folder: this.folder, paths });
    this.busy = false;
    if (answer.error) { this.note = `⚠ ${answer.error}`; return; }
    const refused = Object.entries(answer.refused || {});
    this.note = html`${count(answer.taken.length)} taken in as originals: each file stays here and is now also in
      kept.${refused.length ? html` ${count(refused.length)} not: ${refused.slice(0, 5).map(([p, why]) =>
        html`<div class="muted">· ${p}: ${why}</div>`)}` : nothing}`;
    const taken = new Map(answer.taken.map(t => [t.path, t]));
    this.found = { ...this.found, files: this.found.files.map(f => {
      const t = taken.get(f.path);
      if (!t) return f;
      const look = this.bigger(f) || {};
      return { ...f, state: 'kept', kept: [{ chat: look.chat, container: look.container, item: look.item }], looks: [],
        sha256: t.original };
    }) };
    if (taken.size) this.load();  // the figures counted again by the viewer
  }

  async recycle() {
    if (!this.confirm) { this.confirm = true; return; }
    this.confirm = false;
    this.busy = true;
    const answer = await post('/api/compare/recycle', { folder: this.folder, paths: [...this.ticked] });
    this.busy = false;
    if (answer.error) { this.note = `⚠ ${answer.error}`; return; }
    const refused = Object.entries(answer.refused || {});
    this.note = html`${count(answer.moved.length)} moved to the Recycle Bin.${refused.length ? html` ${count(refused.length)}
      not: ${refused.slice(0, 5).map(([p, why]) => html`<div class="muted">· ${p}: ${why}</div>`)}` : nothing}`;
    const gone = new Set(answer.moved);
    this.found = { ...this.found, files: this.found.files.filter(f => !gone.has(f.path)) };
    if (gone.size) this.load();  // the figures counted again by the viewer
    this.ticked = new Set([...this.ticked].filter(p => !gone.has(p) && !answer.refused?.[p]));
  }

  render() {
    return html`<h1>Compare a folder</h1>
      <p class="muted">Any folder on this PC, checked against kept: which of its files are also in kept, and which
        pictures are similar to one in kept (Telegram recompresses what it is sent). Nothing is copied into kept; what
        you tick goes to the Recycle Bin, never a file that is not in kept.</p>
      <div class="row">
        <input type="text" placeholder="the folder: ~\\Downloads, D:\\Photos, %USERPROFILE%\\Desktop" .value=${this.folder}
          list="recent" title="the folders compared before drop down under the box (arrow down, or a double click)"
          @input=${e => this.typed(e)} @keydown=${e => { if (e.key === 'Enter') this.compare(); }}>
        <datalist id="recent">${this.recent.map(f => html`<option value=${f}></option>`)}</datalist>
        <button class="main" ?disabled=${this.busy || !this.folder} @click=${() => this.compare()}>Compare</button>
        ${this.found ? html`<span class="muted">compared ${localTime(this.found.compared_at)}</span>` : nothing}
      </div>
      ${(this.places || []).length ? html`<div class="row places"><span class="muted">Folders</span>${this.places.map(p =>
        html`<button class=${this.folder === p.folder ? 'on' : ''} title=${p.tip || p.folder}
          @click=${() => this.pick(p.folder)}>${p.label}</button>`)}</div>` : nothing}
      ${this.runLine()}
      ${this.note ? html`<p>${this.note}</p>` : nothing}
      ${this.found ? this.result(this.found) : nothing}`;
  }

  result(found) {
    const files = found.files;
    const ticked = files.filter(f => this.ticked.has(f.path));
    const biggerTicked = ticked.filter(f => this.bigger(f));
    const tickedBytes = ticked.reduce((n, f) => n + f.size, 0);
    const kinds = files.filter(f => this.shown.has(f.state));
    const listed = kinds.filter(f => f.size >= this.smallest);
    const hidden = kinds.filter(f => f.size < this.smallest);
    // the files not in kept under the size were never sent: their count comes from the viewer
    const smaller = this.shown.has('only') && found.only_smaller ? found.only_smaller : { count: 0, bytes: 0 };
    const hiddenCount = hidden.length + smaller.count;
    const hiddenBytes = hidden.reduce((n, f) => n + f.size, 0) + smaller.bytes;
    const at = Math.max(0, SMALL.findIndex(([n]) => n === this.smallest));
    return html`<div class="bar">
        <div class="row" role="group" aria-label="Show in the list">
          <span class="muted">Show</span>${Object.entries(STATES).map(([key, [mark, label, tip]]) => html`<label
          class="shown" title=${`${exact(found.counts[key])} files: ${tip}`}><input type="checkbox"
            .checked=${this.shown.has(key)} @change=${e => this.setShown(key, e.target.checked)}>
          ${mark} ${short(found.counts[key] || 0)} ${label} · ${size(found.bytes[key])}</label>`)}</div>
        <div class="row">
          <label class="muted" for="smallest">Hide smaller than</label>
          <span class="slider-box">
            <input id="smallest" class="slider" type="range" min="0" max=${SMALL.length - 1} step="1" list="sizes"
              .value=${String(at)} aria-valuetext=${SMALL[at][1]}
              @input=${e => this.setSmallest(SMALL[Number(e.target.value)][0])}>
            <datalist id="sizes">${SMALL.map((_, i) => html`<option value=${i}></option>`)}</datalist>
            <span class="ticks" aria-hidden="true">${SMALL.map(([, label], i) => html`<span class=${i === at ? 'on' : ''}
              style=${`left:calc(8px + (100% - 16px) * ${i / (SMALL.length - 1)})`}>${label}</span>`)}</span>
          </span>
          <!-- always there, the same place: the controls never move (the user: "UI controls should not jump around") -->
          <span class="muted hidden-count" title=${hiddenCount ? `${exact(hiddenCount)} files hidden` : ''}>${hiddenCount
            ? `${short(hiddenCount)} hidden · ${size(hiddenBytes)}` : 'nothing hidden'}</span>
        </div>
        <div class="row">
          <span class="muted">Order</span><span class="order" role="group" aria-label="Order">${ORDERS.map(([key, label, tip]) =>
            html`<button class=${this.order === key ? 'on' : ''} title=${tip} aria-pressed=${this.order === key}
              @click=${() => this.setOrder(key)}>${label}</button>`)}</span>
        </div>
        <div class="row">
          <button @click=${() => this.tick(files.filter(f => f.state === 'kept'), true)}>Tick everything also in kept</button>
          <button ?disabled=${!ticked.length} @click=${() => { this.ticked = new Set(); this.confirm = false; }}>Clear</button>
          <button class=${this.confirm ? 'danger' : 'main'} ?disabled=${!ticked.length || this.busy}
            @click=${() => this.recycle()}>${this.confirm ? `Really move ${count(ticked.length)} files?`
              : `Move ${count(ticked.length)} ticked (${size(tickedBytes)}) to the Recycle Bin`}</button>
          ${biggerTicked.length ? html`<button class=${this.confirmTake ? 'danger' : ''} ?disabled=${this.busy}
            title="Each bigger copy goes into kept as the original of the picture it looks like; the file stays here"
            @click=${() => this.takeOriginals(biggerTicked.map(f => f.path))}>${this.confirmTake
              ? `Really take ${count(biggerTicked.length)} in as originals?`
              : `Take ${count(biggerTicked.length)} bigger ticked in as originals`}</button>` : nothing}
        </div>
      </div>
      ${listed.length ? nothing : html`<p class="empty">${hiddenCount
        ? html`Nothing of ${size(this.smallest)} or more. <button @click=${() => this.setSmallest(0)}>Show the
          ${short(hiddenCount)} smaller</button>`
        : html`Nothing to show: no file of the kinds ticked above.`}</p>`}
      <div class="tree" ?hidden=${!listed.length}>${this.order === 'folders' ? this.node(tree(listed), 0)
        : this.flat(listed)}</div>
      ${this.shown.has('only') && found.only_unlisted > 0 ? html`<p class="muted">The ${short(listed.filter(f =>
        f.state === 'only').length)} biggest files not in kept are listed; ${short(found.only_unlisted)} smaller ones
        of ${size(this.smallest)} or more are not.</p>` : nothing}`;
  }

  flat(files) {  // one list across the folders: the biggest, or the newest, first; each with its folder
    const key = this.order === 'size' ? f => f.size : f => f.modified || 0;
    const sorted = [...files].sort((a, b) => key(b) - key(a) || a.path.localeCompare(b.path));
    return sorted.map(f => this.file(f, 0, true));
  }

  node(n, depth) {
    const pad = `padding-left:${10 + depth * 18}px`;
    const folders = Object.values(n.folders).sort((a, b) => a.name.localeCompare(b.name));
    const isOpen = this.open.has(n.path);
    const under = depth || n.path ? filesUnder(n) : [];
    const deletable = under.filter(f => f.state !== 'only');
    const head = n.path ? html`<div class="line folder" style=${pad} @click=${e => {
        if (e.target.type === 'checkbox' || e.target.closest('button')) return;
        const next = new Set(this.open); isOpen ? next.delete(n.path) : next.add(n.path); this.open = next; }}>
        ${deletable.length ? html`<input type="checkbox" .checked=${deletable.every(f => this.ticked.has(f.path))}
          @change=${e => this.tick(under, e.target.checked)}>` : html`<span class="nobox"></span>`}
        <span>${isOpen ? '▾' : '▸'} ${n.name}/</span>${this.copyButton(n.path, 'the folder')}
        <span class="counts">${Object.entries(tally(n)).filter(([k, v]) => v && k !== 'bytes').map(([k, v]) =>
          html`<span title=${STATES[k][1]}>${STATES[k][0]} ${count(v)}</span>`)}</span>
      </div>` : nothing;
    if (n.path && !isOpen) return head;
    const files = [...n.files].sort((a, b) => a.path.localeCompare(b.path));
    return html`${head}${folders.map(child => this.node(child, n.path ? depth + 1 : depth))}${files.map(f =>
      this.file(f, n.path ? depth + 1 : depth))}`;
  }

  // A path on this PC, the compared folder's own joined to one inside it, as Windows writes it
  full(inside) {
    const base = (this.found && this.found.folder) || '';
    const sep = base.includes('\\') ? '\\' : '/';
    return [base.replace(/[\\/]+$/, ''), ...inside.split('/').filter(Boolean)].join(sep);
  }

  // Copy a file's or a folder's whole path (the user, 2026-12-24: "i want to be able to copy file path or folder
  // path"): a small button beside it, a tick once it is on the clipboard
  copyButton(inside, what) {
    const path = this.full(inside);
    return html`<button class="copy" title="copy ${what}'s path: ${path}" @click=${e => {
      e.preventDefault(); e.stopPropagation();
      navigator.clipboard.writeText(path).then(() => {
        this.copied = path;
        setTimeout(() => { if (this.copied === path) this.copied = ''; }, 1500);
      }, () => { this.note = '⚠ the browser did not allow copying'; });
    }}>${this.copied === path ? '✓' : '⧉'}</button>`;
  }

  file(f, depth, withFolder = false) {
    const [mark, label] = STATES[f.state];
    const why = f.state === 'kept' ? html`in ${f.kept.map((k, i) => html`${i ? ', ' : ''}<a href="/message/${k.item}"
        target="_blank">${k.chat}</a>`)}`
      : f.state === 'looks' ? html`looks like ${f.looks.slice(0, 2).map((k, i) => html`${i ? ', ' : ''}<a
        href="/message/${k.item}" target="_blank">${k.chat}</a> (${k.distance} bits apart)`)}${this.bigger(f)
        ? html` · bigger: ${this.bigger(f).bigger.pixels.join('×')} against kept's ${this.bigger(f).bigger.kept.join('×')}
          <button class="take" ?disabled=${this.busy} title="It goes into kept as the original of that picture; the file stays here"
            @click=${() => this.takeOriginals([f.path], false)}>Take as original</button>` : nothing}`
      : label;
    const folder = withFolder && f.path.includes('/') ? f.path.slice(0, f.path.lastIndexOf('/') + 1) : '';
    return html`<div class="line ${f.state}" data-path=${f.path} style=${`padding-left:${10 + depth * 18}px`}
      title=${label}>
      ${f.state === 'only' ? html`<span class="nobox"></span>`  /* never deleted: no box to tick (the user, 2026-12-24) */
        : html`<input type="checkbox" .checked=${this.ticked.has(f.path)}
          @mousedown=${e => { if (e.shiftKey) e.preventDefault(); }} @click=${e => this.clicked(e, f)}>`}
      <span class="mark">${mark}</span>
      <div class="body"><div class="name">${this.previewButton(f)}${f.path.split('/').pop()}${this.copyButton(f.path,
        'the file')}</div>
        <div class="sub">${folder ? html`<span class="where">${folder}</span>${this.copyButton(folder.slice(0, -1),
          'the folder')} · ` : nothing}<span class="why">${why}</span>
          · <span class="when" title="last changed">${day(f.modified)}</span></div>
        ${this.previewing.has(f.path) ? this.preview(f) : nothing}</div>
      <span class="size">${size(f.size)}</span></div>`;
  }

  // What a preview shows: kept's copy of the file (the same bytes), or the picture in kept it looks like
  shownCopy(f) {
    if (f.state === 'kept' && f.sha256) return { sha: f.sha256, kind: kindOf(f.path) };
    const like = f.state === 'looks' && (f.looks || []).find(k => k.sha256);
    return like ? { sha: like.sha256, kind: 'image', like } : null;
  }

  previewButton(f) {
    const copy = this.shownCopy(f);
    if (!copy || !copy.kind) return nothing;
    const open = this.previewing.has(f.path);
    return html`<button class="eye" aria-expanded=${open} title=${open ? 'Close the preview'
      : copy.like ? 'Preview the picture in kept it looks like' : "Preview it (kept's copy: the same file)"}
      @click=${() => { const next = new Set(this.previewing); open ? next.delete(f.path) : next.add(f.path);
        this.previewing = next; }}>${open ? '▾' : '▸'}</button>`;
  }

  preview(f) {
    const { sha, kind, like } = this.shownCopy(f);
    const src = `/media/${sha}`;
    const media = kind === 'image' ? html`<img src=${src} alt="" loading="lazy">`
      : kind === 'video' ? html`<video src=${src} controls preload="metadata"></video>`
      : html`<audio src=${src} controls preload="metadata"></audio>`;
    return html`<div class="preview">${media}${like ? html`<div class="muted">The picture in kept it looks like
      (${like.distance} bits apart)</div>` : nothing}</div>`;
  }
}

customElements.define('kept-compare', KeptCompare);
