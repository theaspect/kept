"""Opening a TDLib session: unlock the database key with Windows Hello, then walk the authorization states."""

import base64
import getpass
import logging
import shutil
from typing import Any

from . import config, keystore, proxy, settings, tdjson
from . import log as logfile
from .tdjson import TdClient, TdError

log = logging.getLogger("tg_sync.session")


class LoginRequired(Exception):
    pass


def _tdlib_parameters(secrets: keystore.Secrets) -> dict[str, Any]:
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
        "application_version": config.APP_VERSION,
    }


def _ask_until_accepted(td: TdClient, prompt, build_request) -> None:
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


def _handle_state(td: TdClient, state: dict[str, Any], secrets: keystore.Secrets, interactive: bool) -> bool:
    """Act on one authorization state. Returns True once ready."""
    kind = state["@type"]
    if kind == "authorizationStateWaitTdlibParameters":
        td.request(_tdlib_parameters(secrets))
        proxy.apply(td, settings.load().proxy, secrets.proxy_secret)  # before login: every connection goes through it
        return False
    if kind == "authorizationStateReady":
        return True
    if kind in ("authorizationStateClosed", "authorizationStateClosing", "authorizationStateLoggingOut"):
        raise RuntimeError(f"TDLib session ended: {kind}")
    if not interactive:
        raise LoginRequired("not logged in: run `python -m tg_sync login`")

    if kind == "authorizationStateWaitPhoneNumber":
        if config.USE_TEST_DC:
            print("Test servers: use a test number 99966XYYYY (X = 1, 2 or 3, YYYY any digits); the code is X "
                  "repeated (X=2: 22222).\nTest numbers are shared by everyone: put nothing private there.")
        _ask_until_accepted(td, lambda: input("Phone number, international format (+...): "),
                            lambda v: {"@type": "setAuthenticationPhoneNumber", "phone_number": v})
    elif kind == "authorizationStateWaitEmailAddress":
        _ask_until_accepted(td, lambda: input("Login email address: "),
                            lambda v: {"@type": "setAuthenticationEmailAddress", "email_address": v})
    elif kind == "authorizationStateWaitEmailCode":
        _ask_until_accepted(td, lambda: input("Code sent to your email: "),
                            lambda v: {"@type": "checkAuthenticationEmailCode",
                                       "code": {"@type": "emailAddressAuthenticationCode", "code": v}})
    elif kind == "authorizationStateWaitCode":
        _ask_until_accepted(td, lambda: input("Login code (sent in Telegram or by SMS): "),
                            lambda v: {"@type": "checkAuthenticationCode", "code": v})
    elif kind == "authorizationStateWaitPassword":
        hint = state.get("password_hint") or "none"
        _ask_until_accepted(td, lambda: getpass.getpass(f"Two-step verification password (hint: {hint}): "),
                            lambda v: {"@type": "checkAuthenticationPassword", "password": v})
    elif kind == "authorizationStateWaitRegistration":
        if not config.USE_TEST_DC:
            raise RuntimeError("this phone number has no Telegram account; sign up in an official app first")
        _ask_until_accepted(td, lambda: input("New test account, first name: "),
                            lambda v: {"@type": "registerUser", "first_name": v, "last_name": "",
                                       "disable_notification": True})
    else:
        raise RuntimeError(f"unsupported login step: {kind}")
    return False


def unlock_or_setup(interactive: bool) -> keystore.Secrets:
    """Open the vault (one fingerprint), or, on first use, show the API keys window and create it. When the secret
    store holds Telegram's secrets (moved in from the Secrets page, D063), it is the one opened."""
    from . import vault
    if vault.holds_telegram():
        log.info("secret store: Windows Hello or the passphrase opens Telegram's secrets")
        return vault.telegram_secrets(vault.store("telegram session"),  # serve's agent when open: no prompt
                                      ask_passphrase=lambda: getpass.getpass("Secret store passphrase: "))
    if keystore.exists():
        log.info("Windows Hello: confirm with your fingerprint")
        return keystore.unlock()
    log.info("no vault yet: asking for API keys")
    if not interactive:
        raise LoginRequired("no API keys yet: run `python -m tg_sync login`")
    keys = ask_api_keys()
    if keys is None:
        raise LoginRequired("cancelled: no API keys entered")
    print("Windows Hello will ask for your fingerprint (twice the very first time: create the key, then use it).")
    return keystore.create(*keys)


def ask_api_keys(current_id: int | None = None) -> tuple[int, str] | None:
    """Telegram's API keys from the user: the small window where tkinter exists (Python from python.org's installer),
    else in the terminal (the Kept app's embeddable Python has no tkinter, D074); None when cancelled."""
    try:
        from . import setup_ui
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


def open_session(interactive: bool = False, secrets: keystore.Secrets | None = None) -> TdClient:
    """Return a ready client. Asks for the fingerprint; asks for phone and code only when `interactive`."""
    secrets = secrets or unlock_or_setup(interactive)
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
    """Close the session cleanly, so TDLib flushes its database."""
    td.send({"@type": "close"})
    while True:
        event = td.receive(timeout=10.0)
        if event is None:
            return
        state = event.get("authorization_state", {}) if event.get("@type") == "updateAuthorizationState" else {}
        if state.get("@type") == "authorizationStateClosed":
            return


def reset() -> None:
    """Forget the TDLib session and the vault: delete tdlib-data/ (auth key, cache) and the Credential Manager
    record (API keys, salt). The archive is not touched."""
    if config.TDLIB_DIR.exists():
        shutil.rmtree(config.TDLIB_DIR)
    keystore.delete()
