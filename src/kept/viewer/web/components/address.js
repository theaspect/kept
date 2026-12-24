// The address holds the place (60-FRONTEND, "The shape"; the user: "compare should also update url. record it for all
// scrollable pages as guidance", "main page scrolling doesn't update url and we decided to do it"): what a page shows
// and the row being read, written with replaceState as they change (no reload, no extra history entries), so
// reloading, going back or sharing the address opens the page right there.

/** Write these parameters into the address (an empty value removes it). */
export function setParams(values) {
  const url = new URL(location.href);
  for (const [key, value] of Object.entries(values)) {
    if (value === '' || value === null || value === undefined) url.searchParams.delete(key);
    else url.searchParams.set(key, String(value));
  }
  const next = url.pathname + url.search + url.hash;
  if (next !== location.pathname + location.search + location.hash) history.replaceState(null, '', next);
}

/** A parameter of the address as the page opened. */
export const param = key => new URLSearchParams(location.search).get(key) || '';

// Where the page's sticky top ends: the row under it is the one being read
const topEdge = () => {
  const header = document.querySelector('header');
  return header ? header.getBoundingClientRect().bottom : 0;
};

/** Follow scrolling: the first row (`selector`, its `data-<attr>`) under the top bar goes into `?at=`. */
export function followRows(root, selector, attr) {
  let ticking = false;
  const follow = () => {
    ticking = false;
    const edge = topEdge() + 1;
    const row = [...root.querySelectorAll(selector)].find(r => r.getBoundingClientRect().bottom > edge);
    setParams({ at: row && window.scrollY > 0 ? row.dataset[attr] : '' });  // at the top: no place to name
  };
  window.addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(follow); } });
}

/** Opened with `?at=`: that row scrolled under the top bar, once it is drawn; false while it is not there yet. */
export function openAt(root, selector, attr) {
  const at = param('at');
  if (!at) return true;
  const row = [...root.querySelectorAll(selector)].find(r => r.dataset[attr] === at);
  if (!row) return false;
  window.scrollTo({ top: window.scrollY + row.getBoundingClientRect().top - topEdge() });
  return true;
}
