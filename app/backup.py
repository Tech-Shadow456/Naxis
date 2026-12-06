"""Safe backups (SQLite online backup) and restore."""
import glob
import os
import shutil
import sqlite3
import time

from . import config


def backup(db_path=None, keep=14):
    db_path = db_path or config.DB_PATH
    os.makedirs(config.BACKUP_DIR, exist_ok=True)
    stamp = time.strftime("naxis_%Y%m%d_%H%M%S")
    out = os.path.join(config.BACKUP_DIR, stamp + ".db")
    n = 1
    while os.path.exists(out):          # never overwrite an existing backup, even within the same second
        out = os.path.join(config.BACKUP_DIR, f"{stamp}_{n}.db")
        n += 1
    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    files = sorted(glob.glob(os.path.join(config.BACKUP_DIR, "naxis_*.db")))
    for old in files[:-keep]:
        os.remove(old)
    return out


def restore(backup_file, db_path=None):
    """Replaces the live database with a backup. Stop NAXIS first. A safety copy of the current one is made."""
    db_path = db_path or config.DB_PATH
    chk = sqlite3.connect(backup_file)
    ok = chk.execute("PRAGMA integrity_check").fetchone()[0]
    chk.close()
    if ok != "ok":
        raise ValueError("That backup file is damaged: " + str(ok))
    safety = None
    if os.path.exists(db_path):
        safety = backup(db_path)
    for ext in ("-wal", "-shm"):
        if os.path.exists(db_path + ext):
            os.remove(db_path + ext)
    shutil.copy2(backup_file, db_path)
    return safety
