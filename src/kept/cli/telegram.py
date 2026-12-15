"""The commands that talk to Telegram: login, keys, proxy-secret, whoami, chats, sync, links, verify."""

from kept.core import config
from kept.sources.telegram import session
from kept.keys import vault
from kept.cli import options


def login(argv: list[str]) -> int:
    if "--reset" in argv:
        print(f"This deletes the login ({config.TDLIB_DIR}) and its key in the secret store; the API keys and "
              f"the archive stay.")
        if input("Type 'reset' to continue: ").strip() != "reset":
            print("cancelled")
            return 1
        session.reset()
    td = session.open_session(interactive=True)
    me = td.request({"@type": "getMe"})
    print(f"Logged in as {me.get('first_name', '')} {me.get('last_name', '')}".rstrip() + ".")
    session.close(td)
    return 0


def keys() -> int:
    """Telegram's API keys, entered again into the secret store."""
    store = vault.store("keys")
    vault.open_store(store, session.ask_passphrase())
    current = vault.telegram_secrets(store).api_id if vault.has_telegram_keys(store) else None
    keys = session.ask_api_keys(current_id=current)
    if keys is None:
        print("cancelled")
        return 1
    vault.put_telegram_keys(store, *keys)
    print("API keys stored in the secret store.")
    return 0


def proxy_secret() -> int:
    """The Telegram proxy's password or MTProto secret, into the secret store (proxy/telegram)."""
    import getpass
    from kept.core import proxy, settings
    store = vault.store("proxy-secret")
    vault.open_store(store, session.ask_passphrase())
    print(f"Proxy for Telegram: {proxy.describe(settings.load().proxy)}")
    value = getpass.getpass("Proxy password or MTProto secret (hidden; empty removes the stored one): ").strip()
    if value:
        store.put(vault.TELEGRAM_PROXY, value, "proxy", "telegram")
    else:
        store.remove(vault.TELEGRAM_PROXY)
    print("Stored in the secret store." if value else "Removed from the secret store.")
    return 0


def whoami() -> int:
    td = session.open_session(interactive=False)
    me = td.request({"@type": "getMe"})
    print(f"{me.get('first_name', '')} {me.get('last_name', '')}".strip())
    session.close(td)
    return 0


def chats(argv: list[str]) -> int:
    from kept.sources.telegram import chats
    refresh = "--refresh" in argv
    text = " ".join(a for a in argv if a != "--refresh").lower()
    cached = None if refresh else chats.load_cache()
    if cached:
        rows, fetched_at = cached
        print(f"(cached {fetched_at} UTC; --refresh to update from Telegram)")
    else:
        td = session.open_session(interactive=False)
        try:
            rows = chats.list_chats(td)
        finally:
            session.close(td)
        chats.save_cache(rows)
    rows = [c for c in rows if not text or text in c.title.lower() or any(text in l.lower() for l in c.lists)]
    print(f"{'id':>16}  {'kind':<10}  {'lists / folders':<28}  title")
    for c in rows:
        print(f"{c.id:>16}  {c.kind:<10}  {', '.join(c.lists)[:28]:<28}  {c.title}")
    print(f"{len(rows)} chats")
    return 0


def loaded_chats(db) -> list[int]:
    """Chats that already have messages in the archive, most messages first; not those switched out of "all chats"
    in their own settings (D080)."""
    from kept.store import chat_settings
    left_out = chat_settings.left_out_of_all(db)
    return [r[0] for r in db.execute("SELECT chat_id FROM messages GROUP BY chat_id ORDER BY count(*) DESC")
            if r[0] not in left_out]


def pick_targets(td, db, specs: list[str], loaded: bool) -> dict[int, str]:
    """chat id -> title for --chat specs and --loaded, every one resolved before any work starts (a typo fails
    fast)."""
    from kept.sources.telegram import chats
    targets: dict[int, str] = {}
    cached = (chats.load_cache() or ([], ""))[0]
    for spec in specs:
        chat_id = chats.resolve(td, spec)
        targets[chat_id] = next((c.title for c in cached if c.id == chat_id), str(chat_id))
    if loaded:  # every chat already archived, titles from the archive's own chat rows
        titles = {r[0]: r[1] for r in db.execute("SELECT chat_id, title FROM chats")}
        for chat_id in loaded_chats(db):
            targets.setdefault(chat_id, titles.get(chat_id, str(chat_id)))
        print(f"Refreshing {len(targets)} chat{'s' if len(targets) != 1 else ''}: " + ", ".join(targets.values()))
    return targets


def sync(argv: list[str]) -> int:
    from kept.store import archive
    from kept.sources.telegram import chats, sync
    from kept.core import dates, settings
    from kept.sources.telegram.tdjson import TdError
    from kept.core.throttle import Throttle
    specs = options.options(argv, "--chat")
    loaded = "--loaded" in argv
    if not specs and not loaded:
        print("usage: sync --chat <saved | id | @username | part of a title> [--chat ...] | --loaded "
              "[--full] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--skip N] [--limit N] [--no-media] [--no-links]")
        return 2
    since, until = dates.day_start(options.option(argv, "--from")), dates.day_end(options.option(argv, "--to"))
    if since is not None and until is not None and since > until:
        print("--from is after --to")
        return 2
    skip, limit = options.int_option(argv, "--skip") or 0, options.int_option(argv, "--limit")
    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    failed = False
    try:
        targets = pick_targets(td, db, specs, loaded)
        throttle = Throttle(rules.throttle)  # one budget and pace for the whole run
        for chat_id, title in targets.items():
            try:
                result = sync.sync_chat(td, db, chat_id, title, since, until, rules, throttle,
                                        with_media="--no-media" not in argv, skip=skip, limit=limit,
                                        with_links="--no-links" not in argv, full="--full" in argv)
            except sync.TimedChat as e:  # Telegram deletes its messages after a while: skipped, not a failure
                print(f"{title}: skipped: {e}")
                continue
            except TdError as e:  # one chat failing does not stop the others
                print(f"{title}: failed: {e}")
                failed = True
                continue
            failed = failed or result.files_failed > 0
            print(f"{title}: {result.messages} messages ({result.new_versions} new versions, {result.unchanged} "
                  f"unchanged), {result.files_stored} files stored, {result.files_reused} reused from the archive, "
                  f"{result.files_failed} failed, {result.files_gone} gone from Telegram, "
                  f"{result.files_replaced} replaced by new copies, {result.protected_skipped} protected skipped, "
                  f"{result.self_destructing} self-destructing kept as placeholders.")
    finally:
        db.close()
        session.close(td)
    return 1 if failed else 0


def links(argv: list[str]) -> int:
    from kept.store import archive
    from kept.sources.telegram import sync
    from kept.core import settings
    from kept.core.throttle import Throttle
    specs, loaded = options.options(argv, "--chat"), "--loaded" in argv
    if not specs and not loaded:
        print("usage: links --chat <saved | id | @username | part of a title> [--chat ...] | --loaded [--no-media]")
        return 2
    rules = settings.load()
    td = session.open_session(interactive=False)
    db = archive.connect()
    try:
        targets = pick_targets(td, db, specs, loaded)
        throttle = Throttle(rules.throttle)
        for chat_id, title in targets.items():
            result = sync.capture_links(td, db, chat_id, title, rules, throttle, with_media="--no-media" not in argv)
            print(f"{title}: {result.files_stored} files stored, {result.files_reused} reused, "
                  f"{result.files_failed} failed, {result.files_gone} gone from Telegram, "
                  f"{result.files_replaced} replaced by new copies.")
    finally:
        db.close()
        session.close(td)
    return 0


def verify(argv: list[str]) -> int:
    from kept.store import archive
    from kept.sources.telegram import verify
    deep, fix = "--deep" in argv, "--repair" in argv
    db = archive.connect()
    try:
        total = db.execute("SELECT count(*) FROM message_files WHERE status = 'stored'").fetchone()[0]
        found = verify.check(db, deep)
        print(verify.report(found, total, deep))
        problems = sum(len(rows) for rows in found.values())
        if fix and problems:
            queued = verify.repair(db, found)
            db.commit()
            print(f"Queued {queued} file{'s' if queued != 1 else ''} for a fresh download: the next sync gets them.")
        elif problems:
            print("Run with --repair to download them again.")
    finally:
        db.close()
    return 0
