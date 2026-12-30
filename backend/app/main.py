"""ANTON AI AGENT local API."""
from __future__ import annotations

import os
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .browser import BrowserInputError, BrowserManager, validate_http_url
from .llm import PlannerNotConfigured, create_plan
from .policy import evaluate_action, inspect_page_for_handoff
from .vault import VaultNotConfigured, decrypt_text, encrypt_text

REPO_DIR = Path(__file__).resolve().parents[2]
load_dotenv(REPO_DIR / ".env")
DB_PATH = Path(os.getenv("ANTON_DB_PATH", str(REPO_DIR / "data" / "anton.db")))
if not DB_PATH.is_absolute():
    DB_PATH = (REPO_DIR / DB_PATH).resolve()
FRONTEND_FILE = REPO_DIR / "frontend" / "index.html"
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield
    await browser.close_all()


app = FastAPI(
    title="ANTON AI AGENT",
    version="0.1.0",
    description="Local-first website task agent with visible browser snapshots and approval gates.",
    lifespan=lifespan,
)


class SiteCreate(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=2048)
    username: str = Field(default="", max_length=320)
    password: str = Field(default="", max_length=2048)


class TaskRequest(BaseModel):
    task: str = Field(min_length=3, max_length=3000)


class ActionRequest(BaseModel):
    action: Literal["read", "click", "fill", "navigate", "screenshot"]
    selector: str = Field(default="", max_length=1000)
    value: str = Field(default="", max_length=5000)
    approved: bool = False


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
    return {"status": "ok", "service": "ANTON AI AGENT", "version": "0.1.0"}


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


@app.post("/api/sites/{site_id}/start")
async def start_session(site_id: int):
    site = get_site(site_id)
    try:
        session = await browser.open(site_id, site["url"])
        snap = await browser.snapshot(session.session_id)
    except (BrowserInputError, Exception) as exc:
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


@app.post("/api/sessions/{session_id}/plan")
async def plan_task(session_id: str, payload: TaskRequest):
    try:
        snapshot = await browser.snapshot(session_id)
        plan = await create_plan(payload.task, snapshot)
        page_policy = inspect_page_for_handoff(snapshot.get("text", ""))
        handoff = list(plan.user_handoff)
        if page_policy.handoff_to_user:
            handoff.append(page_policy.reason)
        return {
            "summary": plan.summary,
            "steps": [step.model_dump() for step in plan.steps[:20]],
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
    try:
        description = ""
        if payload.action == "click":
            description = await browser.element_description(session_id, payload.selector)
        elif payload.action == "fill":
            description = await browser.element_description(session_id, payload.selector)

        value = payload.value
        needs_secret_approval = value in {"$site.username", "$site.password"}
        if needs_secret_approval:
            session = browser.get(session_id)
            site = get_site(session.site_id)
            encrypted = site["username_cipher"] if value == "$site.username" else site["password_cipher"]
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
            external = (current.scheme, current.hostname, current.port) != (new.scheme, new.hostname, new.port)

        decision = evaluate_action(
            payload.action,
            target_description=description,
            value=payload.value,
            is_external_navigation=external,
        )
        if (decision.requires_approval or needs_secret_approval) and not payload.approved:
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
        return result
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except BrowserInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/sessions/{session_id}")
async def close_session(session_id: str):
    try:
        await browser.close(session_id)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
