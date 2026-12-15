"""The "Accounts and secrets" page (D063): the secret store's names, kinds and accounts (never a value), create, unlock,
lock, add or replace, remove. A value is posted once to this PC's viewer with the write token, sealed at once, and
never sent back."""

import sys
from typing import Any

from . import vault
from .render import esc

CSS = """
.vault-box { background:var(--card); border-radius:12px; padding:14px 16px; margin:10px 0; }
.vault-box label { display:flex; flex-direction:column; gap:4px; font-size:13px; margin:6px 0; }
.vault-box input, .vault-box select, .vault-box textarea { font:inherit; padding:6px 8px; border:1px solid var(--line);
  border-radius:8px; background:var(--bg); color:var(--text); }
.vault-box textarea { min-height:5em; font-family:ui-monospace, monospace; font-size:12px; }
.vault-list { width:100%; border-collapse:collapse; font-size:13px; }
.vault-list td, .vault-list th { text-align:left; padding:5px 8px; border-bottom:1px solid var(--line); }
.vault-state { font-weight:600; } .vault-state.open { color:var(--ok); } .vault-state.locked { color:var(--warn); }
.vault-error { color:var(--danger); font-size:13px; }
"""

SCRIPT = r"""
(() => {
  const token = (document.querySelector('meta[name="tg-token"]') || {}).content || '';
  const post = async (path, body) => {
    const response = await fetch(path, {method: 'POST', body: JSON.stringify(body || {}),
                                        headers: {'Content-Type': 'application/json', 'X-Token': token}});
    const data = await response.json().catch(() => ({}));
    return response.ok ? data : {error: data.error || String(response.status)};
  };
  const run = async (form, path, body) => {
    const error = form.querySelector('.vault-error');
    if (error) error.textContent = 'Working… (Windows Hello may ask for your fingerprint)';
    const data = await post(path, body);
    if (data.error) { if (error) error.textContent = '⚠ ' + data.error; return; }
    location.reload();
  };
  document.addEventListener('submit', e => {
    const form = e.target.closest('form[data-action]');
    if (!form) return;
    e.preventDefault();
    const body = Object.fromEntries(new FormData(form).entries());
    run(form, '/api/vault/' + form.dataset.action, body);
    form.querySelectorAll('input[type=password], textarea').forEach(f => { f.value = ''; });  // gone from the page
  });
  document.addEventListener('click', e => {
    const way = e.target.closest('button[data-remove-unlock]');
    if (way) {
      way.disabled = true;
      post('/api/vault/remove-unlock', {id: way.dataset.removeUnlock}).then(d => d.error ? (way.title = d.error) : location.reload());
      return;
    }
    const button = e.target.closest('button[data-remove]');
    if (!button) return;
    button.disabled = true;
    post('/api/vault/remove', {name: button.dataset.remove}).then(d => d.error ? (button.title = d.error) : location.reload());
  });
})();
"""


def _kinds() -> str:
    return "".join(f'<option value="{esc(k)}">{esc(v)}</option>' for k, v in vault.KINDS.items())


def page_html() -> str:
    try:
        status = vault.VAULT.status()
    except vault.VaultError as e:
        return f'<h1>Accounts and secrets</h1><p class="vault-error">{esc(e)}</p>'
    intro = ('<p class="muted">Passwords, keys and cookies of the accounts tg-sync uses, sealed under one key that is '
             'never stored. Values are never shown again once saved. Telegram\'s own API keys stay in the vault made '
             'at login (Windows Hello), for now.</p>')
    if not status["exists"]:
        hello = sys.platform == "win32"
        create = (f'<form class="vault-box" data-action="create"><h3>Create the secret store</h3>'
                  f'<label>Unlock with<select name="unlock">'
                  f'{"<option value=hello>Windows Hello (fingerprint or PIN)</option>" if hello else ""}'
                  f'<option value="passphrase">a passphrase (any system)</option></select></label>'
                  f'<label>Passphrase (only for a passphrase; 10 characters or more)'
                  f'<input type="password" name="passphrase" autocomplete="new-password"></label>'
                  f'<button>Create</button><div class="vault-error"></div></form>')
        return f'<style>{CSS}</style><h1>Accounts and secrets</h1>{intro}{create}<script>{SCRIPT}</script>'
    state = ('<span class="vault-state open">open</span> (locks itself after 15 idle minutes) '
             '<form data-action="lock" style="display:inline"><button>Lock now</button></form>' if status["open"] else
             '<span class="vault-state locked">locked</span>')
    kinds = {u["kind"] for u in status["unlockers"]}
    unlock = "" if status["open"] else (
        f'<form class="vault-box" data-action="unlock"><h3>Unlock</h3>'
        + ('<label>Passphrase<input type="password" name="passphrase" autocomplete="current-password"></label>'
           if "passphrase" in kinds else "")
        + ('<p class="muted">Leave it empty to use Windows Hello (fingerprint, face or PIN).</p>'
           if "hello" in kinds and "passphrase" in kinds else
           '<p class="muted">Windows Hello asks for your fingerprint, face or PIN.</p>' if "hello" in kinds else "")
        + '<button>Unlock</button><div class="vault-error"></div></form>')
    ways = "".join(f'<li>{esc(u["label"])} <span class="muted">({esc(u["kind"])}, added {esc(u["added"][:10])})</span>'
                   + (f' <button type="button" data-remove-unlock="{esc(u["id"])}">Remove</button>'
                      if status["open"] and len(status["unlockers"]) > 1 else "") + '</li>'
                   for u in status["unlockers"])
    add_way = "" if not status["open"] else (
        '<form class="vault-box" data-action="add-unlock"><h3>Add a way to open it</h3>'
        f'<label>Kind<select name="unlock">{"<option value=hello>Windows Hello on this PC</option>" if sys.platform == "win32" else ""}'
        '<option value="passphrase">a passphrase</option></select></label>'
        '<label>Passphrase (only for a passphrase)<input type="password" name="passphrase" autocomplete="new-password">'
        '</label><label>Label<input name="label" placeholder="e.g. laptop fingerprint"></label>'
        '<button>Add</button><div class="vault-error"></div></form>')
    unlock += f'<div class="vault-box"><h3>Ways to open it</h3><ul>{ways}</ul></div>{add_way}'
    if status["open"] and not vault.holds_telegram():
        unlock += ('<form class="vault-box" data-action="import-login"><h3>Move the login vault in</h3>'
                   '<p class="muted">Telegram\'s API keys, the database key and the proxy secret, sealed into this '
                   'store (Windows Hello opens the login vault once). From then on a sync opens Telegram with this '
                   'store; the login vault stays as it was until you remove it.</p><button>Move them in</button>'
                   '<div class="vault-error"></div></form>')
    rows = "".join(f'<tr><td><code>{esc(s["name"])}</code></td><td>{esc(vault.KINDS.get(s["kind"], s["kind"]))}</td>'
                   f'<td>{esc(s["account"])}</td><td>{esc(s["updated"][:16].replace("T", " "))}</td>'
                   f'<td>{s["size"]:,} bytes</td><td><button type="button" data-remove="{esc(s["name"])}" '
                   f'{"" if status["open"] else "disabled"} title="remove it for good">Remove</button></td></tr>'
                   for s in status["secrets"])
    table = (f'<table class="vault-list"><tr><th>name</th><th>kind</th><th>account</th><th>saved</th><th>size</th>'
             f'<th></th></tr>{rows}</table>' if rows else '<p class="muted">No secrets yet.</p>')
    add = "" if not status["open"] else (
        f'<form class="vault-box" data-action="put"><h3>Add or replace a secret</h3>'
        f'<label>Name (e.g. proxy/home, google/me/cookies)<input name="name" required pattern="[a-z0-9][a-z0-9._@+/-]*"></label>'
        f'<label>Kind<select name="kind">{_kinds()}</select></label>'
        f'<label>Account (optional)<input name="account"></label>'
        f'<label>Value (sealed at once, never shown again)<textarea name="value" required></textarea></label>'
        f'<button>Save</button><div class="vault-error"></div></form>')
    return (f'<style>{CSS}</style><h1>Accounts and secrets</h1>{intro}<p>The store is {state}; it unlocks with '
            f'{"Windows Hello" if status["unlock"] == "hello" else "a passphrase" if status["unlock"] == "passphrase" else "Windows Hello or a passphrase"}.</p>{unlock}{table}{add}'
            f'<script>{SCRIPT}</script>')


def handle(action: str, request: dict[str, Any]) -> dict[str, Any]:
    """One change from the page; raises vault.VaultError with a plain reason."""
    store = vault.VAULT
    if action == "create":
        store.create(str(request.get("unlock") or "passphrase"), request.get("passphrase") or None)
    elif action == "unlock":
        store.unlock(request.get("passphrase") or None)
    elif action == "import-login":
        names = vault.import_login_vault(store)
        return {"ok": True, "moved": names}
    elif action == "add-unlock":
        store.add_unlocker(str(request.get("unlock") or "passphrase"), request.get("passphrase") or None,
                           str(request.get("label") or ""))
    elif action == "remove-unlock":
        store.remove_unlocker(str(request.get("id") or ""))
    elif action == "lock":
        store.lock()
    elif action == "put":
        store.put(str(request.get("name") or ""), str(request.get("value") or ""), str(request.get("kind") or "other"),
                  str(request.get("account") or ""))
    elif action == "remove":
        if not store.remove(str(request.get("name") or "")):
            raise vault.VaultError("no such secret")
    else:
        raise vault.VaultError(f"unknown action {action!r}")
    return {"ok": True}
