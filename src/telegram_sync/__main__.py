"""Command line: python -m telegram_sync <command> [--test] (run from src/).

    Runs against your real account; --test uses Telegram's test servers instead (D012).

    login            first time: a window asks for the API keys; then phone, code, 2FA password in this terminal.
                     Everything secret is locked under Windows Hello.
    login --reset    forget the Telegram session and the stored API keys first (after a lost Hello key);
                     the archive is not touched
    keys             replace the stored API keys (window; one fingerprint)
    whoami           open the session (fingerprint) and print the account's name
    chats [TEXT]     list your chats (id, kind, title, lists and folders); TEXT filters by title or folder.
                     Reads the local cache (output/archive.sqlite, no fingerprint); --refresh asks Telegram again
    media stats                         how much is inside SQLite and how much in files
    media move-out|move-in SHA... | --ext .pdf [--min-size BYTES]
                                        move items by hand; recorded, and never undone by rebalance
    media rebalance                     apply the current settings to everything not placed by hand

    Detailed log: logs/telegram-sync.log (secrets masked); TDLib's own log: logs/tdlib.log
"""

import sys

from . import config, keystore, session


def _login(argv: list[str]) -> int:
    if "--reset" in argv:
        print(f"This deletes {config.TDLIB_DIR} and the stored API keys "
              f"(the archive in {config.OUTPUT_DIR} stays).")
        if input("Type 'reset' to continue: ").strip() != "reset":
            print("cancelled")
            return 1
        session.reset()
    td = session.open_session(interactive=True)
    me = td.request({"@type": "getMe"})
    print(f"Logged in as {me.get('first_name', '')} {me.get('last_name', '')}".rstrip() + ".")
    session.close(td)
    return 0


def _keys() -> int:
    if not keystore.exists():
        return _login([])
    from . import setup_ui
    current = keystore.unlock()
    keys = setup_ui.ask_api_keys(current_id=current.api_id)
    if keys is None:
        print("cancelled")
        return 1
    keystore.replace_api_keys(current, *keys)
    print("API keys replaced.")
    return 0


def _whoami() -> int:
    td = session.open_session(interactive=False)
    me = td.request({"@type": "getMe"})
    print(f"{me.get('first_name', '')} {me.get('last_name', '')}".strip())
    session.close(td)
    return 0


def _chats(argv: list[str]) -> int:
    from . import chats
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


def _media(argv: list[str]) -> int:
    from . import archive, media, settings
    action = argv[0] if argv else "stats"
    db = archive.connect()
    try:
        if action == "stats":
            for storage, count, total in media.stats(db):
                print(f"{storage:<7} {count:>8} items {total / 1e6:>12.1f} MB")
            return 0
        if action == "rebalance":
            out, moved_in = media.rebalance(db, settings.load().media)
            print(f"moved out: {out}, moved in: {moved_in} (manual placements untouched)")
            return 0
        if action in ("move-out", "move-in"):
            args = argv[1:]
            exts = [args[i + 1] for i, a in enumerate(args) if a == "--ext" and i + 1 < len(args)]
            min_size = next((int(args[i + 1]) for i, a in enumerate(args) if a == "--min-size"), None)
            hashes = [a for a in args if len(a) == 64 and all(c in "0123456789abcdef" for c in a)]
            if exts or min_size is not None:
                hashes += media.select(db, extensions=exts or None, min_size=min_size)
            if not hashes:
                print("name items by sha256, or select them with --ext .pdf and/or --min-size BYTES")
                return 2
            move = media.move_out if action == "move-out" else media.move_in
            moved = sum(move(db, h, how=f"command line: media {action}") for h in dict.fromkeys(hashes))
            print(f"{action}: {moved} moved, {len(set(hashes)) - moved} already there; recorded as manual placements")
            return 0
    finally:
        db.close()
    print(__doc__)
    return 2


def main(argv: list[str]) -> int:
    from . import log as logfile, settings, tdjson
    test = "--test" in argv
    argv = [a for a in argv if a != "--test"]
    config.use_environment(production=not test)
    log_settings = settings.load().logging
    logfile.setup(log_settings.level)
    tdjson.LOG_PAYLOADS = log_settings.payloads
    logfile.logger.info("command: %s [%s]", " ".join(argv[1:]) or "(none)", config.environment_name())
    command = argv[1] if len(argv) > 1 else ""
    if command in ("login", "whoami", "chats"):
        print(f"[{config.environment_name()}]")
    try:
        return _dispatch(command, argv)
    except Exception as e:  # anything unexpected: full details to the log, a short line to the terminal
        logfile.logger.exception("command failed")
        print(f"Error: {e}\nDetails: {logfile.LOG_FILE}")
        return 1


def _dispatch(command: str, argv: list[str]) -> int:
    try:
        if command == "login":
            return _login(argv[2:])
        if command == "keys":
            return _keys()
        if command == "whoami":
            return _whoami()
        if command == "chats":
            return _chats(argv[2:])
        if command == "media":
            return _media(argv[2:])
    except keystore.KeyLost as e:
        print(f"Cannot unlock: {e}.\n"
              f"Run `python -m telegram_sync login --reset` to log in again; the archive is not touched.")
        return 3
    except session.LoginRequired as e:
        print(e)
        return 4
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
