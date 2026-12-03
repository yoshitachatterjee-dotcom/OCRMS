# ClassFlow — Online Class Routine Management System

**ClassFlow** is a complete, responsive **Online Class Routine Management System** built with a modern web frontend, FastAPI REST API backend, auto-initialized SQLite relational database covering **1st through 8th Semesters**, and a standalone Windows `.exe` executable (`dist/ClassFlow.exe`).

---

## Project Structure

```text
Online Routine Management/
├── backend/
│   ├── app.py                  # FastAPI application, static frontend serving & safe error handlers
│   ├── config.py               # Runtime & PyInstaller-safe path resolution, semesters & slot constants
│   ├── db.py                   # SQLite connection helper, schema execution & Sem 1-8 seeding
│   ├── security.py             # PBKDF2-HMAC-SHA256 hashing, session timeout, RBAC & audit logging
│   ├── validation.py           # Time-range, date, meeting URL & instructor/batch clash detection
│   └── routers/
│       ├── auth.py             # Account registration, semester-bound login, re-auth & logout
│       ├── portals.py          # Strict portal access gates + Coordinator batch & instructor CRUD
│       ├── routines.py         # Sem 1-8 routine CRUD, reschedule, cancel, publish/draft & conflicts
│       ├── notifications.py    # Persistent in-app alert feed & per-user read tracking
│       └── reports.py          # Analytics summary, change logs, security audit logs & CSV export
├── database/
│   ├── schema.sql              # Normalized SQLite schema with FKs, constraints & indexes
│   └── seed.sql                # Academic batches, instructors & courses across Semesters 1-8
├── frontend/
│   ├── index.html              # Login-first SPA shell, Student/Teacher/Coordinator portals & modals
│   ├── css/styles.css          # Desktop timetable grid, mobile cards & @media print styles
│   └── js/
│       ├── api.js              # Fetch client with in-memory bearer auth & session-expiry handling
│       ├── ui.js               # Escaping, semester formatting, live class detector & confirm dialogs
│       └── app.js              # Auth flows, strict portal routing, student prompt & management UI
├── packaging/
│   ├── classflow.spec          # PyInstaller spec bundling frontend, SQL files & FastAPI server
│   └── build_exe.ps1           # Windows PowerShell script to build dist/ClassFlow.exe
├── tests/
│   └── test_api.py             # Automated end-to-end API & workflow test suite
├── launcher.py                 # Entrypoint for both source execution & standalone .exe
└── requirements.txt            # Python dependencies
```

---

## First-Run Onboarding (Account Creation & Login)

- ClassFlow **always opens on the User Login page** with **no pre-given or hardcoded user credentials**.
- Anyone can register via the **Create Account** tab by choosing:
  - **Role:** `Student`, `Teacher`, or `Coordinator`
  - **Semester:** `1st Semester` through `8th Semester`
  - **Username**, **Email (Optional)**, and **Password** (hashed with PBKDF2-HMAC-SHA256, 200,000 iterations)
- Sign in on the **Sign In** tab using **Semester (`1st`–`8th`)**, **Username or Email**, and **Password**.

---

## Role-Based Portal Access Hierarchy

- **Student:** Accesses **Student Portal** only. Prompts dynamically for **Name**, **Batch**, and **Semester** (pre-filled from login semester, no pre-given student name), then renders the personalized timetable. Blocked (`403 Forbidden`) from Teacher and Coordinator Portals.
- **Teacher:** Accesses **Teacher Portal** and may also open **Student Portal**. Blocked (`403 Forbidden`) from Coordinator Portal.
- **Coordinator:** Full access to **Coordinator Portal**, **Teacher Portal**, and **Student Portal**, including adding/deleting **Batches**, **Instructors**, and **Classes/Routines** across all semesters (1st–8th) and batches, plus security audit logs.

---

## Running from Source (Development)

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -r requirements.txt

# 3. Launch ClassFlow (starts FastAPI + SQLite and opens your browser)
python launcher.py
```

Optional flags:
- `python launcher.py --port 8080` — choose a preferred local port.
- `python launcher.py --no-browser` — start server without launching a browser window.

Run automated tests:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Building & Running `ClassFlow.exe`

1. Ensure dependencies (including `pyinstaller`) are installed in `.venv`:
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. Run the build script from PowerShell:
   ```powershell
   .\packaging\build_exe.ps1
   ```
3. The standalone executable is generated at:
   ```text
   dist\ClassFlow.exe
   ```
4. **Running `ClassFlow.exe`:**
   - Double-click `dist\ClassFlow.exe` (or run it from terminal).
   - It automatically initializes `dist\data\classflow.db` with batches, instructors, and 1st–8th semester routines, starts the server on `http://127.0.0.1:8000` (auto-selecting an open port if busy), and opens the **ClassFlow** Login page in your default browser.
