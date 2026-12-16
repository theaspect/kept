"""`kept secrets status|unlock|lock`: the secret store from the command line (D093), as the Secrets page has it.
While `kept serve` runs, its key agent keeps the open store for every command (D072): these act on that one.
Without serve, each command opens the store itself when it needs a secret, so unlocking here would end with this
command. Never a secret's value: names, kinds and dates only. Creating the store and adding or removing a way in stay
on the Secrets page (a recovery key to save is shown there)."""

import getpass


def _agent():
    from kept.keys import agent
    return agent.client("command line")


def status(rest: list[str]) -> int:
    from kept.keys import vault
    found = _agent()
    store = found if found is not None else vault.VAULT
    if not vault.Vault.exists():
        print("No secret store yet: create it on the Secrets page (start Kept, then 🔐 Secrets).")
        return 0
    info = store.status()
    where = "kept by serve's key agent" if found is not None else "serve is not running: each command opens it itself"
    print(f"Secret store: {'open' if info['open'] else 'locked'} ({where})")
    print("Ways in: " + ", ".join(f"{u['label']} ({u['kind']})" for u in info["unlockers"]))
    print(f"Secrets ({len(info['secrets'])}, names only):")
    for item in info["secrets"]:
        account = f" · {item['account']}" if item.get("account") else ""
        print(f"  {item['name']:<28} {item['kind']}{account}  updated {str(item.get('updated', ''))[:16]}")
    return 0


def unlock(rest: list[str]) -> int:
    from kept.keys import vault
    found = _agent()
    if found is None:
        print("Kept serve is not running: a command that needs a secret opens the store itself (Windows Hello or the "
              "passphrase). Start Kept to keep it open for every command.")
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
        print("Kept serve is not running: nothing holds the store open.")
        return 0
    found.lock()
    print("Locked.")
    return 0
