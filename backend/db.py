"""SQLite connection management, schema initialization, and Sem 1-8 academic seeding for ClassFlow."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from backend.config import DAYS_OF_WEEK, SCHEMA_PATH, SEED_SQL_PATH, SEMESTERS, STANDARD_SLOTS, get_db_path
from backend.security import utc_now_iso
from backend.validation import detect_conflicts


def open_connection() -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys and WAL enabled."""
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path), timeout=15.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Context manager yielding a SQLite connection and ensuring clean close."""
    conn = open_connection()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Initialize SQLite schema and populate Sem 1-8 academic catalog & routines on first run."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    seed_sql = SEED_SQL_PATH.read_text(encoding="utf-8")

    with get_connection() as conn:
        conn.executescript(schema_sql)
        conn.executescript(seed_sql)

        seeded_flag = conn.execute(
            "SELECT COUNT(*) AS cnt FROM audit_logs WHERE action = 'SYSTEM_SEED'"
        ).fetchone()["cnt"]
        if seeded_flag == 0:
            _seed_academic_routines(conn)

        conn.commit()


def _seed_academic_routines(conn: sqlite3.Connection) -> None:
    """
    Populate conflict-free weekly routines for all 8 semesters (1st-8th Sem) across all batches.
    Does NOT create any pre-given student, teacher, or coordinator user login accounts.
    """
    now = utc_now_iso()
    batches = conn.execute("SELECT id, name, department FROM batches ORDER BY id").fetchall()
    instructors = conn.execute("SELECT id, full_name, department FROM instructors ORDER BY id").fetchall()
    courses_by_sem: dict[int, list[sqlite3.Row]] = {s: [] for s in SEMESTERS}
    for c in conn.execute("SELECT id, code, name, department, semester FROM courses ORDER BY id").fetchall():
        courses_by_sem[c["semester"]].append(c)

    meeting_hosts = (
        "https://meet.google.com/classflow",
        "https://zoom.us/j/9482011",
        "https://teams.microsoft.com/l/meetup-join/classflow",
    )

    candidate_slots = [
        (day, start_t, end_t)
        for day in DAYS_OF_WEEK[:5]
        for start_t, end_t in STANDARD_SLOTS[:5]
    ]
    # Add Saturday morning slots for Extra Class entries
    extra_slots = [
        ("Saturday", "09:30", "10:30"),
        ("Saturday", "10:30", "11:30"),
        ("Saturday", "11:30", "12:30"),
        ("Saturday", "14:00", "15:00"),
    ]

    sample_notes = {
        "Scheduled": "Regular interactive lecture session",
        "Rescheduled": "Rescheduled to avoid departmental event overlap",
        "Cancelled": "Cancelled due to academic workshop; make-up scheduled",
        "Extra Class": "Make-up & doubt-clearing session",
    }

    seeded_ids_for_history: list[tuple[int, int, str, str, str, str, str]] = []
    inst_cursor = 0
    slot_cursor = 0

    for sem in SEMESTERS:
        sem_courses = courses_by_sem[sem]
        for b_idx, batch in enumerate(batches):
            # Assign 4 classes per (semester, batch): 3 Mon-Fri + 1 Extra/Special across Mon-Sat
            for c_idx in range(4):
                course = sem_courses[(c_idx + b_idx) % len(sem_courses)]

                if c_idx == 3:
                    # 4th class uses Saturday extra slot or Friday afternoon
                    status_val = "Extra Class" if (sem + b_idx) % 2 == 0 else "Rescheduled"
                    pool = extra_slots if status_val == "Extra Class" else candidate_slots
                else:
                    pool = candidate_slots
                    if c_idx == 2 and (sem + b_idx) % 4 == 1:
                        status_val = "Cancelled"
                    elif c_idx == 1 and (sem + b_idx) % 4 == 2:
                        status_val = "Rescheduled"
                    else:
                        status_val = "Scheduled"

                # Find a guaranteed conflict-free (day, start, end, instructor)
                chosen = None
                for s_offset in range(len(pool)):
                    day, start_t, end_t = pool[(slot_cursor + s_offset) % len(pool)]
                    for i_offset in range(len(instructors)):
                        inst = instructors[(inst_cursor + i_offset) % len(instructors)]
                        conflicts = detect_conflicts(
                            conn,
                            semester=sem,
                            day_of_week=day,
                            specific_date=None,
                            start_time=start_t,
                            end_time=end_t,
                            instructor_id=inst["id"],
                            batch_id=batch["id"],
                        )
                        if not conflicts:
                            chosen = (day, start_t, end_t, inst)
                            slot_cursor += 1
                            inst_cursor += 1
                            break
                    if chosen is not None:
                        break

                if chosen is None:
                    continue

                day, start_t, end_t, inst = chosen
                is_offline = (sem % 2 == 0 and c_idx == 2 and status_val == "Scheduled")
                mode = "Offline" if is_offline else "Online"
                if is_offline:
                    link = f"Block-B Room {100 + sem * 10 + b_idx}"
                else:
                    host = meeting_hosts[(sem + b_idx + c_idx) % len(meeting_hosts)]
                    slug = course["code"].lower().replace("-", "")
                    link = (
                        f"{host}{sem}{b_idx}{c_idx}"
                        if "zoom.us" in host
                        else f"{host}-sem{sem}-{slug}-{batch['name'].lower()}"
                    )

                # Keep 1 draft per odd semester for coordinator publish testing
                is_published = 0 if (c_idx == 2 and b_idx == 3 and sem % 2 == 1 and status_val == "Scheduled") else 1
                notes = sample_notes[status_val] if is_published else "Draft slot pending Coordinator confirmation"

                cur = conn.execute(
                    """
                    INSERT INTO routines (
                        semester, course_id, course_code, course_name,
                        instructor_id, instructor_name,
                        batch_id, batch_section,
                        day_of_week, specific_date, start_time, end_time,
                        delivery_mode, room_or_meeting_link, status, is_published,
                        notes, created_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                    """,
                    (
                        sem,
                        course["id"],
                        course["code"],
                        course["name"],
                        inst["id"],
                        inst["full_name"],
                        batch["id"],
                        batch["name"],
                        day,
                        start_t,
                        end_t,
                        mode,
                        link,
                        status_val,
                        is_published,
                        notes,
                        now,
                        now,
                    ),
                )
                rid = int(cur.lastrowid)
                if is_published == 1 and status_val in ("Rescheduled", "Cancelled", "Extra Class") and len(seeded_ids_for_history) < 8:
                    seeded_ids_for_history.append(
                        (rid, sem, course["code"], course["name"], batch["name"], status_val, f"{day} {start_t}-{end_t}")
                    )

    for rid, sem, code, cname, bname, st, slot_str in seeded_ids_for_history:
        action = "RESCHEDULE" if st == "Rescheduled" else ("CANCEL" if st == "Cancelled" else "EXTRA_CLASS")
        cat = "rescheduled" if st == "Rescheduled" else ("cancelled" if st == "Cancelled" else "extra_class")
        conn.execute(
            """
            INSERT INTO routine_history (routine_id, action, changed_by, changed_by_name, previous_data, new_data, reason, created_at)
            VALUES (?, ?, NULL, 'ClassFlow Scheduler', NULL, ?, ?, ?)
            """,
            (rid, action, json.dumps({"semester": sem, "status": st, "slot": slot_str}), sample_notes[st], now),
        )
        conn.execute(
            """
            INSERT INTO notifications (routine_id, semester, target_role, target_batch, title, message, category, created_by, created_at)
            VALUES (?, ?, 'all', ?, ?, ?, ?, NULL, ?)
            """,
            (
                rid,
                sem,
                bname,
                f"{st}: {code} (Sem {sem} • {bname})",
                f"{cname} for {bname} (Sem {sem}) is marked {st} on {slot_str}.",
                cat,
                now,
            ),
        )

    conn.execute(
        """
        INSERT INTO audit_logs (user_id, username, role, action, details, ip_address, created_at)
        VALUES (NULL, 'system', 'coordinator', 'SYSTEM_SEED', 'Initialized ClassFlow database with batches, instructors, and Sem 1-8 routines.', '127.0.0.1', ?)
        """,
        (now,),
    )
