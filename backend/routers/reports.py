"""Reporting, analytics, schedule-change log, security audit log, and CSV export endpoints."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from backend.config import DAYS_OF_WEEK, STANDARD_SLOTS
from backend.db import get_connection
from backend.security import authenticate_request, require_roles
from backend.validation import time_to_minutes

router = APIRouter(prefix="/api/reports", tags=["Reports & Analytics"])


@router.get("/summary")
def get_analytics_summary(
    semester: int | None = Query(default=None, ge=1, le=8),
    batch_section: str | None = Query(default=None),
    instructor_id: int | None = Query(default=None),
    user: dict[str, Any] = Depends(authenticate_request),
) -> dict[str, Any]:
    """Compute class totals, status breakdowns, workload distributions, conflicts, and unscheduled slots."""
    is_coordinator = user["role"] == "coordinator"

    with get_connection() as conn:
        where = ["1=1"]
        params: list[Any] = []
        if not is_coordinator:
            where.append("is_published = 1")
        if semester is not None:
            where.append("semester = ?")
            params.append(semester)
        if batch_section and batch_section != "All":
            where.append("batch_section = ?")
            params.append(batch_section)
        if instructor_id:
            where.append("instructor_id = ?")
            params.append(instructor_id)

        rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM routines WHERE {' AND '.join(where)}",
                params,
            ).fetchall()
        ]

        total = len(rows)
        published = sum(1 for r in rows if r["is_published"] == 1)
        drafts = sum(1 for r in rows if r["is_published"] == 0)
        scheduled = sum(1 for r in rows if r["status"] == "Scheduled")
        rescheduled = sum(1 for r in rows if r["status"] == "Rescheduled")
        cancelled = sum(1 for r in rows if r["status"] == "Cancelled")
        extra_classes = sum(1 for r in rows if r["status"] == "Extra Class")
        online_count = sum(1 for r in rows if r["delivery_mode"] == "Online")
        offline_count = sum(1 for r in rows if r["delivery_mode"] != "Online")

        instructor_load: dict[str, dict[str, Any]] = {}
        section_load: dict[str, dict[str, Any]] = {}
        day_load: dict[str, int] = {d: 0 for d in DAYS_OF_WEEK}

        for r in rows:
            inst_key = r["instructor_name"]
            if inst_key not in instructor_load:
                instructor_load[inst_key] = {
                    "instructor_id": r["instructor_id"],
                    "instructor_name": inst_key,
                    "active_classes": 0,
                    "cancelled": 0,
                    "total_hours": 0.0,
                }
            if r["status"] == "Cancelled":
                instructor_load[inst_key]["cancelled"] += 1
            else:
                instructor_load[inst_key]["active_classes"] += 1
                hrs = (time_to_minutes(r["end_time"]) - time_to_minutes(r["start_time"])) / 60.0
                instructor_load[inst_key]["total_hours"] = round(
                    instructor_load[inst_key]["total_hours"] + hrs, 2
                )
                day_load[r["day_of_week"]] = day_load.get(r["day_of_week"], 0) + 1

            sec_key = r["batch_section"]
            if sec_key not in section_load:
                section_load[sec_key] = {
                    "batch_section": sec_key,
                    "scheduled": 0,
                    "rescheduled": 0,
                    "cancelled": 0,
                    "extra": 0,
                    "total": 0,
                }
            section_load[sec_key]["total"] += 1
            if r["status"] == "Scheduled":
                section_load[sec_key]["scheduled"] += 1
            elif r["status"] == "Rescheduled":
                section_load[sec_key]["rescheduled"] += 1
            elif r["status"] == "Cancelled":
                section_load[sec_key]["cancelled"] += 1
            elif r["status"] == "Extra Class":
                section_load[sec_key]["extra"] += 1

        all_active = [
            dict(r)
            for r in conn.execute("SELECT * FROM routines WHERE status != 'Cancelled'").fetchall()
        ]
        conflict_pairs: list[dict[str, Any]] = []
        for i in range(len(all_active)):
            for j in range(i + 1, len(all_active)):
                a, b = all_active[i], all_active[j]
                if a["day_of_week"] != b["day_of_week"]:
                    continue
                if a["specific_date"] and b["specific_date"] and a["specific_date"] != b["specific_date"]:
                    continue
                same_inst = a["instructor_id"] == b["instructor_id"]
                same_batch_sem = a["batch_id"] == b["batch_id"] and a["semester"] == b["semester"]
                if not (same_inst or same_batch_sem):
                    continue
                a_s, a_e = time_to_minutes(a["start_time"]), time_to_minutes(a["end_time"])
                b_s, b_e = time_to_minutes(b["start_time"]), time_to_minutes(b["end_time"])
                if a_s < b_e and a_e > b_s:
                    conflict_pairs.append(
                        {
                            "day_of_week": a["day_of_week"],
                            "routine_a": f"Sem {a['semester']} {a['course_code']} ({a['batch_section']} {a['start_time']}-{a['end_time']})",
                            "routine_b": f"Sem {b['semester']} {b['course_code']} ({b['batch_section']} {b['start_time']}-{b['end_time']})",
                        }
                    )

        batches = [
            r["name"] for r in conn.execute("SELECT name FROM batches ORDER BY name").fetchall()
        ]
        if batch_section and batch_section != "All":
            batches = [b for b in batches if b == batch_section]

        target_sem = semester if semester is not None else user.get("semester", 1)
        unscheduled_summary: list[dict[str, Any]] = []
        for b_name in batches:
            b_rows = [
                r for r in all_active
                if r["batch_section"] == b_name
                and r["semester"] == target_sem
                and (is_coordinator or r["is_published"] == 1)
            ]
            free_slots: list[dict[str, str]] = []
            for day in DAYS_OF_WEEK[:5]:
                day_rows = [r for r in b_rows if r["day_of_week"] == day]
                for slot_s, slot_e in STANDARD_SLOTS:
                    s_m, e_m = time_to_minutes(slot_s), time_to_minutes(slot_e)
                    occupied = any(
                        s_m < time_to_minutes(dr["end_time"]) and e_m > time_to_minutes(dr["start_time"])
                        for dr in day_rows
                    )
                    if not occupied:
                        free_slots.append({"day_of_week": day, "slot": f"{slot_s}-{slot_e}"})
            unscheduled_summary.append(
                {
                    "batch_section": b_name,
                    "semester": target_sem,
                    "free_slot_count": len(free_slots),
                    "sample_free_slots": free_slots[:6],
                }
            )

    return {
        "totals": {
            "total": total,
            "published": published,
            "drafts": drafts,
            "scheduled": scheduled,
            "rescheduled": rescheduled,
            "cancelled": cancelled,
            "extra_classes": extra_classes,
            "online": online_count,
            "offline": offline_count,
            "active_conflicts": len(conflict_pairs),
        },
        "day_distribution": [{"day": d, "count": day_load[d]} for d in DAYS_OF_WEEK],
        "instructor_workload": sorted(instructor_load.values(), key=lambda x: x["active_classes"], reverse=True),
        "section_summary": sorted(section_load.values(), key=lambda x: x["batch_section"]),
        "conflicts": conflict_pairs,
        "unscheduled_slots": unscheduled_summary,
    }


@router.get("/changes")
def get_schedule_changes(
    limit: int = Query(default=60, ge=1, le=200),
    user: dict[str, Any] = Depends(authenticate_request),
) -> dict[str, Any]:
    """Return structured routine change history log."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT h.id, h.routine_id, h.action, h.changed_by, h.changed_by_name,
                   h.previous_data, h.new_data, h.reason, h.created_at,
                   r.semester, r.course_code, r.course_name, r.batch_section
            FROM routine_history h
            LEFT JOIN routines r ON r.id = h.routine_id
            ORDER BY h.created_at DESC, h.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/audit-logs")
def get_audit_logs(
    action: str | None = Query(default=None),
    role: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    user: dict[str, Any] = Depends(require_roles("coordinator")),
) -> dict[str, Any]:
    """Return security and routine audit log (Coordinator only)."""
    query = "SELECT id, user_id, username, role, action, details, ip_address, created_at FROM audit_logs WHERE 1=1"
    params: list[Any] = []
    if action and action != "All":
        query += " AND action = ?"
        params.append(action)
    if role and role != "All":
        query += " AND role = ?"
        params.append(role)
    query += " ORDER BY created_at DESC, id DESC LIMIT ?"
    params.append(limit)

    with get_connection() as conn:
        rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    return {"count": len(rows), "items": rows}


@router.get("/export/csv")
def export_routines_csv(
    semester: int | None = Query(default=None, ge=1, le=8),
    batch_section: str | None = Query(default=None),
    instructor_id: int | None = Query(default=None),
    day_of_week: str | None = Query(default=None),
    user: dict[str, Any] = Depends(authenticate_request),
) -> StreamingResponse:
    """Export filtered section-wise or instructor-wise weekly timetable as CSV."""
    is_coordinator = user["role"] == "coordinator"
    query = "SELECT * FROM routines WHERE 1=1"
    params: list[Any] = []

    if not is_coordinator:
        query += " AND is_published = 1"
    if semester is not None:
        query += " AND semester = ?"
        params.append(semester)
    if batch_section and batch_section != "All":
        query += " AND batch_section = ?"
        params.append(batch_section)
    if instructor_id:
        query += " AND instructor_id = ?"
        params.append(instructor_id)
    if day_of_week and day_of_week != "All":
        query += " AND day_of_week = ?"
        params.append(day_of_week)

    day_order = "CASE day_of_week " + " ".join(
        f"WHEN '{d}' THEN {idx}" for idx, d in enumerate(DAYS_OF_WEEK)
    ) + " ELSE 99 END"
    query += f" ORDER BY semester ASC, {day_order}, start_time ASC, batch_section ASC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "ID",
            "Semester",
            "Day",
            "Specific Date",
            "Start Time",
            "End Time",
            "Batch/Section",
            "Course Code",
            "Course Name",
            "Instructor",
            "Mode",
            "Room / Meeting Link",
            "Status",
            "Published",
            "Notes",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r["id"],
                f"Sem {r['semester']}",
                r["day_of_week"],
                r["specific_date"] or "Weekly",
                r["start_time"],
                r["end_time"],
                r["batch_section"],
                r["course_code"],
                r["course_name"],
                r["instructor_name"],
                r["delivery_mode"],
                r["room_or_meeting_link"],
                r["status"],
                "Published" if r["is_published"] == 1 else "Draft",
                r["notes"] or "",
            ]
        )

    buffer.seek(0)
    filename = "classflow_routine"
    if semester is not None:
        filename += f"_sem{semester}"
    if batch_section and batch_section != "All":
        filename += f"_{batch_section}"
    filename += ".csv"

    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
