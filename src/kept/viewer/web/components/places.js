// Places in kept a text names, as links (D168): "Settings > People", "Settings, Data and models", "the Secrets page"
// become links to that place, so a text that sends someone somewhere takes them there. For the texts the server
// words (This PC's checks, the Doctor's notes, a module's state): they read the same on the command line, where
// nothing links; a page's own texts write their <a> themselves.
import { html } from 'lit';

/** Each part of the Settings page a text may name, by the words texts use, and its anchor there. */
export const SETTINGS = {
  'Data and models': 'data', 'Chats': 'chats', 'Transcripts': 'transcripts', 'Text in pictures': 'ocr',
  'Search by meaning': 'search', 'People': 'faces', 'YouTube videos': 'youtube', 'Links': 'links', 'Copies and similar pictures': 'duplicates',
  'Copies': 'duplicates', 'In the background': 'background', 'Sync': 'sync', 'Media storage': 'media',
  'Media': 'media', 'Proxy': 'proxy', 'Pace and limits': 'throttle', 'Logging': 'logging', 'Viewer': 'viewer',
  'Secret store': 'secrets',
};

/** The pages a text may name ("the Jobs page"), and where they are. */
const PAGES = { 'Jobs page': '/jobs', 'Secrets page': '/secrets', 'People page': '/people', 'Doctor page': '/doctor',
  'Settings page': '/settings' };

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
