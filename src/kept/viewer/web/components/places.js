// Places in kept a text names, as links (D168): "Settings > People", "Settings, Data and models", "the Secrets page"
// become links to that place, so a text that sends someone somewhere takes them there. For the texts the server
// words (This PC's checks, the Doctor's notes, a module's state): they read the same on the command line, where
// nothing links; a page's own texts write their <a> themselves.
import { html } from 'lit';

// Every Settings section by its title and every module's page, the core's and the modules' (D213): the page puts
// them in window.KEPT_PLACES (viewer.places_view), so a module's section or page links with no change here
const PLACES = window.KEPT_PLACES || { settings: {}, pages: {} };

/** Each part of the Settings page a text may name, by the words texts use, and its anchor there: the sections, and
 * the core's parts that are no section (the data folder, the chats' table) and shorter names texts use. */
export const SETTINGS = {
  'Data and models': 'data', 'Chats': 'chats', 'Copies': 'duplicates', 'Media': 'media', ...PLACES.settings,
};

/** The pages a text may name ("the Jobs page"), and where they are: the core's, then the modules'. */
const PAGES = { 'Jobs page': '/jobs', 'Secrets page': '/secrets', 'Doctor page': '/doctor', 'Settings page': '/settings',
  ...PLACES.pages };

const escape = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const longestFirst = words => [...words].sort((a, b) => b.length - a.length).map(escape).join('|');
const SECTION = longestFirst(Object.keys(SETTINGS));
// "Settings > People", "Settings, Copies", "Settings › Links"; "Data and models" alone; "the Jobs page"
const PLACE = new RegExp(`Settings(?: > | › |, )(${SECTION})\\b|\\b(Data and models)\\b|\\b(${
  longestFirst(Object.keys(PAGES))})\\b`, 'g');

/** Where a match of PLACE leads: '/settings#faces' for "Settings > People", '/jobs' for "Jobs page". */
const hrefOf = ([, section, data, page]) => section || data ? `/settings#${SETTINGS[section || data]}` : PAGES[page];

/** The text with each place it names as a link there (a lit template; the text itself stays text). */
export function linked(text) {
  if (!text) return text;
  const parts = [];
  let at = 0;
  for (const found of String(text).matchAll(PLACE)) {  // matchAll works on a copy: PLACE itself never moves
    parts.push(text.slice(at, found.index), html`<a href=${hrefOf(found)}>${found[0]}</a>`);
    at = found.index + found[0].length;
  }
  if (!parts.length) return text;
  parts.push(text.slice(at));
  return parts;
}
