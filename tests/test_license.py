import time

from app import license as lic
from tests.helpers import Base


class LicenseTests(Base):
    def test_device_id_is_stable_and_well_formed(self):
        a, b = lic.device_id(), lic.device_id()
        self.assertEqual(a, b)
        self.assertTrue(a.startswith("NAXIS-"))
        self.assertEqual(len(a.split("-")), 5)

    def test_sign_and_verify_round_trip_with_a_fresh_keypair(self):
        n, e, d = _fresh_keypair()
        msg = b"NAXIS-TEST-0000-0000"
        sig = lic.sign(msg, n, d)
        self.assertTrue(lic.verify(msg, sig, n, e))
        self.assertFalse(lic.verify(b"NAXIS-OTHER-1111-1111", sig, n, e))                 # wrong device
        bad = bytearray(sig); bad[0] ^= 0xFF
        self.assertFalse(lic.verify(msg, bytes(bad), n, e))                               # tampered signature

    def test_key_text_encode_decode_round_trip(self):
        raw = bytes(range(256)) * 2
        text = lic._encode_key(raw)
        self.assertEqual(lic._decode_key(text), raw)
        self.assertIn("-", text)

    def test_status_gives_a_24h_trial_then_requires_a_key(self):
        s = lic.status(self.conn, now=1_000_000)
        self.assertFalse(s["licensed"])
        self.assertTrue(s["pro"])
        self.assertAlmostEqual(s["trial_seconds_left"], 24 * 3600, delta=2)
        s2 = lic.status(self.conn, now=1_000_000 + 25 * 3600)                             # a day later, trial over
        self.assertFalse(s2["pro"])
        self.assertEqual(s2["trial_seconds_left"], 0)

    def test_activate_with_a_real_key_unlocks_pro_and_wrong_key_is_rejected(self):
        n, e, d = _fresh_keypair()
        self._swap_pubkey(n, e)
        did = lic.device_id()
        key = lic._encode_key(lic.sign(did.encode(), n, d))
        with self.assertRaises(ValueError):
            lic.activate(self.conn, "not-a-real-key")
        r = lic.activate(self.conn, key)
        self.assertTrue(r["licensed"] and r["pro"])
        lic.deactivate(self.conn)
        self.assertFalse(lic.status(self.conn)["licensed"])

    def _swap_pubkey(self, n, e):
        orig = lic._pubkey
        lic._pubkey = lambda: (n, e)
        self.addCleanup(lambda: setattr(lic, "_pubkey", orig))


def _fresh_keypair(bits=512):
    """A small throwaway RSA keypair, fast enough for tests (never used for anything real)."""
    import random

    def is_prime(n, k=12):
        if n < 2:
            return False
        for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
            if n % p == 0:
                return n == p
        d, r = n - 1, 0
        while d % 2 == 0:
            d //= 2; r += 1
        for _ in range(k):
            a = random.randrange(2, n - 1)
            x = pow(a, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = x * x % n
                if x == n - 1:
                    break
            else:
                return False
        return True

    def gen_prime(bits):
        while True:
            c = random.getrandbits(bits) | (1 << (bits - 1)) | 1
            if is_prime(c):
                return c

    p, q = gen_prime(bits // 2), gen_prime(bits // 2)
    while p == q:
        q = gen_prime(bits // 2)
    n, phi = p * q, (p - 1) * (q - 1)
    e = 65537
    d = pow(e, -1, phi)
    return n, e, d
