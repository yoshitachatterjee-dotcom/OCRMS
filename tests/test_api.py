"""End-to-end API tests for ClassFlow Online Class Routine Management System."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_classflow.db"
    monkeypatch.setenv("CLASSFLOW_DB_PATH", str(db_file))
    monkeypatch.setenv("CLASSFLOW_SESSION_TIMEOUT_MINUTES", "15")

    from backend.app import app

    with TestClient(app) as test_client:
        yield test_client


def _register(
    client: TestClient,
    *,
    username: str,
    password: str,
    role: str,
    semester: int,
    email: str | None = None,
) -> dict:
    res = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": email,
            "password": password,
            "role": role,
            "semester": semester,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _login(client: TestClient, identifier: str, password: str, semester: int) -> str:
    res = client.post(
        "/api/auth/login",
        json={"username": identifier, "password": password, "semester": semester},
    )
    assert res.status_code == 200, res.text
    return res.json()["token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_classflow_branding_and_no_pregiven_credentials(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "app": "ClassFlow"}

    home = client.get("/")
    assert home.status_code == 200
    assert "ClassFlow" in home.text
    assert "TMSL" not in home.text
    assert "Techno Main Salt Lake" not in home.text
    assert "demo-chip" not in home.text
    assert "Aarav Chatterjee" not in home.text

    # No pre-given users exist in database on fresh start
    db_path = os.environ["CLASSFLOW_DB_PATH"]
    with sqlite3.connect(db_path) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        assert cnt == 0


def test_registration_login_and_duplicate_checks(client: TestClient) -> None:
    # Register Student (without email), Teacher (with email), Coordinator (with email)
    _register(client, username="stu_user", password="Password@1", role="student", semester=3)
    _register(
        client,
        username="teach_user",
        email="teach@classflow.edu",
        password="Password@2",
        role="teacher",
        semester=5,
    )
    _register(
        client,
        username="coord_user",
        email="coord@classflow.edu",
        password="Password@3",
        role="coordinator",
        semester=1,
    )

    # Duplicate username / email rejected
    dup_u = client.post(
        "/api/auth/register",
        json={"username": "stu_user", "password": "Password@1", "role": "student", "semester": 3},
    )
    assert dup_u.status_code == 409
    dup_e = client.post(
        "/api/auth/register",
        json={
            "username": "other_teach",
            "email": "teach@classflow.edu",
            "password": "Password@2",
            "role": "teacher",
            "semester": 5,
        },
    )
    assert dup_e.status_code == 409

    # Login with username + semester (student)
    stu_tok = _login(client, "stu_user", "Password@1", 3)
    assert client.get("/api/auth/me", headers=_headers(stu_tok)).json()["user"]["semester"] == 3

    # Login with email + semester (teacher)
    teach_tok = _login(client, "teach@classflow.edu", "Password@2", 6)
    assert client.get("/api/auth/me", headers=_headers(teach_tok)).json()["user"]["semester"] == 6

    # Login missing semester fails validation
    bad_sem = client.post(
        "/api/auth/login",
        json={"username": "stu_user", "password": "Password@1", "semester": 9},
    )
    assert bad_sem.status_code == 422


def test_strict_role_based_portal_hierarchy_and_audit(client: TestClient) -> None:
    _register(client, username="stu_role", password="Password@1", role="student", semester=2)
    _register(client, username="teach_role", password="Password@2", role="teacher", semester=4)
    _register(client, username="coord_role", password="Password@3", role="coordinator", semester=5)

    stu_tok = _login(client, "stu_role", "Password@1", 2)
    teach_tok = _login(client, "teach_role", "Password@2", 4)
    coord_tok = _login(client, "coord_role", "Password@3", 5)

    # Student: Student portal OK, Teacher & Coordinator blocked
    assert client.get("/api/portals/student", headers=_headers(stu_tok)).status_code == 200
    assert client.get("/api/portals/teacher", headers=_headers(stu_tok)).status_code == 403
    assert client.get("/api/portals/coordinator", headers=_headers(stu_tok)).status_code == 403

    # Teacher: Student & Teacher portals OK, Coordinator blocked
    assert client.get("/api/portals/student", headers=_headers(teach_tok)).status_code == 200
    assert client.get("/api/portals/teacher", headers=_headers(teach_tok)).status_code == 200
    assert client.get("/api/portals/coordinator", headers=_headers(teach_tok)).status_code == 403
    assert client.get("/api/reports/audit-logs", headers=_headers(teach_tok)).status_code == 403

    # Coordinator: All 3 portals OK + Audit Log OK
    assert client.get("/api/portals/student", headers=_headers(coord_tok)).status_code == 200
    assert client.get("/api/portals/teacher", headers=_headers(coord_tok)).status_code == 200
    assert client.get("/api/portals/coordinator", headers=_headers(coord_tok)).status_code == 200

    audit = client.get("/api/reports/audit-logs", headers=_headers(coord_tok))
    assert audit.status_code == 200
    actions = {item["action"] for item in audit.json()["items"]}
    assert {"USER_REGISTER", "LOGIN_SUCCESS", "UNAUTHORIZED_ACCESS"}.issubset(actions)


def test_all_eight_semesters_and_all_batches_populated(client: TestClient) -> None:
    _register(client, username="c_sem", password="Password@3", role="coordinator", semester=1)
    coord_tok = _login(client, "c_sem", "Password@3", 1)
    hdrs = _headers(coord_tok)

    batches = client.get("/api/batches", headers=hdrs).json()["items"]
    assert len(batches) >= 4
    batch_names = [b["name"] for b in batches]

    # Verify routines exist for every semester 1..8 and every seeded batch with zero conflicts
    for sem in range(1, 9):
        for b_name in batch_names:
            resp = client.get(f"/api/routines?semester={sem}&batch_section={b_name}", headers=hdrs)
            assert resp.status_code == 200
            assert resp.json()["count"] >= 3, f"Expected routines for Sem {sem} {b_name}"

    summary = client.get("/api/reports/summary", headers=hdrs).json()
    assert summary["totals"]["active_conflicts"] == 0


def test_coordinator_batch_instructor_and_class_crud_with_clashes(client: TestClient) -> None:
    _register(client, username="c_crud", password="Password@3", role="coordinator", semester=7)
    _register(client, username="s_crud", password="Password@1", role="student", semester=7)
    coord_tok = _login(client, "c_crud", "Password@3", 7)
    stu_tok = _login(client, "s_crud", "Password@1", 7)
    c_hdrs = _headers(coord_tok)
    s_hdrs = _headers(stu_tok)

    # Add a new Batch and a new Instructor
    b_res = client.post(
        "/api/batches",
        json={"name": "AIML-A", "department": "CSE", "student_count": 55},
        headers=c_hdrs,
    )
    assert b_res.status_code == 201
    new_batch_id = b_res.json()["item"]["id"]

    i_res = client.post(
        "/api/instructors",
        json={
            "full_name": "Prof. Vikram Roy",
            "email": "vikram@classflow.edu",
            "department": "CSE",
            "designation": "Assistant Professor",
        },
        headers=c_hdrs,
    )
    assert i_res.status_code == 201
    new_inst_id = i_res.json()["item"]["id"]

    # Student cannot add batch/instructor
    assert (
        client.post(
            "/api/batches",
            json={"name": "TEST-X", "department": "IT", "student_count": 40},
            headers=s_hdrs,
        ).status_code
        == 403
    )

    # Create a class in Sem 7 for AIML-A
    c1 = client.post(
        "/api/routines",
        json={
            "semester": 7,
            "course_id": 25,
            "instructor_id": new_inst_id,
            "batch_id": new_batch_id,
            "day_of_week": "Monday",
            "start_time": "10:30",
            "end_time": "11:30",
            "delivery_mode": "Online",
            "room_or_meeting_link": "https://meet.google.com/classflow-aiml-7",
            "status": "Scheduled",
            "is_published": False,
        },
        headers=c_hdrs,
    )
    assert c1.status_code == 201
    rid = c1.json()["item"]["id"]

    # Draft hidden from student until published
    assert all(r["id"] != rid for r in client.get("/api/routines?semester=7", headers=s_hdrs).json()["items"])
    assert client.post(f"/api/routines/{rid}/publish", json={"is_published": True}, headers=c_hdrs).status_code == 200
    assert any(r["id"] == rid for r in client.get("/api/routines?semester=7", headers=s_hdrs).json()["items"])

    # Clash detection: same instructor in Sem 2 at overlapping time
    clash_inst = client.post(
        "/api/routines",
        json={
            "semester": 2,
            "course_id": 5,
            "instructor_id": new_inst_id,
            "batch_id": 1,
            "day_of_week": "Monday",
            "start_time": "10:45",
            "end_time": "11:45",
            "delivery_mode": "Online",
            "room_or_meeting_link": "https://zoom.us/j/11223344",
            "status": "Scheduled",
            "is_published": True,
        },
        headers=c_hdrs,
    )
    assert clash_inst.status_code == 409

    # Reschedule, Cancel, then clean deletion of Instructor and Batch (cascades cleanly)
    assert (
        client.post(
            f"/api/routines/{rid}/reschedule",
            json={
                "day_of_week": "Tuesday",
                "start_time": "14:00",
                "end_time": "15:00",
                "delivery_mode": "Online",
                "room_or_meeting_link": "https://zoom.us/j/55667788",
                "reason": "Moved to Tuesday afternoon",
            },
            headers=c_hdrs,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/routines/{rid}/cancel",
            json={"reason": "Departmental seminar"},
            headers=c_hdrs,
        ).status_code
        == 200
    )

    del_inst = client.delete(f"/api/instructors/{new_inst_id}", headers=c_hdrs)
    assert del_inst.status_code == 200
    assert del_inst.json()["removed_routines"] == 1

    del_batch = client.delete(f"/api/batches/{new_batch_id}", headers=c_hdrs)
    assert del_batch.status_code == 200


def test_session_timeout_reauth_and_csv_export(client: TestClient) -> None:
    _register(client, username="timeout_u", password="Password@1", role="student", semester=4)
    tok = _login(client, "timeout_u", "Password@1", 4)

    db_path = os.environ["CLASSFLOW_DB_PATH"]
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE sessions SET last_active_at = ? WHERE token = ?", (old_ts, tok))
        conn.commit()

    exp = client.get("/api/routines", headers=_headers(tok))
    assert exp.status_code == 401
    assert exp.json()["detail"]["code"] == "SESSION_EXPIRED"

    reauth = client.post(
        "/api/auth/reauth",
        json={"username": "timeout_u", "password": "Password@1", "semester": 4},
    )
    assert reauth.status_code == 200
    new_tok = reauth.json()["token"]

    csv_resp = client.get("/api/reports/export/csv?semester=4&batch_section=CSE-A", headers=_headers(new_tok))
    assert csv_resp.status_code == 200
    assert "Sem 4" in csv_resp.text
