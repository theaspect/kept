// <kept-message-list kind="chat|all|search" src="...">: the list of message cards on a chat's page, the Timeline and
// search (D099). It loads pages of messages as JSON (`items`, each its `parts`: cards, blocks, placeholders, gap notes,
// drawn by message-parts.js; the `older` and `newer` pages' addresses),
// more near either end while scrolling, and keeps the view still when a page lands above. It holds the opening place
// (the newest message, a chosen day, a linked #m... message) while pictures load, until the reader scrolls.
// A chat's list also follows the address bar, grows its ends while a sync runs and redraws cards whose file arrived.
// Search results come in rank order, the query's words highlighted, each under the reason it came up.
// Drawn into the page, not a shadow root: the cards need the page's stylesheet and chat.js's handlers. chat.js's rail
// and block editing drive it through its methods once it says `kept-list-ready`.
import { draw } from '@kept/message-parts.js';  // the cards, blocks, placeholders, gap notes (D100)
import { editBlocks } from '@kept/block-edit.js';
import { track } from '@kept/activity.js';  // the bottom line: what loads, and how long it took
import { fold } from '@kept/quiet.js';  // each card says only what changed since the one above (D163)
import { on } from '@kept/events.js';  // what changed elsewhere: a card's files kept (D262)

const TEXT = {
  older: {more: 'scroll up for older messages', end: 'beginning of the archive', loading: 'loading older messages…'},
  newer: {more: 'scroll down for newer messages', end: 'newest message', loading: 'loading newer messages…'},
  search: {more: 'more results', end: 'no more results', loading: 'loading more results…'},
};
const HOW = {
  words: ['words', 'matched by its words'],
  meaning: ['meaning', 'matched by meaning (no word of the query need be in it)'],
  both: ['words + meaning', 'matched by its words and by meaning'],
};
const MAX_CARDS = 300;  // cards kept in a chat's list; the far end is unloaded and fetched again when scrolled back to
// Where highlighting does not go: the card's header band, its tags, buttons, and what is marked already
const NO_HIGHLIGHT = '.msg-top, .msg-tags, button, script, style, mark, .result-head';

const element = (tag, className, text = '') => Object.assign(document.createElement(tag), {className, textContent: text});

class KeptMessageList extends HTMLElement {
  connectedCallback() {
    if (this.list) return;
    this.kind = this.getAttribute('kind') || 'chat';
    this.src = this.getAttribute('src');
    this.olderEnd = element('div', 'sentinel');
    this.olderEnd.id = 'older-sentinel';
    this.newerEnd = element('div', 'sentinel');
    this.newerEnd.id = 'newer-sentinel';
    this.list = element('div', this.kind === 'chat' ? '' : 'readonly');
    this.list.id = 'messages';
    if (this.kind === 'all') this.list.dataset.all = '1';
    if (this.kind === 'search') this.list.classList.add('search-results');
    this.append(this.olderEnd, this.list, this.newerEnd);
    this.loading = new Set();
    this.paused = false;   // while the rail is dragged: pages loading mid-drag would shift everything
    this.pinned = true;    // the opening place is held until the reader scrolls
    this.ownScrollY = null;
    this.open();
  }

  // ---- pages

  // what the list is, for the bottom line (<kept-activity>): "Timeline: older messages"
  where() {
    return this.kind === 'all' ? 'Timeline' : this.kind === 'search' ? 'Search' : 'Chat';
  }

  async fetchPage(link, signal, what = '') {  // `what`: shown on the bottom line while it loads (none: quiet)
    const asked = fetch(link, {signal});
    const response = await (what ? track(`${this.where()}: ${what}`, asked) : asked);
    if (!response.ok) {
      const said = await response.json().catch(() => ({}));
      throw new Error(said.error || `the viewer answered ${response.status}`);
    }
    return response.json();
  }

  // The page's items as elements: a chat's or the Timeline's cards as they come; a search result under its reason
  nodes(page) {
    const found = this.kind === 'all' ? this.timelinePage(page) : null;
    if (found) return found;
    return this.drawn(page);
  }

  // The Timeline's page: its elements carry the page's own neighbours, so the far end can be dropped page by page
  // and fetched again from there (it kept every card it ever loaded, heavier with each page, 2026-12-17)
  timelinePage(page) {
    const items = this.drawn(page);
    this.pageNo = (this.pageNo || 0) + 1;
    items.forEach(el => Object.assign(el.dataset, {page: this.pageNo, pageOlder: page.older || '',
                                                   pageNewer: page.newer || ''}));
    return items;
  }

  drawn(page) {
    const found = [];
    for (const item of page.items || []) {
      const cards = draw(item.parts);
      if (this.kind !== 'search') { found.push(...cards); continue; }
      const result = element('div', 'result');
      result.dataset.page = page.page || 0;  // the address names it while it is read (followResults)
      const head = this.reason(item);
      if (head) result.append(head);
      result.append(...cards);
      const copies = item.copies || [];
      if (copies.length) {  // the same post found in other chats: folded under the oldest (D253)
        const also = element('details', 'result-copies');
        const names = [...new Set(copies.map(c => c.chat))].join(', ');
        also.append(element('summary', '', `Also in ${copies.length === 1 ? 'another chat' : `${copies.length} more chats`}: ${names}`));
        copies.forEach(c => also.append(...draw(c.parts)));
        result.append(also);
      }
      found.push(result);
    }
    return found;
  }

  mark(nodes, page) {  // search's words, once the cards are on the page and have drawn their text
    if (page.highlight) nodes.forEach(n => highlight(n, page.highlight));
  }

  reason(item) {  // why a result came up: words, meaning or both, and the words where they matched
    const [label, tip] = HOW[item.how] || [];
    const parts = item.snippet || [];
    const seen = item.seen || [];
    if (!label && !parts.length && !seen.length) return null;
    const head = element('div', 'result-head');
    if (label) head.append(Object.assign(element('span', 'match-how', label), {title: tip}));
    if (seen.length) {  // where its words were found (seen: in the search narrows it)
      head.append(Object.assign(element('span', 'match-how', `in ${seen.join(', ')}`),
                                {title: 'where its words were found; seen:ocr, seen:transcript... narrow a search'}));
    }
    if (parts.length) {
      const snippet = element('span', 'snippet');
      snippet.title = 'where its words matched: its text, a caption, a link preview, text in a picture or a transcript';
      snippet.append(...parts.map(([text, marked]) => marked ? element('mark', '', text) : document.createTextNode(text)));
      head.append(snippet);
    }
    return head;
  }

  // The ends: where the next pages are, and what they say
  setEnd(sentinel, link) {
    sentinel.dataset.href = link || '';
    const words = this.kind === 'search' ? TEXT.search : sentinel === this.olderEnd ? TEXT.older : TEXT.newer;
    sentinel.textContent = link ? words.more : words.end;
    // a search's end says so (the user, 2026-12-21: "should be no more results"), unless it found nothing at all
    sentinel.hidden = this.kind === 'search' && (sentinel === this.olderEnd || (!link && !this.list.children.length));
  }

  async open() {
    let page;
    try {
      page = await this.fetchPage(this.src, undefined, 'opening');
    } catch (e) {
      this.list.replaceChildren(element('p', 'muted', `Cannot load the messages: ${e.message}`));
      return;
    }
    this.mode = page.mode;
    this.list.dataset.mode = page.mode;
    const items = this.nodes(page);
    this.list.append(...items);
    fold(this.list);
    this.mark(items, page);
    this.setEnd(this.olderEnd, page.older);
    this.setEnd(this.newerEnd, page.newer);
    this.dispatchEvent(new CustomEvent('kept-list-page', {bubbles: true, detail: page}));
    if (this.kind === 'search') await this.reopenResults();
    this.target = location.hash.startsWith('#m') ? document.getElementById(location.hash.slice(1)) : null;
    this.holdPlace();
    this.watchEnds();
    this.markStuckHeaders();
    if (this.kind === 'chat') { this.followAddress(); this.followSync(); }
    if (this.kind === 'search') this.followResults();
    if (this.kind === 'chat') editBlocks(this);  // joining and cutting blocks (block-edit.js)
    this.ready = true;  // for whoever comes later than the event (the rail's script may load after it)
    this.dispatchEvent(new CustomEvent('kept-list-ready', {bubbles: true}));
  }

  // ---- the view

  own(fn) {  // a scroll the page makes itself, not the reader's
    fn();
    this.ownScrollY = window.scrollY;
  }

  // Images and videos grow the page as they load; until the reader scrolls (or for 8 s), keep the opening position:
  // the newest message at the bottom, the linked message, or the chosen day. Hold a message, not the list: older
  // pages load above the chosen day right away, and "the top of the list" would then be an older day (2026-12-14).
  holdPlace() {
    if (this.mode === 'top') { this.pinned = false; return; }
    const dayStart = this.mode === 'after' ? this.list.firstElementChild : null;
    const settle = () => this.own(() => {
      if (this.target) this.target.scrollIntoView({block: 'center'});
      else if (this.mode === 'newest') window.scrollTo(0, document.documentElement.scrollHeight);
      else if (dayStart) dayStart.scrollIntoView({block: 'start'});
    });
    const unpin = () => { this.pinned = false; };
    ['wheel', 'keydown', 'touchstart', 'pointerdown'].forEach(e => window.addEventListener(e, unpin, {once: true}));
    setTimeout(unpin, 8000);
    window.addEventListener('scroll', () => {
      if (this.pinned && this.ownScrollY !== null && Math.abs(window.scrollY - this.ownScrollY) > 4) unpin();
    });
    settle();
    new ResizeObserver(() => { if (this.pinned) settle(); }).observe(this.list);
    window.addEventListener('load', () => { if (this.pinned) settle(); });
  }

  // A header pinned under the chat title (its card's top scrolled away) loses its rounded top corners: the white
  // card behind showed through them as little triangles (2026-12-14).
  markStuckHeaders() {
    let frame = 0;
    const mark = () => {
      frame = 0;
      this.list.querySelectorAll('.msg-top').forEach(band => {
        const r = band.getBoundingClientRect();
        if (r.bottom < 0 || r.top > window.innerHeight) return band.classList.remove('stuck');
        band.classList.toggle('stuck', r.top > band.parentElement.getBoundingClientRect().top + 1);
      });
    };
    window.addEventListener('scroll', () => { if (!frame) frame = requestAnimationFrame(mark); });
  }

  // ---- loading near the ends

  watchEnds() {
    [[this.olderEnd, true], [this.newerEnd, false]].forEach(([sentinel, older]) => {
      new IntersectionObserver(entries => { if (entries.some(e => e.isIntersecting)) this.load(older); },
                               {rootMargin: '800px 0px'}).observe(sentinel);
    });
    // And on scrolling, once a frame: a second way for an end within 800 px to load, should the observer miss it
    let frame = 0;
    window.addEventListener('scroll', () => {
      if (frame) return;
      frame = requestAnimationFrame(() => { frame = 0; if (!this.paused) this.near(); });
    });
  }

  near() {  // the ends within 800 px of the screen load their pages
    [[this.olderEnd, true], [this.newerEnd, false]].forEach(([sentinel, older]) => {
      const r = sentinel.getBoundingClientRect();
      if (!sentinel.hidden && r.bottom > -800 && r.top < window.innerHeight + 800) this.load(older);
    });
  }

  async load(older) {
    const sentinel = older ? this.olderEnd : this.newerEnd;
    const link = sentinel.dataset.href;
    if (!link || this.loading.has(sentinel) || this.paused) return;
    this.loading.add(sentinel);
    sentinel.textContent = (this.kind === 'search' ? TEXT.search : older ? TEXT.older : TEXT.newer).loading;
    try {
      const page = await this.fetchPage(link, undefined, this.kind === 'search' ? 'more results'
        : older ? 'older messages' : 'newer messages');
      const items = this.nodes(page);
      if (older) this.prependKeepingView(items);
      else { this.list.append(...items); fold(this.list); }
      this.mark(items, page);
      this.trim(older);
      this.setEnd(sentinel, older ? page.older : page.newer);
    } catch (e) {
      sentinel.textContent = `⚠ ${e.message}: scroll again to retry`;
    } finally {
      this.loading.delete(sentinel);
    }
  }

  loadNear() {  // pages near either end that would have loaded while paused (a rail drag) load now
    this.paused = false;
    this.near();
  }

  prependKeepingView(items) {
    const before = document.documentElement.scrollHeight;
    this.list.prepend(...items);
    fold(this.list);  // before measuring: what it folds changes the height above the view
    this.own(() => window.scrollBy(0, document.documentElement.scrollHeight - before));
  }

  // A link to the page reaching from a message: the list's own address with another cursor
  cursorLink(key, id) {
    const url = new URL(this.src, location.origin);
    ['before', 'after', 'skip', 'first', 'last'].forEach(k => url.searchParams.delete(k));
    url.searchParams.set(key, id);
    return url.pathname + url.search;
  }

  static ids(el) {  // the messages an element of the list holds: a card, a block, a placeholder's place
    if (el.dataset.first) return [+el.dataset.first, +el.dataset.last];
    return [...(el.id && /^m[0-9]/.test(el.id) ? [el] : []), ...el.querySelectorAll('[id^="m"]')]
      .map(x => +x.id.slice(1)).filter(n => n);
  }

  trim(keptOlder) {  // a chat and the Timeline keep MAX_CARDS; search keeps all its results
    if (this.kind === 'all') return this.trimPages(keptOlder);
    if (this.kind !== 'chat') return;
    const items = [...this.list.children];
    if (items.length <= MAX_CARDS) return;
    const extra = items.slice(...(keptOlder ? [MAX_CARDS] : [0, items.length - MAX_CARDS]));
    if (keptOlder) {  // dropped the newest: the bottom loads again after the last kept message
      extra.forEach(el => el.remove());
      this.setEnd(this.newerEnd, this.cursorLink('after', Math.max(...KeptMessageList.ids(this.list.lastElementChild))));
    } else {  // dropped the oldest: keep the view still, the top loads again before the first kept message
      const before = document.documentElement.scrollHeight;
      extra.forEach(el => el.remove());
      this.own(() => window.scrollBy(0, document.documentElement.scrollHeight - before));
      this.setEnd(this.olderEnd, this.cursorLink('before', Math.min(...KeptMessageList.ids(this.list.firstElementChild))));
    }
  }

  trimPages(keptOlder) {  // the Timeline: whole pages from the far end, its loader set to the page kept next to them
    const pages = () => [...new Set([...this.list.children].map(el => el.dataset.page).filter(Boolean))];
    if (this.list.children.length <= MAX_CARDS || pages().length < 2) return;
    const before = document.documentElement.scrollHeight;
    while (this.list.children.length > MAX_CARDS && pages().length > 1) {
      const all = pages(), drop = keptOlder ? all[all.length - 1] : all[0];
      [...this.list.children].filter(el => el.dataset.page === drop).forEach(el => el.remove());
    }
    if (keptOlder) {  // the newest pages dropped: the bottom loads again after the last page kept
      this.setEnd(this.newerEnd, this.list.lastElementChild.dataset.pageNewer);
    } else {  // the oldest dropped: keep the view still, the top loads again before the first page kept
      this.own(() => window.scrollBy(0, document.documentElement.scrollHeight - before));
      this.setEnd(this.olderEnd, this.list.firstElementChild.dataset.pageOlder);
    }
  }

  // ---- what the rail and block editing ask for

  // The address of the list's page for a link of the page itself (a rail tick: /chat/ID?after=...)
  pageLink(href) {
    const url = new URL(href, location.origin);
    url.pathname = url.pathname.replace(/^[/]chat[/]/, '/api/list/chat/').replace(/^[/]all$/, '/api/list/all');
    return url;
  }

  // A day not loaded, shown at once while the rail is dragged: a small page from there replaces the list, and
  // scrolling on continues from it. `still()` says whether it is still wanted when it arrives. Returns whether shown.
  async showPage(href, limit, signal, still = () => true) {
    const url = this.pageLink(href);
    url.searchParams.set('limit', limit);
    let page;
    try { page = await this.fetchPage(url.pathname + url.search, signal, 'the day chosen'); } catch (e) { return false; }
    if (!still()) return false;
    this.list.replaceChildren(...this.nodes(page));
    fold(this.list);
    this.setEnd(this.olderEnd, page.older);
    this.setEnd(this.newerEnd, page.newer);
    return true;
  }

  // The stretch already shown, drawn again (after a block change): returns once it is in place
  async refreshRange(first, last) {
    const url = new URL(this.cursorLink('first', first), location.origin);
    url.searchParams.set('last', last);
    const page = await this.fetchPage(url.pathname + url.search, undefined, 'drawing the change');
    this.list.replaceChildren(...this.nodes(page));
    fold(this.list);
  }

  // ---- a chat's list: the address bar, and a running sync

  // The address bar follows the message being read: reloading or sharing it opens the chat right there.
  // replaceState: no reload, no extra history entries; skipped while the opening position is still settling.
  followAddress() {
    let lastId = null, ticking = false;
    const follow = () => {
      ticking = false;
      if (this.pinned) return;
      const probe = window.innerHeight / 3;
      const card = [...this.list.querySelectorAll('[data-day]')].find(c => c.getBoundingClientRect().bottom > probe);
      const id = card && +card.id.slice(1);
      if (!id || id === lastId) return;
      lastId = id;
      const url = new URL(location.href);
      ['before', 'after', 'skip'].forEach(k => url.searchParams.delete(k));
      url.searchParams.set('before', +(card.dataset.pos || id) + 1);  // a block member: the page of the block's place
      url.hash = card.id;
      history.replaceState(null, '', url.pathname + url.search + url.hash);
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(follow); } });
  }

  // ---- search: the address bar follows the result being read (the user, 2026-12-23: "search scrolling should also
  // change url"): ?page=N#m<id>, so reloading, going back or sharing it opens the results right there

  followResults() {
    let lastId = null, ticking = false;
    const follow = () => {
      ticking = false;
      if (this.pinned) return;
      const probe = window.innerHeight / 3;
      const result = [...this.list.querySelectorAll('.result')].find(r => r.getBoundingClientRect().bottom > probe);
      const card = result && result.querySelector('[data-day]');
      if (!card || card.id === lastId) return;
      lastId = card.id;
      const url = new URL(location.href);
      url.searchParams.delete('page');
      if (+result.dataset.page) url.searchParams.set('page', result.dataset.page);
      url.hash = card.id;
      history.replaceState(null, '', url.pathname + url.search + url.hash);
    };
    window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(follow); } });
  }

  // Opened at a result further down (the address followResults wrote): the pages up to it load first, then it is
  // held in view as a chat's linked message is (holdPlace)
  async reopenResults() {
    const wanted = +(new URL(location.href).searchParams.get('page') || 0);
    for (let n = 0; n < wanted && this.newerEnd.dataset.href; n++) await this.load(false);
    if (wanted && location.hash.startsWith('#m')) this.mode = 'result';
  }

  // While a sync runs (the status poll's kept-status event), every 10 s and once more when it ends: an end of the list
  // that is shown takes what the sync has read beyond it; cards whose file arrived are drawn again. Scrolling and
  // dragging go first: nothing changes while a page loads or the rail is dragged. At every reading, the cards' tints
  // follow their downloads (tint).
  followSync() {
    const chat = this.getAttribute('chat');
    let at = 0, syncing = false, busy = false;
    // a card's Download done (download on demand, D262's bus): that card drawn again with its files
    on('kept/files/stored', async e => {
      const card = String(e.properties.chat) === chat && this.list.querySelector(`.msg#m${e.properties.message}`);
      if (!card || busy) return;
      card.dataset.redraw = '1';
      busy = true;
      try { await this.redraw(); } catch (err) { /* the viewer busy: the next reading draws it */ } finally { busy = false; }
    }, 0);
    document.addEventListener('kept-status', async e => {
      this.tint();
      if (busy) return;
      const own = (e.detail.chats || []).find(c => String(c.chat_id) === chat);
      const now = Boolean(own && own.syncing), ended = syncing && !now;
      syncing = now;
      const due = ended || (now && Date.now() - at > 10000);
      if (!due && !this.list.querySelector('.msg[data-redraw]')) return;
      busy = true;
      try {
        if (due) {
          at = Date.now();
          await this.growEnd(true);
          await this.growEnd(false);
        }
        await this.redraw();
      } catch (err) {
        // the viewer busy or gone: the next reading tries again
      } finally {
        busy = false;
      }
    });
  }

  async growEnd(older) {
    const sentinel = older ? this.olderEnd : this.newerEnd;
    if (sentinel.dataset.href || this.loading.has(sentinel) || this.paused) return;  // not an end: scrolling loads
    const shown = [...this.list.children].flatMap(KeptMessageList.ids);
    if (!shown.length) return;
    // the edge shown: the top element's first message, or the bottom one's last (by place, not by number: a forward
    // at its original's time stands among older numbers, D165)
    const ends = [...this.list.children].filter(el => KeptMessageList.ids(el).length);
    const edgeIds = KeptMessageList.ids(older ? ends[0] : ends[ends.length - 1]);
    const edge = older ? Math.min(...edgeIds) : Math.max(...edgeIds);
    this.loading.add(sentinel);
    try {  // the page reaching past the edge, the edge included (its note on what is not loaded is about it)
      const page = await this.fetchPage(this.cursorLink(older ? 'before' : 'after', older ? edge + 1 : edge - 1),
                                        undefined, older ? 'older messages' : 'newer messages');
      const have = new Set(shown);
      const items = this.nodes(page).filter(el => {
        // a gap note names the message below it, shown already at the top: kept, it replaces the old one there
        if (el.classList.contains('gap')) return older || !have.has(+el.dataset.first);
        const ids = KeptMessageList.ids(el);
        return ids.length && !ids.some(id => have.has(id));
      });
      if (older) {
        if (this.list.firstElementChild?.classList.contains('gap')) this.list.firstElementChild.remove();  // the page's own now
        this.prependKeepingView(items);
      } else {
        this.list.append(...items);
        fold(this.list);
      }
      this.setEnd(sentinel, older ? page.older : page.newer);
    } finally {
      this.loading.delete(sentinel);
    }
  }

  // The cards' tints follow their downloads as they finish or fail (a card whose file came is marked to be drawn
  // again): the list's own cards, once per status reading, the first 1,000 shown
  async tint() {
    if (this.tinting) return;
    const cards = [...this.list.querySelectorAll('.msg[id^="m"]')].slice(0, 1000);
    if (!cards.length) return;
    this.tinting = true;
    try {
      const ids = cards.map(c => c.id.slice(1)).join(',');
      const states = await (await fetch(`/downloads.json?chat=${this.getAttribute('chat')}&ids=${ids}`)).json();
      cards.forEach(c => {
        const s = states[c.id.slice(1)];
        if (c.classList.contains('download-pending') && s !== 'pending') c.dataset.redraw = '1';  // its file came
        c.classList.toggle('download-pending', s === 'pending');
        c.classList.toggle('download-failed', s === 'failed');
        if (s) c.title = s === 'failed' ? 'a file of this message failed to download'
                                        : 'a file of this message is waiting to download';
        else c.removeAttribute('title');
      });
    } catch (err) {
      // the viewer busy or gone: the next reading tries again
    } finally {
      this.tinting = false;
    }
  }

  async redraw() {  // cards whose file arrived: the stretch they are in, drawn again
    const stale = [...this.list.querySelectorAll('.msg[data-redraw]')].slice(0, 60);
    if (!stale.length || this.paused) return;
    const ids = stale.map(c => +c.id.slice(1));
    const url = new URL(this.cursorLink('first', Math.min(...ids)), location.origin);
    url.searchParams.set('last', Math.max(...ids));
    const holder = element('div', '');
    holder.append(...this.nodes(await this.fetchPage(url.pathname + url.search)));
    stale.forEach(card => {
      const fresh = holder.querySelector(`#${CSS.escape(card.id)}`);
      if (fresh && fresh.classList.contains('msg')) card.replaceWith(fresh);
      else delete card.dataset.redraw;  // drawn elsewhere (a block's place): the next visit shows it
    });
    fold(this.list);
  }
}

// The query's words marked in a card's own text, captions, previews, text in pictures and transcripts (D184): `starts`
// from where a word starts to its end (what the forms of a word share: "проект" marks all of "проектов"), `words` only
// whole (quoted, or short: "of" marked "offer"). The server leaves out "this", "and" and their like (2026-12-22).
function highlight(root, marks) {
  const escape = list => (list || []).filter(Boolean).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const starts = escape(marks.starts), words = escape(marks.words);
  if (!starts.length && !words.length) return;
  const either = [
    ...(starts.length ? [`(?:${starts.join('|')})[\\p{L}\\p{N}]*`] : []),
    ...(words.length ? [`(?:${words.join('|')})(?![\\p{L}\\p{N}])`] : []),
  ];
  const pattern = new RegExp(`(?<![\\p{L}\\p{N}])(?:${either.join('|')})`, 'giu');
  const has = text => { pattern.lastIndex = 0; return pattern.test(text); };  // a global pattern remembers its place
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: node => node.parentElement && !node.parentElement.closest(NO_HIGHLIGHT) && has(node.data)
      ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT,
  });
  const found = [];
  while (walker.nextNode()) found.push(walker.currentNode);
  found.forEach(node => {
    pattern.lastIndex = 0;
    const parts = document.createDocumentFragment();
    let at = 0;
    for (const match of node.data.matchAll(pattern)) {
      parts.append(node.data.slice(at, match.index), element('mark', 'hit', match[0]));
      at = match.index + match[0].length;
    }
    parts.append(node.data.slice(at));
    node.replaceWith(parts);
  });
}

customElements.define('kept-message-list', KeptMessageList);
