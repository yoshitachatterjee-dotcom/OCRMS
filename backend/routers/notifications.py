"""In-app notifications feed and read-status management endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.db import get_connection
from backend.security import authenticate_request, utc_now_iso

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(
    unread_only: bool = Query(default=False),
    category: str | None = Query(default=None),
    semester: int | None = Query(default=None, ge=1, le=8),
    batch_section: str | None = Query(default=None),
    user: dict[str, Any] = Depends(authenticate_request),
) -> dict[str, Any]:
    """List persistent routine notifications relevant to the authenticated user with read state."""
    role = user["role"]
    user_id = user["id"]

    with get_connection() as conn:
        query = """
            SELECT n.id, n.routine_id, n.semester, n.target_role, n.target_batch,
                   n.title, n.message, n.category, n.created_at,
                   COALESCE(u.username, 'ClassFlow') AS created_by_name,
                   CASE WHEN nr.user_id IS NOT NULL THEN 1 ELSE 0 END AS is_read
            FROM notifications n
            LEFT JOIN users u ON u.id = n.created_by
            LEFT JOIN notification_reads nr ON nr.notification_id = n.id AND nr.user_id = ?
            WHERE (n.target_role = 'all' OR n.target_role = ?)
        """
        params: list[Any] = [user_id, role]

        if semester is not None:
            query += " AND (n.semester IS NULL OR n.semester = ?)"
            params.append(semester)

        if batch_section and batch_section != "All":
            query += " AND (n.target_batch IS NULL OR n.target_batch = ?)"
            params.append(batch_section)

        if category:
            query += " AND n.category = ?"
            params.append(category)

        if unread_only:
            query += " AND nr.user_id IS NULL"

        query += " ORDER BY n.created_at DESC, n.id DESC LIMIT 100"
        rows = conn.execute(query, params).fetchall()

        unread_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM notifications n
            LEFT JOIN notification_reads nr ON nr.notification_id = n.id AND nr.user_id = ?
            WHERE nr.user_id IS NULL
              AND (n.target_role = 'all' OR n.target_role = ?)
            """,
            (user_id, role),
        ).fetchone()

        return {
            "unread_count": int(unread_row["cnt"]) if unread_row else 0,
            "items": [dict(r) for r in rows],
        }


@router.post("/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    user: dict[str, Any] = Depends(authenticate_request),
) -> dict[str, Any]:
    """Mark a single notification as read for the current user."""
    with get_connection() as conn:
        exists = conn.execute("SELECT id FROM notifications WHERE id = ?", (notification_id,)).fetchone()
        if not exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"message": "Notification not found.", "code": "NOT_FOUND"},
            )
        conn.execute(
            """
            INSERT OR IGNORE INTO notification_reads (notification_id, user_id, read_at)
            VALUES (?, ?, ?)
            """,
            (notification_id, user["id"], utc_now_iso()),
        )
        conn.commit()
    return {"message": "Notification marked as read.", "id": notification_id}


@router.post("/read-all")
def mark_all_notifications_read(user: dict[str, Any] = Depends(authenticate_request)) -> dict[str, Any]:
    """Mark all visible notifications as read for the current user."""
    role = user["role"]
    user_id = user["id"]
    now = utc_now_iso()

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT n.id
            FROM notifications n
            LEFT JOIN notification_reads nr ON nr.notification_id = n.id AND nr.user_id = ?
            WHERE nr.user_id IS NULL
              AND (n.target_role = 'all' OR n.target_role = ?)
            """,
            (user_id, role),
        ).fetchall()

        conn.executemany(
            "INSERT OR IGNORE INTO notification_reads (notification_id, user_id, read_at) VALUES (?, ?, ?)",
            [(r["id"], user_id, now) for r in rows],
        )
        conn.commit()
    return {"message": "All notifications marked as read.", "marked_count": len(rows)}
