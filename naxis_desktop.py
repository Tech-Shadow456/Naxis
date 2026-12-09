"""NAXIS for PC: one program you double-click. It starts NAXIS and opens your browser.

  NAXIS.exe                 start NAXIS (Windows).  On Linux / Mac the file is called NAXIS
  NAXIS.exe backfill 30     any NAXIS command works too: backfill, train, models, approve 1, backup, restore FILE, diagnose ...
  NAXIS.exe --selftest      quick check that everything is inside the program (used by the automatic build)
  NAXIS.exe --no-browser    start without opening the browser

Your data (database, models, backups, logs) is kept in a folder called NAXIS_data next to the program,
so you can move or back up that folder. NAXIS only listens on this PC (127.0.0.1) and never trades.
You can also run it from source:  python naxis_desktop.py
"""
import os
import socket
import sys
import tempfile
import threading
import urllib.request
import webbrowser

FROZEN = getattr(sys, "frozen", False)
FIRST_PORT, LAST_PORT = 8000, 8010


def bundle_dir():
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def program_dir():
    return os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.abspath(__file__))


def pick_home():
    """Folder for data. From source: the NAXIS folder as always. As a program: NAXIS_data next to it (or in your home folder if that is read-only)."""
    if os.environ.get("NAXIS_HOME"):
        return os.environ["NAXIS_HOME"]
    if not FROZEN:
        return None
    for base in (program_dir(), os.path.expanduser("~")):
        home = os.path.join(base, "NAXIS_data")
        try:
            os.makedirs(home, exist_ok=True)
            probe = os.path.join(home, ".write_test")
            with open(probe, "w") as f:
                f.write("ok")
            os.remove(probe)
            return home
        except OSError:
            continue
    return tempfile.mkdtemp(prefix="naxis_")


def prepare_env():
    """Must run before anything from the app package is imported (config reads these when it loads)."""
    if FROZEN and not os.environ.get("NAXIS_STATIC"):
        os.environ["NAXIS_STATIC"] = os.path.join(bundle_dir(), "static")
    home = pick_home()
    if home:
        os.environ["NAXIS_HOME"] = home
    return home


def is_free(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def is_naxis(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1) as r:
            return b"NAXIS" in r.read(6000)
    except Exception:
        return False


def choose_port():
    """Returns (port, already_running). Reuses a NAXIS that is already open, so two copies never write the same database."""
    if os.environ.get("NAXIS_PORT"):
        p = int(os.environ["NAXIS_PORT"])
        return p, is_naxis(p)
    for p in range(FIRST_PORT, LAST_PORT + 1):
        if not is_free(p) and is_naxis(p):
            return p, True
    for p in range(FIRST_PORT, LAST_PORT + 1):
        if is_free(p):
            return p, False
    raise RuntimeError(f"No free port between {FIRST_PORT} and {LAST_PORT}. Close other programs and try again.")


def selftest():
    """Starts the dashboard on a spare port with a throw-away database and checks that every part is present."""
    os.environ["NAXIS_HOME"] = tempfile.mkdtemp(prefix="naxis_selftest_")
    port, _ = choose_port()
    os.environ["NAXIS_PORT"] = str(port)
    from app import (alarms, assistant, backup, brain, config, currency, db, diagnose, evaluator, flow, hwcheck, learning, market, momentum,  # noqa: F401
                     monitor, news, orderbook, paper, scanner, server)       # importing them all proves they are inside the program
    db.init_db()
    srv = server.make_server(None, None, "127.0.0.1", port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base, bad = f"http://127.0.0.1:{port}", []

    def get(path):
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, r.read()
    try:
        code, body = get("/")
        if code != 200 or b"NAXIS" not in body:
            bad.append("home page")
        for f in ("/app.js", "/chart.js", "/orderbook.js", "/style.css", "/logo.svg"):
            if get(f)[0] != 200:
                bad.append(f)
        for api in ("/api/market", "/api/momentum", "/api/home", "/api/rate", "/api/alarms", "/api/chart?symbol=BTCUSDT&tf=1h"):
            if get(api)[0] != 200:
                bad.append(api)
    except Exception as e:
        bad.append(str(e))
    finally:
        srv.shutdown()
        srv.server_close()
    if bad:
        print("SELFTEST FAILED:", ", ".join(bad))
        return 1
    print("SELFTEST OK: NAXIS starts and serves its pages (port %d)." % port)
    return 0


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    flags = [a for a in argv if a.startswith("--")]
    args = [a for a in argv if not a.startswith("--")]
    home = prepare_env()
    if "--selftest" in flags:
        return selftest()
    if args:                                       # a NAXIS command such as: backfill 30, train, models, backup
        from app import cli
        cli.main(args)
        return 0
    port, running = choose_port()
    url = f"http://127.0.0.1:{port}"
    if running:
        print(f"NAXIS is already running. Opening {url}")
        if "--no-browser" not in flags:
            webbrowser.open(url)
        return 0
    os.environ["NAXIS_PORT"] = str(port)
    from app import cli
    print(f"Your data is kept in: {home or 'the NAXIS folder'}")
    print("Close this window (or press Ctrl+C) to stop NAXIS. The first minute shows 'waiting for data' while prices load.")
    if "--no-browser" not in flags and not os.environ.get("NAXIS_NO_BROWSER"):
        threading.Timer(2.0, webbrowser.open, [url]).start()
    cli.main(["run"])
    return 0


if __name__ == "__main__":
    code = 0
    try:
        code = main(sys.argv[1:])
    except KeyboardInterrupt:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
        print("\nNAXIS could not start. Please send this message to get help.")
        code = 1
        if FROZEN and sys.stdin and sys.stdin.isatty():
            input("Press Enter to close this window...")
    sys.exit(code)
