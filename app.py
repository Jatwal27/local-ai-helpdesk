import json
import os
import secrets
import sys
import threading
import time
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ai_service import check_ai_health, triage_ticket
from database import (
    add_unprocessed_ticket,
    clear_tickets_by_status,
    fetch_kanban_state,
    generate_demo_tickets,
    get_db,
    init_db,
    mark_ticket_resolved,
    toggle_ticket_working,
    update_ticket_triage,
)
from models import ResolutionInput, TicketInput

# Ensure UTF-8 output on Windows console.
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()
init_db()

app = FastAPI(title="Help Desk v2 API")
app.mount("/static", StaticFiles(directory="static"), name="static")

_bearer = HTTPBearer(auto_error=False)
# Prevents concurrent double-clicks on triage-batch from queuing duplicate local GPU jobs.
_triage_lock = threading.Lock()


class MessageInput(BaseModel):
    body: str
    sender_role: str = "technician"
    is_internal_note: bool = False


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


def _log_audit(action: str, ticket_id: Optional[str], details: dict):
    now_ms = int(time.time() * 1000)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (action, ticket_id, details, timestamp)
            VALUES (?, ?, ?, ?)
            """,
            (action, ticket_id, json.dumps(details), now_ms),
        )


def _insert_message(
    ticket_id: str,
    sender_role: str,
    body: str,
    is_internal_note: bool = False,
    is_ai_draft: bool = False,
) -> dict:
    now_ms = int(time.time() * 1000)
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO messages (ticket_id, sender_role, body, is_internal_note, is_ai_draft, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (ticket_id, sender_role, body, int(is_internal_note), int(is_ai_draft), now_ms),
        )
        msg_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
    return dict(row) if row else {}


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


def _triage_single_ticket(ticket_id: str) -> dict:
    if not _triage_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Triage already in progress.")

    try:
        with get_db() as conn:
            row = conn.execute(
                "SELECT ticket_id, subject, body, status FROM tickets WHERE ticket_id = ?",
                (ticket_id,),
            ).fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Ticket not found.")
        if row["status"] != "UNPROCESSED":
            raise HTTPException(status_code=409, detail="Ticket is already triaged or resolved.")

        ticket = {"ticket_id": row["ticket_id"], "subject": row["subject"], "body": row["body"]}
        res = triage_ticket(ticket)

        if res.get("processed_via") == "offline_fallback":
            # Keep ticket UNPROCESSED so it stays retryable on the next triage attempt.
            with get_db() as conn:
                conn.execute(
                    """
                    UPDATE tickets
                    SET status = 'UNPROCESSED',
                        model_name = ?,
                        prompt_version = ?,
                        processed_via = ?
                    WHERE ticket_id = ?
                    """,
                    (
                        res.get("model_name"),
                        res.get("prompt_version"),
                        res.get("processed_via"),
                        ticket_id,
                    ),
                )
            _log_audit(
                "ai_triage_offline",
                ticket_id,
                {
                    "processed_via": res.get("processed_via"),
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
            _insert_message(
                ticket_id=ticket_id,
                sender_role="ai_assistant",
                body=draft,
                is_internal_note=False,
                is_ai_draft=True,
            )

        if res.get("cited_docs"):
            _log_audit("mcp_read", ticket_id, {"cited_docs": res["cited_docs"]})

        if res.get("injection_flag"):
            _log_audit(
                "injection_flagged",
                ticket_id,
                {
                    "processed_via": res.get("processed_via"),
                    "model_name": res.get("model_name"),
                    "prompt_version": res.get("prompt_version"),
                },
            )
        else:
            _log_audit(
                "ai_triage_completed",
                ticket_id,
                {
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
def triage_single_ticket_endpoint(ticket_id: str):
    return _triage_single_ticket(ticket_id)


@app.get("/api/tickets/{ticket_id}/messages")
async def get_ticket_messages(ticket_id: str):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE ticket_id = ? ORDER BY created_at ASC, id ASC",
            (ticket_id,),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/tickets/{ticket_id}/messages")
async def create_ticket_message(ticket_id: str, msg: MessageInput):
    with get_db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM tickets WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    return _insert_message(
        ticket_id=ticket_id,
        sender_role=msg.sender_role,
        body=msg.body,
        is_internal_note=msg.is_internal_note,
        is_ai_draft=False,
    )


@app.post("/api/tickets/{ticket_id}/mark-sent")
async def mark_reply_sent(ticket_id: str):
    with get_db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM tickets WHERE ticket_id = ?",
            (ticket_id,),
        ).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    _log_audit("reply_marked_sent", ticket_id, {"delivery": "manual_operator"})
    return {"status": "ok", "action": "reply_marked_sent", "ticket_id": ticket_id}


@app.get("/api/audit-logs")
async def get_audit_logs(_: None = Depends(require_admin)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY timestamp DESC, id DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/tickets/{ticket_id}/resolve")
async def resolve_ticket_endpoint(ticket_id: str, res_input: Optional[ResolutionInput] = None):
    notes = res_input.resolution_notes if (res_input and res_input.resolution_notes) else "Resolved by technician."
    return mark_ticket_resolved(ticket_id, notes)


@app.post("/api/tickets/{ticket_id}/work")
async def toggle_working_endpoint(ticket_id: str):
    return toggle_ticket_working(ticket_id)


@app.post("/api/column/{status_name}/clear")
async def clear_column_endpoint(status_name: str, _: None = Depends(require_admin)):
    if status_name.upper() not in ["UNPROCESSED", "TRIAGED", "RESOLVED"]:
        raise HTTPException(status_code=400, detail="Invalid column status.")
    return clear_tickets_by_status(status_name)


@app.post("/api/generate-sample-data")
async def generate_sample_data_endpoint():
    return generate_demo_tickets()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
