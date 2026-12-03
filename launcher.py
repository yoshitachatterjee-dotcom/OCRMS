"""Standalone launcher for ClassFlow Online Class Routine Management System (source & .exe)."""

from __future__ import annotations

import argparse
import socket
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from backend.app import app
from backend.config import get_db_path
from backend.db import init_db


def find_available_port(preferred: int = 8000) -> int:
    """Return preferred port if available on 127.0.0.1, otherwise pick an ephemeral free port."""
    for candidate in (preferred, *range(8001, 8020)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def open_browser_when_ready(url: str) -> None:
    """Wait until /api/health responds 200 OK, then open the default web browser."""
    health_url = f"{url}/api/health"
    for _ in range(40):
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.25)


def main() -> None:
    parser = argparse.ArgumentParser(description="ClassFlow Online Class Routine Management System")
    parser.add_argument("--port", type=int, default=8000, help="Preferred local port (default: 8000)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open browser")
    args = parser.parse_args()

    init_db()
    port = find_available_port(args.port)
    url = f"http://127.0.0.1:{port}"

    print("=" * 64)
    print("  ClassFlow — Online Class Routine Management System")
    print(f"  Portal URL : {url}")
    print(f"  Database   : {get_db_path()}")
    print("  Press Ctrl+C to stop the server.")
    print("=" * 64)

    if not args.no_browser:
        threading.Thread(target=open_browser_when_ready, args=(url,), daemon=True).start()

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
