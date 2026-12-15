# Frontend: Web Components, an import map, Lit and Web Awesome

**Status: proposed (2026-12-15), waiting for the dependencies' yes (ALLOWLIST.md).** The user: "you should write the
frontend using web components", "and an import map for maximum reuse", "probably you can try Lit and Web Awesome".
Today the viewer's pages are HTML built in Python with inline CSS and JavaScript strings (`viewer.py` alone is about
3,900 lines); that is where escaping bugs came from (a `\u{...}` in a Python string, CSS overriding `hidden`).

## The shape

- **No build step, no Node at run time.** Lit and Web Awesome ship standard ES modules; the browser loads them
  through one `<script type="importmap">` in every page, so any component imports `lit` or a Web Awesome element by
  name, once, and every page reuses them.
- **Nothing from the internet** (the viewer's rule): the libraries' browser files are vendored under
  `src/tg_sync/web/vendor/` at pinned versions (checked by SHA-256 against the npm package's integrity), and served
  by the viewer at `/static/...` with long cache headers. Web Awesome's icons, if used, are local too.
- **Our components** live in `src/tg_sync/web/components/*.js`, one custom element per file (`tg-message-card`,
  `tg-tag-chips`, `tg-job-card`, `tg-secret-store`, `tg-progress-bar`...), styled by Web Awesome's theme with our
  colour tokens, light and dark. Python sends data (JSON, or the element's attributes) and the components render;
  the server stops writing HTML strings for anything interactive.
- **Server rendering stays where it is cheap and fast** (the long chat timeline): a component can upgrade
  server-rendered markup rather than rebuild it, so a page of 200 messages still paints at once.

## Moving there

In steps, each page working after each: (1) the static route, the import map, the vendored libraries and a first
component on a new page (the Secrets page, then Jobs); (2) shared pieces (progress bar, tag chips, module test
buttons, notices); (3) the settings page; (4) the message card and the timeline, last, as they carry the most
behaviour. The existing tests keep checking the HTML the server sends; components get small tests run in the browser
later.
