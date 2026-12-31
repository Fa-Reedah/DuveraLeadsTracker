from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

try:
    from .seed_tasks import TASKS
except ImportError:
    from seed_tasks import TASKS

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT.parent / ".env")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
DB_PATH = Path(os.getenv("DUVERA_DB_PATH", str(ROOT / "data" / "duvera.db")))
if not USE_POSTGRES:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
APP_PASSWORD = os.getenv("APP_PASSWORD", "change-this-before-deploying")
SESSION_SECRET = os.getenv("SESSION_SECRET", "development-only-secret-change-this")
COOKIE_NAME = "duvera_session"
SESSION_DAYS = 14

ALLOWED_STATUSES = ["Identified", "Contacted", "Interested", "Engaged", "Demo requested", "Pilot prospect", "Onboarded", "Not interested"]
ALLOWED_ROLES = ["Class representative", "Course representative", "Departmental executive", "Faculty executive", "Student", "Other"]
ALLOWED_INTEREST = ["Low", "Medium", "High"]
ALLOWED_AMBASSADOR = ["Not considered", "Invited", "Active", "Inactive"]

app = FastAPI(title="Duvéra Campus Tracker API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace("?", "%s"), params)

    def executemany(self, sql, params):
        return self.connection.cursor().executemany(sql.replace("?", "%s"), params)

    def commit(self):
        self.connection.commit()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            self.connection.close()


def db():
    if USE_POSTGRES:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise RuntimeError("PostgreSQL support requires psycopg. Install requirements-postgres.txt.") from exc
        connection = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        return PostgresConnection(connection)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db() -> None:
    auto_id = "BIGSERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    bool_type = "BOOLEAN DEFAULT FALSE" if USE_POSTGRES else "INTEGER DEFAULT 0"
    contact_fk_type = "BIGINT" if USE_POSTGRES else "INTEGER"
    with db() as conn:
        statements = [
            f"""CREATE TABLE IF NOT EXISTS contacts (
                id {auto_id}, name TEXT NOT NULL, phone TEXT DEFAULT '', email TEXT DEFAULT '',
                university TEXT DEFAULT 'FUTA', faculty TEXT DEFAULT '', department TEXT DEFAULT '',
                level TEXT DEFAULT '', role TEXT DEFAULT 'Class representative', status TEXT DEFAULT 'Identified',
                interest_level TEXT DEFAULT 'Medium', source TEXT DEFAULT '', notes TEXT DEFAULT '',
                meaningful_conversation {bool_type}, interest_confirmed {bool_type},
                campus_network_joined {bool_type}, pilot_commitment {bool_type},
                ambassador_status TEXT DEFAULT 'Not considered', referred_by TEXT DEFAULT '',
                first_contact_date TEXT DEFAULT '', last_contacted TEXT DEFAULT '', next_follow_up TEXT DEFAULT '',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            )""",
            f"""CREATE TABLE IF NOT EXISTS activities (
                id {auto_id}, contact_id {contact_fk_type}, activity_type TEXT NOT NULL, title TEXT NOT NULL,
                details TEXT DEFAULT '', happened_at TEXT NOT NULL,
                FOREIGN KEY(contact_id) REFERENCES contacts(id) ON DELETE CASCADE
            )""",
            f"""CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY, day_number INTEGER NOT NULL, due_date TEXT NOT NULL,
                month TEXT NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
                completed {bool_type}, completed_at TEXT DEFAULT ''
            )""",
            "CREATE INDEX IF NOT EXISTS idx_contacts_followup ON contacts(next_follow_up)",
            "CREATE INDEX IF NOT EXISTS idx_contacts_status ON contacts(status)",
            "CREATE INDEX IF NOT EXISTS idx_tasks_due_date ON tasks(due_date)",
        ]
        for statement in statements:
            conn.execute(statement)
        count = conn.execute("SELECT COUNT(*) AS n FROM tasks").fetchone()["n"]
        if count == 0:
            conn.executemany(
                "INSERT INTO tasks (id, day_number, due_date, month, category, title, description) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(t["id"], t["day_number"], t["due_date"], t["month"], t["category"], t["title"], t["description"]) for t in TASKS]
            )
        conn.commit()


@app.on_event("startup")
def startup() -> None:
    init_db()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def make_session() -> str:
    exp = int((datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).timestamp())
    payload = f"{exp}:{secrets.token_urlsafe(16)}"
    sig = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    return f"{_b64(payload.encode())}.{_b64(sig)}"


def valid_session(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        payload = base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)).decode()
        sig = base64.urlsafe_b64decode(sig_b64 + "=" * (-len(sig_b64) % 4))
        expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).digest()
        exp = int(payload.split(":", 1)[0])
        return hmac.compare_digest(sig, expected) and exp > int(datetime.now(timezone.utc).timestamp())
    except Exception:
        return False


def require_auth(request: Request) -> None:
    if not valid_session(request.cookies.get(COOKIE_NAME)):
        raise HTTPException(status_code=401, detail="Please sign in to continue.")


class LoginBody(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=160)
    university: str = Field(default="FUTA", max_length=120)
    faculty: str = Field(default="", max_length=120)
    department: str = Field(default="", max_length=120)
    level: str = Field(default="", max_length=40)
    role: str = "Class representative"
    status: str = "Identified"
    interest_level: str = "Medium"
    source: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=3000)
    meaningful_conversation: bool = False
    interest_confirmed: bool = False
    campus_network_joined: bool = False
    pilot_commitment: bool = False
    ambassador_status: str = "Not considered"
    referred_by: str = Field(default="", max_length=120)
    first_contact_date: str = ""
    last_contacted: str = ""
    next_follow_up: str = ""

    def check_values(self):
        if self.role not in ALLOWED_ROLES:
            raise ValueError("Invalid role")
        if self.status not in ALLOWED_STATUSES:
            raise ValueError("Invalid status")
        if self.interest_level not in ALLOWED_INTEREST:
            raise ValueError("Invalid interest level")
        if self.ambassador_status not in ALLOWED_AMBASSADOR:
            raise ValueError("Invalid ambassador status")


class ActivityIn(BaseModel):
    activity_type: str = Field(default="Note", max_length=40)
    title: str = Field(min_length=1, max_length=160)
    details: str = Field(default="", max_length=3000)
    happened_at: str = ""


class CompleteTaskIn(BaseModel):
    completed: bool


@app.post("/api/login")
def login(body: LoginBody, request: Request, response: Response):
    if not hmac.compare_digest(body.password, APP_PASSWORD):
        raise HTTPException(status_code=401, detail="That password doesn't match.")
    token = make_session()
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, secure=(request.url.scheme == "https"), samesite="lax",
        max_age=SESSION_DAYS * 24 * 60 * 60, path="/"
    )
    return {"authenticated": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"authenticated": False}


@app.get("/api/me")
def me(_: None = Depends(require_auth)):
    return {"authenticated": True, "workspace": "Duvéra Campus"}


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "duvera-campus-tracker"}


def contact_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key in ["meaningful_conversation", "interest_confirmed", "campus_network_joined", "pilot_commitment"]:
        d[key] = bool(d[key])
    return d


@app.get("/api/contacts")
def list_contacts(q: str = "", status: str = "", department: str = "", _: None = Depends(require_auth)):
    sql = "SELECT * FROM contacts WHERE 1=1"
    vals: list = []
    if q.strip():
        term = f"%{q.strip()}%"
        sql += " AND (name LIKE ? OR phone LIKE ? OR department LIKE ? OR faculty LIKE ? OR notes LIKE ?)"
        vals.extend([term, term, term, term, term])
    if status:
        sql += " AND status = ?"
        vals.append(status)
    if department:
        sql += " AND department = ?"
        vals.append(department)
    name_sort = "name ASC" if USE_POSTGRES else "name COLLATE NOCASE ASC"
    sql += f" ORDER BY updated_at DESC, {name_sort}"
    with db() as conn:
        rows = conn.execute(sql, vals).fetchall()
    return [contact_dict(r) for r in rows]


@app.post("/api/contacts")
def create_contact(body: ContactIn, _: None = Depends(require_auth)):
    try:
        body.check_values()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    now = now_iso()
    fields = list(body.model_dump().keys())
    values = body.model_dump()
    values["name"] = values["name"].strip()
    if values.get("status") in ["Interested", "Engaged", "Demo requested", "Pilot prospect", "Onboarded"]:
        values["interest_confirmed"] = True
    if not values["name"]:
        raise HTTPException(status_code=422, detail="Name is required.")
    with db() as conn:
        cur = conn.execute(
            f"INSERT INTO contacts ({', '.join(fields)}, created_at, updated_at) VALUES ({', '.join(['?'] * len(fields))}, ?, ?) RETURNING id",
            [values[f] for f in fields] + [now, now]
        )
        contact_id = cur.fetchone()["id"]
        conn.execute("INSERT INTO activities (contact_id, activity_type, title, details, happened_at) VALUES (?, ?, ?, ?, ?)",
                     (contact_id, "Created", "Contact added", "Added to the campus acquisition tracker.", now))
        row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        conn.commit()
    return contact_dict(row)


@app.get("/api/contacts/{contact_id}")
def get_contact(contact_id: int, _: None = Depends(require_auth)):
    with db() as conn:
        row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Contact not found.")
    return contact_dict(row)


@app.patch("/api/contacts/{contact_id}")
def update_contact(contact_id: int, request: Request, body: dict, _: None = Depends(require_auth)):
    allowed = set(ContactIn.model_fields.keys())
    updates = {k: v for k, v in body.items() if k in allowed}
    if not updates:
        raise HTTPException(status_code=400, detail="No editable fields supplied.")
    if "name" in updates and not str(updates["name"]).strip():
        raise HTTPException(status_code=422, detail="Name is required.")
    if "status" in updates and updates["status"] not in ALLOWED_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid status.")
    if "role" in updates and updates["role"] not in ALLOWED_ROLES:
        raise HTTPException(status_code=422, detail="Invalid role.")
    if "interest_level" in updates and updates["interest_level"] not in ALLOWED_INTEREST:
        raise HTTPException(status_code=422, detail="Invalid interest level.")
    if "ambassador_status" in updates and updates["ambassador_status"] not in ALLOWED_AMBASSADOR:
        raise HTTPException(status_code=422, detail="Invalid ambassador status.")
    with db() as conn:
        old = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        if not old:
            raise HTTPException(status_code=404, detail="Contact not found.")
        if "name" in updates:
            updates["name"] = str(updates["name"]).strip()
        if updates.get("status") in ["Interested", "Engaged", "Demo requested", "Pilot prospect", "Onboarded"]:
            updates["interest_confirmed"] = True
        for key in ["meaningful_conversation", "interest_confirmed", "campus_network_joined", "pilot_commitment"]:
            if key in updates:
                updates[key] = bool(updates[key])
        updates["updated_at"] = now_iso()
        sql = ", ".join([f"{k} = ?" for k in updates])
        conn.execute(f"UPDATE contacts SET {sql} WHERE id = ?", list(updates.values()) + [contact_id])
        if "status" in updates and updates["status"] != old["status"]:
            conn.execute("INSERT INTO activities (contact_id, activity_type, title, details, happened_at) VALUES (?, ?, ?, ?, ?)",
                         (contact_id, "Status", f"Status changed to {updates['status']}", f"Previous status: {old['status']}", now_iso()))
        row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        conn.commit()
    return contact_dict(row)


@app.delete("/api/contacts/{contact_id}")
def delete_contact(contact_id: int, _: None = Depends(require_auth)):
    with db() as conn:
        cur = conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
        conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Contact not found.")
    return {"deleted": True}


@app.get("/api/contacts/{contact_id}/activities")
def get_activities(contact_id: int, _: None = Depends(require_auth)):
    with db() as conn:
        exists = conn.execute("SELECT id FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Contact not found.")
        rows = conn.execute("SELECT * FROM activities WHERE contact_id = ? ORDER BY happened_at DESC", (contact_id,)).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/contacts/{contact_id}/activities")
def add_activity(contact_id: int, body: ActivityIn, _: None = Depends(require_auth)):
    happened_at = body.happened_at or now_iso()
    with db() as conn:
        exists = conn.execute("SELECT id FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Contact not found.")
        cur = conn.execute("INSERT INTO activities (contact_id, activity_type, title, details, happened_at) VALUES (?, ?, ?, ?, ?) RETURNING id",
                           (contact_id, body.activity_type, body.title, body.details, happened_at))
        activity_id = cur.fetchone()["id"]
        conn.execute("UPDATE contacts SET updated_at = ? WHERE id = ?", (now_iso(), contact_id))
        row = conn.execute("SELECT * FROM activities WHERE id = ?", (activity_id,)).fetchone()
        conn.commit()
    return dict(row)


@app.get("/api/tasks")
def list_tasks(month: str = "", _: None = Depends(require_auth)):
    with db() as conn:
        if month:
            rows = conn.execute("SELECT * FROM tasks WHERE month = ? ORDER BY day_number", (month,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM tasks ORDER BY day_number").fetchall()
    result = [dict(r) for r in rows]
    for r in result:
        r["completed"] = bool(r["completed"])
    return result


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, body: CompleteTaskIn, _: None = Depends(require_auth)):
    with db() as conn:
        cur = conn.execute("UPDATE tasks SET completed = ?, completed_at = ? WHERE id = ?",
                           (bool(body.completed), now_iso() if body.completed else "", task_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Task not found.")
        row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        conn.commit()
    d = dict(row); d["completed"] = bool(d["completed"])
    return d


@app.get("/api/dashboard")
def dashboard(_: None = Depends(require_auth)):
    today = date.today().isoformat()
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) n FROM contacts").fetchone()["n"]
        contacted = conn.execute("SELECT COUNT(*) n FROM contacts WHERE role = 'Class representative' AND status != 'Identified'").fetchone()["n"]
        meaningful = conn.execute("SELECT COUNT(*) n FROM contacts WHERE role = 'Class representative' AND meaningful_conversation = 1").fetchone()["n"]
        interested = conn.execute("SELECT COUNT(*) n FROM contacts WHERE role = 'Class representative' AND interest_confirmed = 1 AND status != 'Not interested'").fetchone()["n"]
        pilot = conn.execute("SELECT COUNT(*) n FROM contacts WHERE role = 'Class representative' AND pilot_commitment = 1 AND status != 'Not interested'").fetchone()["n"]
        ambassadors = conn.execute("SELECT COUNT(*) n FROM contacts WHERE ambassador_status = 'Active'").fetchone()["n"]
        joined = conn.execute("SELECT COUNT(*) n FROM contacts WHERE campus_network_joined = 1").fetchone()["n"]
        overdue = conn.execute("SELECT COUNT(*) n FROM contacts WHERE next_follow_up != '' AND next_follow_up < ? AND status != 'Not interested'", (today,)).fetchone()["n"]
        due = conn.execute("SELECT * FROM contacts WHERE next_follow_up != '' AND next_follow_up <= ? AND status != 'Not interested' ORDER BY next_follow_up ASC LIMIT 8", (today,)).fetchall()
        recent = conn.execute("SELECT * FROM contacts ORDER BY created_at DESC LIMIT 6").fetchall()
        task_stats = conn.execute("SELECT COUNT(*) total, SUM(CASE WHEN completed THEN 1 ELSE 0 END) done FROM tasks").fetchone()
        today_task = conn.execute("SELECT * FROM tasks WHERE due_date = ?", (today,)).fetchone()
        next_task = conn.execute("SELECT * FROM tasks WHERE completed = 0 AND due_date >= ? ORDER BY due_date ASC LIMIT 1", (today,)).fetchone()
    return {
        "stats": {"total_contacts": total, "contacted": contacted, "meaningful_conversations": meaningful,
                  "interested": interested, "pilot_classes": pilot, "active_ambassadors": ambassadors,
                  "network_members": joined, "overdue_followups": overdue,
                  "tasks_done": task_stats["done"] or 0, "tasks_total": task_stats["total"] or 0},
        "followups": [contact_dict(r) for r in due],
        "recent_contacts": [contact_dict(r) for r in recent],
        "today_task": dict(today_task) if today_task else None,
        "next_task": dict(next_task) if next_task else None,
        "today": today,
    }


@app.get("/api/export/backup.json")
def export_backup(_: None = Depends(require_auth)):
    with db() as conn:
        contacts = [contact_dict(r) for r in conn.execute("SELECT * FROM contacts ORDER BY id").fetchall()]
        activities = [dict(r) for r in conn.execute("SELECT * FROM activities ORDER BY id").fetchall()]
        tasks = [dict(r) for r in conn.execute("SELECT * FROM tasks ORDER BY day_number").fetchall()]
    for task in tasks:
        task["completed"] = bool(task["completed"])
    payload = json.dumps({"exported_at": now_iso(), "contacts": contacts, "activities": activities, "tasks": tasks}, ensure_ascii=False, indent=2)
    return StreamingResponse(iter([payload]), media_type="application/json", headers={"Content-Disposition": "attachment; filename=duvera_full_backup.json"})


@app.get("/api/export/contacts.csv")
def export_contacts(_: None = Depends(require_auth)):
    with db() as conn:
        sort_expr = "name ASC" if USE_POSTGRES else "name COLLATE NOCASE ASC"
        rows = conn.execute(f"SELECT name, phone, email, university, faculty, department, level, role, status, interest_level, meaningful_conversation, interest_confirmed, campus_network_joined, pilot_commitment, ambassador_status, referred_by, source, first_contact_date, last_contacted, next_follow_up, notes, created_at FROM contacts ORDER BY {sort_expr}").fetchall()
    output = io.StringIO()
    writer = csv.writer(output)
    if rows:
        writer.writerow(rows[0].keys())
        writer.writerows([tuple(r) for r in rows])
    else:
        writer.writerow(["name", "phone", "department", "status"])
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=duvera_contacts.csv"})


# Serve the compiled Vite frontend in production. In development, run Vite on :5173.
DIST = ROOT.parent / "frontend" / "dist"
if DIST.exists():
    assets = DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")


@app.get("/{full_path:path}")
def frontend(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="API endpoint not found.")
    index = DIST / "index.html"
    if index.exists():
        candidate = DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(index)
    return {"message": "Duvéra Campus Tracker API is running. Start the Vite frontend on port 5173 during development."}
