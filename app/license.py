"""Offline licensing: no server, no internet call, works even with no connection at all.

How it works:
1. NAXIS computes a short device ID from something fixed to THIS machine. The same device always gets the same ID.
2. Everyone gets a 24-hour free trial automatically, no key needed, starting the first time NAXIS runs.
3. To unlock Pro for good, the developer runs tools/keygen.py with the device ID and their PRIVATE key
   (kept only on their own machine, never shipped) and sends back a long key.
4. NAXIS checks that key with the matching PUBLIC key (safe to ship: it can check a signature but can never make one).
   A key signed for one device ID will never verify on a different device ID.

This stops casual copying (a key only works on the device it was made for) but, like any fully offline scheme,
cannot stop a determined attacker from patching the check out of the source, and cannot be remotely revoked.
That trade-off is the price of needing zero server and zero ongoing cost.
"""
import base64
import hashlib
import json
import os
import platform
import time

from . import db

TRIAL_HOURS = 24
PUBKEY_FILE = os.path.join(os.path.dirname(__file__), "license_pubkey.json")

_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")


# ---------------------------------------------------------------- tiny DER reader (no external libraries)
def _tlv(data, i):
    tag = data[i]
    i += 1
    ln = data[i]
    i += 1
    if ln & 0x80:
        num = ln & 0x7F
        ln = int.from_bytes(data[i:i + num], "big")
        i += num
    return tag, data[i:i + ln], i + ln


def _pem_body(pem_text):
    lines = [l.strip() for l in pem_text.strip().splitlines() if l.strip() and "-----" not in l]
    return base64.b64decode("".join(lines))


def parse_public_key(pem_text):
    """Reads an openssl 'BEGIN PUBLIC KEY' (SubjectPublicKeyInfo) file and returns (n, e)."""
    der = _pem_body(pem_text)
    _, outer, _ = _tlv(der, 0)
    _, _alg, i = _tlv(outer, 0)         # AlgorithmIdentifier: not needed, we know it's RSA
    _, bitstr, _ = _tlv(outer, i)
    inner = bitstr[1:]                  # drop the BIT STRING's "unused bits" byte
    _, keyseq, _ = _tlv(inner, 0)
    _, n_b, j = _tlv(keyseq, 0)
    _, e_b, _ = _tlv(keyseq, j)
    return int.from_bytes(n_b, "big"), int.from_bytes(e_b, "big")


def parse_private_key(pem_text):
    """Reads an openssl 'BEGIN RSA PRIVATE KEY' (traditional PKCS1) file and returns (n, d). Developer-side only."""
    der = _pem_body(pem_text)
    _, outer, _ = _tlv(der, 0)
    _, _ver, i = _tlv(outer, 0)
    _, n_b, i = _tlv(outer, i)
    _, e_b, i = _tlv(outer, i)
    _, d_b, _ = _tlv(outer, i)
    return int.from_bytes(n_b, "big"), int.from_bytes(d_b, "big")


# ---------------------------------------------------------------- PKCS#1 v1.5 sign / verify (SHA-256)
def _emsa(msg_hash, k):
    pad = k - 3 - len(_SHA256_DIGESTINFO) - len(msg_hash)
    if pad < 8:
        raise ValueError("RSA key too small for this hash")
    return b"\x00\x01" + b"\xff" * pad + b"\x00" + _SHA256_DIGESTINFO + msg_hash


def sign(message, n, d):
    """Developer-side only (needs the private exponent d, which end users never have)."""
    k = (n.bit_length() + 7) // 8
    em = _emsa(hashlib.sha256(message).digest(), k)
    s = pow(int.from_bytes(em, "big"), d, n)
    return s.to_bytes(k, "big")


def verify(message, signature, n, e):
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    try:
        expected = _emsa(hashlib.sha256(message).digest(), k)
    except ValueError:
        return False
    m = pow(int.from_bytes(signature, "big"), e, n)
    return m.to_bytes(k, "big") == expected


# ---------------------------------------------------------------- key text <-> bytes
def _encode_key(sig_bytes):
    b32 = base64.b32encode(sig_bytes).decode().rstrip("=")
    return "-".join(b32[i:i + 5] for i in range(0, len(b32), 5))


def _decode_key(text):
    raw = "".join(text.split()).replace("-", "").upper()
    pad = (-len(raw)) % 8
    return base64.b32decode(raw + "=" * pad)


# ---------------------------------------------------------------- device id
def _raw_machine_id():
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path) as f:
                v = f.read().strip()
                if v:
                    return v
        except OSError:
            pass
    if platform.system() == "Windows":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography")
            v, _ = winreg.QueryValueEx(k, "MachineGuid")
            if v:
                return v
        except Exception:
            pass
    import uuid
    return str(uuid.getnode())   # MAC-based fallback: works on Linux, Android/Termux, anywhere else


def device_id():
    h = hashlib.sha256((_raw_machine_id() + "|naxis-v1").encode()).hexdigest().upper()
    return "NAXIS-" + "-".join(h[i:i + 4] for i in range(0, 16, 4))


# ---------------------------------------------------------------- public key (safe to ship)
def _pubkey():
    with open(PUBKEY_FILE) as f:
        d = json.load(f)
    return int(d["n"], 16), int(d["e"])


def verify_key_text(did, key_text):
    try:
        sig = _decode_key(key_text)
    except Exception:
        return False
    n, e = _pubkey()
    return verify(did.encode(), sig, n, e)


# ---------------------------------------------------------------- app-facing status
def status(conn, now=None):
    now = int(now or time.time())
    did = device_id()
    start = db.get_setting(conn, "license_trial_start", None)
    if start is None:
        start = now
        db.set_setting(conn, "license_trial_start", start)
    else:
        start = int(start)
    key = (db.get_setting(conn, "license_key", "") or "").strip()
    licensed = bool(key) and verify_key_text(did, key)
    trial_left = max(0, TRIAL_HOURS * 3600 - (now - start))
    return {"device_id": did, "licensed": licensed, "trial_seconds_left": 0 if licensed else trial_left,
            "trial_hours": TRIAL_HOURS, "pro": licensed or trial_left > 0}


def activate(conn, key_text):
    did = device_id()
    key_text = (key_text or "").strip()
    if not verify_key_text(did, key_text):
        raise ValueError("That key does not match this device. Check you copied the whole key, and that it "
                          "was generated for this exact device ID (shown above).")
    db.set_setting(conn, "license_key", key_text)
    return status(conn)


def deactivate(conn):
    db.set_setting(conn, "license_key", "")
    return status(conn)
