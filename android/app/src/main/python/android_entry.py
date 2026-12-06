"""Starts NAXIS inside the Android app. Called once from Kotlin through Chaquopy."""
import os
import threading

_started = False


def start(home, static):
    global _started
    if _started:
        return True
    os.environ["NAXIS_HOME"] = home       # must be set before the app modules are imported
    os.environ["NAXIS_STATIC"] = static
    from app import cli, config, db
    from app.monitor import Monitor
    from app.server import make_server
    cli.setup_logging()
    db.init_db()
    mon = Monitor()
    srv = make_server(monitor=mon, port=config.PORT)
    mon.start()
    threading.Thread(target=srv.serve_forever, daemon=True, name="http").start()
    _started = True
    return True
