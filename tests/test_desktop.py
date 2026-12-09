"""The PC launcher: finds a free port, reuses a running NAXIS, keeps data in a sensible folder, and the self-test passes."""
import os
import socket
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import naxis_desktop as nd  # noqa: E402


class FakeNaxis(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"<html><title>NAXIS</title></html>")

    def log_message(self, *a):
        pass


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ.pop("NAXIS_PORT", None); os.environ.pop("NAXIS_HOME", None)

    def tearDown(self):
        os.environ.clear(); os.environ.update(self._env)

    def test_free_port_check(self):
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
        self.assertFalse(nd.is_free(port)); s.close(); self.assertTrue(nd.is_free(port))

    def test_detects_running_naxis_but_not_other_programs(self):
        srv = HTTPServer(("127.0.0.1", 0), FakeNaxis); port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertTrue(nd.is_naxis(port))
            os.environ["NAXIS_PORT"] = str(port)
            self.assertEqual(nd.choose_port(), (port, True))                  # reuse it, never start a second copy
        finally:
            srv.shutdown()
        s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(1)
        try:
            self.assertFalse(nd.is_naxis(s.getsockname()[1]))                 # something else is on that port
        finally:
            s.close()

    def test_choose_port_skips_busy_ports(self):
        socks = []
        try:
            for p in (nd.FIRST_PORT, nd.FIRST_PORT + 1):
                s = socket.socket()
                try:
                    s.bind(("127.0.0.1", p)); s.listen(1); socks.append(s)
                except OSError:
                    s.close()                                                 # already busy on this machine: fine, same effect
            port, running = nd.choose_port()
            self.assertFalse(running)
            self.assertTrue(nd.FIRST_PORT <= port <= nd.LAST_PORT and nd.is_free(port))
        finally:
            for s in socks:
                s.close()

    def test_home_folder_rules(self):
        self.assertIsNone(nd.pick_home())                                     # from source: the NAXIS folder as always
        os.environ["NAXIS_HOME"] = "/tmp/x"
        self.assertEqual(nd.pick_home(), "/tmp/x")

    def test_packaged_mode_keeps_data_next_to_program_and_finds_static(self):
        import tempfile
        tmp = tempfile.mkdtemp()
        old = (nd.FROZEN, nd.program_dir)
        try:
            nd.FROZEN, nd.program_dir = True, (lambda: tmp)
            home = nd.prepare_env()
            self.assertEqual(home, os.path.join(tmp, "NAXIS_data"))
            self.assertTrue(os.path.isdir(home))
            self.assertTrue(os.environ["NAXIS_STATIC"].endswith("static"))
        finally:
            nd.FROZEN, nd.program_dir = old

    def test_selftest_in_a_clean_process(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "naxis_desktop.py"), "--selftest"], cwd=ROOT,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SELFTEST OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
