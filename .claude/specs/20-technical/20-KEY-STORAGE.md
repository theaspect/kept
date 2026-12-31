# Key storage

**Status:** Telegram's secrets (the API keys, TDLib's database key, the proxy secret) live in **the secret store**
(D063, below), opened by Windows Hello, a passkey or a passphrase. **The first design below (a Credential Manager
record and keys derived from a Hello signature) is history:** its data was moved into the store and the code removed
on 2026-12-15 ("the app isn't published yet, clean up all transitional code"). Still in force from it: the Hello key
credential `telegram-sync.vault.v1` and its signing context, which the store's Hello unlock uses (D022: renaming them
would lock that unlock out).

## Warning: the login folder

**`crucial/telegram/` in the data folder is the Telegram account.** With a copy of it and the secret store (and any
way into the store: Windows Hello on that PC, a passkey, the passphrase or the recovery key), anyone is signed in as
the user, with no login code, until the session is ended in Telegram > Settings > Devices. It is never copied,
uploaded, printed or committed; it exists once (Q80, Q85): `kept backup` copies `crucial/` without it. A copy of
`crucial/` made by hand therefore holds the account: keep it as private as the PC itself, and end the session in Telegram if a copy is ever lost. Details:
[10-ARCHITECTURE, the login folder](10-ARCHITECTURE.md#the-login-folder-tdlibs-database).

## What is protected, and what is not

The stored names below keep the project's first name, telegram-sync: the Hello key name and the signing context
are inputs to the key derivation, so renaming them would make a new key and lose the vault (D022).

| Data | Where | Protection |
| --- | --- | --- |
| Telegram auth key, TDLib's message and chat databases | `backup\telegram\` | Encrypted by TDLib with `database_encryption_key`: a random key in the secret store |
| TDLib's downloaded files | `files_directory` | None (TDLib does not encrypt them, *unverified*); same level as the archive |
| The archive (SQLite, versions, media) | `backup\` | **None by design** (Q6): not sensitive enough to justify it. Never uploaded |
| `api_id`, `api_hash` | the secret store (`telegram/main/api`) | Sealed (secretbox) under the store's master key; entered in a window or the terminal at the first login |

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
`ctypes` (`src/kept/keys/hello_key.py`).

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
sealed in numbered chunks bound to its name; the store forgets the key after `[secrets] forget_after_hours` unused (24; 0: never, D146); a tool that needs a
file gets a temporary one, removed after use. Telegram's API keys and the proxy secret stay in the login vault for
now; they move in when accounts become several.

**On this PC (2026-12-15):** the login vault was moved in ("Move them in"), a session opened from the store
(`kept whoami`), and then the old Credential Manager record `telegram-sync/vault/v1` was deleted at the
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

## The key agent (D072, Q73, Q76)

**Built (2026-12-15):** `agent.py`. `tg-sync serve` starts `tg-sync agent --parent <serve's pid>`; the agent holds
the open store and answers one JSON line per connection on 127.0.0.1, to a caller that shows its token. Address and
token are in `agent.json`, mode 600, in the data folder whose store it holds (`rebuildable/run/`; in the user's
profile until D160, where a viewer of another data folder took the installed one's file), never in the program folder. It checks every 2 s that serve still runs,
ignores Ctrl+C (serve's own Ctrl+C ends serve, and the agent follows), and on the way out wipes the key and removes
the file. It never runs on its own (the user: "agent should be subprocess of serve, I don't want it run constantly").

- **Who uses it:** the viewer's store is the agent (unlock on the Secrets page: Windows Hello, a passkey, the
  passphrase). A command (`sync`, a scheduled job) uses it while its store is open, with no prompt; when it is locked
  or serve is not running, the command opens its own store as before (Windows Hello or the passphrase in the
  terminal).
- **What it hands out:** named secrets (`get`), each logged with who asked; never the master key. Every other
  operation of the store (create, unlock, lock, put, remove, add or remove an unlock, move the login vault in) runs
  inside the agent.
- **If it does not start,** serve says so and keeps the store in its own process, as before.

### Why Python and not C (the analysis behind Q76, 2026-12-15)

Both give the main gain equally: the master key leaves the viewer (a large process that parses web requests) for a
small process that does one thing, lives only while serve runs, and answers only with the token.

| | C | Python (chosen) |
| --- | --- | --- |
| The key in memory | One locked buffer, wiped, no stray copies | One locked buffer, wiped; `hmac` and `hashlib` still make short-lived copies, which may reach the page file or a crash dump until reused |
| Request parsing (the main risk) | A hand-written JSON parser on a socket: one overflow corrupts the process that holds the key | Memory-safe: that class of bug does not exist |
| Crypto | C has none; Windows CNG has SHA-256 and HMAC but no scrypt; Linux needs libcrypto (a dependency) or hand-written crypto | The standard library, already written and tested |
| The store's format | A second copy, kept identical byte for byte, with cross-checking tests | One copy: the agent runs `vault.py` |
| Building | MSVC; gcc in the Docker image; one build per CPU (a NAS may be ARM) | None |
| New features (cookies, new unlocks) | Written twice | Written once |
| Footprint | About 1-2 MB, starts at once | About 20-30 MB, about 0.2 s to start |

Neither protects the secrets in use (Telegram's keys and yt-dlp's cookies reach Python processes either way), nor
stops a program of the same user from reading the agent's memory on Windows. On Linux both can forbid it with
`prctl(PR_SET_DUMPABLE, 0)`, which the agent does. Chosen: Python, with the key's buffer locked (`VirtualLock`,
`mlock`) and wiped on lock: the cheap half of C's gain without its parser and crypto risk. Rust would avoid the
parser risk too, but is a new toolchain (a dependency to approve).

## Options for later

- **ssh-agent as one more unlock (Q75, postponed 2026-12-15).** The store's own salt signed by a key held in the
  user's ssh-agent; the signature, hashed, wraps the master key, the same way the Windows Hello unlock does. It needs
  a key whose signatures are deterministic: Ed25519 or RSA (PKCS#1 v1.5), not ECDSA, and not the `sk-` hardware keys
  (their signatures carry a counter). The agent is reached with the standard library: `SSH_AUTH_SOCK` (a Unix socket)
  on Linux and macOS, the `\\.\pipe\openssh-ssh-agent` pipe of Windows' OpenSSH. It would suit a headless Linux hub
  where the user already unlocks an ssh key at login. Not built: the user, "postpone ssh agent, just note as option".
