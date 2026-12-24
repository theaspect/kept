// Shared by every page built from components (60-FRONTEND): Web Awesome's icons come from its built-in set only
// (never Font Awesome's servers; the page's policy would block them anyway), its dark theme follows the system like
// the rest of the viewer, and the viewer's two request helpers carry the page's write token.
import { registerIconLibrary } from 'webawesome/webawesome.js';
import { library_system_default as system } from 'webawesome/chunks/chunk.L5A4HNJK.js';

registerIconLibrary('default', { resolver: system.resolver, mutator: system.mutator });

import '@kept/progress.js';  // the older pages' live bars (<kept-progress>) are components too
import '@kept/status-bar.js';  // the status line and its poll (<kept-status-bar>), on the main page and a chat's
import '@kept/menu.js';  // the top bar's ☰ menu, the background levels and the store's lock (<kept-menu>)
import '@kept/rail.js';  // the date rail of a chat's page and the Timeline (<kept-rail>)
import '@kept/chat-head.js';  // a chat page's head (<kept-chat-head>)
import '@kept/tags.js';  // a chat page's tag sidebar (<kept-tags>)
import '@kept/message.js';   // a message's card (<kept-message>, D100), wherever one is drawn
import '@kept/search-help.js';  // the search's filters under the top bar's box
import { track } from '@kept/activity.js';  // the faint line at the bottom: what loads, and how long it took
export { track };

const dark = matchMedia('(prefers-color-scheme: dark)');
const followTheme = () => document.documentElement.classList.toggle('wa-dark', dark.matches);
followTheme();
dark.addEventListener('change', followTheme);

export const token = document.querySelector('meta[name="kept-token"]')?.content || '';

// A request in words, from its address when the page gave none: '/api/compare/result?folder=~' -> 'compare result'
const named = path => path.split('?')[0].replace(/^\/(api\/)?/, '').replace(/[/_.-]+/g, ' ').trim() || 'this page';

// Each address's last answer: asked again within a few seconds, it is a poll (a run followed every 2 s), not shown,
// so the line keeps what the page loaded (the user: "every page should report something is loading in the bottom
// left corner and how much it took")
const POLL_MS = 5000;
const lastAsked = new Map();

/** Fetch and read a JSON answer, the whole of it timed (the answer read and parsed, not only its first bytes: a
 * 233 MB comparison took a minute after its headers came). */
async function answer(path, init) {
  const response = await fetch(path, init);
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch (e) { /* not JSON: an error page */ }
  return { response, data, bytes: text.length };
}

/** GET a JSON answer; {error} when the viewer refused or could not be reached. Every one is on the bottom line while
 * it loads, then with its time and size: `what` says it in words (none: from its address); a poll is not shown. */
export async function getJSON(path, what = '') {
  const key = path.split('?')[0];
  const poll = performance.now() - (lastAsked.get(key) ?? -Infinity) < POLL_MS;
  try {
    const asked = answer(path, { headers: { Accept: 'application/json' } });
    const { response, data } = await (poll ? asked : track(what || named(path), asked));
    return response.ok ? data : { error: data.error || `the viewer answered ${response.status}` };
  } catch (err) {
    return { error: 'the viewer cannot be reached: is serve still running?' };
  } finally {
    lastAsked.set(key, performance.now());
  }
}

/** POST JSON with the write token; {error} when refused. On the bottom line too. */
export async function post(path, body) {
  try {
    const { response, data } = await track(named(path), answer(path, {
      method: 'POST', body: JSON.stringify(body || {}),
      headers: { 'Content-Type': 'application/json', 'X-Token': token },
    }));
    return response.ok ? data : { error: data.error || `the viewer answered ${response.status}` };
  } catch (err) {
    return { error: 'the viewer cannot be reached: is serve still running?' };
  }
}
