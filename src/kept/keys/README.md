# Secret store

The secret store keeps everything kept must not leave lying around: your Telegram API keys, the key that encrypts
Telegram's login database, a proxy's password, and any other password or key you give it. Values are sealed in one
file and open only with you present: by Windows Hello, a passkey, or a passphrase.

[Back to the main README](../../../README.md)

## Creating it

The setup guide's *A lock for your Telegram login* step creates it, as does the 🔐 Secrets page (`/secrets`) or
`kept secrets create`. You choose how it opens:

- **Windows Hello** (fingerprint, face or PIN) on this PC, together with a **recovery key**: a passphrase you save
  somewhere safe, on paper say. If Windows Hello is reset, or you move to a new computer, the recovery key is the only
  way back in, so kept will not create a Hello-only store.
- **A passphrase**, on any system.

Passphrases and recovery keys are typed hidden, twice, and never shown again.

## Ways in

A store can have several ways to open it. Add or remove them on the Secrets page, or with `kept secrets add-unlock` and
`kept secrets remove-unlock`:

- Windows Hello on this PC;
- a passphrase;
- a **passkey** in your browser (fingerprint, face or PIN, through the browser's passkey support). Passkeys are added
  and used on the Secrets page only, since they live in the browser. *Check this browser* says whether it can.

The last way in cannot be removed.

## While kept runs

When kept runs (`kept.exe` or `kept serve`), a small helper process holds the open store, so one unlock serves the
viewer, scheduled jobs, the background run and commands typed in other terminals. It hands out one named secret at a
time, logs who asked, and never hands out the store's key. It stops when kept stops.

The store **locks itself after 24 hours** without use (Settings > *Secret store*: *Locks itself after*; 0 hours: only when kept stops or you lock it). Lock it at once from the tray icon, the Secrets page, or with
`kept secrets lock`. The background run uses Telegram only while the store is already open: it never asks you to
unlock it.

## What it holds

The Secrets page lists each secret's name, kind and account, never its value. A value is sent once to the viewer on
this PC, sealed at once, and never sent back. kept itself puts there:

- the Telegram API keys (`kept telegram keys` replaces them);
- the random key that encrypts TDLib's database, which holds your Telegram login;
- a proxy's password or MTProto secret (`kept telegram proxy-secret`).

## How it is kept

- The file is the data folder's `backup\secrets\vault.json`. Each value is sealed (encrypted and authenticated) under
  one random master key.
- The master key is never written down as it is: only wrapped, once per way in. Windows Hello wraps it with a
  signature from a key held in the PC's TPM, a passphrase through scrypt, and a passkey through the secret the
  authenticator computes for it.
- The open key lives only in the helper's memory, kept out of the page file where Windows allows, and wiped on lock.
  No value is written to a file, a log or a page.
- It uses Python's standard library and Windows' own Windows Hello API, with no third-party cryptography.

**Losing every way in** loses the secrets, and with them the Telegram login on this PC, but not the archive: the
archive does not depend on the store.

## Commands

| Command | What it does |
| --- | --- |
| `kept secrets status` | open or locked, its ways in, the secrets' names (never their values) |
| `kept secrets create [--hello]` | create it: a passphrase, or Windows Hello with a recovery key |
| `kept secrets unlock [--passphrase]` | open it for every command while kept runs |
| `kept secrets lock` | lock it now |
| `kept secrets add-unlock --passphrase\|--hello [--label TEXT]` | one more way to open it (passkeys: on the Secrets page) |
| `kept secrets remove-unlock ID` | remove a way in, by the id `status` shows |

## What it sends outside this PC

Nothing. Windows Hello and passkeys run on this PC and in your browser, and the helper listens on this PC only.
