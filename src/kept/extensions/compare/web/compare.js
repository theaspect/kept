// <kept-compare>: a folder on this PC against the archive, as a tree (/compare, D116; the user: "a tree-like list of
// files so I can remove them from the folder and keep them in kept; think of GitHub's diff"). Each file: in kept (the
// same bytes), looks like a kept picture, repeats in the folder, or nowhere else. Ticked files go to the Recycle Bin,
// checked again by the viewer first; a file found nowhere else, or the last copy of a repeat, never goes.
import { LitElement, html, css, nothing } from 'lit';
import { getJSON, post } from '@kept/base.js';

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
  kept: ['✓', 'also in kept', 'the same file is in kept too: safe to delete here'],
  looks: ['≈', 'similar to a picture in kept', 'a resized or re-saved copy of a picture in kept: look before deleting'],
  repeat: ['⧉', 'extra copies in this folder', 'the same file more than once here: deleting all but one copy frees this; one copy always stays'],
  only: ['•', 'not in kept', 'kept has no copy: never moved to the Recycle Bin'],
};
const SAVED = 'kept-compare-folder';
const ORDER = 'kept-compare-order';
const SMALLEST = 'kept-compare-smallest';
// What the list leaves out, by the space a line frees (the user, 2026-12-24: "fast and simple identification of what
// could be deleted ... top down from the biggest doubles ... i don't care about small files"; "let's start with
// 100mb", then "change to 10 mb"): a file's size, or for a set of copies, all but one of them
const SMALL = [[0, 'All'], [1e6, '1 MB'], [1e7, '10 MB'], [1e8, '100 MB']];

// The sets of copies among duplicates: each file names its twins (same_as), so every copy of a set has one key
const setKey = f => [f.path, ...(f.same_as || [])].sort().join('\n');
function copySets(files) {
  const sets = new Map();
  for (const f of files.filter(x => x.state === 'repeat')) {
    const key = setKey(f);
    if (!sets.has(key)) sets.set(key, []);
    sets.get(key).push(f);
  }
  return [...sets.values()];
}
const frees = set => set[0].size * (set.length - 1);  // all but one copy
// How the files are listed: in their folders, or one list across them, the biggest or the newest first (so the
// biggest copies go to the Recycle Bin first, the user, 2026-12-19)
const ORDERS = [['folders', 'Folders', 'in their folders, by name'],
                ['size', 'Biggest first', 'every file in one list, the biggest first'],
                ['date', 'Newest first', 'every file in one list, the most recently changed first']];
const day = unix => unix ? new Date(unix * 1000).toISOString().slice(0, 10) : '';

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

function tally(node, out = { kept: 0, looks: 0, repeat: 0, only: 0, bytes: 0 }) {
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
                        confirm: { state: true }, order: { state: true }, run: { state: true },
                        smallest: { state: true } };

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
    .line.repeat { background: color-mix(in srgb, var(--card), #8250df 8%); }
    .mark { width: 1.2em; text-align: center; }
    .kept .mark { color: #2da44e; } .looks .mark { color: #bf8700; } .repeat .mark { color: #8250df; }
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
    this.folder = '';
    try { this.folder = localStorage.getItem(SAVED) || ''; } catch (e) { /* no storage: start empty */ }
    this.ticked = new Set();
    this.open = new Set(['']);
    // the kinds there is something to do about; the files found nowhere else stay unticked and off the list until
    // asked for (the user: "not archived should be off by default then"; named "not in kept")
    this.shown = new Set(['kept', 'looks', 'repeat']);
    this.order = 'size';  // biggest first unless chosen otherwise (Q206)
    this.smallest = 1e7;
    try {
      this.order = localStorage.getItem(ORDER) || 'size';
      const kept = localStorage.getItem(SMALLEST);
      if (kept !== null && SMALL.some(([n]) => String(n) === kept)) this.smallest = Number(kept);
    } catch (e) { /* no storage: the defaults */ }
  }

  setSmallest(n) {
    this.smallest = n;
    try { localStorage.setItem(SMALLEST, String(n)); } catch (e) { /* not remembered */ }
  }

  setOrder(order) {
    this.order = order;
    try { localStorage.setItem(ORDER, order); } catch (e) { /* not remembered */ }
  }

  connectedCallback() {
    super.connectedCallback();
    if (this.folder) this.load().then(() => this.follow());  // a comparison still going: shown, followed
  }

  async load() {
    const found = await getJSON(`/api/compare/result?folder=${encodeURIComponent(this.folder)}`);
    this.found = found && found.files ? found : null;
  }

  async compare() {
    if (!this.folder) return;
    try { localStorage.setItem(SAVED, this.folder); } catch (e) { /* the folder is not remembered */ }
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

  tickRepeats() {  // every repeat but the first of its group (by path): one copy stays
    const keep = new Set();
    const next = new Set(this.ticked);
    for (const f of this.found.files.filter(x => x.state === 'repeat').sort((a, b) => a.path.localeCompare(b.path))) {
      const group = [f.path, ...f.same_as].sort()[0];
      if (keep.has(group) || f.path !== group) next.add(f.path); else keep.add(group);
    }
    this.ticked = next;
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
    this.ticked = new Set([...this.ticked].filter(p => !gone.has(p) && !answer.refused?.[p]));
  }

  render() {
    return html`<h1>Compare a folder</h1>
      <p class="muted">Any folder on this PC, checked against kept: which of its files are also in kept, which
        pictures are similar to one in kept (Telegram recompresses what it is sent), and which files are duplicated in
        the folder. Nothing is copied into kept; what you tick goes to the Recycle Bin, never a file that is not in
        kept.</p>
      <div class="row">
        <input type="text" placeholder="the folder, e.g. D:\\Photos" .value=${this.folder}
          @input=${e => { this.folder = e.target.value; }} @keydown=${e => { if (e.key === 'Enter') this.compare(); }}>
        <button class="main" ?disabled=${this.busy || !this.folder} @click=${() => this.compare()}>Compare</button>
        ${this.found ? html`<span class="muted">compared ${this.found.compared_at.slice(0, 16).replace('T', ' ')}</span>` : nothing}
      </div>
      ${this.runLine()}
      ${this.note ? html`<p>${this.note}</p>` : nothing}
      ${this.found ? this.result(this.found) : nothing}`;
  }

  result(found) {
    const files = found.files;
    const ticked = files.filter(f => this.ticked.has(f.path));
    const tickedBytes = ticked.reduce((n, f) => n + f.size, 0);
    const sets = copySets(files);
    const setFrees = new Map(sets.flatMap(set => set.map(f => [f.path, frees(set)])));
    const worth = f => (f.state === 'repeat' ? setFrees.get(f.path) || 0 : f.size);  // the space its line frees
    const kinds = files.filter(f => this.shown.has(f.state));
    const listed = kinds.filter(f => worth(f) >= this.smallest);
    const hidden = kinds.filter(f => worth(f) < this.smallest);
    // the duplicates' figure is what deleting them frees: the extra copies, not every copy
    const figure = key => key === 'repeat'
      ? [sets.reduce((n, set) => n + set.length - 1, 0), sets.reduce((n, set) => n + frees(set), 0)]
      : [found.counts[key], found.bytes[key]];
    return html`<div class="bar">
        <div class="row" role="group" aria-label="Show in the list">
          <span class="muted">Show</span>${Object.entries(STATES).map(([key, [mark, label, tip]]) => html`<label
          class="shown" title=${tip}><input type="checkbox" .checked=${this.shown.has(key)} @change=${e => {
            const next = new Set(this.shown); e.target.checked ? next.add(key) : next.delete(key); this.shown = next; }}>
          ${mark} ${count(figure(key)[0])} ${label} · ${size(figure(key)[1])}</label>`)}</div>
        <div class="row" role="group" aria-label="Hide smaller than">
          <span class="muted">Hide smaller than</span><span class="order">${SMALL.map(([n, label]) =>
            html`<button class=${this.smallest === n ? 'on' : ''} aria-pressed=${this.smallest === n}
              @click=${() => this.setSmallest(n)}>${label}</button>`)}</span>
          ${hidden.length ? html`<span class="muted">${count(hidden.length)} smaller files hidden · ${size(
            hidden.reduce((n, f) => n + f.size, 0))}</span>` : nothing}
        </div>
        <div class="row">
          <span class="muted">Order</span><span class="order" role="group" aria-label="Order">${ORDERS.map(([key, label, tip]) =>
            html`<button class=${this.order === key ? 'on' : ''} title=${tip} aria-pressed=${this.order === key}
              @click=${() => this.setOrder(key)}>${label}</button>`)}</span>
        </div>
        <div class="row">
          <button @click=${() => this.tick(files.filter(f => f.state === 'kept'), true)}>Tick everything also in kept</button>
          <button @click=${() => this.tickRepeats()}>Tick extra copies (one stays)</button>
          <button ?disabled=${!ticked.length} @click=${() => { this.ticked = new Set(); this.confirm = false; }}>Clear</button>
          <button class=${this.confirm ? 'danger' : 'main'} ?disabled=${!ticked.length || this.busy}
            @click=${() => this.recycle()}>${this.confirm ? `Really move ${count(ticked.length)} files?`
              : `Move ${count(ticked.length)} ticked (${size(tickedBytes)}) to the Recycle Bin`}</button>
        </div>
      </div>
      <div class="tree">${this.order === 'folders' ? this.node(tree(listed), 0) : this.flat(listed)}</div>`;
  }

  flat(files) {  // one list across the folders, the biggest or the newest first; a set of copies is one line, by the
    // space deleting all but one of them frees (Q206), its copies under it
    const sets = copySets(files);
    const inSet = new Set(sets.flat().map(f => f.path));
    const items = [
      ...files.filter(f => !inSet.has(f.path)).map(f => ({ worth: f.size, when: f.modified || 0, file: f })),
      ...sets.map(set => ({ worth: frees(set), when: Math.max(...set.map(f => f.modified || 0)), set })),
    ];
    const key = this.order === 'size' ? i => i.worth : i => i.when;
    items.sort((a, b) => key(b) - key(a));
    return items.map(i => (i.file ? this.file(i.file, 0, true) : this.copies(i.set)));
  }

  copies(set) {  // a set of copies: what deleting all but one frees, a button doing that, the copies under it
    const ordered = [...set].sort((a, b) => a.path.localeCompare(b.path));
    const rest = ordered.slice(1);
    const allButOne = rest.every(f => this.ticked.has(f.path)) && !this.ticked.has(ordered[0].path);
    return html`<div class="line set"><span class="mark">⧉</span><span class="name">${count(set.length)} copies of
        ${ordered[0].path.split('/').pop()}</span><button class="small" ?disabled=${allButOne}
        @click=${() => { this.tick([ordered[0]], false); this.tick(rest, true); }}>Tick all but one</button>
        <span class="why">frees</span><span class="size">${size(frees(set))}</span></div>
      ${ordered.map(f => this.file(f, 1, true))}`;
  }

  node(n, depth) {
    const pad = `padding-left:${10 + depth * 18}px`;
    const folders = Object.values(n.folders).sort((a, b) => a.name.localeCompare(b.name));
    const isOpen = this.open.has(n.path);
    const under = depth || n.path ? filesUnder(n) : [];
    const head = n.path ? html`<div class="line folder" style=${pad} @click=${e => {
        if (e.target.type === 'checkbox') return;
        const next = new Set(this.open); isOpen ? next.delete(n.path) : next.add(n.path); this.open = next; }}>
        <input type="checkbox" .checked=${under.some(f => f.state !== 'only') && under.filter(f => f.state !== 'only')
          .every(f => this.ticked.has(f.path))} @change=${e => this.tick(under, e.target.checked)}>
        <span>${isOpen ? '▾' : '▸'} ${n.name}/</span>
        <span class="counts">${Object.entries(tally(n)).filter(([k, v]) => v && k !== 'bytes').map(([k, v]) =>
          html`<span title=${STATES[k][1]}>${STATES[k][0]} ${count(v)}</span>`)}</span>
      </div>` : nothing;
    if (n.path && !isOpen) return head;
    const files = [...n.files].sort((a, b) => a.path.localeCompare(b.path));
    return html`${head}${folders.map(child => this.node(child, n.path ? depth + 1 : depth))}${files.map(f =>
      this.file(f, n.path ? depth + 1 : depth))}`;
  }

  file(f, depth, withFolder = false) {
    const [mark, label] = STATES[f.state];
    const why = f.state === 'kept' ? html`in ${f.kept.map((k, i) => html`${i ? ', ' : ''}<a href="/message/${k.item}"
        target="_blank">${k.chat}</a>`)}`
      : f.state === 'looks' ? html`looks like ${f.looks.slice(0, 2).map((k, i) => html`${i ? ', ' : ''}<a
        href="/message/${k.item}" target="_blank">${k.chat}</a> (${k.distance} bits apart)`)}`
      : f.state === 'repeat' ? html`same as ${f.same_as[0]}${f.same_as.length > 1 ? ` and ${f.same_as.length - 1} more` : ''}`
      : label;
    const folder = withFolder && f.path.includes('/') ? f.path.slice(0, f.path.lastIndexOf('/') + 1) : '';
    return html`<div class="line ${f.state}" data-path=${f.path} style=${`padding-left:${10 + depth * 18}px`}
      title=${label}>
      <input type="checkbox" ?disabled=${f.state === 'only'} .checked=${this.ticked.has(f.path)}
        @mousedown=${e => { if (e.shiftKey) e.preventDefault(); }} @click=${e => this.clicked(e, f)}>
      <span class="mark">${mark}</span>
      <div class="body"><div class="name">${f.path.split('/').pop()}</div>
        <div class="sub">${folder ? html`<span class="where">${folder}</span> · ` : nothing}<span class="why">${why}</span>
          · <span class="when" title="last changed">${day(f.modified)}</span></div></div>
      <span class="size">${size(f.size)}</span></div>`;
  }
}

customElements.define('kept-compare', KeptCompare);
