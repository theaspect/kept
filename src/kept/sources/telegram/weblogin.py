"""Logging in to Telegram from the Secrets page (D078): the steps `kept telegram login` asks in a terminal, answered in the web
page instead, so a double-clicked Kept never needs a terminal.

One login at a time, in the viewer's process, on a thread of its own: it opens TDLib with the secrets from the store,
follows its authorization states, and waits at each one for the page's answer (phone number, code, email and its
code, two-step password). While it runs it holds Telegram's session (`jobs.HELD_HERE`): no sync starts beside it, and
it does not start while a run holds the session. It ends when the session is ready (the account's name is shown),
when the user cancels, or after IDLE_SECONDS without an answer; then TDLib closes, so syncs can open it again.

What the user types goes to this PC's viewer only, with the page's write token, and is never logged (tdjson masks
phone numbers, codes and passwords)."""

import logging
import queue
import threading
import time
from typing import Any

from kept.core import config, settings
from kept.runs import jobs
from kept.sources.telegram import session, tdjson
from kept.keys import vault
from kept.core import log as logfile

log = logging.getLogger("kept.weblogin")
IDLE_SECONDS = 600
RESOURCE = "source:telegram"

# authorization state -> (the step the page shows, what it asks, the request its answer makes)
STEPS = {
    "authorizationStateWaitPhoneNumber": ("phone", "Phone number, international format (+...)",
                                          lambda v: {"@type": "setAuthenticationPhoneNumber", "phone_number": v}),
    "authorizationStateWaitEmailAddress": ("email", "Login email address",
                                           lambda v: {"@type": "setAuthenticationEmailAddress", "email_address": v}),
    "authorizationStateWaitEmailCode": ("email_code", "The code sent to your email",
                                        lambda v: {"@type": "checkAuthenticationEmailCode", "code": {
                                            "@type": "emailAddressAuthenticationCode", "code": v}}),
    "authorizationStateWaitCode": ("code", "The login code Telegram sent (in Telegram, or by SMS)",
                                   lambda v: {"@type": "checkAuthenticationCode", "code": v}),
    "authorizationStateWaitPassword": ("password", "Your two-step verification password",
                                       lambda v: {"@type": "checkAuthenticationPassword", "password": v}),
}


class LoginError(Exception):
    pass


class Login:
    """The one login of this viewer: its state for the page, and the thread that talks to TDLib."""

    def __init__(self):
        self._lock = threading.Lock()
        self._answers: queue.Queue[str | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self.state: dict[str, Any] = {"step": "idle"}

    def status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.state)

    def _set(self, **state: Any) -> None:
        with self._lock:
            self.state = state

    def start(self) -> None:
        """Begin (or check) the login; refused while one runs, while a run holds Telegram, or without keys."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise LoginError("a login is already under way")
        if RESOURCE in jobs.HELD_HERE:
            raise LoginError(f"{jobs.HELD_HERE[RESOURCE]} holds Telegram's session")
        from kept.store import archive
        db = archive.connect()
        try:
            for row in jobs.running(db):
                job = jobs.JOBS.get(row["job"])
                if job and RESOURCE in job.holds:
                    raise LoginError(f"run {row['id']} ({row['job']}) holds Telegram's session: wait for it, or stop "
                                     f"it")
        finally:
            db.close()
        store = vault.VAULT
        if not store.is_open():
            raise LoginError("unlock the secret store first")
        if not vault.has_telegram_keys(store):
            raise LoginError("enter Telegram's API keys first (below)")
        secrets = vault.telegram_secrets(store)
        self._answers = queue.Queue()
        jobs.HELD_HERE[RESOURCE] = "the login on the Secrets page"
        self._set(step="starting")
        self._thread = threading.Thread(target=self._run, args=(secrets,), name="web-login", daemon=True)
        self._thread.start()

    def answer(self, value: str) -> None:
        if self.status().get("step") not in {s for s, _, _ in STEPS.values()}:
            raise LoginError("nothing is being asked now")
        if not value.strip():
            raise LoginError("an answer, please")
        self._set(**{**self.status(), "working": True, "error": ""})
        self._answers.put(value.strip())

    def cancel(self) -> None:
        self._answers.put(None)

    def _run(self, secrets: vault.TelegramSecrets) -> None:
        td = None
        try:
            config.TDLIB_DIR.mkdir(parents=True, exist_ok=True)
            tdjson.configure_logging(str(logfile.TDLIB_LOG_FILE), settings.load().logging.tdlib_verbosity)
            td = session.TdClient()
            td.send({"@type": "getOption", "name": "version"})
            handled = None
            while True:
                event = td.receive(timeout=5.0)
                if event is None or event.get("@type") != "updateAuthorizationState":
                    continue
                state = event["authorization_state"]
                kind = state["@type"]
                if kind == handled:
                    continue
                handled = kind
                if kind == "authorizationStateWaitTdlibParameters":
                    td.request(session._tdlib_parameters(secrets))
                    session.apply_proxy(td, settings.load().proxy, secrets.proxy_secret)
                    continue
                if kind == "authorizationStateReady":
                    me = td.request({"@type": "getMe"})
                    name = f"{me.get('first_name', '')} {me.get('last_name', '')}".strip()
                    self._set(step="ready", name=name or "your account")
                    log.info("web login: the session is ready")
                    return
                if kind in ("authorizationStateClosed", "authorizationStateClosing", "authorizationStateLoggingOut"):
                    raise LoginError(f"the session ended ({kind})")
                if kind not in STEPS:
                    raise LoginError("Telegram asks for a step this page cannot answer (an account that does not "
                                     "exist yet: sign up in an official app first)")
                if not self._ask(td, state, kind):
                    self._set(step="cancelled")
                    return
                handled = None  # an answer can lead back to the same state (a wrong code)
        except Exception as e:  # shown on the page; never what was typed
            log.warning("web login failed: %s", type(e).__name__)
            self._set(step="failed", error=str(e))
        finally:
            if td is not None:
                try:
                    session.close(td)
                except Exception:
                    pass
            jobs.HELD_HERE.pop(RESOURCE, None)

    def _ask(self, td, state: dict[str, Any], kind: str) -> bool:
        """Wait for the page's answer to one step and send it; again on a rejected answer. False: cancelled."""
        step, prompt, request = STEPS[kind]
        hint = state.get("password_hint", "") if step == "password" else ""
        error = ""
        while True:
            self._set(step=step, prompt=prompt, hint=hint, error=error, working=False,
                      test=config.USE_TEST_DC)
            try:
                value = self._answers.get(timeout=IDLE_SECONDS)
            except queue.Empty:
                raise LoginError(f"no answer for {IDLE_SECONDS // 60} minutes: start again") from None
            if value is None:
                return False
            try:
                td.request(request(value))
                return True
            except session.TdError as e:
                log.info("web login: an answer was rejected (%s)", e.code)
                error = e.message


LOGIN = Login()
