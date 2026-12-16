# Removed

Features Kept had and dropped: what each did, how it was built, why it went, and where its code still is (git keeps
it), so one can come back without starting over. Newest on top.

## The MCP server for AI assistants (2026-12-15 to 2026-12-17; D059, removed by D114)

**What it did.** `kept mcp` let an AI assistant (Claude Code, Claude Desktop) search and read the archive, and, if
allowed, change the user's own tags and blocks. It was off until turned on, and saw only the chats the user shared
one by one.

**Where the code is.** `src/kept/assistants/mcp.py` (554 lines) and `tests/test_mcp.py`, last at commit `282d81d`
(`git show 282d81d:src/kept/assistants/mcp.py`). Its reading part lives on as the command line's
`src/kept/cli/archive_view.py` (the `Reader`, `search`, `get_message`, `context`, `timeline`, `list_tags`,
`change`), rewritten to read the neutral layer instead of TDLib's JSON.

**Transport.** MCP over stdio: JSON-RPC 2.0, one message per line on stdin and stdout, batches answered as batches;
logs to the log file and stderr, never stdout. Standard library only (the official Python SDK was rejected: a
dependency, for a small protocol). Protocol versions 2025-06-18, 2025-03-26 and 2024-11-05 (the client's when it
asked for one of them, else the newest). Methods: `initialize` (capabilities: tools, no list changes; server info
`kept` with the build's version; instructions telling the model what the archive is, the search syntax, and to cite
messages by their viewer link), `ping`, `tools/list`, `tools/call`; notifications ignored; an unknown method -32601,
a line that is not JSON -32700, anything unexpected -32603 with the error in the log.

**Starting it.** The assistant started it. The settings page's "This PC" health card showed both lines:
- Claude Code: `claude mcp add kept --scope user -e PYTHONPATH="<app>" -- "<python>" -m kept mcp`;
- Claude Desktop: `{"mcpServers": {"kept": {"command": "<python>", "args": ["-m", "kept", "mcp"], "env":
  {"PYTHONPATH": "<app>"}}}}` in `%APPDATA%\Claude\claude_desktop_config.json`.

**What the user allowed** (Q57-Q60: what a tool returns goes to the assistant's provider):
- settings `[mcp]`: `enabled` (off: every call refused with how to turn it on), `pictures` (off: text only, the text
  read in pictures included), `changes` (on: tags and blocks, the overlay only), `max_results` (50 messages per
  answer); on the settings page as *AI assistants (MCP)*;
- each chat shared on its own: a 🤖 switch in the chat's header (`POST /api/chat-share`), the chat setting `mcp`
  (`overlay_chat_settings`), `kept chats share|unshare CHAT`, a column in Settings → Chats;
- every call logged with what went out ("4 message(s) from chat(s) …").

**Tools.** `list_chats`; `search` (the viewer's smart search, words and filters, newest first without words, by
meaning too once the vectors existed; each hit with its snippet, how it matched and where its words were found);
`get_message` (text, link preview, text read in its pictures and videos, transcripts, tags, earlier versions, its
files by index); `context` (the neighbours, and the block the message is in); `timeline` (a chat newest first,
between dates, paged by `before_message_id`); `list_tags`; `get_picture` (a stored picture as an image block, up to
5 MB, only with `pictures`); `tag_message`, `join_messages`, `detach_messages`, `undo_block_change` (only with
`changes`, recorded as made by "mcp"). Each message carried its viewer link. Errors a model can act on came back as
tool results with `isError`, not as protocol errors.

**Why it went.** The user, 2026-12-17: "you can drop MCP for now, CLI should be enough". The command line already
answered the same questions (Q102-Q105: `kept messages search|get|list`, `kept tags`, JSON output, paging tokens),
and an assistant that runs commands reads the archive through it. MCP was a second surface to keep in step (its
links still named Telegram's chat ids after D111), one of the last places reading TDLib's JSON outside Telegram's
package, and a way for private chats to reach a provider.

**Coming back.** Start from `archive_view.py` (the reading is there, source-neutral); put the transport above it;
the per-chat sharing needs its chat setting again (the old `mcp` rows are still in `overlay_chat_settings`, unread).
