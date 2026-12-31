// <kept-progress>: what a running sync or step is doing, as a bar and one sentence (D052, D061). The server's view of a
// live state is {percent, text}: no percent (nothing to measure against) shows the sentence alone, no view hides it.
//   <kept-progress key="all" data-view='{"percent": 21, "text": "..."}'>   on the older pages: the first paint from the
//       server; then the page's status poll sends each new reading (the `kept-status` event) and the bar takes the
//       view of its key ("all", or a chat id)
//   <kept-progress .view=${view}>   inside a component (the Jobs page's runs)
// A run's whole program (view.pipeline: every stage, done, running, waiting or off) shows as a row of pictograms, the
// way a washing machine shows its program: the running ones lit (a ring filling with their share), the done ones
// ticked, the off ones crossed out with why in their tip. With the program shown there is no bar (the user,
// 2026-12-16: "no need in progress bar as we move to circles"); a run without one keeps the bar.
import { LitElement, html, css, nothing } from 'lit';

// Each stage's pictogram, short name, meaning and nudge, as its module declares it (registry.Stage, D212): the page
// puts them in window.KEPT_STAGES; a stage it does not know is a dot with its own name
const looks = name => (window.KEPT_STAGES || {})[name] || { icon: '•', short: name, long: '', nudge: '' };
const SAID = { done: 'done', running: 'running', blocked: 'waits its turn', held: 'held', sleeping: 'sleeping',
  waiting: 'not started yet', off: 'off' };

// A stage's circle; one with a known share fills a ring around it, its failed share in red after it (D197: "keep
// the progress disc", "render failed sector too")
// Each pictogram centred by eye, not by its box (the user: "all icons should be properly centered visually"):
// measured in Edge, every glyph's ink sits 0.5 to 1 px under its box's middle, so all go up a pixel; a play
// triangle's weight is a third of the way from its flat side, so it goes right too
const glyph = (icon, nudge) => html`<span class="glyph ${nudge || ''}">${icon}</span>`;
const dot = (stage, icon, nudge) => typeof stage.percent === 'number' && stage.state !== 'done' && stage.state !== 'off'
  ? html`<span class="dot share" style="--p: ${stage.percent.toFixed(1)}; --f: ${(stage.failed_percent || 0).toFixed(1)}">${glyph(icon, nudge)}</span>`
  : html`<span class="dot">${glyph(icon, nudge)}</span>`;

// The tip of a stage: everything about it (D197: "on hover you can show in tooltip detailed info")
const tipOf = (stage, name) => `${name}${looks(stage.stage).long ? ` (${looks(stage.stage).long})` : ''}: ${
  stage.tip || `${SAID[stage.state] || stage.state}${stage.why ? ` (${stage.why})` : ''}`}`;

// The bar: only for a run without a program (its circles show how far each stage is) and with a share to show
const bar = view => view.pipeline || view.percent === null || view.percent === undefined ? nothing
  : html`<div class="bar"><span style="width: ${view.percent.toFixed(1)}%"></span></div>`;

class KeptProgress extends LitElement {
  static properties = { key: { type: String }, view: { attribute: false }, compact: { type: Boolean, reflect: true },
    hovered: { state: true }, chatLink: { type: String, attribute: 'chat-link' } };

  static styles = css`
    :host { display: block; width: 100%; }
    :host([hidden]) { display: none; }
    .bar { height: 6px; border-radius: 3px; overflow: hidden; margin: 6px 0 3px;
      background: color-mix(in srgb, var(--accent, var(--wa-color-brand-fill-loud)) 15%, transparent); }
    .bar > span { display: block; height: 100%; border-radius: 3px; transition: width .6s ease;
      background: var(--accent, var(--wa-color-brand-fill-loud)); }
    .text { font-size: 12.5px; color: var(--muted, var(--wa-color-text-quiet)); overflow-wrap: anywhere; }
    .program { display: flex; align-items: flex-start; margin: 6px 0 2px; }
    /* each stage up to 72px, narrower when they don't fit (nine made 648px in a card's 528px, the user: "still won't
       fit", 2026-12-30); a long name wraps under its circle */
    .stage { display: flex; flex-direction: column; align-items: center; gap: 3px; flex: 0 1 72px; min-width: 0;
      position: relative; font-size: 11px; color: var(--muted, var(--wa-color-text-quiet)); text-align: center;
      line-height: 1.2; }
    .stage + .stage::before { content: ""; position: absolute; top: 15px; right: calc(50% + 17px); width: calc(100% - 34px);
      height: 2px; background: var(--line, #ccc); }
    /* what is done steps back, what is left stands out (the user, 2026-12-23: "three rows and it's distracting now.
       whatever is done should be dimmed. but think how to differentiate done with waiting"): done is faded and solid,
       with its tick and no word under it; waiting is full strength with a dashed outline and how much is left; the
       running one alone is bright and glowing */
    .stage.done { opacity: .35; }
    .stage.done .left { display: none; }
    .dot { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; font-size: 15px;
      border: 2px solid var(--line, #ccc); background: var(--card, #fff); position: relative; box-sizing: border-box; }
    .glyph { display: block; line-height: 1; transform: translateY(-1px); }
    .glyph.nudge-play { transform: translate(1.5px, -1px); }
    .done .dot { border-color: var(--accent, #2563eb);
      background: color-mix(in srgb, var(--accent, #2563eb) 14%, var(--card, #fff)); }
    .done .dot::after { content: "✓"; position: absolute; right: -5px; bottom: -4px; width: 14px; height: 14px;
      border-radius: 50%; background: var(--accent, #2563eb); color: var(--on-accent, #fff); font-size: 9px;
      display: grid; place-items: center; font-weight: 700; }
    .running .dot { border-color: var(--accent, #2563eb); animation: glow 1.6s ease-in-out infinite; }
    /* a running stage's own share: a ring filling around its circle (the user, 2026-12-16) */
    .dot.share { border-color: transparent; }
    .dot.share::before { content: ""; position: absolute; inset: -2px; border-radius: 50%;
      background: conic-gradient(var(--accent, #2563eb) calc(var(--p) * 1%),
                                 var(--danger, #c33) 0 calc((var(--p) + var(--f, 0)) * 1%),
                                 color-mix(in srgb, var(--accent, #2563eb) 18%, transparent) 0);
      -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - 3px), #000 calc(100% - 3px));
              mask: radial-gradient(farthest-side, transparent calc(100% - 3px), #000 calc(100% - 3px)); }
    .running { color: var(--text, inherit); font-weight: 600; }
    .waiting .dot, .sleeping .dot, .blocked .dot { border-style: dashed; border-color: var(--muted, #888); }
    .waiting .dot, .sleeping .dot { filter: grayscale(1); }
    /* a name breaks between its words, a single long one hyphenated, never cut anywhere (the user, 2027-01-01:
       "Transcript / s": "transcropts wrapped doesn't look good") */
    .name { max-width: 100%; overflow-wrap: normal; word-break: normal; hyphens: auto; }
    .left { font-size: 10.5px; opacity: .85; white-space: nowrap; }
    /* its own tip, drawn with each reading: the browser's title stayed as it was while open (the user: "tooltip is
       outdated should be refreshed consistently and don't lie to user about what is going on", 2026-12-22) */
    .tip { position: absolute; top: calc(100% + 4px); left: 50%; transform: translateX(-50%); z-index: 10;
      width: max-content; max-width: 280px; padding: 5px 8px; border-radius: 6px; text-align: left;
      font-size: 12px; font-weight: 400; line-height: 1.35; white-space: normal; pointer-events: none;
      color: var(--card, #fff); background: var(--text, #222); box-shadow: 0 2px 8px rgb(0 0 0 / .2); }
    .stage.linked { cursor: pointer; }
    .stage.linked:hover .name { text-decoration: underline; }
    .off .dot { opacity: .35; filter: grayscale(1); border-style: dashed; }
    .off .name { text-decoration: line-through; opacity: .6; }
    /* held: it has work, and something other than its turn holds it (the disk's floor, a model missing, the store
       locked): a solid amber ring with "!", unlike waiting its turn, dashed and grey (the user, 2026-12-30: "render
       bubble differently so you can see that it has a job but something prevents it") */
    .held .dot { border-color: var(--warning, #d97706); border-style: solid;
      background: color-mix(in srgb, var(--warning, #d97706) 10%, var(--card, #fff)); }
    .held .dot::after { content: "!"; position: absolute; right: -5px; bottom: -4px; width: 14px; height: 14px;
      border-radius: 50%; background: var(--warning, #d97706); color: #fff; font-size: 10px; font-weight: 700;
      display: grid; place-items: center; }
    .held .name, .held .left { color: var(--warning, #b45309); }
    .mini .held .dot::after { width: 10px; height: 10px; font-size: 7px; right: -4px; bottom: -3px; }
    @keyframes glow {
      0%, 100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent, #2563eb) 45%, transparent); }
      50% { box-shadow: 0 0 0 6px color-mix(in srgb, var(--accent, #2563eb) 0%, transparent); } }
    @media (prefers-reduced-motion: reduce) { .running .dot { animation: none; } }
    .mini { display: flex; align-items: center; gap: 8px; font-size: 12px;
      color: var(--muted, var(--wa-color-text-quiet)); }
    .mini .program { margin: 0; gap: 3px; }
    .mini .stage { flex: none; }
    .mini .stage + .stage::before, .mini .name { display: none; }
    .mini .dot { width: 20px; height: 20px; font-size: 10px; border-width: 1.5px; }
    .mini .done .dot::after { width: 10px; height: 10px; font-size: 7px; right: -4px; bottom: -3px; }
    .mini .bar { flex: 1; margin: 0; min-width: 60px; }
    .mini .short { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; min-width: 0; }
  `;

  constructor() {
    super();
    this.key = '';
    this.view = null;
    this.onStatus = event => this.take(event.detail);
  }

  connectedCallback() {
    super.connectedCallback();
    if (this.view === null && this.dataset.view) {
      try { this.view = JSON.parse(this.dataset.view); } catch (err) { this.view = null; }
    }
    if (this.key) document.addEventListener('kept-status', this.onStatus);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    document.removeEventListener('kept-status', this.onStatus);
  }

  take(data) {
    const found = this.key === 'all' ? data.totals.progress
      : (data.chats.find(chat => String(chat.chat_id) === this.key) || {}).progress;
    this.view = found || null;
  }

  updated() {
    this.hidden = !this.view;
  }

  render() {
    const view = this.view;
    if (!view) return nothing;
    if (this.compact) return this.mini(view);
    return html`
      ${view.pipeline ? html`<div class="program" role="list" aria-label="the run's stages">${view.pipeline.map(stage => {
        const { icon, short: name, nudge } = looks(stage.stage);
        const href = this.linkOf(stage);
        const tip = href ? `${tipOf(stage, name)} · click: ${LINKS[stage.link]}` : tipOf(stage, name);
        return html`<div class="stage ${stage.state} ${href ? 'linked' : ''}" role=${href ? 'link' : 'listitem'}
          tabindex="0" aria-label=${tip} @click=${e => this.open(e, href)}
          @keydown=${e => { if (e.key === 'Enter') this.open(e, href); }}
          @mouseenter=${() => { this.hovered = stage.stage; }} @mouseleave=${() => { this.hovered = null; }}
          @focus=${() => { this.hovered = stage.stage; }} @blur=${() => { this.hovered = null; }}>
          ${this.hovered === stage.stage ? html`<span class="tip" role="tooltip">${tip}</span>` : nothing}
          ${dot(stage, icon, nudge)}<span class="name" lang="en">${name}</span>${
            stage.left ? html`<span class="left">${stage.left}</span>` : nothing}</div>`;
      })}</div>` : nothing}
      ${bar(view)}
      ${view.pipeline ? nothing : html`<div class="text">${view.text}</div>`}`;  // with circles, all of it in their tips
  }
}

// A circle standing for a part of the chat's badge opens what that part opened (Q290: its Files circle, the
// messages whose files wait to download, when "1 to download" left the badge for it): the server names the filter,
// the row gives its chat's address (chat-link)
const LINKS = { pending: 'show the messages whose files wait to download' };

KeptProgress.prototype.linkOf = function linkOf(stage) {
  return stage.link in LINKS && this.chatLink ? `${this.chatLink}?tags=${stage.link}` : '';
};

KeptProgress.prototype.open = function open(e, href) {  // a link inside the row's link: its own place, not the row's
  if (!href) return;
  e.preventDefault();
  e.stopPropagation();
  location.href = href;
};

// The folded chat header's one line: the stages as small dots (or the bar), the step in short; the whole in the tip.
KeptProgress.prototype.mini = function mini(view) {
  const short = view.text.split(' · ').slice(0, 2).join(' · ');
  return html`<div class="mini" title=${view.text}>
    ${view.pipeline ? html`<div class="program" role="list" aria-label="the run's stages">${view.pipeline.map(stage => {
      const { icon, short: name, nudge } = looks(stage.stage);
      const tip = tipOf(stage, name);
      return html`<div class="stage ${stage.state}" role="listitem" title=${tip} aria-label=${tip}>
        ${dot(stage, icon, nudge)}</div>`;
    })}</div>` : nothing}
    ${bar(view)}
    <span class="short">${short}</span>
  </div>`;
};

customElements.define('kept-progress', KeptProgress);
