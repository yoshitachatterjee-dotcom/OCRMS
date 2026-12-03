"""Routine CRUD, publishing, rescheduling, cancellation, extra-class, and clash-detection endpoints."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from backend.config import DAYS_OF_WEEK, SEMESTERS, STANDARD_SLOTS
from backend.db import get_connection
from backend.security import authenticate_request, require_roles, utc_now_iso, write_audit_log
from backend.validation import (
    VALID_MODES,
    VALID_STATUSES,
    detect_conflicts,
    validate_day_and_date,
    validate_room_or_link,
    validate_semester,
    validate_time_range,
)

router = APIRouter(prefix="/api/routines", tags=["Routines"])


class RoutinePayload(BaseModel):
    semester: int = Field(..., ge=1, le=8)
    course_id: int = Field(..., gt=0)
    instructor_id: int = Field(..., gt=0)
    batch_id: int = Field(..., gt=0)
    day_of_week: str = Field(..., min_length=3, max_length=16)
    specific_date: str | None = Field(default=None, max_length=16)
    start_time: str = Field(..., min_length=4, max_length=8)
    end_time: str = Field(..., min_length=4, max_length=8)
    delivery_mode: str = Field(default="Online", max_length=16)
    room_or_meeting_link: str = Field(..., min_length=2, max_length=300)
    status: str = Field(default="Scheduled", max_length=24)
    is_published: bool = Field(default=True)
    notes: str = Field(default="", max_length=500)
    reason: str = Field(default="", max_length=300)


class ConflictCheckPayload(BaseModel):
    semester: int = Field(..., ge=1, le=8)
    instructor_id: int = Field(..., gt=0)
    batch_id: int = Field(..., gt=0)
    day_of_week: str
    specific_date: str | None = None
    start_time: str
    end_time: str
    exclude_routine_id: int | None = None


class ReschedulePayload(BaseModel):
    day_of_week: str
    specific_date: str | None = None
    start_time: str
    end_time: str
    delivery_mode: str = Field(default="Online")
    room_or_meeting_link: str
    reason: str = Field(..., min_length=3, max_length=300)


class CancelPayload(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


class PublishPayload(BaseModel):
    is_published: bool
    reason: str = Field(default="", max_length=300)


def _resolve_entities(
    conn: sqlite3.Connection,
    course_id: int,
    instructor_id: int,
    batch_id: int,
) -> tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row]:
    course = conn.execute("SELECT id, code, name, semester FROM courses WHERE id = ?", (course_id,)).fetchone()
    if not course:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Selected course does not exist.", "code": "INVALID_COURSE"},
        )
    instructor = conn.execute(
        "SELECT id, full_name, email, department FROM instructors WHERE id = ?",
        (instructor_id,),
    ).fetchone()
    if not instructor:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Selected instructor does not exist.", "code": "INVALID_INSTRUCTOR"},
        )
    batch = conn.execute("SELECT id, name FROM batches WHERE id = ?", (batch_id,)).fetchone()
    if not batch:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Selected batch/section does not exist.", "code": "INVALID_BATCH"},
        )
    return course, instructor, batch


def _validate_and_check(
    conn: sqlite3.Connection,
    *,
    semester: int,
    day_of_week: str,
    specific_date: str | None,
    start_time: str,
    end_time: str,
    delivery_mode: str,
    room_or_meeting_link: str,
    status_val: str,
    instructor_id: int,
    batch_id: int,
    exclude_id: int | None = None,
) -> tuple[int, str, str | None, str, str, str]:
    if status_val not in VALID_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": f"Status must be one of: {', '.join(VALID_STATUSES)}.", "code": "INVALID_STATUS"},
        )
    if delivery_mode not in VALID_MODES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": f"Delivery mode must be one of: {', '.join(VALID_MODES)}.", "code": "INVALID_MODE"},
        )
    try:
        sem_clean = validate_semester(semester)
        day_clean, date_clean = validate_day_and_date(day_of_week, specific_date)
        start_clean, end_clean = validate_time_range(start_time, end_time)
        link_clean = validate_room_or_link(delivery_mode, room_or_meeting_link)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": str(exc), "code": "VALIDATION_ERROR"},
        ) from exc

    if status_val != "Cancelled":
        conflicts = detect_conflicts(
            conn,
            semester=sem_clean,
            day_of_week=day_clean,
            specific_date=date_clean,
            start_time=start_clean,
            end_time=end_clean,
            instructor_id=instructor_id,
            batch_id=batch_id,
            exclude_routine_id=exclude_id,
        )
        if conflicts:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": conflicts[0]["message"],
                    "code": "SCHEDULE_CONFLICT",
                    "conflicts": conflicts,
                },
            )

    return sem_clean, day_clean, date_clean, start_clean, end_clean, link_clean


def _record_history(
    conn: sqlite3.Connection,
    *,
    routine_id: int,
    action: str,
    user: dict[str, Any],
    previous_data: dict[str, Any] | None,
    new_data: dict[str, Any] | None,
    reason: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO routine_history (
            routine_id, action, changed_by, changed_by_name, previous_data, new_data, reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            routine_id,
            action,
            user["id"],
            user["username"],
            json.dumps(previous_data) if previous_data is not None else None,
            json.dumps(new_data) if new_data is not None else None,
            reason.strip(),
            utc_now_iso(),
        ),
    )


def _emit_notification(
    conn: sqlite3.Connection,
    *,
    routine_id: int | None,
    semester: int | None,
    target_batch: str | None,
    title: str,
    message: str,
    category: str,
    created_by: int,
) -> None:
    conn.execute(
        """
        INSERT INTO notifications (
            routine_id, semester, target_role, target_batch, title, message, category, created_by, created_at
        ) VALUES (?, ?, 'all', ?, ?, ?, ?, ?, ?)
        """,
        (routine_id, semester, target_batch, title, message, category, created_by, utc_now_iso()),
    )


@router.get("/catalog")
def get_catalog(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, Any]:
    """Return semesters, courses, batches, instructors, days, and standard slots for UI dropdowns."""
    with get_connection() as conn:
        courses = [
            dict(r)
            for r in conn.execute(
                "SELECT id, code, name, department, semester, credits FROM courses ORDER BY semester, code"
            ).fetchall()
        ]
        batches = [
            dict(r)
            for r in conn.execute(
                "SELECT id, name, department, student_count FROM batches ORDER BY name"
            ).fetchall()
        ]
        instructors = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, full_name, email, department, designation
                FROM instructors
                ORDER BY full_name
                """
            ).fetchall()
        ]

    return {
        "semesters": list(SEMESTERS),
        "courses": courses,
        "batches": batches,
        "instructors": instructors,
        "days_of_week": list(DAYS_OF_WEEK),
        "standard_slots": [{"start_time": s, "end_time": e} for s, e in STANDARD_SLOTS],
        "statuses": list(VALID_STATUSES),
        "delivery_modes": list(VALID_MODES),
    }


@router.get("")
def list_routines(
    semester: int | None = Query(default=None, ge=1, le=8),
    day_of_week: str | None = Query(default=None),
    specific_date: str | None = Query(default=None),
    batch_section: str | None = Query(default=None),
    instructor_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    include_drafts: bool = Query(default=True),
    user: dict[str, Any] = Depends(authenticate_request),
) -> dict[str, Any]:
    """List routines filtered by semester, day, batch, instructor, status, and keyword."""
    is_coordinator = user["role"] == "coordinator"

    query = """
        SELECT r.*, i.email AS instructor_email
        FROM routines r
        LEFT JOIN instructors i ON i.id = r.instructor_id
        WHERE 1=1
    """
    params: list[Any] = []

    if not is_coordinator or not include_drafts:
        query += " AND r.is_published = 1"

    if semester is not None:
        query += " AND r.semester = ?"
        params.append(semester)

    if day_of_week and day_of_week != "All":
        query += " AND r.day_of_week = ?"
        params.append(day_of_week)

    if specific_date:
        query += " AND (r.specific_date IS NULL OR r.specific_date = ?)"
        params.append(specific_date)

    if batch_section and batch_section != "All":
        query += " AND r.batch_section = ?"
        params.append(batch_section)

    if instructor_id:
        query += " AND r.instructor_id = ?"
        params.append(instructor_id)

    if status_filter and status_filter != "All":
        query += " AND r.status = ?"
        params.append(status_filter)

    if search and search.strip():
        like = f"%{search.strip()}%"
        query += """
            AND (
                r.course_code LIKE ?
                OR r.course_name LIKE ?
                OR r.instructor_name LIKE ?
                OR r.batch_section LIKE ?
                OR r.notes LIKE ?
                OR r.room_or_meeting_link LIKE ?
            )
        """
        params.extend([like, like, like, like, like, like])

    day_order = "CASE r.day_of_week " + " ".join(
        f"WHEN '{d}' THEN {idx}" for idx, d in enumerate(DAYS_OF_WEEK)
    ) + " ELSE 99 END"
    query += f" ORDER BY r.semester ASC, {day_order}, r.start_time ASC, r.batch_section ASC"

    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(query, params).fetchall()]

    return {"count": len(rows), "items": rows}


@router.post("/check-conflicts")
def check_conflicts_endpoint(
    payload: ConflictCheckPayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Preview time-slot conflicts before saving or rescheduling."""
    try:
        sem_clean = validate_semester(payload.semester)
        day_clean, date_clean = validate_day_and_date(payload.day_of_week, payload.specific_date)
        start_clean, end_clean = validate_time_range(payload.start_time, payload.end_time)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"message": str(exc), "code": "VALIDATION_ERROR"},
        ) from exc

    with get_connection() as conn:
        conflicts = detect_conflicts(
            conn,
            semester=sem_clean,
            day_of_week=day_clean,
            specific_date=date_clean,
            start_time=start_clean,
            end_time=end_clean,
            instructor_id=payload.instructor_id,
            batch_id=payload.batch_id,
            exclude_routine_id=payload.exclude_routine_id,
        )
    return {"has_conflicts": len(conflicts) > 0, "conflicts": conflicts}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_routine(
    payload: RoutinePayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Create a new scheduled class, extra class, or draft routine entry (Coordinator only)."""
    with get_connection() as conn:
        course, instructor, batch = _resolve_entities(conn, payload.course_id, payload.instructor_id, payload.batch_id)
        sem_clean, day_clean, date_clean, start_clean, end_clean, link_clean = _validate_and_check(
            conn,
            semester=payload.semester,
            day_of_week=payload.day_of_week,
            specific_date=payload.specific_date,
            start_time=payload.start_time,
            end_time=payload.end_time,
            delivery_mode=payload.delivery_mode,
            room_or_meeting_link=payload.room_or_meeting_link,
            status_val=payload.status,
            instructor_id=instructor["id"],
            batch_id=batch["id"],
        )

        now = utc_now_iso()
        pub_int = 1 if payload.is_published else 0
        cur = conn.execute(
            """
            INSERT INTO routines (
                semester, course_id, course_code, course_name,
                instructor_id, instructor_name,
                batch_id, batch_section,
                day_of_week, specific_date, start_time, end_time,
                delivery_mode, room_or_meeting_link, status, is_published,
                notes, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sem_clean,
                course["id"],
                course["code"],
                course["name"],
                instructor["id"],
                instructor["full_name"],
                batch["id"],
                batch["name"],
                day_clean,
                date_clean,
                start_clean,
                end_clean,
                payload.delivery_mode,
                link_clean,
                payload.status,
                pub_int,
                payload.notes.strip(),
                user["id"],
                now,
                now,
            ),
        )
        routine_id = int(cur.lastrowid)
        created = dict(conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone())

        action_name = "EXTRA_CLASS" if payload.status == "Extra Class" else "CREATE"
        _record_history(
            conn,
            routine_id=routine_id,
            action=action_name,
            user=user,
            previous_data=None,
            new_data=created,
            reason=payload.reason or payload.notes or f"Created {payload.status} entry (Sem {sem_clean})",
        )
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action=f"ROUTINE_{action_name}",
            details=f"Created Sem {sem_clean} {course['code']} for {batch['name']} on {day_clean} {start_clean}-{end_clean} (published={pub_int}).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )

        if pub_int == 1:
            cat = "extra_class" if payload.status == "Extra Class" else "added"
            prefix = "Extra Class Added" if payload.status == "Extra Class" else "New Class Scheduled"
            date_label = f" ({date_clean})" if date_clean else ""
            _emit_notification(
                conn,
                routine_id=routine_id,
                semester=sem_clean,
                target_batch=batch["name"],
                title=f"{prefix}: {course['code']} (Sem {sem_clean} • {batch['name']})",
                message=(
                    f"{course['name']} with {instructor['full_name']} on {day_clean}{date_label} "
                    f"from {start_clean} to {end_clean}."
                ),
                category=cat,
                created_by=user["id"],
            )

        conn.commit()
        return {"message": "Routine entry created successfully.", "item": created}


@router.put("/{routine_id}")
def update_routine(
    routine_id: int,
    payload: RoutinePayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Update an existing routine entry with full validation, conflict checks, and history."""
    with get_connection() as conn:
        existing_row = conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
        if not existing_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Routine entry not found.", "code": "NOT_FOUND"},
            )
        existing = dict(existing_row)

        course, instructor, batch = _resolve_entities(conn, payload.course_id, payload.instructor_id, payload.batch_id)
        sem_clean, day_clean, date_clean, start_clean, end_clean, link_clean = _validate_and_check(
            conn,
            semester=payload.semester,
            day_of_week=payload.day_of_week,
            specific_date=payload.specific_date,
            start_time=payload.start_time,
            end_time=payload.end_time,
            delivery_mode=payload.delivery_mode,
            room_or_meeting_link=payload.room_or_meeting_link,
            status_val=payload.status,
            instructor_id=instructor["id"],
            batch_id=batch["id"],
            exclude_id=routine_id,
        )

        pub_int = 1 if payload.is_published else 0
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE routines SET
                semester = ?, course_id = ?, course_code = ?, course_name = ?,
                instructor_id = ?, instructor_name = ?,
                batch_id = ?, batch_section = ?,
                day_of_week = ?, specific_date = ?, start_time = ?, end_time = ?,
                delivery_mode = ?, room_or_meeting_link = ?, status = ?, is_published = ?,
                notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                sem_clean,
                course["id"],
                course["code"],
                course["name"],
                instructor["id"],
                instructor["full_name"],
                batch["id"],
                batch["name"],
                day_clean,
                date_clean,
                start_clean,
                end_clean,
                payload.delivery_mode,
                link_clean,
                payload.status,
                pub_int,
                payload.notes.strip(),
                now,
                routine_id,
            ),
        )
        updated = dict(conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone())

        _record_history(
            conn,
            routine_id=routine_id,
            action="UPDATE",
            user=user,
            previous_data=existing,
            new_data=updated,
            reason=payload.reason or "Updated routine details",
        )
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="ROUTINE_UPDATE",
            details=f"Updated routine #{routine_id}: Sem {sem_clean} {course['code']} ({batch['name']}, {day_clean} {start_clean}-{end_clean}).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )

        if pub_int == 1:
            link_changed = existing["room_or_meeting_link"] != link_clean
            slot_changed = (
                existing["semester"] != sem_clean
                or existing["day_of_week"] != day_clean
                or existing["start_time"] != start_clean
                or existing["end_time"] != end_clean
                or existing["specific_date"] != date_clean
            )
            if existing["is_published"] == 0:
                _emit_notification(
                    conn,
                    routine_id=routine_id,
                    semester=sem_clean,
                    target_batch=batch["name"],
                    title=f"Class Published: {course['code']} (Sem {sem_clean} • {batch['name']})",
                    message=f"{course['name']} scheduled on {day_clean} {start_clean}–{end_clean}.",
                    category="published",
                    created_by=user["id"],
                )
            elif payload.status == "Cancelled" and existing["status"] != "Cancelled":
                _emit_notification(
                    conn,
                    routine_id=routine_id,
                    semester=sem_clean,
                    target_batch=batch["name"],
                    title=f"Class Cancelled: {course['code']} (Sem {sem_clean} • {batch['name']})",
                    message=f"{course['name']} on {day_clean} {start_clean}–{end_clean} has been cancelled.",
                    category="cancelled",
                    created_by=user["id"],
                )
            elif slot_changed or payload.status == "Rescheduled":
                _emit_notification(
                    conn,
                    routine_id=routine_id,
                    semester=sem_clean,
                    target_batch=batch["name"],
                    title=f"Schedule Updated: {course['code']} (Sem {sem_clean} • {batch['name']})",
                    message=f"{course['name']} moved to {day_clean} {start_clean}–{end_clean} ({instructor['full_name']}).",
                    category="rescheduled",
                    created_by=user["id"],
                )
            elif link_changed:
                _emit_notification(
                    conn,
                    routine_id=routine_id,
                    semester=sem_clean,
                    target_batch=batch["name"],
                    title=f"Class Link/Room Updated: {course['code']} (Sem {sem_clean} • {batch['name']})",
                    message=f"Updated location/link for {course['name']} ({day_clean} {start_clean}–{end_clean}): {link_clean}",
                    category="link_updated",
                    created_by=user["id"],
                )

        conn.commit()
        return {"message": "Routine entry updated successfully.", "item": updated}


@router.post("/{routine_id}/reschedule")
def reschedule_routine(
    routine_id: int,
    payload: ReschedulePayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Reschedule a class to a new day/date/time/link with mandatory reason and clash check."""
    with get_connection() as conn:
        existing_row = conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
        if not existing_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Routine entry not found.", "code": "NOT_FOUND"},
            )
        existing = dict(existing_row)

        sem_clean, day_clean, date_clean, start_clean, end_clean, link_clean = _validate_and_check(
            conn,
            semester=existing["semester"],
            day_of_week=payload.day_of_week,
            specific_date=payload.specific_date,
            start_time=payload.start_time,
            end_time=payload.end_time,
            delivery_mode=payload.delivery_mode,
            room_or_meeting_link=payload.room_or_meeting_link,
            status_val="Rescheduled",
            instructor_id=existing["instructor_id"],
            batch_id=existing["batch_id"],
            exclude_id=routine_id,
        )

        now = utc_now_iso()
        conn.execute(
            """
            UPDATE routines SET
                day_of_week = ?, specific_date = ?, start_time = ?, end_time = ?,
                delivery_mode = ?, room_or_meeting_link = ?, status = 'Rescheduled',
                notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                day_clean,
                date_clean,
                start_clean,
                end_clean,
                payload.delivery_mode,
                link_clean,
                payload.reason.strip(),
                now,
                routine_id,
            ),
        )
        updated = dict(conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone())

        _record_history(
            conn,
            routine_id=routine_id,
            action="RESCHEDULE",
            user=user,
            previous_data=existing,
            new_data=updated,
            reason=payload.reason,
        )
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="ROUTINE_RESCHEDULE",
            details=(
                f"Rescheduled #{routine_id} (Sem {sem_clean} {existing['course_code']} {existing['batch_section']}) "
                f"from {existing['day_of_week']} {existing['start_time']} to {day_clean} {start_clean}-{end_clean}."
            ),
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        if updated["is_published"] == 1:
            date_note = f" ({date_clean})" if date_clean else ""
            _emit_notification(
                conn,
                routine_id=routine_id,
                semester=sem_clean,
                target_batch=existing["batch_section"],
                title=f"Class Rescheduled: {existing['course_code']} (Sem {sem_clean} • {existing['batch_section']})",
                message=(
                    f"{existing['course_name']} moved from {existing['day_of_week']} {existing['start_time']} "
                    f"to {day_clean}{date_note} {start_clean}–{end_clean}. Reason: {payload.reason.strip()}"
                ),
                category="rescheduled",
                created_by=user["id"],
            )

        conn.commit()
        return {"message": "Class rescheduled successfully.", "item": updated}


@router.post("/{routine_id}/cancel")
def cancel_routine(
    routine_id: int,
    payload: CancelPayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Cancel a scheduled class while preserving audit and change history."""
    with get_connection() as conn:
        existing_row = conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
        if not existing_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Routine entry not found.", "code": "NOT_FOUND"},
            )
        existing = dict(existing_row)

        conn.execute(
            "UPDATE routines SET status = 'Cancelled', notes = ?, updated_at = ? WHERE id = ?",
            (payload.reason.strip(), utc_now_iso(), routine_id),
        )
        updated = dict(conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone())

        _record_history(
            conn,
            routine_id=routine_id,
            action="CANCEL",
            user=user,
            previous_data=existing,
            new_data=updated,
            reason=payload.reason,
        )
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="ROUTINE_CANCEL",
            details=f"Cancelled #{routine_id} (Sem {existing['semester']} {existing['course_code']} {existing['batch_section']}): {payload.reason.strip()}",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        if updated["is_published"] == 1:
            _emit_notification(
                conn,
                routine_id=routine_id,
                semester=existing["semester"],
                target_batch=existing["batch_section"],
                title=f"Class Cancelled: {existing['course_code']} (Sem {existing['semester']} • {existing['batch_section']})",
                message=(
                    f"{existing['course_name']} on {existing['day_of_week']} {existing['start_time']}–{existing['end_time']} "
                    f"is cancelled. Reason: {payload.reason.strip()}"
                ),
                category="cancelled",
                created_by=user["id"],
            )

        conn.commit()
        return {"message": "Class cancelled.", "item": updated}


@router.post("/{routine_id}/publish")
def publish_routine(
    routine_id: int,
    payload: PublishPayload,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Publish a draft routine (making it visible to Teachers & Students) or revert to draft."""
    with get_connection() as conn:
        existing_row = conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
        if not existing_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Routine entry not found.", "code": "NOT_FOUND"},
            )
        existing = dict(existing_row)
        target_val = 1 if payload.is_published else 0

        if target_val == 1 and existing["status"] != "Cancelled":
            conflicts = detect_conflicts(
                conn,
                semester=existing["semester"],
                day_of_week=existing["day_of_week"],
                specific_date=existing["specific_date"],
                start_time=existing["start_time"],
                end_time=existing["end_time"],
                instructor_id=existing["instructor_id"],
                batch_id=existing["batch_id"],
                exclude_routine_id=routine_id,
            )
            if conflicts:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "message": f"Cannot publish due to conflict: {conflicts[0]['message']}",
                        "code": "SCHEDULE_CONFLICT",
                        "conflicts": conflicts,
                    },
                )

        conn.execute(
            "UPDATE routines SET is_published = ?, updated_at = ? WHERE id = ?",
            (target_val, utc_now_iso(), routine_id),
        )
        updated = dict(conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone())
        action_name = "PUBLISH" if target_val == 1 else "UNPUBLISH"

        _record_history(
            conn,
            routine_id=routine_id,
            action=action_name,
            user=user,
            previous_data=existing,
            new_data=updated,
            reason=payload.reason or f"Marked as {'Published' if target_val == 1 else 'Draft'}",
        )
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action=f"ROUTINE_{action_name}",
            details=f"{action_name} #{routine_id} (Sem {existing['semester']} {existing['course_code']} {existing['batch_section']}).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        if target_val == 1 and existing["is_published"] == 0:
            _emit_notification(
                conn,
                routine_id=routine_id,
                semester=existing["semester"],
                target_batch=existing["batch_section"],
                title=f"Routine Published: {existing['course_code']} (Sem {existing['semester']} • {existing['batch_section']})",
                message=(
                    f"{existing['course_name']} is now published for {existing['day_of_week']} "
                    f"{existing['start_time']}–{existing['end_time']} ({existing['instructor_name']})."
                ),
                category="published",
                created_by=user["id"],
            )

        conn.commit()
        return {"message": f"Routine {'published' if target_val == 1 else 'moved to draft'}.", "item": updated}


@router.delete("/{routine_id}")
def delete_routine(
    routine_id: int,
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Delete a routine entry while preserving change history and security audit log."""
    with get_connection() as conn:
        existing_row = conn.execute("SELECT * FROM routines WHERE id = ?", (routine_id,)).fetchone()
        if not existing_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Routine entry not found.", "code": "NOT_FOUND"},
            )
        existing = dict(existing_row)

        conn.execute("DELETE FROM routines WHERE id = ?", (routine_id,))
        _record_history(
            conn,
            routine_id=routine_id,
            action="DELETE",
            user=user,
            previous_data=existing,
            new_data=None,
            reason="Deleted by Coordinator",
        )
        write_audit_log(
            conn,
            user_id=user["id"],
            username=user["username"],
            role=user["role"],
            action="ROUTINE_DELETE",
            details=f"Deleted routine #{routine_id} (Sem {existing['semester']} {existing['course_code']} {existing['batch_section']}).",
            ip_address=user.get("ip_address", "127.0.0.1"),
        )
        conn.commit()
    return {"message": "Routine entry deleted.", "id": routine_id}


@router.get("/{routine_id}/history")
def get_routine_history(
    routine_id: int,
    user: dict[str, Any] = Depends(authenticate_request),
) -> dict[str, Any]:
    """Retrieve change history for a specific routine entry."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, routine_id, action, changed_by, changed_by_name, previous_data, new_data, reason, created_at
            FROM routine_history
            WHERE routine_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (routine_id,),
        ).fetchall()
    return {"items": [dict(r) for r in rows]}
