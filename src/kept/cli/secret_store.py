"""`kept secrets status|unlock|lock|create|add-unlock|remove-unlock|put|remove`: the secret store from the command
line (D093),
as the Secrets page has it. While `kept serve` runs, its key agent keeps the open store for every command (D072):
these act on that one. Without serve, each command opens the store itself when it needs a secret, so unlocking here
would end with this command. Never a secret's value: names, kinds and dates only; a passphrase or recovery key is
typed hidden, twice, and never shown. Passkeys are added on the page (they live in the browser)."""

import getpass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # loaded when a command runs, as before
    from kept.keys import agent, vault

ask = getpass.getpass  # tests answer it


def _agent() -> "agent.AgentClient | None":
    from kept.keys import agent

    return agent.client("command line")


def _store() -> "vault.Store":
    """serve's key agent when it runs, else this process's own store."""
    from kept.keys import vault

    found = _agent()
    return found if found is not None else vault.VAULT


def _new_key(what: str) -> str | None:
    """A new passphrase or recovery key, typed hidden twice; None when the two differ."""
    first = ask(f"{what} (hidden, at least 10 characters): ")
    if ask(f"{what} again: ") != first:
        print("The two differ: nothing changed.")
        return None
    return first


def _option(rest: list[str], name: str) -> str:
    """The value after --name, or ""."""
    return rest[rest.index(name) + 1] if name in rest and rest.index(name) + 1 < len(rest) else ""


def create(rest: list[str]) -> int:
    from kept.keys import vault

    if vault.Vault.exists():
        print("A secret store exists already: `kept secrets status` shows it.")
        return 1
    hello = "--hello" in rest
    if hello:
        print(
            "Windows Hello opens it on this PC. A recovery key opens it if Hello is ever lost (a new PC, a Hello "
            "reset): choose one and save it in a password manager or on paper."
        )
    key = _new_key("Recovery key" if hello else "Passphrase")
    if key is None:
        return 1
    if input("Saved it somewhere safe? It cannot be shown again [y/N] ").strip().lower() not in ("y", "yes"):
        print("Not created: save it first.")
        return 1
    try:
        if hello:
            _store().create("hello", recovery=key)
        else:
            _store().create("passphrase", key)
    except vault.VaultError as e:
        print(f"Not created: {e}")
        return 1
    print("Created and open.")
    return 0


def _opened() -> "vault.Store | None":
    """The store, open (Windows Hello, or the passphrase typed hidden); None when it cannot be."""
    from kept.keys import vault

    store = _store()
    try:
        vault.open_store(store, lambda: ask("Passphrase to open the store (hidden): "))
    except vault.VaultError as e:
        print(f"Not opened: {e}")
        return None
    return store


def add_unlock(rest: list[str]) -> int:
    from kept.keys import vault

    kind = "hello" if "--hello" in rest else "passphrase" if "--passphrase" in rest else ""
    if not kind:
        print("Which way in: --passphrase, or --hello (this PC's Windows Hello). Passkeys: on the Secrets page.")
        return 2
    store = _opened()
    if store is None:
        return 1
    key = _new_key("New passphrase") if kind == "passphrase" else None
    if kind == "passphrase" and key is None:
        return 1
    try:
        added = store.add_unlocker(kind, key, _option(rest, "--label"))
    except vault.VaultError as e:
        print(f"Not added: {e}")
        return 1
    print(f"Added: {kind} (id {added}).")
    return 0


def remove_unlock(rest: list[str]) -> int:
    from kept.keys import vault

    wanted = next((word for word in rest if not word.startswith("--")), "")
    if not wanted:
        print("Which one: its id, as `kept secrets status` shows it.")
        return 2
    store = _opened()
    if store is None:
        return 1
    try:
        store.remove_unlocker(wanted)
    except vault.VaultError as e:
        print(f"Not removed: {e}")
        return 1
    print(f"Removed: {wanted}.")
    return 0


def put(rest: list[str]) -> int:
    """A secret saved under NAME (as the Secrets page's form): its value typed hidden, never shown again."""
    from kept.keys import vault

    name = next(
        (
            word
            for word in rest
            if not word.startswith("--") and word not in (_option(rest, "--kind"), _option(rest, "--account"))
        ),
        "",
    )
    if not name:
        print("Which name: lower case letters, digits and . _ @ + -, up to four parts joined by / (proxy/home).")
        return 2
    kind = _option(rest, "--kind") or "other"
    if kind not in vault.KINDS:
        print(f"No kind {kind!r}: " + ", ".join(vault.KINDS))
        return 2
    store = _opened()
    if store is None:
        return 1
    value = ask(f"The value of {name} (hidden): ")
    try:
        store.put(name, value, kind, _option(rest, "--account"))
    except vault.VaultError as e:
        print(f"Not saved: {e}")
        return 1
    print(f"Saved: {name} ({vault.KINDS[kind]}).")
    return 0


def remove(rest: list[str]) -> int:
    """A secret removed by name (as the Secrets page's Remove), after a yes."""
    from kept.keys import vault

    name = next((word for word in rest if not word.startswith("--")), "")
    if not name:
        print("Which one: its name, as `kept secrets status` shows it.")
        return 2
    store = _opened()
    if store is None:
        return 1
    if "--yes" not in rest and input(f"Remove {name}? It cannot be undone [y/N] ").strip().lower() not in ("y", "yes"):
        print("Nothing removed.")
        return 1
    try:
        removed = store.remove(name)
    except vault.VaultError as e:
        print(f"Not removed: {e}")
        return 1
    if not removed:
        print(f"No secret {name}: `kept secrets status` lists them.")
        return 1
    print(f"Removed: {name}.")
    return 0


def status(rest: list[str]) -> int:
    from kept.keys import vault

    found = _agent()
    store = found if found is not None else vault.VAULT
    if not vault.Vault.exists():
        print("No secret store yet: `kept secrets create`, or the Secrets page (start kept, then 🔐 Secrets).")
        return 0
    info = store.status()
    where = "kept by serve's key agent" if found is not None else "serve is not running: each command opens it itself"
    print(f"Secret store: {'open' if info['open'] else 'locked'} ({where})")
    print("Ways in: " + ", ".join(f"{u['label']} ({u['kind']}, id {u['id']})" for u in info["unlockers"]))
    print(f"Secrets ({len(info['secrets'])}, names only):")
    for item in info["secrets"]:
        account = f" · {item['account']}" if item.get("account") else ""
        print(f"  {item['name']:<28} {item['kind']}{account}  updated {str(item.get('updated', ''))[:16]}")
    return 0


def unlock(rest: list[str]) -> int:
    from kept.keys import vault

    found = _agent()
    if found is None:
        print(
            "kept serve is not running: a command that needs a secret opens the store itself (Windows Hello or the "
            "passphrase). Start kept to keep it open for every command."
        )
        return 1
    if found.is_open():
        print("The secret store is already open.")
        return 0
    kinds = {u["kind"] for u in found.status()["unlockers"]}
    try:
        if "hello" in kinds and "--passphrase" not in rest:
            print("Windows Hello asks on this PC's screen…")
            found.unlock(kind="hello")
        elif "passphrase" in kinds:
            found.unlock(getpass.getpass("Passphrase (hidden): "))
        else:
            print("This store opens with a passkey only: unlock it on the Secrets page.")
            return 1
    except vault.VaultError as e:
        print(f"Not opened: {e}")
        return 1
    print("Open: jobs and commands use it while serve runs (it locks itself after a while unused).")
    return 0


def lock(rest: list[str]) -> int:
    found = _agent()
    if found is None:
        print("kept serve is not running: nothing holds the store open.")
        return 0
    found.lock()
    print("Locked.")
    return 0
