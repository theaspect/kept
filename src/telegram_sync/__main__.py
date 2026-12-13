"""Command line: python -m telegram_sync <command> [--test] (run from src/).

    Runs against your real account; --test uses Telegram's test servers instead (D012).

    login            first time: a window asks for the API keys; then phone, code, 2FA password in this terminal.
                     Everything secret is locked under Windows Hello.
    login --reset    forget the Telegram session and the stored API keys first (after a lost Hello key);
                     the archive is not touched
    keys             replace the stored API keys (window; one fingerprint)
    whoami           open the session (fingerprint) and print the account's name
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


def main(argv: list[str]) -> int:
    test = "--test" in argv
    argv = [a for a in argv if a != "--test"]
    config.use_environment(production=not test)
    command = argv[1] if len(argv) > 1 else ""
    if command in ("login", "whoami"):
        print(f"[{config.environment_name()}]")
    try:
        if command == "login":
            return _login(argv[2:])
        if command == "keys":
            return _keys()
        if command == "whoami":
            return _whoami()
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
