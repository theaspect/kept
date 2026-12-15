# Key storage

**Status: decided (D007, D008; Q5 to Q7).** The Hello binding works (self-test passed 2026-12-14); not yet wired to
TDLib.

## What is protected, and what is not

The stored names below keep the project's first name, telegram-sync: the Hello key name and the signing context
are inputs to the key derivation, so renaming them would make a new key and lose the vault (D022).

| Data | Where | Protection |
| --- | --- | --- |
| Telegram auth key, TDLib's message and chat databases | `tdlib-data/` | Encrypted by TDLib with `database_encryption_key`; that key is wrapped by **Windows Hello** |
| TDLib's downloaded files | `files_directory` | None (TDLib does not encrypt them, *unverified*); same level as the archive |
| The archive (SQLite, versions, media) | `output/` | **None by design** (Q6): not sensitive enough to justify it. Git-ignored; never uploaded |
| `api_id`, `api_hash` | Credential Manager record `telegram-sync/vault/v1` | Sealed under the Hello-derived vault key (D011); entered in a window, never in a file |

**Why only the key:** a stolen auth key gives full access to the account, without a login code, until the session
is ended in Telegram's settings. The archive is a copy of conversations the user does not consider that secret.
td_api.tl on `setDatabaseEncryptionKey`: "Usually, the encryption key is never changed and is stored in some OS
keychain".

## Design

1. **Windows Hello key credential** `telegram-sync.vault.v1`, created at first login. It lives in the TPM (this
   machine: TPM 2.0, STMicroelectronics), cannot be exported, and can sign but not encrypt.
2. **Keys are derived, not stored** (D008): sign `"telegram-sync/vault/v1/" + salt` (the fingerprint prompt), then
   HKDF-SHA256 over the signature gives the 32-byte TDLib database key, a 16-byte check value and the vault key.
   This needs the signature to be deterministic (RSA PKCS#1 v1.5 is; `selftest` confirmed it). The check value tells
   "the Hello key changed" apart from "TDLib's database is corrupt".
3. **The vault** (D011): one Windows Credential Manager record, `telegram-sync/vault/v1`, holding the salt, the
   check value and the API keys sealed with the vault key (`secretbox.py`). Credential Manager adds DPAPI on top.
   The API keys are entered in a tkinter window (`setup_ui.py`) at first login or with the `keys` command.
3. **Every start asks for the fingerprint.** No unattended start.
4. **No recovery code.** If the Hello key is lost (new PC, Windows reinstall, Hello reset, cleared TPM), unlocking
   fails and the tool says so. `login --reset` (after typing "reset") deletes `tdlib-data/` and the vault record;
   the user enters the API keys again and logs in with a code from Telegram. The archive is untouched, and the sync
   resumes from it. Nothing is deleted without that explicit command.
5. **Without Windows Hello** (not set up, or a remote session): refuse by default; DPAPI (`CryptProtectData`, user
   scope) only with an explicit opt-in flag.

## The Windows Hello route (D008)

**A C++/WinRT DLL**, `native/hello_key/hello_key.cpp` → `build/bin/hello_key.dll` (`scripts/build-hello-key.cmd`),
over the documented WinRT `KeyCredentialManager`, with headers and `WindowsApp.lib` from the Windows SDK. Three C
exports (`hk_is_supported`, `hk_sign`, `hk_delete`) each run on their own MTA thread; Python calls them through
`ctypes` (`src/tg_sync/hello_key.py`).

Rejected: `ncrypt.dll` with the Passport key storage provider from `ctypes` (whether a console app gets the prompt
was unverified); WinRT COM vtables by hand from `ctypes` (fragile); the `winrt`/`winsdk` Python packages (a new
dependency, where the SDK already has what is needed).

**Status (2026-12-14): works.** `check`: available. `selftest`: two fingerprint prompts, two identical 256-byte
signatures (RSA-2048), `deterministic: True`.
- **Bug found and fixed:** the second call in one process crashed with an access violation. C++/WinRT caches
  activation factories process-wide, and uninitializing the last MTA thread let COM tear the MTA down under them.
  `keep_mta_alive()` calls `CoIncrementMTAUsage` once and never releases it.
- `HK_TRACE=1` prints each native step to stderr; `faulthandler` in the CLI turns a native crash into a traceback.

## What the Hello wrap buys over DPAPI alone

| Threat | DPAPI alone | Windows Hello wrap |
| --- | --- | --- |
| `tdlib-data/` or a backup copied off the machine | Protected, but crackable offline if the Windows password is weak | Protected by the TPM, with anti-hammering |
| Another program running as the user, tool stopped | **Decrypts silently** | Needs the fingerprint: a visible prompt |
| Another program running as the user, tool running | Can read process memory | Same |

## One secret store for every account, on Windows and Linux (D063, Q67)

**Built (2026-12-15):** `vault.py` and the "Accounts and secrets" page (🔐 in the header). The store is
`secrets/vault.json` (git-ignored): names, kinds, accounts and sealed values. It unlocks with Windows Hello (signing
the store's own salt) or a passphrase (scrypt, n = 2^15); a check value tells a wrong key from damage; a long value is
sealed in numbered chunks bound to its name; the viewer forgets the key after 15 idle minutes; a tool that needs a
file gets a temporary one, removed after use. Telegram's API keys and the proxy secret stay in the login vault for
now; they move in when accounts become several.

**On this PC (2026-12-15):** the login vault was moved in ("Move them in"), a session opened from the store
(`python -m tg_sync whoami`), and then the old Credential Manager record `telegram-sync/vault/v1` was deleted at the
user's request. The Windows Hello key stays: the store's Hello unlock signs with it. The store opens with Windows
Hello or the recovery key.

**Next (the user, 2026-12-15): unlock from the browser with WebAuthn.** "I thought it's a PIN-lock API that modern
browsers support: it could be PIN, face or fingertip scanner, and it doesn't need server support." It is WebAuthn
(passkeys): the browser asks the platform authenticator (Windows Hello: PIN, face or fingerprint; a phone's own lock)
from any device, the NAS hub included. Its **PRF extension** returns a secret the authenticator computes from a salt
we choose; that secret wraps the store's key, so no signature needs checking on our side (the standard library has
no ECDSA) and the server stores only the credential id and the salt. Plan: the store gets a random master key,
wrapped once per unlocker (passphrase, this PC's Hello, each WebAuthn device), so one store opens several ways; a
test page first checks that the browser and the authenticator support PRF (recent Chrome or Edge on Windows 11,
Safari, Firefox 135+: *unverified* on this PC). Pages over plain HTTP qualify only on 127.0.0.1 (a secure context);
the hub needs HTTPS.

The user (2026-12-15): Q67 "should be generic enough to work on Linux and Windows, and manageable through the web
page"; "note that we could have many accounts"; "we will add yt-dlp with Google auth, so it should be stored securely
too". What changes:

- **Secrets are named, per account and module:** `telegram/<account>/api`, `telegram/<account>/database_key`,
  `proxy/<name>`, `google/<account>/cookies` (yt-dlp), `mail/<account>/password`, `openrouter/api_key`,
  `worker/<name>/token`. Any number of accounts of each kind (two Telegram accounts, a work and a home mailbox); each
  Telegram account has its own TDLib database folder and key.
- **Sealed the same way everywhere:** each secret sealed with `secretbox` (standard library, portable) under one
  **master key**. Only how the master key is unwrapped differs, by a platform **unlocker**: Windows Hello (as today,
  the TPM), a **passphrase** (`hashlib.scrypt`, on both platforms, typed in the web page or the terminal), or a key file
  / Docker secret (opt-in, for unattended starts). The sealed secrets live in Windows Credential Manager on Windows
  and in a vault file beside the archive on Linux. Today's record (`telegram-sync/vault/v1`) is migrated into it.
- **Managed in the web page** ("Accounts and secrets"): every account of every kind, with what is stored (never the
  values), its module's test, and add, replace, rename, remove; unlock (the fingerprint on Windows, the passphrase
  elsewhere) and lock now. A value is posted once to the local server with the write token, sealed at once, and never
  shown again, logged or written in plain text.
- **yt-dlp's Google sign-in:** its cookies are a secret; for each yt-dlp run they are written to a temporary file
  readable only by the user and deleted after the run. yt-dlp itself is a dependency: trust analysis when it is added.
- The archive stays unencrypted (D007): on a NAS, the volume's own encryption is the place for it.
