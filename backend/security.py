"""Authentication, PBKDF2 password hashing, session management, RBAC, and audit logging."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import Depends, Header, HTTPException, Request, status

from backend.config import (
    PBKDF2_ITERATIONS,
    SESSION_INACTIVITY_MINUTES,
    SESSION_MAX_AGE_HOURS,
)


def utc_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    """Return current UTC ISO-8601 timestamp."""
    return utc_now().strftime("%Y-%m-%d %H:%M:%S")


def parse_utc(ts: str) -> datetime:
    """Parse stored UTC timestamp string into aware datetime."""
    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    return dt.replace(tzinfo=timezone.utc)


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a per-user random salt."""
    if not salt:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2-HMAC-SHA256 hash using constant-time compare."""
    try:
        algorithm, iter_str, salt, expected_hex = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    )
    return hmac.compare_digest(digest.hex(), expected_hex)


def write_audit_log(
    conn: sqlite3.Connection,
    *,
    action: str,
    details: str,
    user_id: int | None = None,
    username: str = "anonymous",
    role: str = "anonymous",
    ip_address: str = "127.0.0.1",
) -> None:
    """Record a security or routine action in the audit_logs table."""
    conn.execute(
        """
        INSERT INTO audit_logs (user_id, username, role, action, details, ip_address, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, username, role, action, details, ip_address, utc_now_iso()),
    )


def create_session(
    conn: sqlite3.Connection,
    user_id: int,
    semester: int,
    ip_address: str = "127.0.0.1",
) -> dict[str, Any]:
    """Create a new server-side session token bound to the selected semester."""
    token = secrets.token_urlsafe(32)
    now = utc_now()
    expires = now + timedelta(hours=SESSION_MAX_AGE_HOURS)
    now_str = now.strftime("%Y-%m-%d %H:%M:%S")
    expires_str = expires.strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        """
        INSERT INTO sessions (token, user_id, semester, created_at, last_active_at, expires_at, revoked, ip_address)
        VALUES (?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (token, user_id, semester, now_str, now_str, expires_str, ip_address),
    )
    return {
        "token": token,
        "semester": semester,
        "created_at": now_str,
        "expires_at": expires_str,
        "inactivity_timeout_minutes": SESSION_INACTIVITY_MINUTES,
    }


def extract_bearer_token(authorization: str | None) -> str:
    """Extract bearer token from Authorization header."""
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Authentication required. Please sign in.", "code": "AUTH_REQUIRED"},
        )
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": "Invalid authorization header.", "code": "INVALID_AUTH_HEADER"},
        )
    return parts[1].strip()


def authenticate_request(
    request: Request,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Validate session token, enforce inactivity & max-age expiration, and return user context."""
    from backend.db import get_connection

    token = extract_bearer_token(authorization)
    client_ip = request.client.host if request.client else "127.0.0.1"

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT s.token, s.user_id, s.semester AS session_semester,
                   s.last_active_at, s.expires_at, s.revoked,
                   u.username, u.email, u.role, u.semester AS account_semester, u.is_active
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()

        if row is None or row["revoked"] == 1 or row["is_active"] != 1:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"message": "Session is invalid or signed out. Please sign in again.", "code": "SESSION_INVALID"},
            )

        now = utc_now()
        last_active = parse_utc(row["last_active_at"])
        expires_at = parse_utc(row["expires_at"])

        if now > expires_at or (now - last_active) > timedelta(minutes=SESSION_INACTIVITY_MINUTES):
            conn.execute("UPDATE sessions SET revoked = 1 WHERE token = ?", (token,))
            write_audit_log(
                conn,
                user_id=row["user_id"],
                username=row["username"],
                role=row["role"],
                action="SESSION_TIMEOUT",
                details="Session expired due to inactivity or max lifetime.",
                ip_address=client_ip,
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "message": "Your session timed out due to inactivity. Please re-authenticate.",
                    "code": "SESSION_EXPIRED",
                },
            )

        if request.headers.get("X-Session-Passive") != "1":
            conn.execute(
                "UPDATE sessions SET last_active_at = ? WHERE token = ?",
                (utc_now_iso(), token),
            )
            conn.commit()

        return {
            "id": row["user_id"],
            "username": row["username"],
            "email": row["email"],
            "role": row["role"],
            "semester": row["session_semester"],
            "account_semester": row["account_semester"],
            "token": token,
            "ip_address": client_ip,
        }


def require_roles(*allowed_roles: str) -> Callable[..., dict[str, Any]]:
    """Dependency enforcing role-based access control and auditing unauthorized attempts."""
    from backend.db import get_connection

    def _checker(
        request: Request,
        user: dict[str, Any] = Depends(authenticate_request),
    ) -> dict[str, Any]:
        if user["role"] not in allowed_roles:
            with get_connection() as conn:
                write_audit_log(
                    conn,
                    user_id=user["id"],
                    username=user["username"],
                    role=user["role"],
                    action="UNAUTHORIZED_ACCESS",
                    details=f"Blocked {request.method} {request.url.path} for role '{user['role']}'.",
                    ip_address=user.get("ip_address", "127.0.0.1"),
                )
                conn.commit()
            allowed_label = ", ".join(r.title() for r in allowed_roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": f"Access denied. Role '{user['role'].title()}' is not permitted here (requires: {allowed_label}).",
                    "code": "FORBIDDEN",
                },
            )
        return user

    return _checker
