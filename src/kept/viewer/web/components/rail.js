// <kept-rail [chat=<id>] data-view={ticks, now}>: the date rail on a chat's page and the Timeline (2026-12-19, from
// chat.js and viewer.date_rail): Time Machine style, a tick per period with messages, oldest at the top, "Now" at the
// bottom. Ticks grow near the pointer and a tip floats beside them; the period being read is highlighted. Dragging
// scrolls the list live through the loaded days, and a day not loaded yet opens in place; a click or Enter on a tick
// goes there in this page, never a reload. It drives the message list (<kept-message-list>) through its methods once
// the list is ready. On a chat's page it follows a running sync: each status reading (kept-status), at most every 10 s
// and once more when the sync ends, it asks for its ticks again (?part=rail, JSON) and says the chat's new coverage
// line to the head (kept-coverage).
import { LitElement, html, nothing } from 'lit';
import { repeat } from 'lit/directives/repeat.js';
import { classMap } from 'lit/directives/class-map.js';

const make = (tag, className, textContent = '') => Object.assign(document.createElement(tag), {className, textContent});
const DRAG_PAGE = 20;  // a day shown while dragging: a small page, fast to render
const PAGE = 50;       // a day clicked: a full page

class KeptRail extends LitElement {
  static properties = { view: { state: true } };

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    try { this.view = JSON.parse(this.dataset.view || '{}'); } catch (err) { this.view = {ticks: []}; }
    this.followSync();
  }

  render() {
    const v = this.view || {ticks: []};
    return html`<nav id="rail" aria-label="Timeline">${repeat(v.ticks || [], t => t.start, t => html`<a
      class=${classMap({'rail-tick': true, 'month-start': Boolean(t.month), failed: t.failed > 0,
                        pending: !t.failed && t.pending > 0})}
      href=${t.href} draggable="false" data-start=${t.start} data-end=${t.end} data-label=${t.label}
      aria-label=${t.label} data-when=${t.when} data-n=${t.n} data-pending=${t.pending} data-failed=${t.failed}
      data-failed-names=${t.failed_names || ''}>${t.month ? html`<span class="rail-month">${t.month}</span>` : nothing}<span
      class="rail-line"></span></a>`)}<a class="rail-now" href=${v.now} title="the newest messages">Now</a></nav><div
      id="rail-tip" hidden></div>`;
  }

  firstUpdated() {
    this.rail = this.querySelector('#rail');
    this.tip = this.querySelector('#rail-tip');
    const list = document.querySelector('kept-message-list');
    if (!list) return;
    if (list.ready) this.wire(list);
    else list.addEventListener('kept-list-ready', () => this.wire(list), {once: true});
  }

  updated() {
    if (this.redrawn) this.redrawn();  // new ticks: measured again, the highlight kept
  }

  // A chat's ticks again while a sync writes to it (the status bar's readings)
  followSync() {
    const chat = this.getAttribute('chat');
    if (!chat) return;
    let fetched = 0, wasSyncing = this.view.syncing === true, busy = false;
    this.onStatus = async e => {
      const own = (e.detail.chats || []).find(c => String(c.chat_id) === chat);
      const ended = wasSyncing && own && !own.syncing;  // one last refresh when the sync ends
      wasSyncing = Boolean(own && own.syncing);
      if (busy || !own || !(own.syncing || ended) || this.rail?.matches(':hover')) return;
      if (!ended && Date.now() - fetched <= 10000) return;
      busy = true;
      fetched = Date.now();
      try {
        const url = new URL(location.href);
        url.searchParams.set('part', 'rail');
        const found = await (await fetch(url.pathname + url.search, {headers: {Accept: 'application/json'}})).json();
        if (found.rail) this.view = found.rail;
        document.dispatchEvent(new CustomEvent('kept-coverage', {detail: found.coverage || ''}));
      } catch (err) {
        // the viewer busy or gone: the next reading tries again
      } finally {
        busy = false;
      }
    };
    document.addEventListener('kept-status', this.onStatus);
  }

  disconnectedCallback() {
    if (this.onStatus) document.removeEventListener('kept-status', this.onStatus);
    super.disconnectedCallback();
  }

  wire(holder) {
    const list = holder.list, mode = holder.mode, target = holder.target;
    const rail = this.rail, tip = this.tip, topBar = document.querySelector('header');
    let ticks = [], lines = [], labels = [];
    const collect = () => {
      ticks = [...rail.querySelectorAll('.rail-tick')];
      lines = ticks.map(t => t.querySelector('.rail-line'));
      labels = ticks.map(t => t.querySelector('.rail-month'));  // only month starts have one
    };
    collect();
    // While hovering, the tip glides with the pointer and only its text follows the nearest period; snapping to
    // packed ticks made it hop about (2026-12-14). Scrolling still puts it beside the period being read.
    // Two lines (the date, then the counts) in a box of steady width: one-day and several-day ticks alternate,
    // and a box sized to each text made its edge jump (2026-12-14). The period, then three fixed slots: only the
    // numbers change as the pointer moves. Anchored by its first line: a line of failed files grows downward.
    const slots = ['failed', 'pending', 'n'].map(key => {  // messages rightmost: always there, always in place
      const cell = make('span', 'tip-slot');
      const number = make('span', 'tip-num');
      cell.append(number, make('span', 'tip-word', {pending: 'to download', n: 'messages', failed: 'failed'}[key]));
      return {key, cell, number};
    });
    const tipDate = make('div', 'tip-date'), tipFailed = make('div', 'tip-failed');
    const row = make('div', 'tip-slots');
    row.append(...slots.map(s => s.cell));
    tip.replaceChildren(tipDate, row, tipFailed);
    // Sized to this rail: each number as wide as its largest value here, a column dropped when it is zero on every
    // tick, and the box as wide as its widest date with those columns, measured once; again when the rail changes.
    const sizeTip = () => {
      const all = ticks.map(t => t.dataset);
      tip.style.width = 'max-content';
      slots.forEach(({key, cell, number}) => {
        cell.hidden = key !== 'n' && !all.some(d => +d[key] > 0);
        number.style.minWidth = Math.max(1, ...all.map(d => (+d[key] || 0).toLocaleString().length)) + 'ch';
        number.textContent = '';
      });
      const wasHidden = tip.hidden;
      tip.style.visibility = 'hidden';
      tip.hidden = false;
      tipFailed.textContent = '';
      let widest = 0;
      for (const when of new Set(all.map(d => d.when || d.start))) {
        tipDate.textContent = when;
        widest = Math.max(widest, tip.getBoundingClientRect().width);
      }
      tip.style.width = Math.ceil(widest) + 'px';
      tip.hidden = wasHidden;
      tip.style.visibility = '';
    };
    sizeTip();
    const showTip = (tick, text, y) => {
      const r = tick.getBoundingClientRect(), d = tick.dataset;
      tipDate.textContent = d.when || d.start;
      slots.forEach(({key, cell, number}) => {
        const value = +(d[key] || 0);
        number.textContent = value.toLocaleString();
        cell.classList.toggle('zero', !value);
      });
      tipFailed.textContent = d.failedNames || '';
      tip.style.top = (y ?? r.top + r.height / 2) + 'px';
      tip.hidden = false;
    };
    // Month labels never overlap. Which ones show is decided at rest, with room for the magnified size (1.5x), so
    // hovering never hides or reveals one ("hide and seek is not good while hovering", 2026-12-14).
    const declutter = () => {
      const placed = [];
      labels.map((l, i) => l && {l, i}).filter(Boolean)
        .forEach(({l, i}) => {
          const r = ticks[i].getBoundingClientRect(), middle = r.top + r.height / 2;
          const half = l.offsetHeight * 1.5 / 2 + 1;
          const clash = placed.some(p => middle - half < p.bottom && middle + half > p.top);
          l.classList.toggle('crowded', clash);
          if (!clash) placed.push({top: middle - half, bottom: middle + half});
        });
    };
    declutter();
    window.addEventListener('resize', () => declutter());
    // Magnify the ticks around a height on the screen (the pointer, or the period being read); returns the nearest
    const magnify = (y, centers) => {  // centers: tick middles measured once (while dragging)
      let nearest = null, best = Infinity;
      ticks.forEach((t, i) => {
        let middle = centers && centers[i];
        if (middle === undefined) { const r = t.getBoundingClientRect(); middle = r.top + r.height / 2; }
        const d = Math.abs(y - middle);
        const grow = Math.max(0, 1 - d / 90);  // like the Dock: the closer, the bigger
        lines[i].style.width = (12 + 30 * grow) + 'px';
        lines[i].style.opacity = 0.5 + 0.5 * grow;
        if (labels[i]) {  // like Time Machine: the dates near the pointer grow too
          labels[i].style.transform = `scale(${1 + 0.5 * grow})`;
          labels[i].style.color = grow > 0.5 ? 'var(--text)' : '';
        }
        if (d < best) { best = d; nearest = t; }
      });
      return nearest;
    };
    const relax = () => {
      lines.forEach(l => { l.style.width = ''; l.style.opacity = ''; });
      labels.forEach(l => { if (l) { l.style.transform = ''; l.style.opacity = ''; l.style.color = ''; } });
      tip.hidden = true;
    };
    let hovering = false, fade = null, scrolled = false;
    // The magnification rests on the period being read once the reader has scrolled; only its date label fades.
    const restOnCurrent = () => {
      const current = ticks.find(t => t.classList.contains('current'));
      if (!current) return relax();
      const r = current.getBoundingClientRect();
      magnify(r.top + r.height / 2);
    };
    rail.addEventListener('mousemove', e => {
      hovering = true;
      clearTimeout(fade);
      const nearest = magnify(e.clientY);
      if (nearest) showTip(nearest, null, e.clientY);
    });
    rail.addEventListener('mouseleave', () => {
      hovering = false;
      tip.hidden = true;
      if (scrolled) restOnCurrent(); else relax();
    });
    // New ticks (a sync read more): measured again; the period being read keeps its highlight
    this.redrawn = () => {
      collect();
      sizeTip();
      declutter();
      if (scrolled && !hovering) restOnCurrent();
    };

    // Drag along the rail to scroll: the page follows live through the loaded days; let go over a day not loaded
    // yet and the page opens there. A plain click on a tick still jumps (Q33, 2026-12-14).
    let drag = null;
    const cardOn = tick => [...list.querySelectorAll('[data-day]')]
      .find(c => c.dataset.day >= tick.dataset.start && c.dataset.day <= tick.dataset.end);
    // kept light so the rail keeps up with the pointer: ticks measured once per drag (the rail does not move),
    // one step per frame for the latest position only, and a scroll only when the day under the pointer changes
    let frame = 0;
    const step = () => {
      frame = 0;
      if (!drag) return;
      const tick = magnify(drag.y, drag.centers);
      if (!tick) return;
      showTip(tick, null, drag.y);
      if (tick === drag.tick) return;
      drag.tick = tick;
      const card = cardOn(tick);
      if (card) holder.own(() => card.scrollIntoView({block: 'start'}));
      else showDay(tick);
    };
    // A day not loaded shows at once while dragging: a small page from that day replaces the list. A short pause
    // skips days swept past; a request overtaken by the pointer is dropped (waiting for the release felt broken,
    // 2026-12-14). Scrolling from there loads full pages again.
    let dayTimer = 0, dayRequest = null, wanted = null;
    const showDay = (tick, wait = 60, limit = DRAG_PAGE) => {
      wanted = tick;
      clearTimeout(dayTimer);
      dayTimer = setTimeout(async () => {
        if (dayRequest) dayRequest.abort();
        dayRequest = new AbortController();
        // overtaken (a newer day on its way) or there already: nothing replaced
        const shown = await holder.showPage(tick.href, limit, dayRequest.signal,
                                            () => wanted === tick && !cardOn(tick));
        if (!shown) return;
        const first = cardOn(tick) || list.firstElementChild;
        if (first) holder.own(() => first.scrollIntoView({block: 'start'}));
      }, wait);
    };
    rail.addEventListener('pointerdown', e => {
      if (e.button !== 0 || e.target.closest('.rail-now')) return;
      drag = {startY: e.clientY, y: e.clientY, moved: false, tick: null,
              centers: ticks.map(t => { const r = t.getBoundingClientRect(); return r.top + r.height / 2; })};
      rail.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    rail.addEventListener('pointermove', e => {
      if (!drag) return;
      if (!drag.moved && Math.abs(e.clientY - drag.startY) < 4) return;  // a click, so far
      if (!drag.moved) {
        drag.moved = true;
        rail.classList.add('dragging');
        hovering = true;
        holder.paused = true;
      }
      drag.y = e.clientY;
      if (!frame) frame = requestAnimationFrame(step);
    });
    const resumeLoading = () => holder.loadNear();  // pages near either end that would have loaded during the drag
    rail.addEventListener('pointerup', e => {
      if (!drag) return;
      const {moved, tick} = drag;
      drag = null;
      rail.classList.remove('dragging');
      if (moved) resumeLoading();
      if (!moved) {  // a click: the tick under the pointer, its period here in the page
        const clicked = document.elementFromPoint(e.clientX, e.clientY)?.closest('.rail-tick');
        if (clicked) goTo(clicked);
        return;
      }
      if (tick && !cardOn(tick)) showDay(tick, 0);  // not shown yet: right away, in place
    });
    rail.addEventListener('pointercancel', () => {
      const moved = drag && drag.moved;
      drag = null;
      rail.classList.remove('dragging');
      if (moved) resumeLoading();
    });
    // A click on a period, or Enter on a focused tick: there in this page, never a reload (the user, 2026-12-16):
    // scrolled to when its messages are loaded, else a page from there replaces the list, as dragging does
    const goTo = tick => {
      holder.pinned = false;
      const card = cardOn(tick);
      if (card) holder.own(() => card.scrollIntoView({block: 'start'}));
      else showDay(tick, 0, PAGE);
    };
    rail.addEventListener('click', e => {  // pointer clicks are handled above (pointerup)
      const tick = e.target.closest('.rail-tick');
      if (!tick) return;
      e.preventDefault();
      if (!e.detail) goTo(tick);  // Enter: no pointer behind it
    });
    const showWhereWeAre = () => {
      const current = ticks.find(t => t.classList.contains('current'));
      if (!current || hovering) return;
      scrolled = true;
      restOnCurrent();
      showTip(current);
      clearTimeout(fade);
      fade = setTimeout(() => { if (!hovering) tip.hidden = true; }, 1500);
    };
    let ticking = false;
    const mark = () => {
      ticking = false;
      const probe = window.innerHeight / 3;
      const card = [...list.querySelectorAll('[data-day]')].find(c => c.getBoundingClientRect().bottom > probe);
      if (!card) return;
      const day = card.dataset.day;
      ticks.forEach(t => t.classList.toggle('current', t.dataset.start <= day && day <= t.dataset.end));
      // The band: every period with a message on screen, like a scrollbar's thumb.
      const onScreen = [...list.querySelectorAll('[data-day]')].filter(c => {
        const r = c.getBoundingClientRect();
        return r.bottom > topBar.offsetHeight && r.top < window.innerHeight;
      }).map(c => c.dataset.day);
      if (onScreen.length) {
        const first = onScreen.reduce((a, b) => a < b ? a : b), last = onScreen.reduce((a, b) => a > b ? a : b);
        ticks.forEach(t => t.classList.toggle('in-view', t.dataset.start <= last && t.dataset.end >= first));
      }
      // Show where we are once the reader scrolls, or right away when they came to a chosen place
      // (a rail day, a search hit, an errors-page link); a plain opening at the newest message stays calm.
      if (!holder.pinned || mode === 'after' || target) showWhereWeAre();
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(mark); } });
    mark();
  }
}

customElements.define('kept-rail', KeptRail);
