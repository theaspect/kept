"""Opening a TDLib session: unlock the database key with Windows Hello, then walk the authorization states."""

import base64
import getpass
import logging
import shutil
import sys
from collections.abc import Callable
from typing import Any

from kept.core import build, config, proxy, registry, settings
from kept.core import log as logfile
from kept.keys import vault
from kept.sources.telegram import tdjson
from kept.sources.telegram.tdjson import TdClient, TdError

log = logging.getLogger("kept.session")


class LoginRequired(registry.LoginRequired):
    """Not logged in on this PC: `kept telegram login`, or the Secrets page."""


SIGNED_IN = "kept-signed-in.txt"  # beside TDLib's database: written when TDLib says the session is ready


def mark_signed_in() -> None:
    """Note that this PC's session reached "ready": a login under way leaves TDLib's files too, so they alone do not
    say the account is signed in (the setup guide ticked Connect Telegram mid-login)."""
    marker = config.TDLIB_DIR / SIGNED_IN
    if not marker.exists():
        marker.write_text("TDLib said the session is ready: kept is signed in here.\n", encoding="utf-8")


def signed_in() -> bool:
    """Whether this PC is signed in to Telegram, without opening TDLib: it said "ready" once (the marker), or the
    archive has the chat list, which only a signed-in session fetches (an archive from before the marker)."""
    if not (config.TDLIB_DIR / "td.binlog").exists():
        return False
    if (config.TDLIB_DIR / SIGNED_IN).exists():
        return True
    from kept.store import archive

    try:
        db = archive.connect_readonly()
        try:
            return db.execute("SELECT 1 FROM chats LIMIT 1").fetchone() is not None
        finally:
            db.close()
    except Exception:  # no archive yet, or it cannot be read now: not known to be signed in
        return False


def _tdlib_parameters(secrets: vault.TelegramSecrets) -> dict[str, Any]:
    return {
        "@type": "setTdlibParameters",
        "use_test_dc": config.USE_TEST_DC,
        "database_directory": str(config.TDLIB_DIR),
        "files_directory": str(config.TDLIB_FILES_DIR),
        "database_encryption_key": base64.b64encode(secrets.database_key).decode(),
        "use_file_database": True,
        "use_chat_info_database": True,
        "use_message_database": True,
        "use_secret_chats": False,
        "api_id": secrets.api_id,
        "api_hash": secrets.api_hash,
        "system_language_code": "en",
        "device_model": "Windows PC",
        "system_version": "",
        "application_version": build.label(),
    }


def _ask_until_accepted(
    td: TdClient, prompt: Callable[[], str], build_request: Callable[[str], dict[str, Any]]
) -> None:
    """Prompt, send, and prompt again while TDLib rejects the answer (a mistyped code, say)."""
    while True:
        answer = prompt().strip()
        if not answer:
            continue
        try:
            td.request(build_request(answer))
            return
        except TdError as e:
            log.warning("login answer rejected: %s %s", e.code, e.message)
            print(f"  rejected: {e.message}")


def _handle_state(td: TdClient, state: dict[str, Any], secrets: vault.TelegramSecrets, interactive: bool) -> bool:
    """Act on one authorization state. Returns True once ready."""
    kind = state["@type"]
    if kind == "authorizationStateWaitTdlibParameters":
        td.request(_tdlib_parameters(secrets))
        apply_proxy(td, settings.load().proxy, secrets.proxy_secret)  # before login: every connection goes through it
        return False
    if kind == "authorizationStateReady":
        mark_signed_in()
        return True
    if kind in ("authorizationStateClosed", "authorizationStateClosing", "authorizationStateLoggingOut"):
        raise RuntimeError(f"TDLib session ended: {kind}")
    if not interactive:
        raise LoginRequired(
            "not signed in to Telegram yet: connect it on the Secrets page (or in the setup "
            "guide), or run `kept telegram login`"
        )

    if kind == "authorizationStateWaitPhoneNumber":
        if config.USE_TEST_DC:
            print(
                "Test servers: use a test number 99966XYYYY (X = 1, 2 or 3, YYYY any digits); the code is X "
                "repeated (X=2: 22222).\nTest numbers are shared by everyone: put nothing private there."
            )
        _ask_until_accepted(
            td,
            lambda: input("Phone number, international format (+...): "),
            lambda v: {"@type": "setAuthenticationPhoneNumber", "phone_number": v},
        )
    elif kind == "authorizationStateWaitEmailAddress":
        _ask_until_accepted(
            td,
            lambda: input("Login email address: "),
            lambda v: {"@type": "setAuthenticationEmailAddress", "email_address": v},
        )
    elif kind == "authorizationStateWaitEmailCode":
        _ask_until_accepted(
            td,
            lambda: input("Code sent to your email: "),
            lambda v: {
                "@type": "checkAuthenticationEmailCode",
                "code": {"@type": "emailAddressAuthenticationCode", "code": v},
            },
        )
    elif kind == "authorizationStateWaitCode":
        _ask_until_accepted(
            td,
            lambda: input("Login code (sent in Telegram or by SMS): "),
            lambda v: {"@type": "checkAuthenticationCode", "code": v},
        )
    elif kind == "authorizationStateWaitPassword":
        hint = state.get("password_hint") or "none"
        _ask_until_accepted(
            td,
            lambda: getpass.getpass(f"Two-step verification password (hint: {hint}): "),
            lambda v: {"@type": "checkAuthenticationPassword", "password": v},
        )
    elif kind == "authorizationStateWaitRegistration":
        if not config.USE_TEST_DC:
            raise RuntimeError("this phone number has no Telegram account; sign up in an official app first")
        _ask_until_accepted(
            td,
            lambda: input("New test account, first name: "),
            lambda v: {"@type": "registerUser", "first_name": v, "last_name": "", "disable_notification": True},
        )
    else:
        raise RuntimeError(f"unsupported login step: {kind}")
    return False


def ask_passphrase() -> Callable[[], str] | None:
    """A passphrase prompt when there is a terminal to type it in, else None (a job, the tray)."""
    if sys.stdin is None or not sys.stdin.isatty():
        return None
    return lambda: getpass.getpass("Secret store passphrase: ")


def unlock_or_setup(interactive: bool) -> vault.TelegramSecrets:
    """Telegram's secrets from the secret store (serve's agent when it is open: no prompt; else unlocked here). On
    the first login (`interactive`), the API keys are asked for and sealed into it, with a new database key."""
    store = vault.store("telegram session")
    vault.open_store(store, ask_passphrase())
    if not vault.has_telegram_keys(store):
        if not interactive:
            raise LoginRequired("no Telegram API keys yet: run `kept telegram login`")
        keys = ask_api_keys()
        if keys is None:
            raise LoginRequired("cancelled: no API keys entered")
        vault.put_telegram_keys(store, *keys)
    return vault.telegram_secrets(store)


def ask_api_keys(current_id: int | None = None) -> tuple[int, str] | None:
    """Telegram's API keys from the user: the small window where tkinter exists (Python from python.org's installer),
    else in the terminal (the kept app's embeddable Python has no tkinter, D074); None when cancelled."""
    try:
        from kept.sources.telegram import setup_ui
    except ImportError:
        setup_ui = None
    if setup_ui is not None:
        print("Opening the API keys window...")
        return setup_ui.ask_api_keys(current_id=current_id)
    print("Telegram's API keys, from https://my.telegram.org (API development tools). Empty cancels.")
    raw_id = input(f"api_id{f' (now {current_id})' if current_id else ''}: ").strip()
    if not raw_id:
        return None
    if not raw_id.isdigit():
        print("api_id is a number.")
        return None
    api_hash = getpass.getpass("api_hash (hidden): ").strip()
    if len(api_hash) != 32:
        print("api_hash is 32 characters.")
        return None
    return int(raw_id), api_hash


def open_session(interactive: bool = False, secrets: vault.TelegramSecrets | None = None, who: str = "") -> TdClient:
    """Return a ready client. Asks for the fingerprint; asks for phone and code only when `interactive`. The session is
    one: it takes `source:telegram` until `close` (D118: whoever opens it waits for its turn, then is refused saying
    who holds it, limits.Busy); `who` names this one for the others' messages."""
    from kept.core import limits

    secrets = secrets or unlock_or_setup(interactive)
    hold = limits.take(RESOURCE, who or _who())
    try:
        td = _open(interactive, secrets)
    except BaseException:
        hold.release()
        raise
    td.kept_hold = hold
    return td


RESOURCE = "source:telegram"


def _who() -> str:
    """This process as the others' messages name it: its job's run, or the command typed."""
    from kept.core import limits

    return limits.who()


def _open(interactive: bool, secrets: vault.TelegramSecrets) -> TdClient:
    log.debug("opening session: %s, database %s", config.environment_name(), config.TDLIB_DIR)
    config.TDLIB_DIR.mkdir(parents=True, exist_ok=True)
    tdjson.configure_logging(str(logfile.TDLIB_LOG_FILE), settings.load().logging.tdlib_verbosity)
    td = TdClient()
    # Any request starts the client. The authorization state is followed ONLY through updateAuthorizationState:
    # asking with getAuthorizationState as well delivered WaitTdlibParameters twice, and the second
    # setTdlibParameters failed with "400 Unexpected setTdlibParameters" (2026-12-14).
    td.send({"@type": "getOption", "name": "version"})
    handled = None
    while True:
        event = td.receive(timeout=5.0)
        if event is None or event.get("@type") != "updateAuthorizationState":
            continue
        state = event["authorization_state"]
        if state["@type"] == handled:
            log.debug("authorization state %s repeated; ignored", state["@type"])
            continue
        log.debug("authorization state: %s", state["@type"])
        handled = state["@type"]
        if _handle_state(td, state, secrets, interactive):
            log.debug("session ready")
            return td


def close(td: TdClient) -> None:
    """Close the session cleanly, so TDLib flushes its database; then its turn at Telegram's session ends."""
    try:
        td.send({"@type": "close"})
        while True:
            event = td.receive(timeout=10.0)
            if event is None:
                return
            state = event.get("authorization_state", {}) if event.get("@type") == "updateAuthorizationState" else {}
            if state.get("@type") == "authorizationStateClosed":
                return
    finally:
        hold = getattr(td, "kept_hold", None)
        if hold is not None:
            hold.release()


def log_out(who: str) -> None:
    """Forget the login on this PC (`reset`), never while Telegram's session is open (a sync, a login): TDLib's
    database is in use then; limits.Busy says who holds it."""
    from kept.core import limits

    with limits.take(RESOURCE, who, wait=0):
        reset()


def reset() -> None:
    """Forget the login: delete TDLib's database (the account's auth key) and its key in the secret store. The API
    keys stay in the store; the archive is not touched. Call `log_out`, which waits for no open session."""
    if config.TDLIB_DIR.exists():
        shutil.rmtree(config.TDLIB_DIR)
    if vault.Vault.exists():
        store = vault.store("login --reset")
        vault.open_store(store, ask_passphrase())
        store.remove(vault.TELEGRAM_DB_KEY)


def telegram_proxy(rules: settings.ProxySettings, secret: str = "") -> dict[str, Any] | None:
    """TDLib's `proxy` object for the settings (D058), or None when Telegram connects directly."""
    proxy.check_settings(rules, secret)
    if rules.telegram == "none":
        return None
    if rules.telegram == "socks5":
        kind = {"@type": "proxyTypeSocks5", "username": rules.telegram_user, "password": secret}
    elif rules.telegram == "http":
        kind = {"@type": "proxyTypeHttp", "username": rules.telegram_user, "password": secret, "http_only": False}
    else:
        kind = {"@type": "proxyTypeMtproto", "secret": secret}
    return {"@type": "proxy", "server": rules.telegram_host, "port": rules.telegram_port, "type": kind}


def _same_proxy(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (a.get("server"), a.get("port"), a.get("type")) == (b.get("server"), b.get("port"), b.get("type"))


def apply_proxy(td: TdClient, rules: settings.ProxySettings, secret: str = "") -> None:
    """Make TDLib's enabled proxy match the settings: enable the matching entry (added if missing), or disable any
    proxy for a direct connection. Called right after setTdlibParameters, before anything goes to Telegram."""
    wanted = telegram_proxy(rules, secret)
    try:
        added = td.request({"@type": "getProxies"}).get("proxies") or []
    except TdError as e:
        log.warning("Telegram proxy: could not read TDLib's list: %s", e.message)
        added = []
    if wanted is None:
        if any(p.get("is_enabled") for p in added):
            td.request({"@type": "disableProxy"})
            log.info("Telegram: proxy turned off, connecting directly")
        return
    match = next((p for p in added if _same_proxy(p.get("proxy") or {}, wanted)), None)
    if match is None:
        td.request({"@type": "addProxy", "proxy": wanted, "enable": True, "comment": "kept settings"})
    elif not match.get("is_enabled"):
        td.request({"@type": "enableProxy", "proxy_id": match["id"]})
    log.info("Telegram: through the proxy %s", proxy.describe(rules))
