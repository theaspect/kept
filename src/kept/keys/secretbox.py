"""Authenticated encryption of small secrets with the standard library only (it has no AES).

Encrypt-then-MAC: a fresh 16-byte nonce per seal; HKDF-SHA256(key, nonce) gives a keystream as long as the message
and a separate MAC key; HMAC-SHA256 over nonce and ciphertext authenticates both. A nonce is never reused, so the
keystream is never reused. Meant for a few hundred bytes (HKDF output is capped at 8160 bytes).
"""

import base64
import hashlib
import hmac
import secrets

MAX_LEN = 255 * 32


class BoxError(Exception):
    pass


def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """RFC 5869 HKDF with SHA-256."""
    if length > MAX_LEN:
        raise ValueError("HKDF-SHA256 output is limited to 8160 bytes")
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    okm, block, counter = b"", b"", 1
    while len(okm) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        okm += block
        counter += 1
    return okm[:length]


def seal(key: bytes, plaintext: bytes) -> dict[str, str]:
    if len(plaintext) > MAX_LEN:
        raise BoxError("secret too long")
    nonce = secrets.token_bytes(16)
    stream = hkdf_sha256(key, nonce, b"secretbox stream", len(plaintext))
    ciphertext = bytes(p ^ s for p, s in zip(plaintext, stream, strict=True))
    tag = hmac.new(hkdf_sha256(key, nonce, b"secretbox mac"), nonce + ciphertext, hashlib.sha256).digest()

    def b64(b: bytes) -> str:
        return base64.b64encode(b).decode()

    return {"nonce": b64(nonce), "ciphertext": b64(ciphertext), "tag": b64(tag)}


def open_box(key: bytes, box: dict[str, str]) -> bytes:
    nonce, ciphertext, tag = (base64.b64decode(box[k]) for k in ("nonce", "ciphertext", "tag"))
    expected = hmac.new(hkdf_sha256(key, nonce, b"secretbox mac"), nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise BoxError("wrong key or tampered data")
    stream = hkdf_sha256(key, nonce, b"secretbox stream", len(ciphertext))
    return bytes(c ^ s for c, s in zip(ciphertext, stream, strict=True))
