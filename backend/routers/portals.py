"""Strict role-based portal access endpoints and Coordinator batch/instructor management."""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.db import get_connection
from backend.security import authenticate_request, require_roles, utc_now_iso, write_audit_log

router = APIRouter(tags=["Portals & Academic Management"])

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class BatchCreatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=40)
    department: str = Field(..., min_length=2, max_length=40)
    student_count: int = Field(default=60, ge=1, le=500)


class InstructorCreatePayload(BaseModel):
    full_name: str = Field(..., min_length=3, max_length=80)
    email: str | None = Field(default=None, max_length=120)
    department: str = Field(..., min_length=2, max_length=40)
    designation: str = Field(default="Assistant Professor", min_length=2, max_length=60)


# ---------------- Strict Portal Access Verification ----------------
@router.get("/api/portals/student")
def access_student_portal(
    user: dict[str, Any] = Depends(require_roles("student", "teacher", "coordinator")),
) -> dict[str, Any]:
    """Student Portal access (permitted for Student, Teacher, and Coordinator)."""
    return {"portal": "student", "granted": True, "role": user["role"], "semester": user["semester"]}


@router.get("/api/portals/teacher")
def access_teacher_portal(
    user: dict[str, Any] = Depends(require_roles("teacher", "coordinator")),
) -> dict[str, Any]:
    """Teacher Portal access (permitted for Teacher and Coordinator; blocked for Student)."""
    return {"portal": "teacher", "granted": True, "role": user["role"], "semester": user["semester"]}


@router.get("/api/portals/coordinator")
def access_coordinator_portal(
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Coordinator Portal access (permitted ONLY for Coordinator; blocked for Student & Teacher)."""
    return {"portal": "coordinator", "granted": True, "role": user["role"], "semester": user["semester"]}


# ---------------- Batches CRUD ----------------
@router.get("/api/batches")
def list_batches(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, Any]:
    """List all academic batches/sections along with scheduled routine counts."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT b.id, b.name, b.department, b.student_count, b.created_at,
                   COUNT(r.id) AS routine_count
            FROM batches b
            LEFT JOIN routines r ON r.batch_id = b.id
            GROUP BY b.id
            ORDER BY b.name ASC
            """
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/api/batches", status_code=status.HTTP_201_CREATED)
def create_batch(
    payload: BatchCreatePayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Create a new batch/section (Coordinator only)."""
    name_clean = payload.name.strip().upper()
    dept_clean = payload.department.strip()

    with get_connection() as conn:
        dup = conn.execute("SELECT id FROM batches WHERE lower(name) = lower(?)", (name_clean,)).fetchone()
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"message": f"Batch '{name_clean}' already exists.", "code": "DUPLICATE_BATCH"},
            )
        cur = conn.execute(
            "INSERT INTO batches (name, department, student_count, created_at) VALUES (?, ?, ?, ?)",
            (name_clean, dept_clean, payload.student_count, utc_now_iso()),
        )
        new_id = int(cur.lastrowid)
        created = dict(conn.execute("SELECT * FROM batches WHERE id = ?", (new_id,)).fetchone())
        created["routine_count"] = 0
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="BATCH_CREATE",
            details=f"Added batch '{name_clean}' ({dept_clean}, {payload.student_count} students).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        conn.commit()
    return {"message": f"Batch '{name_clean}' added successfully.", "item": created}


@router.delete("/api/batches/{batch_id}")
def delete_batch(
    batch_id: int,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Delete a batch/section and cleanly cascade-remove its routines (Coordinator only)."""
    with get_connection() as conn:
        existing = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Batch not found.", "code": "NOT_FOUND"},
            )
        linked_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM routines WHERE batch_id = ?", (batch_id,)
        ).fetchone()["cnt"]

        conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="BATCH_DELETE",
            details=f"Deleted batch '{existing['name']}' (removed {linked_count} linked routines).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        conn.commit()
    return {
        "message": f"Batch '{existing['name']}' deleted cleanly.",
        "id": batch_id,
        "removed_routines": linked_count,
    }


# ---------------- Instructors CRUD ----------------
@router.get("/api/instructors")
def list_instructors(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, Any]:
    """List all instructors along with assigned routine counts."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT i.id, i.full_name, i.email, i.department, i.designation, i.created_at,
                   COUNT(r.id) AS routine_count
            FROM instructors i
            LEFT JOIN routines r ON r.instructor_id = i.id
            GROUP BY i.id
            ORDER BY i.full_name ASC
            """
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.post("/api/instructors", status_code=status.HTTP_201_CREATED)
def create_instructor(
    payload: InstructorCreatePayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Add a new instructor profile (Coordinator only)."""
    name_clean = payload.full_name.strip()
    dept_clean = payload.department.strip()
    desig_clean = payload.designation.strip()
    email_clean = payload.email.strip().lower() if payload.email and payload.email.strip() else None

    if email_clean is not None and not EMAIL_REGEX.match(email_clean):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": "Instructor email format is invalid.", "code": "INVALID_EMAIL"},
        )

    with get_connection() as conn:
        if email_clean is not None:
            dup = conn.execute("SELECT id FROM instructors WHERE lower(email) = lower(?)", (email_clean,)).fetchone()
            if dup:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={"message": f"Instructor email '{email_clean}' already exists.", "code": "DUPLICATE_EMAIL"},
                )

        cur = conn.execute(
            """
            INSERT INTO instructors (full_name, email, department, designation, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name_clean, email_clean, dept_clean, desig_clean, utc_now_iso()),
        )
        new_id = int(cur.lastrowid)
        created = dict(conn.execute("SELECT * FROM instructors WHERE id = ?", (new_id,)).fetchone())
        created["routine_count"] = 0
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="INSTRUCTOR_CREATE",
            details=f"Added instructor '{name_clean}' ({dept_clean}).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        conn.commit()
    return {"message": f"Instructor '{name_clean}' added successfully.", "item": created}


@router.delete("/api/instructors/{instructor_id}")
def delete_instructor(
    instructor_id: int,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Delete an instructor and cleanly cascade-remove linked routines (Coordinator only)."""
    with get_connection() as conn:
        existing = conn.execute("SELECT * FROM instructors WHERE id = ?", (instructor_id,)).fetchone()
        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Instructor not found.", "code": "NOT_FOUND"},
            )
        linked_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM routines WHERE instructor_id = ?", (instructor_id,)
        ).fetchone()["cnt"]

        conn.execute("DELETE FROM instructors WHERE id = ?", (instructor_id,))
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="INSTRUCTOR_DELETE",
            details=f"Deleted instructor '{existing['full_name']}' (removed {linked_count} linked routines).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        conn.commit()
    return {
        "message": f"Instructor '{existing['full_name']}' deleted cleanly.",
        "id": instructor_id,
        "removed_routines": linked_count,
    }
