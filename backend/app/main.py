"""ANTON AI AGENT local API."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .browser import BrowserInputError, BrowserManager, validate_http_url
from .llm import PlannerNotConfigured, create_plan, discover_tasks, verify_task
from .policy import evaluate_action, inspect_page_for_handoff
from .site_discovery import scan_task_pages
from .vault import VaultNotConfigured, decrypt_text, encrypt_text

REPO_DIR = Path(__file__).resolve().parents[2]
load_dotenv(REPO_DIR / ".env")
DB_PATH = Path(os.getenv("ANTON_DB_PATH", str(REPO_DIR / "data" / "anton.db")))
if not DB_PATH.is_absolute():
    DB_PATH = (REPO_DIR / DB_PATH).resolve()
FRONTEND_FILE = REPO_DIR / "frontend" / "index.html"
EVIDENCE_DIR = REPO_DIR / "data" / "evidence"
browser = BrowserManager()


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS sites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                url TEXT NOT NULL,
                username_cipher TEXT NOT NULL DEFAULT '',
                password_cipher TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                site_id INTEGER NOT NULL,
                instruction TEXT NOT NULL,
                plan_json TEXT NOT NULL,
                before_snapshot TEXT NOT NULL,
                after_snapshot TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                verification_json TEXT NOT NULL DEFAULT '',
                evidence_path TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS task_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )


def add_task_event(conn: sqlite3.Connection, task_id: str, event_type: str, details: dict) -> None:
    conn.execute(
        "INSERT INTO task_events(task_id,event_type,details_json) VALUES(?,?,?)",
        (task_id, event_type, json.dumps(details, ensure_ascii=False)),
    )


def get_task(task_id: str) -> sqlite3.Row:
    with db() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found.")
    return row


async def save_evidence(task_id: str, session_id: str) -> str:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    image = await browser.screenshot(session_id)
    destination = EVIDENCE_DIR / f"{task_id}.jpg"
    destination.write_bytes(image)
    return str(destination)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield
    await browser.close_all()


app = FastAPI(
    title="ANTON AI AGENT",
    version="0.6.0",
    description="Local-first website task agent with visible browser snapshots, task history, and evidence checks.",
    lifespan=lifespan,
)


class SiteCreate(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=2048)
    username: str = Field(default="", max_length=320)
    password: str = Field(default="", max_length=2048)


class CredentialsUpdate(BaseModel):
    username: str = Field(default="", max_length=320)
    password: str = Field(default="", max_length=2048)


class TaskRequest(BaseModel):
    task: str = Field(min_length=3, max_length=3000)


class ActionRequest(BaseModel):
    action: Literal["read", "click", "fill", "navigate", "screenshot", "upload"]
    selector: str = Field(default="", max_length=1000)
    value: str = Field(default="", max_length=5000)
    approved: bool = False
    task_id: str = Field(default="", max_length=80)


def get_site(site_id: int) -> sqlite3.Row:
    with db() as conn:
        row = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Website not found.")
    return row


@app.get("/")
async def home():
    if not FRONTEND_FILE.exists():
        raise HTTPException(status_code=404, detail="Frontend file is missing.")
    return FileResponse(FRONTEND_FILE)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "ANTON AI AGENT", "version": "0.6.0"}


@app.get("/api/sites")
async def list_sites():
    with db() as conn:
        rows = conn.execute(
            "SELECT id,label,url,created_at FROM sites ORDER BY id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/sites")
async def add_site(payload: SiteCreate):
    try:
        safe_url = validate_http_url(payload.url)
        username_cipher = encrypt_text(payload.username)
        password_cipher = encrypt_text(payload.password)
    except (BrowserInputError, VaultNotConfigured) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db() as conn:
        cursor = conn.execute(
            "INSERT INTO sites(label,url,username_cipher,password_cipher) VALUES(?,?,?,?)",
            (payload.label.strip(), safe_url, username_cipher, password_cipher),
        )
        site_id = cursor.lastrowid
    return {"id": site_id, "label": payload.label.strip(), "url": safe_url}


@app.put("/api/sites/{site_id}/credentials")
async def update_site_credentials(site_id: int, payload: CredentialsUpdate):
    site = get_site(site_id)
    if not payload.username.strip() and not payload.password:
        raise HTTPException(status_code=400, detail="Enter a username or password before saving.")
    try:
        username_cipher = encrypt_text(payload.username.strip()) if payload.username.strip() else site["username_cipher"]
        password_cipher = encrypt_text(payload.password) if payload.password else site["password_cipher"]
    except VaultNotConfigured as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    with db() as conn:
        conn.execute(
            "UPDATE sites SET username_cipher=?,password_cipher=? WHERE id=?",
            (username_cipher, password_cipher, site_id),
        )
    return {"site_id": site_id, "saved": True, "encrypted": True}


@app.post("/api/sites/{site_id}/start")
async def start_session(site_id: int):
    site = get_site(site_id)
    try:
        session = await browser.open(site_id, site["url"])
        snap = await browser.snapshot(session.session_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not open website: {exc}") from exc
    return {"session_id": session.session_id, "snapshot": snap}


@app.get("/api/sessions/{session_id}/snapshot")
async def get_snapshot(session_id: str):
    try:
        return await browser.snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/screenshot")
async def get_screenshot(session_id: str):
    try:
        image = await browser.screenshot(session_id)
        return Response(content=image, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/discover")
async def discover_page_tasks(session_id: str):
    try:
        snapshot = await scan_task_pages(browser, session_id, max_pages=6)
        result = await discover_tasks(snapshot)
        return {
            "url": snapshot.get("url", ""),
            "title": snapshot.get("title", ""),
            "summary": result.summary,
            "tasks": [item.model_dump() for item in result.tasks],
            "count": len(result.tasks),
            "pages_scanned": snapshot.get("pages_scanned", 1),
            "candidate_pages": snapshot.get("candidate_pages", []),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlannerNotConfigured as exc:
        raise HTTPException(status_code=424, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Task discovery failed: {exc}") from exc


@app.post("/api/sessions/{session_id}/plan")
async def plan_task(session_id: str, payload: TaskRequest):
    try:
        session = browser.get(session_id)
        snapshot = await browser.snapshot(session_id)
        plan = await create_plan(payload.task, snapshot)
        page_policy = inspect_page_for_handoff(snapshot.get("text", ""))
        handoff = list(plan.user_handoff)
        if page_policy.handoff_to_user:
            handoff.append(page_policy.reason)

        task_id = str(uuid.uuid4())
        with db() as conn:
            conn.execute(
                """INSERT INTO tasks(
                    task_id,session_id,site_id,instruction,plan_json,before_snapshot,status
                ) VALUES(?,?,?,?,?,?,?)""",
                (
                    task_id,
                    session_id,
                    session.site_id,
                    payload.task,
                    plan.model_dump_json(),
                    json.dumps(snapshot, ensure_ascii=False),
                    "planned",
                ),
            )
            add_task_event(conn, task_id, "plan_created", {
                "step_count": len(plan.steps),
                "success_checks": plan.success_checks,
            })
        return {
            "task_id": task_id,
            "summary": plan.summary,
            "steps": [step.model_dump() for step in plan.steps[:20]],
            "success_checks": plan.success_checks,
            "user_handoff": handoff,
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlannerNotConfigured as exc:
        raise HTTPException(status_code=424, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Task planning failed: {exc}") from exc


@app.post("/api/sessions/{session_id}/execute")
async def execute_step(session_id: str, payload: ActionRequest):
    task_row = None
    if payload.task_id:
        task_row = get_task(payload.task_id)
        if task_row["session_id"] != session_id:
            raise HTTPException(status_code=400, detail="Task does not belong to this browser session.")

    if task_row and task_row["status"] == "cancelled":
        raise HTTPException(status_code=409, detail="This task was cancelled; create a new plan to continue.")

    try:
        description = ""
        if payload.action in {"click", "fill"}:
            description = await browser.element_description(session_id, payload.selector)

        value = payload.value
        if payload.action == "upload":
            if not task_row:
                raise HTTPException(status_code=400, detail="Screenshot upload requires a saved task.")
            if value != "$task.screenshot":
                raise HTTPException(status_code=400, detail="Only the current task screenshot can be uploaded in this version.")
            if not task_row["evidence_path"]:
                raise HTTPException(status_code=400, detail="Capture a screenshot step before uploading it.")
            screenshot_path = Path(task_row["evidence_path"]).resolve()
            if screenshot_path.parent != EVIDENCE_DIR.resolve() or not screenshot_path.is_file():
                raise HTTPException(status_code=400, detail="The task screenshot evidence is missing.")
            value = str(screenshot_path)

        needs_secret_approval = payload.value in {"$site.username", "$site.password"}
        if needs_secret_approval:
            session = browser.get(session_id)
            site = get_site(session.site_id)
            encrypted = site["username_cipher"] if value == "$site.username" else site["password_cipher"]
            if not encrypted:
                raise HTTPException(status_code=400, detail="The requested saved credential is empty.")
            try:
                value = decrypt_text(encrypted)
            except VaultNotConfigured as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        external = False
        if payload.action == "navigate":
            target = validate_http_url(value)
            session = browser.get(session_id)
            current = urlparse(session.page.url)
            new = urlparse(target)
            external = (current.scheme, current.hostname, current.port) != (
                new.scheme, new.hostname, new.port
            )

        decision = evaluate_action(
            payload.action,
            target_description=description,
            value=payload.value,
            is_external_navigation=external,
        )
        if (decision.requires_approval or needs_secret_approval) and not payload.approved:
            if task_row:
                with db() as conn:
                    conn.execute(
                        "UPDATE tasks SET status=?,updated_at=CURRENT_TIMESTAMP WHERE task_id=?",
                        ("needs_approval", payload.task_id),
                    )
                    add_task_event(conn, payload.task_id, "approval_required", {
                        "action": payload.action,
                        "reason": decision.reason,
                    })
            return {
                "ok": False,
                "needs_approval": True,
                "reason": decision.reason or "Confirm this action before continuing.",
            }

        result = await browser.execute(
            session_id,
            payload.action,
            payload.selector,
            value,
            approved=payload.approved,
        )
        if task_row and result.get("ok"):
            evidence_path = task_row["evidence_path"]
            if payload.action == "screenshot":
                evidence_path = await save_evidence(payload.task_id, session_id)
            after = await browser.snapshot(session_id)
            handoff = inspect_page_for_handoff(after.get("text", ""))
            next_status = "needs_user" if handoff.handoff_to_user else "in_progress"
            with db() as conn:
                conn.execute(
                    """UPDATE tasks SET status=?,after_snapshot=?,evidence_path=?,
                       updated_at=CURRENT_TIMESTAMP WHERE task_id=? AND status != 'cancelled'""",
                    (next_status, json.dumps(after, ensure_ascii=False), evidence_path, payload.task_id),
                )
                add_task_event(conn, payload.task_id, "step_executed", {
                    "action": payload.action,
                    "selector": payload.selector,
                    "result": result.get("message", ""),
                })
                if handoff.handoff_to_user:
                    add_task_event(conn, payload.task_id, "human_handoff", {"reason": handoff.reason})
            if handoff.handoff_to_user:
                result["handoff_to_user"] = True
                result["reason"] = handoff.reason
        return result
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BrowserInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    task = get_task(task_id)
    if task["status"] in {"completed", "cancelled"}:
        return {"task_id": task_id, "status": task["status"], "cancelled": task["status"] == "cancelled"}
    with db() as conn:
        conn.execute(
            "UPDATE tasks SET status=?,updated_at=CURRENT_TIMESTAMP WHERE task_id=?",
            ("cancelled", task_id),
        )
        add_task_event(conn, task_id, "execution_cancelled", {"source": "user"})
    return {"task_id": task_id, "status": "cancelled", "cancelled": True}


@app.post("/api/tasks/{task_id}/verify")
async def verify_task_completion(task_id: str):
    task = get_task(task_id)
    if task["status"] == "cancelled":
        raise HTTPException(status_code=409, detail="Cancelled tasks cannot be verified. Create a new plan.")
    try:
        snapshot = await browser.snapshot(task["session_id"])
        verification = await verify_task(
            task["instruction"],
            json.loads(task["plan_json"]).get("success_checks", []),
            snapshot,
        )
        evidence_path = await save_evidence(task_id, task["session_id"])
        status = {
            "verified": "completed",
            "not_verified": "not_verified",
            "needs_user": "needs_user",
        }[verification.verdict]
        verification_json = verification.model_dump_json()
        with db() as conn:
            conn.execute(
                """UPDATE tasks SET status=?,after_snapshot=?,verification_json=?,
                   evidence_path=?,updated_at=CURRENT_TIMESTAMP WHERE task_id=?""",
                (
                    status,
                    json.dumps(snapshot, ensure_ascii=False),
                    verification_json,
                    evidence_path,
                    task_id,
                ),
            )
            add_task_event(conn, task_id, "verification_finished", verification.model_dump())
        return {
            "task_id": task_id,
            "status": status,
            "verification": verification.model_dump(),
            "evidence_url": f"/api/tasks/{task_id}/evidence",
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PlannerNotConfigured as exc:
        raise HTTPException(status_code=424, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Task verification failed: {exc}") from exc


@app.get("/api/tasks")
async def list_tasks():
    with db() as conn:
        rows = conn.execute(
            """SELECT task_id,instruction,status,created_at,updated_at
               FROM tasks ORDER BY created_at DESC LIMIT 50"""
        ).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/tasks/{task_id}")
async def task_details(task_id: str):
    task = get_task(task_id)
    return {
        "task_id": task["task_id"],
        "instruction": task["instruction"],
        "status": task["status"],
        "plan": json.loads(task["plan_json"]),
        "verification": json.loads(task["verification_json"]) if task["verification_json"] else None,
    }


@app.get("/api/tasks/{task_id}/evidence")
async def task_evidence(task_id: str):
    task = get_task(task_id)
    if not task["evidence_path"]:
        raise HTTPException(status_code=404, detail="No screenshot evidence has been saved.")
    evidence_path = Path(task["evidence_path"]).resolve()
    if evidence_path.parent != EVIDENCE_DIR.resolve() or not evidence_path.is_file():
        raise HTTPException(status_code=404, detail="Evidence file not found.")
    return FileResponse(evidence_path, media_type="image/jpeg", filename=f"anton-{task_id}.jpg")


@app.delete("/api/sessions/{session_id}")
async def close_session(session_id: str):
    try:
        await browser.close(session_id)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
