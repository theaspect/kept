"""The "Accounts and secrets" page (D063): the secret store's names, kinds and accounts (never a value), create, unlock,
lock, add or replace, remove. A value is posted once to this PC's viewer with the write token, sealed at once, and
never sent back."""

import base64
import json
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
.passphrase { font-family:ui-monospace, monospace; font-size:15px; letter-spacing:.02em; }
.passphrase-tools { display:flex; gap:8px; align-items:center; flex-wrap:wrap; margin:4px 0 8px; }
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
    const row = form.querySelector('.passphrase-row');
    if (row && row.hidden) delete body.passphrase;
    run(form, '/api/vault/' + form.dataset.action, body);
    form.querySelectorAll('input[type=password], textarea, .passphrase').forEach(f => { f.value = ''; });  // gone from the page
  });
  // A passphrase like a password manager's (the user: "Abcd xyz bnbnb!"): three pronounceable words, one of them
  // capitalised, spaces between, and one symbol every phone keyboard has, made here with crypto.getRandomValues
  // (the server never picks it). Each word: two or three consonant-vowel syllables, then a closing consonant or none
  // (4 to 7 letters: "nuta", "Felotis", "bodevak").
  const CONSONANTS = 'bdfghjklmnprstvz', VOWELS = 'aeiou', CLOSING = ['', ...'nrstlmkd'], SYMBOLS = '!?.,-@#$%&*+=';
  const pick = (chars, n) => { const out = new Uint32Array(n); crypto.getRandomValues(out);
    return [...out].map(v => chars[v % chars.length]); };  // 32-bit draws: the modulo bias is under 1 in 300 million
  const word = () => {
    const syllables = 2 + +pick('01', 1)[0];
    const cs = pick(CONSONANTS, syllables), vs = pick(VOWELS, syllables);
    return cs.map((c, i) => c + vs[i]).join('') + pick(CLOSING, 1)[0];
  };
  // per word: which length (1 bit), the syllables (on average 2.5 of 80 choices each), the closing (9 choices)
  const WORD_BITS = 1 + 2.5 * Math.log2(16 * 5) + Math.log2(CLOSING.length);
  const passphrase = () => {
    const words = [word(), word(), word()];
    const [which] = pick('012', 1);
    words[+which] = words[+which][0].toUpperCase() + words[+which].slice(1);
    return words.join(' ') + pick(SYMBOLS, 1)[0];
  };
  const BITS = Math.round(3 * WORD_BITS + Math.log2(3) + Math.log2(SYMBOLS.length));
  const fill = row => { const field = row.querySelector('.passphrase'); field.value = passphrase();
    field.dataset.generated = field.value;
    row.querySelector('.pass-strength').textContent = `about ${BITS} bits, made in this browser`; };
  document.addEventListener('input', e => {  // edited by hand: the note follows what is in the field now
    const field = e.target.closest && e.target.closest('.passphrase');
    if (!field) return;
    const note = field.closest('.passphrase-row').querySelector('.pass-strength');
    const length = [...field.value].length;
    note.textContent = field.value === field.dataset.generated ? `about ${BITS} bits, made in this browser`
      : length < 10 ? `your own: ${length} characters (10 at least)`
      : `your own: ${length} characters` + (length < 16 ? ' (longer is safer: 16 or more, or Regenerate)' : '');
  });
  const sync = form => {  // creating: always a key to save (the passphrase, or Hello's recovery key)
    const kind = form.querySelector('select[name=unlock]');
    const row = form.querySelector('.passphrase-row');
    if (!row) return;
    const creating = form.dataset.action === 'create', hello = !!kind && kind.value !== 'passphrase';
    row.hidden = hello && !creating;
    row.querySelector('.pass-title').textContent = hello && creating
      ? 'Recovery key: it opens the store if Windows Hello is ever lost (a new PC, a Hello reset)' : 'Passphrase';
    const saved = row.querySelector('.pass-saved');
    if (saved) { saved.hidden = !creating; saved.querySelector('input').required = creating; }
    if (!row.hidden && !row.querySelector('.passphrase').value) fill(row);
  };
  document.querySelectorAll('form[data-action]').forEach(sync);
  document.addEventListener('change', e => { const form = e.target.closest('form[data-action]'); if (form) sync(form); });
  document.addEventListener('click', async e => {
    const again = e.target.closest('.pass-regenerate'), copy = e.target.closest('.pass-copy');
    if (!again && !copy) return;
    e.preventDefault();
    const row = (again || copy).closest('.passphrase-row');
    if (again) return fill(row);
    try { await navigator.clipboard.writeText(row.querySelector('.passphrase').value); copy.textContent = 'Copied'; }
    catch (err) { row.querySelector('.passphrase').select(); copy.textContent = 'Press Ctrl+C'; }
    setTimeout(() => { copy.textContent = 'Copy'; }, 2000);
  });

  // Passkeys (WebAuthn PRF): the authenticator computes a secret for a salt; that secret opens the store.
  const b64 = buf => btoa(String.fromCharCode(...new Uint8Array(buf)));
  const unb64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  const say = (el, text) => { const out = el.closest('.vault-box').querySelector('.vault-error'); if (out) out.textContent = text; };
  const prfOf = async (credential, salt) => {
    const got = await navigator.credentials.get({publicKey: {
      challenge: crypto.getRandomValues(new Uint8Array(32)), rpId: location.hostname, userVerification: 'required',
      allowCredentials: [{type: 'public-key', id: unb64(credential)}],
      extensions: {prf: {eval: {first: unb64(salt)}}}}});
    const result = got.getClientExtensionResults().prf;
    if (!result || !result.results || !result.results.first) throw new Error('this browser or authenticator gave no PRF secret');
    return b64(result.results.first);
  };
  document.addEventListener('click', async e => {
    const check = e.target.closest('.passkey-check');
    const add = e.target.closest('.passkey-add');
    const open = e.target.closest('.passkey-unlock');
    if (!check && !add && !open) return;
    e.preventDefault();
    const button = check || add || open;
    if (location.hostname === '127.0.0.1') return say(button, '\u26a0 open the viewer as http://localhost:' + location.port + ' (passkeys need a site name, not an address)');
    if (!window.PublicKeyCredential) return say(button, '\u26a0 this browser has no passkeys (WebAuthn)');
    try {
      if (check) {
        const platform = await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
        const caps = PublicKeyCredential.getClientCapabilities ? await PublicKeyCredential.getClientCapabilities() : {};
        return say(button, `Windows Hello / built-in authenticator: ${platform ? 'yes' : 'no'} · PRF: ${caps['extension:prf'] === true ? 'yes' : caps['extension:prf'] === false ? 'no' : 'unknown (try adding one)'}`);
      }
      if (open) {
        say(button, 'Waiting for the passkey…');
        const prf = await prfOf(open.dataset.credential, open.dataset.salt);
        const data = await post('/api/vault/unlock', {prf, unlocker: open.dataset.unlocker});
        return data.error ? say(button, '\u26a0 ' + data.error) : location.reload();
      }
      say(button, 'Making a passkey: follow the browser…');
      const salt = crypto.getRandomValues(new Uint8Array(32));
      const made = await navigator.credentials.create({publicKey: {
        rp: {name: 'tg-sync', id: location.hostname}, challenge: crypto.getRandomValues(new Uint8Array(32)),
        user: {id: crypto.getRandomValues(new Uint8Array(16)), name: 'tg-sync secret store', displayName: 'tg-sync'},
        pubKeyCredParams: [{type: 'public-key', alg: -7}, {type: 'public-key', alg: -257}],
        authenticatorSelection: {userVerification: 'required', residentKey: 'preferred'},
        extensions: {prf: {eval: {first: salt}}}}});
      const created = made.getClientExtensionResults().prf || {};
      if (created.enabled === false) return say(button, '\u26a0 this authenticator does not support PRF: it cannot open the store');
      const id = b64(made.rawId);
      const prf = created.results && created.results.first ? b64(created.results.first) : await prfOf(id, b64(salt));
      const label = (document.querySelector('.passkey-label') || {}).value || 'passkey';
      const data = await post('/api/vault/add-passkey', {credential_id: id, rp_id: location.hostname, salt: b64(salt), prf, label});
      return data.error ? say(button, '\u26a0 ' + data.error) : location.reload();
    } catch (err) {
      say(button, '\u26a0 ' + (err.name === 'NotAllowedError' ? 'cancelled, or not allowed here' : err.message || err));
    }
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


PASSPHRASE_FIELD = """<div class="passphrase-row"><label><span class="pass-title">Passphrase</span>
<input type="text" name="passphrase" class="passphrase" autocomplete="new-password" spellcheck="false"></label>
<div class="passphrase-tools"><button type="button" class="pass-regenerate">Regenerate</button>
<button type="button" class="pass-copy">Copy</button><span class="muted pass-strength"></span></div>
<label class="pass-saved" style="flex-direction:row;align-items:center"><input type="checkbox" name="saved" required>
I saved it somewhere safe (a password manager, or on paper): it cannot be shown again</label></div>"""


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
                  f'{PASSPHRASE_FIELD}'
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
    passkeys = [u for u in status["unlockers"] if u["kind"] == "webauthn"]
    if not status["open"] and passkeys:
        unlock += ('<div class="vault-box"><h3>Unlock with a passkey</h3><p class="muted">The browser asks Windows Hello '
                   '(fingerprint, face or PIN) or your phone. Works at <code>http://localhost:8765</code>.</p>'
                   + "".join(f'<button type="button" class="passkey-unlock" data-unlocker="{esc(u["id"])}" '
                             f'data-credential="{esc(u["credential_id"])}" data-salt="{esc(u["salt"])}">'
                             f'{esc(u["label"])}</button> ' for u in passkeys)
                   + '<div class="vault-error"></div></div>')
    ways = "".join(f'<li>{esc(u["label"])} <span class="muted">({esc(u["kind"])}, added {esc(u["added"][:10])})</span>'
                   + (f' <button type="button" data-remove-unlock="{esc(u["id"])}">Remove</button>'
                      if status["open"] and len(status["unlockers"]) > 1 else "") + '</li>'
                   for u in status["unlockers"])
    add_way = "" if not status["open"] else (
        '<form class="vault-box" data-action="add-unlock"><h3>Add a way to open it</h3>'
        f'<label>Kind<select name="unlock">{"<option value=hello>Windows Hello on this PC</option>" if sys.platform == "win32" else ""}'
        '<option value="passphrase">a passphrase</option></select></label>'
        f'{PASSPHRASE_FIELD}<label>Label<input name="label" placeholder="e.g. laptop fingerprint"></label>'
        '<button>Add</button><div class="vault-error"></div></form>')
    unlock += f'<div class="vault-box"><h3>Ways to open it</h3><ul>{ways}</ul></div>{add_way}'
    if status["open"]:
        unlock += ('<div class="vault-box"><h3>Add a passkey (fingerprint, face or PIN in the browser)</h3>'
                   '<p class="muted">The browser makes a passkey for tg-sync on this device (Windows Hello, or a phone) '
                   'and asks it for a secret that opens the store. Needs a browser with the PRF extension, at '
                   '<code>http://localhost:8765</code>.</p><button type="button" class="passkey-check">Check this '
                   'browser</button> <label style="display:inline">Label <input class="passkey-label" '
                   'placeholder="e.g. laptop fingerprint"></label> <button type="button" class="passkey-add">Add a '
                   'passkey</button><div class="vault-error passkey-out"></div></div>')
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
        if not request.get("saved"):
            raise vault.VaultError("save the key somewhere safe first, and tick the box")
        unlock = str(request.get("unlock") or "passphrase")
        key = request.get("passphrase") or None
        if unlock == "hello":  # Windows Hello first, the saved key as the recovery key
            store.create("hello", recovery=key)
        else:
            store.create("passphrase", key)
    elif action == "unlock":
        prf = request.get("prf")
        store.unlock(request.get("passphrase") or None, prf=base64.b64decode(prf) if prf else None,
                     unlocker=request.get("unlocker") or None)
    elif action == "add-passkey":
        store.add_unlocker("webauthn", label=str(request.get("label") or "passkey"),
                           passkey={k: request.get(k) for k in ("credential_id", "rp_id", "salt", "prf")})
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
