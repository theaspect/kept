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

/** GET a JSON answer; {error} when the viewer refused or could not be reached. `what`, in words: shown on the
 * bottom line while it loads, then with its time (none: a poll or a background refresh, not shown). */
export async function getJSON(path, what = '') {
  try {
    const asked = fetch(path, { headers: { Accept: 'application/json' } });
    const response = await (what ? track(what, asked) : asked);
    const data = await response.json().catch(() => ({}));
    return response.ok ? data : { error: data.error || `the viewer answered ${response.status}` };
  } catch (err) {
    return { error: 'the viewer cannot be reached: is serve still running?' };
  }
}

/** POST JSON with the write token; {error} when refused. */
export async function post(path, body) {
  try {
    const response = await fetch(path, {
      method: 'POST', body: JSON.stringify(body || {}),
      headers: { 'Content-Type': 'application/json', 'X-Token': token },
    });
    const data = await response.json().catch(() => ({}));
    return response.ok ? data : { error: data.error || `the viewer answered ${response.status}` };
  } catch (err) {
    return { error: 'the viewer cannot be reached: is serve still running?' };
  }
}
