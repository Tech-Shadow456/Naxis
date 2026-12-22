"""Encrypts small secrets (like the Telegram bot token) at rest, keyed to THIS machine, pure stdlib.

Not a replacement for a real server-side secrets vault -- it protects against the ordinary, realistic risks
for a local app: someone grepping the database file, a backup copied to cloud storage, a screen-share of the
raw .db file. It does not protect against someone with a shell on this same machine who can also run NAXIS's
own code (they could just ask the running app to decrypt it, the same as any local secret).
"""
import base64
import hashlib

from . import license

PREFIX = "ENC1:"


def _keystream(key, length):
    out, counter = b"", 0
    while len(out) < length:
        out += hashlib.sha256(key + counter.to_bytes(4, "big")).digest()
        counter += 1
    return out[:length]


def _key():
    return hashlib.sha256((license.device_id() + "|naxis-secrets-v1").encode()).digest()


def encrypt(plain):
    if not plain:
        return ""
    raw = plain.encode()
    ks = _keystream(_key(), len(raw))
    enc = bytes(a ^ b for a, b in zip(raw, ks))
    return PREFIX + base64.b64encode(enc).decode()


def decrypt(stored):
    """Transparently handles values saved before this existed: anything without the ENC1: marker is
    treated as legacy plain text and returned as-is, so nothing that was already configured breaks."""
    if not stored:
        return ""
    if not stored.startswith(PREFIX):
        return stored                                     # legacy plain-text value, untouched
    try:
        enc = base64.b64decode(stored[len(PREFIX):])
        ks = _keystream(_key(), len(enc))
        return bytes(a ^ b for a, b in zip(enc, ks)).decode()
    except Exception:
        return ""                                          # cannot decrypt (e.g. moved to a different machine)
