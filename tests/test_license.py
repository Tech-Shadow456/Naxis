import os
import tempfile
import time
from unittest.mock import patch

from app import license as lic
from tests.helpers import Base


class LicenseTests(Base):
    def setUp(self):
        super().setUp()
        # Isolate the "outside the project folder" state file per test -- it must never read or write the
        # real machine's actual ~/.naxis_license/state.json while running tests.
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.remove(path)   # _read_external() treats a missing file as "nothing saved yet", which is what a fresh test wants
        self._ext_patch = patch("app.license._EXTERNAL_PATH", path)
        self._ext_patch.start()
        self.addCleanup(self._ext_patch.stop)
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))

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
        self.assertEqual(s["trial_seconds_left"], lic.TRIAL_HOURS * 3600)                   # nothing used yet

    def test_the_trial_only_spends_time_the_app_was_actually_open_not_calendar_time(self):
        # Leaving it installed for days between sessions, with no heartbeat, must never burn the trial --
        # this is exactly the bug a real person hit: it looked like it locked after "12 hours open" when
        # really days of untouched calendar time had passed since the very first run.
        lic.heartbeat(self.conn, now=1_000_000)
        s = lic.status(self.conn, now=1_000_000 + 30 * 86400)                             # 30 idle days pass, no heartbeats
        self.assertTrue(s["pro"])
        self.assertEqual(s["trial_seconds_left"], lic.TRIAL_HOURS * 3600)

    def test_heartbeats_while_open_do_spend_the_trial_and_it_eventually_locks(self):
        t = 1_000_000
        for _ in range(lic.TRIAL_HOURS * 60 + 5):                                          # a heartbeat every minute, well past the trial
            t += 60
            s = lic.heartbeat(self.conn, now=t)
        self.assertFalse(s["pro"])
        self.assertEqual(s["trial_seconds_left"], 0)

    def test_a_long_gap_between_heartbeats_is_capped_not_charged_in_full(self):
        lic.heartbeat(self.conn, now=1_000_000)
        s = lic.heartbeat(self.conn, now=1_000_000 + 10 * 86400)                          # the app sat open, untouched, for 10 days
        self.assertEqual(s["trial_seconds_used"], lic.HEARTBEAT_MAX_GAP)                  # not 10 days' worth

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

    def _exhaust_trial(self, conn, start=1_000_000):
        t = start
        for _ in range(lic.TRIAL_HOURS * 60 + 5):           # a heartbeat every minute, well past the trial
            t += 60
            s = lic.heartbeat(conn, now=t)
        return t, s

    def test_uninstalling_and_reinstalling_on_the_same_phone_does_not_reset_the_trial(self):
        from app import db
        t, s = self._exhaust_trial(self.conn)
        self.assertFalse(s["pro"])
        # "Uninstall and reinstall": the app's own database is gone, a brand new empty one takes its place.
        # The device ID stays the same (it comes from the phone itself, not from anything NAXIS stored).
        fresh = db.init_db(tempfile.mktemp(suffix=".db"))
        s2 = lic.status(fresh, now=t)
        self.assertFalse(s2["pro"])                                                      # still locked, not a fresh 12 hours
        self.assertEqual(s2["trial_seconds_left"], 0)

    def test_one_key_activates_the_phone_for_good_even_through_a_reinstall(self):
        from app import db
        n, e, d = _fresh_keypair()
        self._swap_pubkey(n, e)
        did = lic.device_id()
        key = lic._encode_key(lic.sign(did.encode(), n, d))
        lic.activate(self.conn, key)
        # Same "reinstall" simulation: a brand new, empty database.
        fresh = db.init_db(tempfile.mktemp(suffix=".db"))
        s = lic.status(fresh)
        self.assertTrue(s["licensed"] and s["pro"])                                       # no need to re-enter the key

    def test_deleting_only_the_external_copy_cannot_reset_the_trial_either(self):
        t, _ = self._exhaust_trial(self.conn)
        os.remove(lic._EXTERNAL_PATH)                                                    # only the outside-the-folder copy is gone
        s = lic.status(self.conn, now=t)
        self.assertFalse(s["pro"])                                                       # the database copy alone still remembers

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
