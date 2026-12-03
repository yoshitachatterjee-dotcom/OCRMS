"""Application configuration and PyInstaller-safe path resolution for ClassFlow."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def get_bundle_root() -> Path:
    """Return root directory containing bundled read-only assets (frontend, database SQL)."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parent.parent


def get_runtime_root() -> Path:
    """Return writable directory for persistent runtime data (SQLite DB)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BUNDLE_ROOT: Path = get_bundle_root()
RUNTIME_ROOT: Path = get_runtime_root()

FRONTEND_DIR: Path = BUNDLE_ROOT / "frontend"
SCHEMA_PATH: Path = BUNDLE_ROOT / "database" / "schema.sql"
SEED_SQL_PATH: Path = BUNDLE_ROOT / "database" / "seed.sql"


def get_db_path() -> Path:
    """Resolve the SQLite database path, honoring CLASSFLOW_DB_PATH when set."""
    env_path = os.environ.get("CLASSFLOW_DB_PATH")
    if env_path:
        path = Path(env_path)
    elif is_frozen():
        path = RUNTIME_ROOT / "data" / "classflow.db"
    else:
        path = RUNTIME_ROOT / "database" / "classflow.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


SESSION_INACTIVITY_MINUTES: int = int(os.environ.get("CLASSFLOW_SESSION_TIMEOUT_MINUTES", "15"))
SESSION_MAX_AGE_HOURS: int = int(os.environ.get("CLASSFLOW_SESSION_MAX_HOURS", "12"))
PBKDF2_ITERATIONS: int = 200_000

VALID_ROLES: tuple[str, ...] = ("student", "teacher", "coordinator")
SEMESTERS: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7, 8)

DAYS_OF_WEEK: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
)

STANDARD_SLOTS: tuple[tuple[str, str], ...] = (
    ("09:30", "10:30"),
    ("10:30", "11:30"),
    ("11:30", "12:30"),
    ("12:30", "13:30"),
    ("14:00", "15:00"),
    ("15:00", "16:00"),
    ("16:00", "17:00"),
)
