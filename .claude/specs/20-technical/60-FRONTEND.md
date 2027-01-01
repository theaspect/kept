# Frontend: Web Components, an import map, Lit and Web Awesome

**Status: step 1 built (2026-12-15)**: Lit 3.3.3 and Web Awesome 3.15.0 approved (Q74) and vendored; the Secrets
page is the first page made of components. The user: "you should write the
frontend using web components", "and an import map for maximum reuse", "probably you can try Lit and Web Awesome".
Today the viewer's pages are HTML built in Python with inline CSS and JavaScript strings (`viewer.py` alone is about
3,900 lines); that is where escaping bugs came from (a `\u{...}` in a Python string, CSS overriding `hidden`).

## The shape

- **No build step, no Node at run time.** Lit and Web Awesome ship standard ES modules; the browser loads them
  through one `<script type="importmap">` in every page, so any component imports `lit` or a Web Awesome element by
  name, once, and every page reuses them.
- **Nothing from the internet** (the viewer's rule): the libraries' browser files are vendored under
  `src/kept/core/web/vendor/` at pinned versions (checked by SHA-256 against the npm package's integrity), and served
  by the viewer at `/static/...` with long cache headers. Web Awesome's icons, if used, are local too.
- **Our components** live in `src/kept/core/web/components/*.js`, one custom element per file (`tg-message-card`,
  `tg-tag-chips`, `tg-job-card`, `kept-secret-store`, `tg-progress-bar`...), styled by Web Awesome's theme with our
  colour tokens, light and dark. Python sends data (JSON, or the element's attributes) and the components render;
  the server stops writing HTML strings for anything interactive.
- **Server rendering stays where it is cheap and fast** (the long chat timeline): a component can upgrade
  server-rendered markup rather than rebuild it, so a page of 200 messages still paints at once.
- **The address holds the place** on every page that scrolls or filters (the user, 2026-12-23 and 2026-12-24:
  "search scrolling should also change url", "compare should also update url. record it for all scrollable pages
  as guidance"): what is shown (its filters, sort, folder or chat) and the item at a third of the window's height,
  written with `history.replaceState` as it changes (no reload, no extra history entries), so reloading, going back
  or sharing the address opens the page right there. The address wins over what the browser remembers
  (`localStorage` keeps only the defaults for a bare address). Opening at an item loads what lies before it, opens
  what hides it (a folder, a fold), and scrolls it under the sticky controls. Done: a chat and the Timeline
  (`before`, `#m<id>`), search (`page`, `#m<id>`), Compare (`folder`, `show`, `min`, `order`, `at`), the main page (`q`, `hidden`, `at`), All chats (`q`, `place`, `kept`, `kind`, `folder`, `sort`, `at`), Settings (`#<section>`, `#s-<setting>`, Data and models' parts `#data-<part>`: the one at the view's top; each title's own `#` link, the current section's settings and parts listed under it on the side; the user, 2027-01-01: "each section and subsection should be navgatable"), People (`p`, `at`: a person, a face), Statistics, Errors, the Doctor and Jobs (`at`: a section or row; 2027-01-01, the user on People: "опять скролл не сохраняет урл", "почему пропускаешь рекомендации", "перепроверь страницы где не сохраняется позиция"); a new page uses `address.js` (`setParams`, `followRows`, `openAt`: its rows carry `data-at`). **Checked:** `tests/test_frontend_place.py` fails for a component that reads data and draws a list without them, unless it says why (a part of another page, a short form) or how it keeps the place its own way.

## Moving there

In steps, each page working after each: (1) the static route, the import map, the vendored libraries and a first
component on a new page (the Secrets page, then Jobs); (2) shared pieces (progress bar, tag chips, module test
buttons, notices); (3) the settings page; (4) the message card and the timeline, last, as they carry the most
behaviour. The existing tests keep checking the HTML the server sends; components get small tests run in the browser
later.

## Step 1, as built (2026-12-15)

- **`/static/`** serves `src/kept/core/web/` only: `.js`, `.css`, `.svg`, `.woff2`, `.json`, resolved inside that
  folder (no way out of it), `nosniff`; the vendored files are cached a week, our components are checked each time.
  It is answered before the archive is opened.
- **`page(..., components=True)`** adds the import map (`lit`, `lit/`, `lit-html`, `lit-element/`,
  `@lit/reactive-element`, `webawesome/`, and `@kept/` for ours), Web Awesome's default theme, `components/base.js`,
  and `data-webawesome` on `<html>` (where Web Awesome finds its own files). Older pages are unchanged.
- **A content policy on every page:** scripts, styles, pictures, media, fonts and requests from this viewer only
  (`data:` for pictures, fonts and requests, because Web Awesome draws its icons inline); no frames, no plugins.
  Inline scripts and styles stay allowed while older pages are built from them.
- **Icons:** Web Awesome's *default* icon library fetches from Font Awesome's servers; `base.js` registers its
  built-in *system* set (inline SVG) under that name, so no icon is ever asked for elsewhere.
- **Dark theme:** `base.js` puts `wa-dark` on `<html>` while the system is dark, as the rest of the viewer follows it.
- **Components:** `base.js` (the setup, `getJSON`, `post` with the write token), `passphrase.js`
  (`<kept-passphrase>`: the generated passphrase, Regenerate, Copy, the strength note), `secret-store.js`
  (`<kept-secret-store>`: the whole Secrets page from `GET /api/vault/status`, each change posted to
  `/api/vault/<action>`, the status read again after it; no page reloads); `telegram.js` (`<kept-telegram>`, inside
  it: the API keys and the web login, D078); `data-folder.js` (`<kept-data-folder>` on the settings page, which now
  loads the components too: the data folder, its parts, Move to..., the models and their downloads).
- **Checked:** `tests/test_frontend.py` (the route serves nothing outside its folder, the policy is on every page, the
  import map points at files that exist and resolves every import of our components and of the vendored modules they
  pull in, the status never holds a value); and in headless Edge driven over its DevTools protocol (Node's own
  WebSocket, no package): the page drawn in each state with no console error, and create, lock, a wrong and the
  right passphrase, save and remove a secret, Regenerate, each working.

## Step 2: the Jobs page (2026-12-15)

`jobs.js` (`<kept-jobs>`): a card per job (its fields as Web Awesome controls, Run, or every N hours and Schedule),
the schedules (Turn on or off, Remove), the runs (state badge, what a run is doing, Stop, its log). The server sends
`/api/jobs` (the jobs, their parameters, the chats to pick from) and `/api/jobs/state` (runs and schedules, read again
every 2 s while a run is under way); starting, stopping and scheduling use the endpoints the old page used. The run
log stays a plain page. Checked in headless Edge: the page drawn with no console error; a refused Run shows its
reason on its card; Schedule, Turn off and Remove work.

**Two views, each searchable (2026-12-25):** the user: "jobs admin cards and jobs queue should be separated", "and
both searchable". Runs and queue (who holds what, the queue, the runs; its tab says how many run and wait) and Start
a job (the cards, the schedules), each with a search box that keeps the rows or cards holding every word typed (job,
chats, command, description). The view and the searches are in the address (`?view=start`, `?q=`, `?find=`); a card
the search hides keeps what was typed in it.

**The live progress bar (2026-12-15):** `progress.js` (`<kept-progress>`): the server writes the element with its
first view (`data-view`, {percent, text}); the older pages' status poll sends each reading as the `kept-status` event
and each bar takes its own key's view ("all", or a chat id); inside a component it takes `.view` (the Jobs page's
runs now show a bar too). Every page loads the components now (the import map, the theme, `base.js`): computed
styles of the older pages checked against the same pages without them, on the real archive: no difference but
`color-scheme` (light, or dark with the system: native controls and scrollbars follow the theme).

**Names:** our components are `kept-*` (`<kept-jobs>`, `<kept-secret-store>`...) and import each other as `@kept/...`;
the page's write token is the `kept-token` meta tag (D075). `a.tg-link` stays: it is the link to Telegram.

## Step 3: the settings page (2026-12-15)

`settings.js` (`<kept-settings>`): the whole page from `GET /api/settings` (`settings_page.catalog_json`: per section,
each setting's declaration, its default in words and its state: value, source, the file that sets it). Every kind
has its control: a switch (`wa-switch`), up to three choices as a segmented `wa-radio-group`, more as a `wa-select`
(the GPUs too), numbers with their unit and scale, text, a list (commas), the vision questions (`wa-textarea`), the
ordered modules (drag to reorder, a switch to skip one, each module's check and Test with its samples), and the
translation and mirror editors (Add, remove, Save; the mirror tester). A change is posted to `/api/settings` at once
and its answer (the new state) is drawn in place: the badge (changed, or from which file) and Reset, the section's
and the page's change counts; no reload. The health card (`/api/settings/health`, a Copy button for each fix), the
layers (defaults, program file, data file, this page), `<kept-data-folder>`, folded Advanced cards and "More" rows,
and `#section` links (the nav, or a link from elsewhere: a folded card opens) are kept. The server's HTML builder,
CSS and script for the page are gone. Checked in headless Edge on a throwaway archive, typing through the DevTools
protocol: a switch, a typed number, one out of range (refused, said beside it), a segmented choice, a select, a host
refused by the server, the prompt, a list, Reset, a drag in an order and a module switched off, a mirror added and
tried, a translation removed; each read back from the archive. No console error or warning.

**Pages as components over JSON (D095, 2026-12-16):** the server-drawn pages move to components page by page; their
stylesheet and script are already files: `web/viewer.css` (every page) and `web/chat.js` (the server-drawn pages),
linked with `?v=<version>` so a new build is fetched again. Done: Status (`status.js`, /status.json), Errors
(`errors.js`, /api/errors), Search (`search.js`, /api/search). Search draws into the page itself, not a shadow root:
its results are message cards (`<kept-message>`, drawn from their data), which need `viewer.css` and chat.js's
document-wide handlers. The search behind it is `smart.find`, the one the assistants and `kept messages search` use. The filters
it understands are said once (`search-help.js`): folded on the Search page, and under the top bar's box once the user
clicks or types in it (`<kept-search-tips open>`, every page with components; not when the page's autofocus gives the
box its focus on load; Escape or leaving the box folds them), where a click on one adds it to the query; the box
has `autocomplete="off"`, so the browser's history of boxes named `q` (other sites' queries) no longer covers them
(2026-12-16, the user: "where's tooltip with the search syntax").
Checked in headless Edge (1100 and 600 px; its headless window is never narrower than 540 px, so a 420 px shot is a
crop). On a screen up to 640 px the top bar puts its links first and the search box on a row of its own.

**What a component drew, only it writes (D143, 2026-12-19):** every live part of the pages is a component
drawn from data: the top bar's menu, the status line (which owns the status poll), a chat's head, tag sidebar and
date rail, the Timeline's head, All chats, a run's log, the cards and the list. News between them travels as
events (`kept-status`, `kept-tag`, `kept-coverage`), never as one script writing into another's part (bug pattern
5c). chat.js keeps page-wide helpers only (the picture viewer, tabs, spoilers, a link inside a link, videos
pausing, the sticky offsets). A message's history and an Instant View stay server-drawn: plain pages.

**One message list (D099, 2026-12-16):** `<kept-message-list kind="chat|all|search" src>` (`message-list.js`) holds
the cards of a chat's page, the Timeline and search; the pages around it stay server-drawn for now (the chat head,
tag sidebar and rail). It loads JSON pages (`/api/list/chat/<id>`, `/api/list/all`, `/api/search`: `items`, each
its `parts`, search's with `how` and `snippet`; `older`, `newer`; `mode`; search's `highlight`). The parts (D100 slice
7, `message-parts.js`): `message` (the card element's `attrs` and its view model, `card`), `album`, `block` (`kind`,
`members`, `first`, `last`, `why` and its `full` tip, `tags` with their links, `hidden`, its `parts`), `moved` (the
placeholder where a block's message stood: `anchor`, `when`, `there`) and `gap` (`from`, None before the chat's
first message, `to`); the markup is what chat.js's handlers and the stylesheet look for. It keeps the old behaviour
(opening place held while pictures load, older pages above with the view still, 300 cards kept in a chat, the
address bar following, a running sync growing the ends and redrawing cards), and says `kept-list-page` (each page's
data: `<kept-search>` draws its heading from the first) and `kept-list-ready`. chat.js's rail and block editing start
on the latter and use its methods (`own`, `pinned`, `paused`, `loadNear`, `showPage`, `refreshRange`); chat.js went
from 1,080 to 862 lines, and no page is fetched as HTML and parsed any more (`?fragment=1` is gone; `?part=rail`
stays). Search results come in rank order and load on while scrolling, each under its reason, the query's words
marked (`mark.hit`) where a word starts in the card's text, captions, previews, text in pictures and transcripts.
Checked in headless Edge with a harness that frames the pages (its process only lets them be framed): a chat opens
at its newest message, scrolling up loads 50 older with the card in view still (1 px), a chosen day opens at its
first message, the address follows, block editing starts; the Timeline names every card's chat; search marks the
words and loads the next 50 at the bottom.

**Known mirrors (D088, 2026-12-16):** the Mirrors setting spans the card's width; under its editor, "Known mirrors"
(from `known` in the setting's description): each with its verdict, site, the day tried, what it gives, Add (or "in
use") and Test, whose samples reuse the OCR Test's cards. Checked in headless Edge on a throwaway folder (1100 px);
Test not clicked there (it uses the real session; its answers are covered by tests/test_mirror_check.py).

**The setup guide (D085, 2026-12-16):** `setup.js` (`<kept-setup>`): the steps on the left (ticked from
`GET /api/setup`), one at a time on the right with Back, Next and "Skip the guide"; it embeds
`<kept-secret-store essentials>` and `<kept-telegram>`, whose `kept-vault` and `kept-telegram` events make it read
the state again; a level posts `/api/setup/level` and then starts each missing model's download through
`/api/jobs/start`; Finish posts `/api/setup/done`. Checked in headless Edge on a throwaway folder: every step,
Light chosen (no downloads), the checks, Finish (the home page's invitation gone), at 1100 and 420 px; no console
error or warning. Not clicked: creating the store (Windows Hello would ask), the login, a download.

**The Doctor (D083, 2026-12-15):** `doctor.js` (`<kept-doctor>`): the last report from `GET /api/doctor` (a table:
what, how many, the chats with the most, what fixes it; a note where an engine cannot run here) and Check, Fix, Fix
with Telegram, each starting the doctor job through `/api/jobs/start`; read again every 2 s while it runs. Checked in
headless Edge with made-up chats (the fix run here with the engines stubbed, the job's start stubbed): the table, the
fix's callout, Check, at 1200 and 420 px; no console error or warning.

**Chat settings (D080, 2026-12-15):** `chat-settings.js` (`<kept-chat-settings chat="id">`: ⚙ in the chat's header,
a `wa-dialog` with each of the chat's settings) and `chat-list.js` (`<kept-chat-list>`: the settings page's Chats
card, every archived chat in a table with the same controls and a filter by title). Both read
`GET /api/chat-settings` (`?chat=` for one) and post each change to `/api/chat-settings`; the controls are one
function shared by both (`chatControl`). A change of "shared with AI" also turns the header's switch. Checked in
headless Edge with made-up chats: the dialog's switches, select, size and AI switch, the table's switch, select and
filter; each read back from the archive.

**The run's program (2026-12-15):** "I want to see a full pipeline pictograms for every subjob like in washing
machine". A run plans its stages (`progress.plan`: messages, files, text in pictures, transcripts, search index; the
ones it will not run with why: "off in this chat's settings", "off in Settings", "no files this run", "cannot run on
this PC"); each live state carries the program (`pipeline`: every stage done, running, waiting or off), and
`<kept-progress>` draws it as a row of pictograms: running ones lit and pulsing (a ring filling with their share),
done ones ticked, off ones crossed out with why in the tip. With the program shown there is no bar (2026-12-16, the
user: "no need in progress bar as we move to circles"); a run without a program (one offline step) keeps its bar. Steps that run at once (D061) are lit together; a step that found nothing to
do shows done. Everywhere a live bar shows (home, a chat, a run on the Jobs page); the `work` job draws its own
shorter program.

**The queue (D081):** the Jobs page lists the jobs waiting for a session another run holds, in order, each with
Cancel; Run, Sync and Archive say "queued, number N" instead of a refusal.

**Next:** tag chips (with the message cards, step 4).

## What changed, told to every open page (D262, 2027-01-01)

A component that shows a state someone else may change (a count, a list, a run) reads it again when told:
`import { on } from '@kept/events.js'`, then `on(['kept/chat/changed', 'kept/run/ended'], () => this.load())` in
`connectedCallback`, the function it returns called in `disconnectedCallback`. A burst of events calls it once; after
a gap (the page away longer than serve keeps events) every listener is called. The browser holds one stream for all
its tabs. A component polls only what has no event yet (a run's progress, every 2 s while it runs), and drops the poll
once its event exists.
