"""Authentication, account registration, session lifecycle, and re-authentication endpoints."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.config import SEMESTERS, SESSION_INACTIVITY_MINUTES, VALID_ROLES
from backend.db import get_connection
from backend.security import (
    authenticate_request,
    create_session,
    hash_password,
    utc_now_iso,
    verify_password,
    write_audit_log,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=60)
    email: str | None = Field(default=None, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    role: str = Field(..., min_length=4, max_length=20)
    semester: int = Field(..., ge=1, le=8)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=4, max_length=128)
    semester: int = Field(..., ge=1, le=8)


class ReauthRequest(BaseModel):
    password: str = Field(..., min_length=4, max_length=128)
    username: str | None = None
    semester: int | None = Field(default=None, ge=1, le=8)


def _allowed_portals_for_role(role: str) -> list[str]:
    if role == "coordinator":
        return ["coordinator", "teacher", "student"]
    if role == "teacher":
        return ["teacher", "student"]
    return ["student"]


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_account(payload: RegisterRequest, request: Request) -> dict[str, Any]:
    """Create a new Student, Teacher, or Coordinator account with PBKDF2 password hashing."""
    username_clean = payload.username.strip()
    role_clean = payload.role.strip().lower()
    email_clean = payload.email.strip().lower() if payload.email and payload.email.strip() else None
    client_ip = request.client.host if request.client else "127.0.0.1"

    if not re.match(r"^[a-zA-Z0-9._-]{3,60}$", username_clean):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Username must be 3–60 characters using letters, numbers, dots, underscores, or hyphens.",
                "code": "INVALID_USERNAME",
            },
        )

    if role_clean not in VALID_ROLES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": f"Role must be one of: {', '.join(VALID_ROLES)}.", "code": "INVALID_ROLE"},
        )

    if payload.semester not in SEMESTERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Semester must be between 1 and 8.", "code": "INVALID_SEMESTER"},
        )

    if email_clean is not None and not EMAIL_REGEX.match(email_clean):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Please enter a valid email address or leave it blank.", "code": "INVALID_EMAIL"},
        )

    with get_connection() as conn:
        dup_user = conn.execute(
            "SELECT id FROM users WHERE lower(username) = lower(?)",
            (username_clean,),
        ).fetchone()
        if dup_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"message": f"Username '{username_clean}' is already registered.", "code": "DUPLICATE_USERNAME"},
            )

        if email_clean is not None:
            dup_email = conn.execute(
                "SELECT id FROM users WHERE lower(email) = lower(?)",
                (email_clean,),
            ).fetchone()
            if dup_email:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"message": f"Email '{email_clean}' is already registered.", "code": "DUPLICATE_EMAIL"},
                )

        pw_hash = hash_password(payload.password)
        now = utc_now_iso()
        cur = conn.execute(
            """
            INSERT INTO users (username, email, password_hash, role, semester, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (username_clean, email_clean, pw_hash, role_clean, payload.semester, now),
        )
        new_id = int(cur.lastrowid)
        write_audit_log(
            conn,
            user_id=new_id,
            username=username_clean,
            role=role_clean,
            action="USER_REGISTER",
            details=f"Registered {role_clean} account '{username_clean}' (Sem {payload.semester}).",
            ip_address=client_ip,
        )
        conn.commit()

    return {
        "message": "Account created successfully. You can now sign in with your credentials and semester.",
        "user": {
            "id": new_id,
            "username": username_clean,
            "email": email_clean,
            "role": role_clean,
            "semester": payload.semester,
        },
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request) -> dict[str, Any]:
    """Authenticate a user by username or email + password + semester and issue a session token."""
    identifier = payload.username.strip()
    client_ip = request.client.host if request.client else "127.0.0.1"

    if payload.semester not in SEMESTERS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Please select a valid semester (1st to 8th).", "code": "INVALID_SEMESTER"},
        )

    with get_connection() as conn:
        user = conn.execute(
            """
            SELECT id, username, email, password_hash, role, semester, is_active
            FROM users
            WHERE lower(username) = lower(?) OR (email IS NOT NULL AND lower(email) = lower(?))
            """,
            (identifier, identifier),
        ).fetchone()

        if user is None or not verify_password(payload.password, user["password_hash"]):
            write_audit_log(
                conn,
                user_id=user["id"] if user else None,
                username=identifier,
                role=user["role"] if user else "unknown",
                action="LOGIN_FAILED",
                details=f"Failed login attempt for '{identifier}' (Sem {payload.semester}).",
                ip_address=client_ip,
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"message": "Invalid username/email or password.", "code": "INVALID_CREDENTIALS"},
            )

        if user["is_active"] != 1:
            write_audit_log(
                conn,
                user_id=user["id"],
                username=user["username"],
                role=user["role"],
                action="LOGIN_FAILED",
                details="Attempted login to deactivated account.",
                ip_address=client_ip,
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"message": "This account is deactivated. Contact the coordinator.", "code": "ACCOUNT_DISABLED"},
            )

        session_info = create_session(conn, user["id"], payload.semester, ip_address=client_ip)
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="LOGIN_SUCCESS",
            details=f"Signed in as {user['username']} ({user['role']}, Sem {payload.semester}).",
            ip_address=client_ip,
        )
        conn.commit()

        return {
            "token": session_info["token"],
            "expires_at": session_info["expires_at"],
            "inactivity_timeout_minutes": session_info["inactivity_timeout_minutes"],
            "user": {
                "id": user["id"],
                "username": user["username"],
                "email": user["email"],
                "role": user["role"],
                "semester": payload.semester,
                "account_semester": user["semester"],
                "allowed_portals": _allowed_portals_for_role(user["role"]),
            },
        }


@router.post("/reauth")
def reauthenticate(payload: ReauthRequest, request: Request) -> dict[str, Any]:
    """Re-authenticate after inactivity lock using current username/email + password."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    if not payload.username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Username is required for re-authentication.", "code": "USERNAME_REQUIRED"},
        )

    identifier = payload.username.strip()
    with get_connection() as conn:
        user = conn.execute(
            """
            SELECT id, username, email, password_hash, role, semester, is_active
            FROM users
            WHERE lower(username) = lower(?) OR (email IS NOT NULL AND lower(email) = lower(?))
            """,
            (identifier, identifier),
        ).fetchone()

        if user is None or not verify_password(payload.password, user["password_hash"]) or user["is_active"] != 1:
            write_audit_log(
                conn,
                user_id=user["id"] if user else None,
                username=identifier,
                role=user["role"] if user else "unknown",
                action="LOGIN_FAILED",
                details="Failed re-authentication attempt after session lock.",
                ip_address=client_ip,
            )
            conn.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"message": "Incorrect password. Unable to unlock session.", "code": "REAUTH_FAILED"},
            )

        active_sem = payload.semester if payload.semester in SEMESTERS else int(user["semester"])
        session_info = create_session(conn, user["id"], active_sem, ip_address=client_ip)
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="REAUTH_SUCCESS",
            details=f"Session unlocked via re-authentication (Sem {active_sem}).",
            ip_address=client_ip,
        )
        conn.commit()

        return {
            "token": session_info["token"],
            "expires_at": session_info["expires_at"],
            "inactivity_timeout_minutes": session_info["inactivity_timeout_minutes"],
            "user": {
                "id": user["id"],
                "username": user["username"],
                "email": user["email"],
                "role": user["role"],
                "semester": active_sem,
                "account_semester": user["semester"],
                "allowed_portals": _allowed_portals_for_role(user["role"]),
            },
        }


@router.post("/logout")
def logout(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, str]:
    """Revoke active session token and record logout in audit logs."""
    with get_connection() as conn:
        conn.execute("UPDATE sessions SET revoked = 1 WHERE token = ?", (user["token"],))
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="LOGOUT",
            details="User signed out.",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        conn.commit()
    return {"message": "Signed out cleanly."}


@router.get("/me")
def get_me(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, Any]:
    """Return authenticated user profile, active semester, allowed portals, and session policy."""
    return {
        "user": {
            "id": user["id"],
            "username": user["username"],
            "email": user["email"],
            "role": user["role"],
            "semester": user["semester"],
            "account_semester": user["account_semester"],
            "allowed_portals": _allowed_portals_for_role(user["role"]),
        },
        "inactivity_timeout_minutes": SESSION_INACTIVITY_MINUTES,
        "server_time": utc_now_iso(),
    }


@router.post("/ping")
def keep_alive(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, str]:
    """Refresh session activity timestamp while user is actively interacting."""
    return {"status": "active", "server_time": utc_now_iso()}
