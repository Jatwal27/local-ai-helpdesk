from contextlib import asynccontextmanager
import os
import secrets
import sys
import threading
from typing import Optional

from dotenv import load_dotenv, set_key
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ai_service import check_ai_health, triage_ticket
from auto_triage import AutoTriageWorker
from email_service import ImapSyncWorker, get_imap_settings, test_imap_connection
import rag_service
from database import (
    add_unprocessed_ticket,
    clear_flagged_tickets,
    clear_tickets_by_status,
    fetch_audit_logs,
    fetch_kanban_state,
    fetch_ticket_messages,
    generate_demo_tickets,
    get_ticket,
    init_db,
    insert_message,
    log_audit,
    mark_ticket_offline,
    mark_ticket_resolved,
    ticket_exists,
    toggle_ticket_working,
    update_ticket_triage,
)
from models import MessageInput, ResolutionInput, TicketInput

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()
init_db()


class AutoTriageConfig(BaseModel):
    enabled: Optional[bool] = None
    delay_sec: Optional[int] = None


class ImapSettingsInput(BaseModel):
    server: str
    port: int = 993
    user: str
    password: Optional[str] = None


_bearer = HTTPBearer(auto_error=False)
# Prevents concurrent requests from queuing duplicate local GPU jobs.
_triage_lock = threading.Lock()


def _run_auto_triage(ticket_id: str) -> dict:
    return _execute_triage(ticket_id, trigger="auto")


def _ingest_imap_emails(emails: list[dict]):
    for item in emails:
        add_unprocessed_ticket(
            submitter_email=item["submitter"],
            subject=item["subject"],
            body=item["body"],
            name=item.get("submitter_name") or "Email Submitter",
            dept="Inbound Email",
        )
    log_audit("imap_synced", None, {"fetched": len(emails)})


auto_triage_worker = AutoTriageWorker(triage_fn=_run_auto_triage)
imap_sync_worker = ImapSyncWorker(ingest_fn=_ingest_imap_emails)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    auto_triage_worker.start()
    imap_sync_worker.start()
    try:
        yield
    finally:
        imap_sync_worker.stop()
        auto_triage_worker.stop()


app = FastAPI(title="Help Desk v2 API", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="static"), name="static")


def require_admin(credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer)):
    # Fail closed if ADMIN_PASSWORD is unset or token does not match.
    expected = os.getenv("ADMIN_PASSWORD", "")
    token = credentials.credentials if credentials else ""
    if not expected or not token or not secrets.compare_digest(token, expected):
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Bearer"},
        )


@app.get("/", response_class=HTMLResponse)
async def read_index():
    return FileResponse("static/index.html")


@app.get("/api/health/ai")
async def ai_health():
    return check_ai_health()


@app.get("/api/kanban")
async def get_kanban():
    return fetch_kanban_state()


@app.post("/api/tickets/unprocessed")
async def create_ticket(ticket: TicketInput):
    return add_unprocessed_ticket(
        submitter_email=ticket.submitter or "user@company.com",
        subject=ticket.subject,
        body=ticket.body,
        name=ticket.submitter_name or "IT Submitter",
        dept=ticket.department or "General Ops",
    )


def _execute_triage(ticket_id: str, trigger: str = "manual") -> dict:
    if not _triage_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Triage already in progress.")

    try:
        row = get_ticket(ticket_id)
        if not row:
            raise HTTPException(status_code=404, detail="Ticket not found.")
        if row["status"] != "UNPROCESSED":
            raise HTTPException(status_code=409, detail="Ticket is already triaged or resolved.")

        res = triage_ticket({"ticket_id": row["ticket_id"], "subject": row["subject"], "body": row["body"]})

        if res.get("processed_via") == "offline_fallback":
            mark_ticket_offline(
                ticket_id=ticket_id,
                model_name=res.get("model_name"),
                prompt_version=res.get("prompt_version"),
                processed_via="offline_fallback",
            )
            log_audit(
                "ai_triage_offline",
                ticket_id,
                {
                    "trigger": trigger,
                    "processed_via": "offline_fallback",
                    "model_name": res.get("model_name"),
                    "prompt_version": res.get("prompt_version"),
                },
            )
            return {
                "ticket_id": ticket_id,
                "status": "UNPROCESSED",
                "processed_via": "offline_fallback",
                "result": res,
                "kanban": fetch_kanban_state(),
            }

        update_ticket_triage(
            ticket_id=ticket_id,
            category=res["category"],
            priority=res["priority"],
            summary=res["summary"],
            recommended_action=res["recommended_action"],
            model_name=res.get("model_name"),
            prompt_version=res.get("prompt_version"),
            confidence_score=res.get("confidence_score"),
            cited_docs=res.get("cited_docs", []),
            injection_flag=bool(res.get("injection_flag", False)),
            processed_via=res.get("processed_via"),
        )

        draft = (res.get("draft_reply") or "").strip()
        if draft and not res.get("injection_flag"):
            insert_message(
                ticket_id=ticket_id,
                sender_role="ai_assistant",
                body=draft,
                is_internal_note=False,
                is_ai_draft=True,
            )

        if res.get("cited_docs"):
            log_audit("mcp_read", ticket_id, {"cited_docs": res["cited_docs"], "trigger": trigger})

        if res.get("injection_flag"):
            log_audit(
                "injection_flagged",
                ticket_id,
                {
                    "trigger": trigger,
                    "processed_via": res.get("processed_via"),
                    "model_name": res.get("model_name"),
                    "prompt_version": res.get("prompt_version"),
                },
            )
        else:
            log_audit(
                "ai_triage_completed",
                ticket_id,
                {
                    "trigger": trigger,
                    "processed_via": res.get("processed_via"),
                    "model_name": res.get("model_name"),
                    "prompt_version": res.get("prompt_version"),
                    "category": res.get("category"),
                    "priority": res.get("priority"),
                },
            )

        return {
            "ticket_id": ticket_id,
            "status": "TRIAGED",
            "processed_via": res.get("processed_via"),
            "result": res,
            "kanban": fetch_kanban_state(),
        }
    finally:
        _triage_lock.release()


@app.post("/api/tickets/{ticket_id}/triage")
def triage_single_ticket(ticket_id: str):
    return _execute_triage(ticket_id, trigger="manual")


@app.get("/api/auto-triage/status")
async def get_auto_triage_status():
    return auto_triage_worker.status()


@app.post("/api/auto-triage/config")
async def set_auto_triage_config(cfg: AutoTriageConfig):
    return auto_triage_worker.configure(enabled=cfg.enabled, delay_sec=cfg.delay_sec)


@app.get("/api/sync-email/status")
async def get_sync_email_status():
    return imap_sync_worker.status()


@app.post("/api/sync-email")
def sync_email_endpoint():
    fetched, error_msg = imap_sync_worker.sync_once()
    return {
        "status": "error" if error_msg else "ok",
        "error": error_msg,
        "fetched": fetched,
        "kanban": fetch_kanban_state(),
    }


@app.get("/api/settings/imap")
async def read_imap_settings(_: None = Depends(require_admin)):
    return get_imap_settings()


@app.post("/api/settings/imap")
async def save_imap_settings(cfg: ImapSettingsInput, _: None = Depends(require_admin)):
    server = cfg.server.strip()
    user = cfg.user.strip()
    port = str(int(cfg.port))
    if not server or not user:
        raise HTTPException(status_code=400, detail="IMAP server and email are required.")

    env_path = ".env"
    if not os.path.exists(env_path):
        open(env_path, "a", encoding="utf-8").close()

    set_key(env_path, "IMAP_SERVER", server)
    set_key(env_path, "IMAP_PORT", port)
    set_key(env_path, "IMAP_USER", user)
    os.environ["IMAP_SERVER"] = server
    os.environ["IMAP_PORT"] = port
    os.environ["IMAP_USER"] = user

    if cfg.password and cfg.password.strip():
        pwd = cfg.password.strip()
        set_key(env_path, "IMAP_PASSWORD", pwd)
        os.environ["IMAP_PASSWORD"] = pwd

    imap_sync_worker.consecutive_errors = 0
    imap_sync_worker.last_error = None
    log_audit("imap_settings_updated", None, {"server": server, "port": int(port), "user": user})
    return get_imap_settings()


@app.post("/api/settings/imap/test")
def test_imap_settings_endpoint(cfg: ImapSettingsInput, _: None = Depends(require_admin)):
    return test_imap_connection(cfg.server, cfg.port, cfg.user, cfg.password)


@app.get("/api/tickets/{ticket_id}/messages")
async def get_ticket_messages(ticket_id: str):
    return fetch_ticket_messages(ticket_id)


@app.post("/api/tickets/{ticket_id}/messages")
async def create_ticket_message(ticket_id: str, msg: MessageInput):
    if not ticket_exists(ticket_id):
        raise HTTPException(status_code=404, detail="Ticket not found.")
    return insert_message(
        ticket_id=ticket_id,
        sender_role=msg.sender_role,
        body=msg.body,
        is_internal_note=msg.is_internal_note,
        is_ai_draft=False,
    )


@app.post("/api/tickets/{ticket_id}/mark-sent")
async def mark_reply_sent(ticket_id: str):
    if not ticket_exists(ticket_id):
        raise HTTPException(status_code=404, detail="Ticket not found.")
    log_audit("reply_marked_sent", ticket_id, {"delivery": "manual_operator"})
    return {"status": "ok", "action": "reply_marked_sent", "ticket_id": ticket_id}


@app.get("/api/audit-logs")
async def get_audit_logs(_: None = Depends(require_admin)):
    return fetch_audit_logs()


@app.post("/api/tickets/{ticket_id}/resolve")
async def resolve_ticket_endpoint(ticket_id: str, res_input: Optional[ResolutionInput] = None):
    notes = res_input.resolution_notes if (res_input and res_input.resolution_notes) else "Resolved by technician."
    return mark_ticket_resolved(ticket_id, notes)


@app.post("/api/tickets/{ticket_id}/work")
async def toggle_working_endpoint(ticket_id: str):
    return toggle_ticket_working(ticket_id)


@app.post("/api/column/{status_name}/clear")
async def clear_column_endpoint(status_name: str, _: None = Depends(require_admin)):
    target = status_name.upper()
    if target == "INJECTION":
        return clear_flagged_tickets()
    if target not in {"UNPROCESSED", "TRIAGED", "RESOLVED"}:
        raise HTTPException(status_code=400, detail="Invalid column status.")
    return clear_tickets_by_status(target)


@app.post("/api/kb/rebuild")
def rebuild_kb_endpoint(_: None = Depends(require_admin)):
    chunks = rag_service.rebuild_index()
    log_audit("kb_rebuilt", None, {"chunks": chunks})
    return {"status": "ok", "chunks": chunks}


@app.post("/api/generate-sample-data")
async def generate_sample_data_endpoint():
    return generate_demo_tickets()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
