#!/usr/bin/env python3
"""NAXIS license keygen -- run this on YOUR OWN machine. Never share naxis_private.pem with anyone, never
commit it to GitHub, never put it on a server. Whoever holds it can issue unlimited valid license keys.

First time only:
    python3 tools/keygen.py --init

For every customer, after they send you the device ID shown in their app's Settings page:
    python3 tools/keygen.py NAXIS-XXXX-XXXX-XXXX-XXXX
    (prints a long key -- send that back to them to paste into Settings)
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

PRIV_PATH = os.path.join(HERE, "naxis_private.pem")
PUB_JSON = os.path.join(ROOT, "app", "license_pubkey.json")


def cmd_init():
    if os.path.exists(PRIV_PATH):
        print(f"A private key already exists at {PRIV_PATH}.")
        print("Delete it first if you really want a new one -- doing so invalidates every key you already issued.")
        return 1
    print("Generating a new 2048-bit RSA keypair with openssl (one-time, runs locally, nothing is sent anywhere)...")
    subprocess.run(["openssl", "genrsa", "-out", PRIV_PATH, "2048"], check=True, capture_output=True)
    pub_tmp = PRIV_PATH + ".pub"
    subprocess.run(["openssl", "rsa", "-in", PRIV_PATH, "-out", PRIV_PATH, "-traditional"], check=True, capture_output=True)
    subprocess.run(["openssl", "rsa", "-in", PRIV_PATH, "-pubout", "-out", pub_tmp], check=True, capture_output=True)
    from app import license as lic
    import json
    with open(pub_tmp) as f:
        n, e = lic.parse_public_key(f.read())
    os.remove(pub_tmp)
    with open(PUB_JSON, "w") as f:
        json.dump({"n": format(n, "x"), "e": e}, f, indent=2)
    try:
        os.chmod(PRIV_PATH, 0o600)
    except OSError:
        pass
    print(f"\nPrivate key saved to: {PRIV_PATH}  (back this up somewhere safe and OFFLINE -- if you lose it, you")
    print("can never issue a key for this build of NAXIS again; if someone else gets a copy, they can issue keys too.)")
    print(f"Public key written to: {PUB_JSON}  (this one is meant to ship with the app -- commit it.)")
    return 0


def cmd_issue(device_id):
    if not os.path.exists(PRIV_PATH):
        print(f"No private key yet at {PRIV_PATH}. Run:  python3 tools/keygen.py --init")
        return 1
    from app import license as lic
    with open(PRIV_PATH) as f:
        n, d = lic.parse_private_key(f.read())
    n2, _ = lic._pubkey()
    if n != n2:
        print("Warning: this private key does not match app/license_pubkey.json. Keys issued with it will not verify.")
    sig = lic.sign(device_id.strip().encode(), n, d)
    key = lic._encode_key(sig)
    print(f"\nDevice ID: {device_id}")
    print(f"License key:\n{key}\n")
    print("Send this key to the customer. It will only unlock the device ID above.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    arg = sys.argv[1]
    sys.exit(cmd_init() if arg == "--init" else cmd_issue(arg))
