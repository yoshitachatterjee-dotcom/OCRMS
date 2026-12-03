"""Server-side validation and timetable conflict detection for ClassFlow."""

from __future__ import annotations

import re
import sqlite3
from datetime import date
from typing import Any
from urllib.parse import urlparse

from backend.config import DAYS_OF_WEEK, SEMESTERS

TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
URL_LIKE_PATTERN = re.compile(r"^(https?://|ftp://|www\.|[a-zA-Z0-9-]+://)", re.IGNORECASE)
DOMAIN_HINT_PATTERN = re.compile(r"\.(com|us|org|net|edu|in|io|gov|meet|zoom|teams)\b", re.IGNORECASE)

VALID_STATUSES = ("Scheduled", "Rescheduled", "Cancelled", "Extra Class")
VALID_MODES = ("Online", "Offline", "Hybrid")


def validate_semester(semester: int) -> int:
    """Validate semester is an integer between 1 and 8."""
    if not isinstance(semester, int) or semester not in SEMESTERS:
        raise ValueError("Semester must be between 1 and 8.")
    return semester


def time_to_minutes(hhmm: str) -> int:
    """Convert HH:MM 24-hour string into minutes since midnight after strict regex check."""
    if not isinstance(hhmm, str):
        raise ValueError("Time must be a string in HH:MM format.")
    match = TIME_PATTERN.match(hhmm.strip())
    if not match:
        raise ValueError(f"Invalid time '{hhmm}'. Use 24-hour HH:MM format (e.g., 09:30, 14:00).")
    hours, minutes = int(match.group(1)), int(match.group(2))
    return hours * 60 + minutes


def validate_time_range(start_time: str, end_time: str) -> tuple[str, str]:
    """Ensure start_time and end_time are valid HH:MM strings with end_time strictly greater than start_time."""
    start_clean = (start_time or "").strip()
    end_clean = (end_time or "").strip()
    start_min = time_to_minutes(start_clean)
    end_min = time_to_minutes(end_clean)
    if end_min <= start_min:
        raise ValueError("End time must be strictly after start time.")
    if end_min - start_min < 15:
        raise ValueError("Class duration must be at least 15 minutes.")
    if start_min < 7 * 60 or end_min > 21 * 60:
        raise ValueError("Classes must be scheduled between 07:00 and 21:00.")
    return start_clean, end_clean


def validate_day_and_date(day_of_week: str, specific_date: str | None) -> tuple[str, str | None]:
    """Validate day_of_week and optional ISO specific_date (ensuring weekday consistency if provided)."""
    day_clean = (day_of_week or "").strip()
    if day_clean not in DAYS_OF_WEEK:
        raise ValueError(f"Day must be one of: {', '.join(DAYS_OF_WEEK)}.")

    date_clean = specific_date.strip() if isinstance(specific_date, str) and specific_date.strip() else None
    if date_clean is not None:
        try:
            parsed = date.fromisoformat(date_clean)
        except ValueError as exc:
            raise ValueError("Specific date must be in YYYY-MM-DD format.") from exc
        actual_day = parsed.strftime("%A")
        if actual_day == "Sunday":
            raise ValueError("Specific date falls on a Sunday, which is outside Monday–Saturday academic days.")
        if actual_day != day_clean:
            raise ValueError(
                f"Specific date {date_clean} is a {actual_day}, which does not match selected day '{day_clean}'."
            )
    return day_clean, date_clean


def is_valid_http_url(value: str) -> bool:
    """Validate strict http/https URL with a valid network host."""
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    if not parsed.netloc or ("." not in parsed.netloc and "localhost" not in parsed.netloc):
        return False
    if any(ch.isspace() for ch in value):
        return False
    return True


def validate_room_or_link(delivery_mode: str, room_or_meeting_link: str) -> str:
    """Validate meeting URL for Online/Hybrid or URL-like strings, and physical room labels for Offline."""
    mode = (delivery_mode or "Online").strip()
    if mode not in VALID_MODES:
        raise ValueError(f"Delivery mode must be one of: {', '.join(VALID_MODES)}.")

    raw = (room_or_meeting_link or "").strip()
    if not raw:
        raise ValueError("Room number or meeting link is required.")

    looks_like_url = bool(URL_LIKE_PATTERN.search(raw) or DOMAIN_HINT_PATTERN.search(raw))
    if mode == "Online" or looks_like_url:
        if not is_valid_http_url(raw):
            raise ValueError(
                "Online meeting link must be a valid URL starting with http:// or https:// (e.g., https://meet.google.com/abc-defg-hij)."
            )
    elif len(raw) < 2 or len(raw) > 120:
        raise ValueError("Room label must be between 2 and 120 characters.")
    return raw


def detect_conflicts(
    conn: sqlite3.Connection,
    *,
    semester: int,
    day_of_week: str,
    specific_date: str | None,
    start_time: str,
    end_time: str,
    instructor_id: int,
    batch_id: int,
    exclude_routine_id: int | None = None,
) -> list[dict[str, Any]]:
    """
    Detect overlapping non-cancelled classes on the same day/date for either:
    - the same instructor (across all semesters), or
    - the same batch/section within the same semester.
    """
    new_start = time_to_minutes(start_time)
    new_end = time_to_minutes(end_time)

    query = """
        SELECT id, semester, course_code, course_name, instructor_id, instructor_name,
               batch_id, batch_section, day_of_week, specific_date,
               start_time, end_time, status, is_published
        FROM routines
        WHERE day_of_week = ?
          AND status != 'Cancelled'
          AND (instructor_id = ? OR (batch_id = ? AND semester = ?))
    """
    params: list[Any] = [day_of_week, instructor_id, batch_id, semester]
    if exclude_routine_id is not None:
        query += " AND id != ?"
        params.append(exclude_routine_id)

    rows = conn.execute(query, params).fetchall()
    conflicts: list[dict[str, Any]] = []

    for row in rows:
        existing_date = row["specific_date"]
        if specific_date is not None and existing_date is not None and specific_date != existing_date:
            continue

        ex_start = time_to_minutes(row["start_time"])
        ex_end = time_to_minutes(row["end_time"])

        if new_start < ex_end and new_end > ex_start:
            is_inst = row["instructor_id"] == instructor_id
            is_batch = row["batch_id"] == batch_id and row["semester"] == semester
            reasons: list[str] = []
            if is_inst:
                reasons.append(f"Instructor {row['instructor_name']} is busy (Sem {row['semester']})")
            if is_batch:
                reasons.append(f"Batch {row['batch_section']} (Sem {row['semester']}) already has a class")

            date_note = f" on {existing_date}" if existing_date else " (Weekly)"
            conflicts.append(
                {
                    "routine_id": row["id"],
                    "conflict_type": "both"
                    if (is_inst and is_batch)
                    else ("instructor_clash" if is_inst else "batch_clash"),
                    "semester": row["semester"],
                    "course_code": row["course_code"],
                    "course_name": row["course_name"],
                    "instructor_name": row["instructor_name"],
                    "batch_section": row["batch_section"],
                    "day_of_week": row["day_of_week"],
                    "specific_date": row["specific_date"],
                    "start_time": row["start_time"],
                    "end_time": row["end_time"],
                    "status": row["status"],
                    "message": (
                        f"{' & '.join(reasons)}{date_note}: "
                        f"{row['course_code']} ({row['start_time']}–{row['end_time']}, {row['status']})."
                    ),
                }
            )

    return conflicts
