// The server-drawn pages' script (chat, Timeline, search...): moved out of viewer.py (D095).
// Images enlarge on the page instead of opening their file: Esc, the close button (shown on hover) or a click
// outside the image closes it. Ctrl, Shift or middle click still open the file in a new tab.
// Zoom past the window (the user: "why can't I zoom deeper? only till the fullscreen"): the wheel zooms around the
// pointer (to 4x the picture's own pixels, at least 8x the fitted size), a drag moves it, a double click switches
// between fitted and actual size, + - 0 on the keyboard. The page's own zoom cannot do it: the picture is fitted to
// the window, whatever the zoom.
const lightbox = (() => {
  const box = document.createElement('div');
  box.id = 'lightbox';
  box.hidden = true;
  box.innerHTML = '<img alt="" draggable="false" title="Scroll to zoom, drag to move, double-click: actual size">' +
    '<button type="button" class="lb-close" aria-label="Close" title="Close (Esc)">✕</button>';
  document.body.append(box);
  const img = box.querySelector('img');
  let scale = 1, x = 0, y = 0, panned = false, grab = null, corner = null;
  const draw = () => {
    img.style.transform = scale === 1 ? '' : `translate(${x}px, ${y}px) scale(${scale})`;
    box.classList.toggle('zoomed', scale > 1);
  };
  const reset = () => { scale = 1; x = 0; y = 0; draw(); };
  const most = () => Math.max(8, 4 * (img.naturalWidth || 1) / (img.offsetWidth || 1));
  // to `next` around a point of the window: the spot under it stays under it
  const zoomTo = (next, px, py) => {
    next = Math.min(most(), Math.max(1, next));
    if (scale === 1) corner = img.getBoundingClientRect();  // measured unzoomed: the drawn box snaps to pixels
    const cx = px - corner.left, cy = py - corner.top;   // the pointer from the picture's laid-out corner
    x = cx - (next / scale) * (cx - x);                    // the spot under it stays under it
    y = cy - (next / scale) * (cy - y);
    scale = next;
    if (scale === 1) { x = 0; y = 0; }
    draw();
  };
  const close = () => {
    if (box.hidden) return;
    box.hidden = true;
    img.removeAttribute('src');
    reset();
    document.documentElement.classList.remove('lightbox-open');
  };
  box.addEventListener('click', e => {
    if (panned) { panned = false; return; }  // the end of a drag, not a click
    if (e.target !== img) close();
  });
  box.addEventListener('wheel', e => {
    e.preventDefault();  // the page's own zoom and scroll stay as they are
    zoomTo(scale * Math.exp(-e.deltaY * 0.0015), e.clientX, e.clientY);
  }, { passive: false });
  img.addEventListener('dblclick', e => {
    if (scale > 1) { reset(); return; }
    zoomTo(Math.max(2, (img.naturalWidth || 0) / (img.offsetWidth || 1)), e.clientX, e.clientY);
  });
  img.addEventListener('pointerdown', e => {
    if (scale === 1 || e.button !== 0) return;
    grab = { px: e.clientX, py: e.clientY, x, y };
    img.setPointerCapture(e.pointerId);
    box.classList.add('panning');
  });
  img.addEventListener('pointermove', e => {
    if (!grab) return;
    x = grab.x + e.clientX - grab.px;
    y = grab.y + e.clientY - grab.py;
    panned = panned || Math.abs(e.clientX - grab.px) + Math.abs(e.clientY - grab.py) > 3;
    draw();
  });
  const release = () => { grab = null; box.classList.remove('panning'); };
  img.addEventListener('pointerup', release);
  img.addEventListener('pointercancel', release);
  document.addEventListener('keydown', e => {
    if (box.hidden) return;
    if (e.key === 'Escape') close();
    else if (e.key === '+' || e.key === '=') zoomTo(scale * 1.25, window.innerWidth / 2, window.innerHeight / 2);
    else if (e.key === '-') zoomTo(scale / 1.25, window.innerWidth / 2, window.innerHeight / 2);
    else if (e.key === '0') reset();
  });
  return {
    open(src, alt) {
      reset();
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

// A span acting as a link inside a link (the failed count on a home row, its chat in Telegram): go to its own
// place, not the row's; data-target="_blank" opens it in a new tab (an app's link: tg:// hands it to the app).
const follow = link => {
  if (link.dataset.target === '_blank') window.open(link.dataset.href, '_blank', 'noopener');
  else location.href = link.dataset.href;
};
document.addEventListener('click', e => {
  const link = e.target.closest('[data-href]');
  if (!link) return;
  e.preventDefault();
  e.stopPropagation();
  follow(link);
});
document.addEventListener('keydown', e => {
  const link = e.target.closest && e.target.closest('[data-href]');
  if (!link || e.key !== 'Enter') return;
  e.preventDefault();
  follow(link);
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
