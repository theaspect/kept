# Specs

| File | What it holds |
| --- | --- |
| [10-product/10-REQUIREMENTS](10-product/10-REQUIREMENTS.md) | What the extractor must do, and what is still open |
| [10-product/20-PLAN](10-product/20-PLAN.md) | Phases in order, with status |
| [10-product/40-PICTURES](10-product/40-PICTURES.md) | Pictures from folders moved into kept, then Karakeep: dates, folder tags, model tags, Karakeep's text (spec) |
| [10-product/45-TRANSLATION](10-product/45-TRANSLATION.md) | Translation: the quick pass on this PC, then Grok's; resources and projections' first user (spec, plan) |
| [10-product/30-TODO](10-product/30-TODO.md) | Decisions postponed on purpose, with what is known so far |
| [20-technical/10-ARCHITECTURE](20-technical/10-ARCHITECTURE.md) | TDLib build, the `ctypes` bridge, the extraction flow |
| [20-technical/30-DATA-MODEL](20-technical/30-DATA-MODEL.md) | The neutral data model: sources as adapters, items, documents, annotations (draft) |
| [20-technical/40-RUNNER](20-technical/40-RUNNER.md) | The runner: steps in parallel, limited by the resources they name |
| [20-technical/50-DEPLOYMENT](20-technical/50-DEPLOYMENT.md) | One PC, a NAS hub in Docker, workers that come and go; the scheduler (draft) |
| [20-technical/85-BUG-PATTERNS](20-technical/85-BUG-PATTERNS.md) | The kinds of bugs kept has had, their sources, and the check that catches each |
| [20-technical/87-SLOW-PLACES](20-technical/87-SLOW-PLACES.md) | What takes over 200 ms: investigated, made faster, or listed with why not |
| [20-technical/90-MODULES](20-technical/90-MODULES.md) | A lean core; modules publish and consume services, accept data and produce results, publish settings; all drawn dynamically (draft) |
| [20-technical/80-COMMAND-LINE](20-technical/80-COMMAND-LINE.md) | Everything the UI does, the command line does too: each page and control with its command |
| [20-technical/70-RELEASES](20-technical/70-RELEASES.md) | Semantic Versioning, the build, the data's formats and the upgrade plan; transitional code apart |
| [20-technical/60-FRONTEND](20-technical/60-FRONTEND.md) | Web Components, an import map, Lit and Web Awesome, vendored, no build step (proposed) |
| [20-technical/20-KEY-STORAGE](20-technical/20-KEY-STORAGE.md) | Protecting the auth key and the archive: Windows Hello, recovery, encryption |
| [50-decisions/10-DECISIONS](50-decisions/10-DECISIONS.md) | Decisions, newest on top, each with its *Why* |
| [50-decisions/20-QUESTIONS](50-decisions/20-QUESTIONS.md) | Questions to the user and their answers, newest on top |
| [50-decisions/30-REMOVED](50-decisions/30-REMOVED.md) | Features removed: what they did, how they were built, where the code is |
| [60-research/10-TELEGRAM-API](60-research/10-TELEGRAM-API.md) | Facts about Telegram's APIs: previews, edits, export routes |
| [60-research/20-INSPIRATION](60-research/20-INSPIRATION.md) | Projects to learn from (Karakeep, the AWS CLI): what was taken, what is worth a look |
