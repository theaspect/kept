// <kept-activity>: a faint line at the bottom of every page saying what is loading and for how long, then how long it
// took (the user: "when we're loading something I want some signal that content is loading"; "a faint status line
// showing what exactly is loading and how much time it took; after load don't remove it, so we see the last
// command"). Each request reports itself with track() (base.js's getJSON and post do; the message list's pages
// too); while any runs, the line ticks; when all are done, the last one stays.
import { LitElement, html, nothing } from 'lit';

const running = new Map();  // id -> {what, started}
let last = null;            // {what, ms, bytes, error}
let next = 0;

const seconds = ms => ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
const size = bytes => !bytes ? '' : bytes >= 1e6 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`;

/** Report a request: `what` in words ("Timeline: older messages"); the promise's answer passes through. A Response
 * answer gives its size, as does one with `bytes` (base.js's, read whole). */
export async function track(what, promise) {
  const id = ++next;
  running.set(id, { what, started: performance.now() });
  document.dispatchEvent(new CustomEvent('kept-activity'));
  try {
    const answer = await promise;
    const bytes = answer instanceof Response ? Number(answer.headers.get('Content-Length')) || 0
      : Number(answer && answer.bytes) || 0;
    last = { what, ms: performance.now() - running.get(id).started, bytes };
    return answer;
  } catch (e) {
    last = { what, ms: performance.now() - running.get(id).started,
             error: e && e.name === 'AbortError' ? 'cancelled' : String(e && e.message || e) };
    throw e;
  } finally {
    running.delete(id);
    document.dispatchEvent(new CustomEvent('kept-activity'));
  }
}

class KeptActivity extends LitElement {
  static properties = { drawn: { state: true } };  // a count: each change redraws, however close in time

  createRenderRoot() { return this; }

  connectedCallback() {
    super.connectedCallback();
    this.onActivity = () => this.tick();
    document.addEventListener('kept-activity', this.onActivity);
  }

  disconnectedCallback() {
    document.removeEventListener('kept-activity', this.onActivity);
    clearInterval(this.timer);
    super.disconnectedCallback();
  }

  tick() {  // redraw now; while anything runs, ten times a second (its time counting)
    this.drawn = (this.drawn || 0) + 1;
    if (running.size && !this.timer) this.timer = setInterval(() => { this.drawn += 1; }, 100);
    if (!running.size && this.timer) { clearInterval(this.timer); this.timer = null; }
  }

  render() {
    if (running.size) {
      const items = [...running.values()];
      const oldest = Math.min(...items.map(i => i.started));
      const what = items.length === 1 ? items[0].what : `${items[0].what} and ${items.length - 1} more`;
      return html`<span class="busy" aria-live="polite">⏳ ${what}… ${seconds(performance.now() - oldest)}</span>`;
    }
    if (!last) return nothing;
    if (last.error) return html`<span class="failed">⚠ ${last.what}: ${last.error} · ${seconds(last.ms)}</span>`;
    return html`<span>${last.what} · ${seconds(last.ms)}${last.bytes ? ` · ${size(last.bytes)}` : ''}</span>`;
  }
}

customElements.define('kept-activity', KeptActivity);

// The page itself: how long it took to come and be drawn, until a request of its own says more
const pageLoaded = () => {
  const nav = performance.getEntriesByType('navigation')[0];
  if (last || running.size || !nav) return;
  last = { what: 'this page', ms: nav.loadEventStart || nav.domContentLoadedEventEnd || nav.responseEnd,
           bytes: nav.transferSize || 0 };
  document.dispatchEvent(new CustomEvent('kept-activity'));
};
if (document.readyState === 'complete') setTimeout(pageLoaded);
else addEventListener('load', () => setTimeout(pageLoaded));
if (!document.querySelector('kept-activity')) document.body.append(document.createElement('kept-activity'));
