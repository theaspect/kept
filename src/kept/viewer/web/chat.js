// The server-drawn pages' script (chat, Timeline, search...): moved out of viewer.py (D095).
// Images enlarge on the page instead of opening their file: Esc, the close button (shown on hover) or a click
// outside the image closes it. Ctrl, Shift or middle click still open the file in a new tab.
const lightbox = (() => {
  const box = document.createElement('div');
  box.id = 'lightbox';
  box.hidden = true;
  box.innerHTML = '<img alt=""><button type="button" class="lb-close" aria-label="Close" title="Close (Esc)">✕</button>';
  document.body.append(box);
  const img = box.querySelector('img');
  const close = () => {
    if (box.hidden) return;
    box.hidden = true;
    img.removeAttribute('src');
    document.documentElement.classList.remove('lightbox-open');
  };
  box.addEventListener('click', e => { if (e.target !== img) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  return {
    open(src, alt) {
      img.src = src;
      img.alt = alt || '';
      box.hidden = false;
      document.documentElement.classList.add('lightbox-open');
      box.querySelector('.lb-close').focus({preventScroll: true});
    },
  };
})();
document.addEventListener('click', e => {
  const zoom = e.target.closest('a.zoom');
  if (zoom && e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) {
    e.preventDefault();
    const shown = zoom.querySelector('img');
    lightbox.open(zoom.href, shown && shown.alt);
    return;
  }
  if (e.target.classList.contains('spoiler')) e.target.classList.add('shown');
  const button = e.target.closest('.tab-button');
  if (button) {  // show the panel at the clicked button's position, in this tab group only
    const group = button.closest('.tabs');
    const buttons = [...group.querySelector(':scope > .tab-bar').children];
    const panels = [...group.querySelectorAll(':scope > .tab-panel')];
    const index = buttons.indexOf(button);
    buttons.forEach((b, i) => b.classList.toggle('active', i === index));
    panels.forEach((p, i) => p.classList.toggle('active', i === index));
    group.querySelectorAll('video').forEach(v => { if (!v.closest('.tab-panel.active')) v.pause(); });
  } });

// Chat pages: read top-down, newest at the bottom. Opens at the newest message, at a #m... message from search,
// or at the top of a day chosen on the rail. Pages load while scrolling near either end.
// Videos are sized from Telegram's dimensions up front; once the browser knows the real ones, use those (Telegram
// can report wrong sizes, e.g. 320x320 for a portrait clip), keeping the same height cap. A card's videos size
// themselves (message-body.js, fitVideo); this serves the pages still drawn on the server (an Instant View).
document.addEventListener('loadedmetadata', e => {
  const v = e.target;
  if (!(v instanceof HTMLVideoElement) || v.closest('kept-message')) return;
  if (!v.classList.contains('media') || !v.videoWidth || !v.videoHeight) return;
  const shown = v.getAttribute('width') && v.getAttribute('height') ? v.getAttribute('width') / v.getAttribute('height') : 0;
  const real = v.videoWidth / v.videoHeight;
  if (shown && Math.abs(shown - real) < 0.02) return;
  v.style.aspectRatio = `${v.videoWidth} / ${v.videoHeight}`;
  v.style.width = `min(100%, ${Math.round(520 * real)}px)`;
  v.style.height = 'auto';
}, true);

// A playing video pauses once it is scrolled out of view (the user, 2026-12-14); only videos that play are watched,
// so cards loaded later and preview tabs need nothing more. Fullscreen is left alone.
const offscreen = new IntersectionObserver(entries => entries.forEach(entry => {
  const video = entry.target;
  if (!entry.isIntersecting && !video.paused && document.fullscreenElement !== video) video.pause();
}));
document.addEventListener('play', e => {
  if (e.target instanceof HTMLVideoElement) offscreen.observe(e.target);
}, true);
document.addEventListener('pause', e => {
  if (e.target instanceof HTMLVideoElement) offscreen.unobserve(e.target);
}, true);

// A span acting as a link inside a link (the failed count on a home row): go to its own page, not the row's.
document.addEventListener('click', e => {
  const link = e.target.closest('[data-href]');
  if (!link) return;
  e.preventDefault();
  e.stopPropagation();
  location.href = link.dataset.href;
});
document.addEventListener('keydown', e => {
  const link = e.target.closest && e.target.closest('[data-href]');
  if (!link || e.key !== 'Enter') return;
  e.preventDefault();
  location.href = link.dataset.href;
});

// The chat title bar sticks right under the top bar, whatever height the top bar has.
const topBar = document.querySelector('header');
const keepHeight = () => {
  const root = document.documentElement.style, chatHead = document.querySelector('.chat-head');
  root.setProperty('--header-height', topBar.offsetHeight + 'px');
  root.setProperty('--chat-head-height', (chatHead ? chatHead.offsetHeight : 0) + 'px');
};
keepHeight();
window.addEventListener('resize', keepHeight);
// The chat head grows and shrinks on its own (the live progress lines of a running sync come and go): measure again
// whenever it does, or the cards' sticky headers stop short of it and a strip of the card shows between them.
if (window.ResizeObserver) {
  const watcher = new ResizeObserver(keepHeight);
  watcher.observe(topBar);
  const head = document.querySelector('.chat-head');
  if (head) watcher.observe(head);
}
