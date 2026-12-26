+++
repository = "https://github.com/shoelace-style/webawesome"
registry = "https://www.npmjs.com/package/@awesome.me/webawesome"
feeds = []
publisher = "Fonticons (Font Awesome)"
license = "MIT"
reviewed = "3.15.0"
checked = 2026-12-15
+++
Ready-made Web Components (buttons, dialogs, inputs, menus, tabs), the successor of Shoelace (archived). The repository
since 2023-08, 1,431 stars (Shoelace 13.8k); npm since 2025-06-30, 4 maintainers (top contributor claviska), about
224k downloads a week (2026-12-15). The free package has 78 components.

- 3.15.0 released 2026-11-17; npm integrity
  `sha512-r2RWOu/QAaTShbTy3QfpOw+j2Mc7z+iY/PA1rBbsmrWOm2DMv7K2wNYe4IXt6TgTswkrKuQM19RCGC5FJh7GFg==`.
- `dist-cdn/` is self-contained. It bundles Lit 3.3.0, nanoid 5.1.5, marked 11.2.0, Floating UI 1.7.0, tinycolor
  4.1.0, localize 3.2.3, qr-creator 1.0.1. Its npm dependency tree (34 packages) is for Node and SSR.
- `themes/awesome.css` imports fonts from fonts.bunny.net; `<wa-icon name>` loads from ka-f.fontawesome.com by default.
- OSV: the bundled nanoid 5.1.5 has three high advisories (GHSA-28wg-ghj8-5hjv, GHSA-2v37-7h3g-55p8,
  GHSA-xwg4-73v4-xw9w), each needing a caller-chosen size or generator; Web Awesome calls `nanoid()` without arguments
  for element ids. marked 11.2.0: clean.
