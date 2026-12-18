

from __future__ import annotations

import os

# Keep OpenMP threads passive when idle to minimize laptop CPU power/heat
os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
os.environ.setdefault("KMP_BLOCKTIME", "0")

from pathlib import Path
import sys
import threading
import time
import webbrowser

import uvicorn

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import settings
from app.db.sqlite_store import init_db


def main() -> None:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except Exception:
            pass

    print("=" * 64)
    print("AROGYA OFFLINE v1 • INDIAN-ENGLISH VOICE COMPANION")
    print("=" * 64)
    init_db()
    url = f"http://{settings.host}:{settings.port}"
    print(f"[*] Offline server starting at {url}")

    def _open_browser() -> None:
        time.sleep(1.2)
        webbrowser.open(url)

    if os.getenv("AROGYA_NO_BROWSER", "0") != "1":
        threading.Thread(target=_open_browser, daemon=True).start()

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        app_dir=str(ROOT_DIR),
    )


if __name__ == "__main__":
    main()
