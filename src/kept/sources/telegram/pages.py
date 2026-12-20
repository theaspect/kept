"""Telegram's routes in the viewer (D101 step 5, its manifest's `routes`): its part of the Secrets page and of the
setup guide (the API keys set or not, the login, D078), the web login's steps, and a mirror's Test (D088: Telegram
asked about a few of your links). Nothing typed is logged or sent back."""

import sqlite3
from collections.abc import Callable
from typing import Any

from kept.core import registry
from kept.keys import vault


def sign_in_state() -> dict[str, Any]:
    """Whether its API keys are in the store (the id only, never the hash), whether a login is stored, and the web
    login's state."""
    from kept.sources.telegram import session, weblogin

    store = vault.VAULT
    found: dict[str, Any] = {
        "open": False,
        "keys": False,
        "api_id": None,
        "login_stored": session.signed_in(),  # finished, not just begun
        "login": weblogin.LOGIN.status(),
    }
    try:
        found["open"] = vault.Vault.exists() and store.is_open()
        if found["open"] and vault.has_telegram_keys(store):
            found["keys"], found["api_id"] = True, vault.telegram_secrets(store).api_id
    except vault.VaultError:
        pass
    return found


def put_keys(request: dict[str, Any]) -> None:
    """Telegram's API keys from the page into the store (it must be open): api_id a number, api_hash 32 characters."""
    api_id, api_hash = str(request.get("api_id") or "").strip(), str(request.get("api_hash") or "").strip()
    if not api_id.isdigit():
        raise vault.VaultError("api_id is a number (my.telegram.org, API development tools)")
    if len(api_hash) != 32 or not all(c in "0123456789abcdef" for c in api_hash.lower()):
        raise vault.VaultError("api_hash is 32 letters and digits (my.telegram.org, API development tools)")
    vault.put_telegram_keys(vault.VAULT, int(api_id), api_hash)


def _login_step(action: str) -> Callable[[sqlite3.Connection, dict[str, Any]], dict[str, Any]]:
    """A POST of the login's: keys, start, answer, cancel; it answers the state after it."""

    def run(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
        from kept.sources.telegram import weblogin

        try:
            if action == "keys":
                put_keys(request)
            elif action == "start":
                weblogin.LOGIN.start()
            elif action == "answer":
                weblogin.LOGIN.answer(str(request.get("value") or ""))
            else:
                weblogin.LOGIN.cancel()
        except (weblogin.LoginError, vault.VaultError, ValueError) as e:
            raise registry.Refused(str(e)) from None
        return sign_in_state()

    return run


def logout(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    """Log out on this PC, as `kept telegram logout`: the login deleted, the API keys and the archive kept; never
    while Telegram's session is open."""
    from kept.core import limits
    from kept.sources.telegram import session, weblogin

    if request.get("confirm") is not True:
        raise registry.Refused("not confirmed")
    try:
        weblogin.LOGIN.forget()
        session.log_out("the logout on the Secrets page")
    except limits.Busy as e:
        raise registry.Refused(f"{e}: wait for it, or stop it") from None
    except (weblogin.LoginError, vault.VaultError, OSError) as e:
        raise registry.Refused(str(e)) from None
    return sign_in_state()


def mirror_test(db: sqlite3.Connection, request: dict[str, Any]) -> dict[str, Any]:
    from kept.sources.telegram import mirror_check

    return mirror_check.check(db, request.get("name", ""), request.get("url", ""))


ROUTES = {
    "GET /api/telegram": lambda db, request: sign_in_state(),
    **{f"POST /api/telegram/{action}": _login_step(action) for action in ("keys", "start", "answer", "cancel")},
    "POST /api/telegram/logout": logout,
    "GET /api/mirror-check": mirror_test,
}
