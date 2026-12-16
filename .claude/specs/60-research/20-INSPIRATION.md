# Projects to learn from

Other projects whose design Kept borrows from, or may. Each entry: what it is, what Kept took (with the decision),
and what is still worth a look. Facts carry their source and the day they were read; anything from memory is marked
*unverified*.

## Karakeep (formerly Hoarder)

A self-hosted "bookmark everything" app: links, notes, images and PDFs, kept on your own server
([github.com/karakeep-app/karakeep](https://github.com/karakeep-app/karakeep), read 2026-12-16: 31.3k stars,
AGPL-3.0, Localhost Labs Ltd; Next.js, Drizzle, tRPC, Puppeteer, Meilisearch, OpenAI or Ollama).

What it does that is close to Kept: fetches each link's title, description and picture; full-page archives against
link rot, and videos through yt-dlp; text from images (OCR); full-text and semantic search; AI tags and summaries
(local models through Ollama); lists, shared lists, a rule engine and bulk actions; highlights and offline reading
on phones; imports from other bookmark services, RSS feeds saved by themselves; browser extensions and phone apps; a
REST API and a CLI "for LLM agents".

Its CLI ([docs.karakeep.com/command-line](https://docs.karakeep.com/command-line), read 2026-12-16):
`karakeep [global options] GROUP ACTION`, groups `auth`, `bookmarks` (add, get, update, list, delete), `lists`,
`tags`, and `whoami` to check the setup; a global `--json`; the key and server from flags over environment
variables over a config file (`karakeep auth init` writes it).

Taken: the reading commands' shape for agents (D092; its `--json` became `--output json`), `whoami` (Kept has
`kept telegram whoami`).

Worth a look:
- **A rule engine**: "a post from this channel with a link to x.com gets the tag *x*", run on what a sync brings,
  beside the tags Kept derives by itself.
- **AI tags and summaries** of a post or a linked page, from the vision and text models Kept already downloads.
- **Highlights**: marking a passage of a post or of an Instant View page, searchable.
- **Full-page archives** of linked pages: the headless browser postponed in Q95 and Q96 (30-TODO).
- **Lists** across chats (a reading list), and sharing one as a page.
- **Flags over environment over a config file**, for `KEPT_OUTPUT` and whatever global options come next.

## AWS CLI

Amazon's command line for its services: `aws SERVICE OPERATION [options]`
([docs.aws.amazon.com/cli/latest/userguide](https://docs.aws.amazon.com/cli/latest/userguide/), read 2026-12-16:
the pages on command structure, output formats, pagination, skeletons and input files).

Taken (D092): `kept GROUP ACTION`, help at every level; `--output text|json|table|off` with an environment variable
for the default; `--max-items` and `--starting-token` with the answer's `next_token`; `--cli-input-json` (JSON or
`file://PATH`) and `--generate-cli-skeleton`; answers on stdout, errors on stderr; `off` for scripts that need only
the exit code.

Worth a look:
- **`wait`**: `aws cloudformation wait change-set-create-complete` blocks until a state is reached. `kept jobs wait
  RUN` would let an agent start a sync and wait for it without polling.
- **`--query`** (JMESPath) picks fields out of an answer before it is printed; Kept would need its own small subset
  (the standard library has no JMESPath).
- **`yaml` and `yaml-stream`** outputs; a **pager** for long text answers (`--no-cli-pager` to skip it).
- **Profiles**: named sets of settings, the way a second archive (a test account, D012) could be named.
- In `text` output the AWS CLI sorts columns by key name and warns to pin them with `--query`; Kept's `table` keeps
  the answer's own key order.
