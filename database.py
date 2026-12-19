from contextlib import contextmanager
import json
import sqlite3
import time
from typing import Optional
from uuid import uuid4

from models import PRIORITY_ORDER

DB_FILE = "tickets.db"


def _new_ticket_id() -> str:
    return f"TCK-{uuid4().hex[:6].upper()}"


def _now_ms() -> int:
    return int(time.time() * 1000)


@contextmanager
def get_db():
    # Context manager ensures commit/rollback and close even on exceptions so SQLite never locks.
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                ticket_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                submitter_name TEXT,
                submitter TEXT,
                department TEXT,
                subject TEXT,
                body TEXT,
                category TEXT,
                priority TEXT,
                summary TEXT,
                recommended_action TEXT,
                resolution_notes TEXT,
                created_at INTEGER,
                triaged_at INTEGER,
                resolved_at INTEGER,
                is_working INTEGER DEFAULT 0,
                model_name TEXT,
                prompt_version TEXT,
                confidence_score REAL,
                cited_docs TEXT,
                injection_flag INTEGER DEFAULT 0,
                processed_via TEXT
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id TEXT NOT NULL,
                sender_role TEXT NOT NULL,
                body TEXT NOT NULL,
                is_internal_note INTEGER DEFAULT 0,
                is_ai_draft INTEGER DEFAULT 0,
                created_at INTEGER NOT NULL,
                FOREIGN KEY (ticket_id) REFERENCES tickets (ticket_id)
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                ticket_id TEXT,
                details TEXT,
                timestamp INTEGER NOT NULL
            )
        """)


def fetch_kanban_state():
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM tickets WHERE status = 'UNPROCESSED' ORDER BY created_at ASC")
        unprocessed = [dict(row) for row in cursor.fetchall()]

        cursor.execute("SELECT * FROM tickets WHERE status = 'TRIAGED'")
        triaged_rows = [dict(row) for row in cursor.fetchall()]
        triaged_rows.sort(key=lambda t: (-(t.get("is_working") or 0), PRIORITY_ORDER.get(t.get("priority"), 99)))

        cursor.execute("SELECT * FROM tickets WHERE status = 'RESOLVED' ORDER BY created_at DESC")
        resolved = [dict(row) for row in cursor.fetchall()]

    return {
        "unprocessed": unprocessed,
        "triaged": triaged_rows,
        "resolved": resolved,
    }


def get_ticket(ticket_id: str) -> Optional[dict]:
    with get_db() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    return dict(row) if row else None


def ticket_exists(ticket_id: str) -> bool:
    with get_db() as conn:
        row = conn.execute("SELECT 1 FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    return row is not None


def add_unprocessed_ticket(
    submitter_email: str,
    subject: str,
    body: str,
    name: str = "IT Submitter",
    dept: str = "General Ops",
):
    ticket_id = _new_ticket_id()
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO tickets (ticket_id, status, submitter_name, submitter, department, subject, body, created_at)
            VALUES (?, 'UNPROCESSED', ?, ?, ?, ?, ?, ?)
            """,
            (ticket_id, name, submitter_email, dept, subject, body, _now_ms()),
        )
    return fetch_kanban_state()


def mark_ticket_offline(
    ticket_id: str,
    model_name: Optional[str],
    prompt_version: Optional[str],
    processed_via: str,
):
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
            (model_name, prompt_version, processed_via, ticket_id),
        )


def update_ticket_triage(
    ticket_id: str,
    category: str,
    priority: str,
    summary: str,
    recommended_action: str,
    model_name: Optional[str] = None,
    prompt_version: Optional[str] = None,
    confidence_score: Optional[float] = None,
    cited_docs: Optional[list[str] | str] = None,
    injection_flag: bool = False,
    processed_via: Optional[str] = None,
):
    serialized_docs = json.dumps(cited_docs) if isinstance(cited_docs, list) else cited_docs

    with get_db() as conn:
        # Leave original user subject and body untouched on triage.
        conn.execute(
            """
            UPDATE tickets
            SET status = 'TRIAGED',
                category = ?,
                priority = ?,
                summary = ?,
                recommended_action = ?,
                triaged_at = ?,
                model_name = ?,
                prompt_version = ?,
                confidence_score = ?,
                cited_docs = ?,
                injection_flag = ?,
                processed_via = ?
            WHERE ticket_id = ?
            """,
            (
                category,
                priority,
                summary,
                recommended_action,
                _now_ms(),
                model_name,
                prompt_version,
                confidence_score,
                serialized_docs,
                int(bool(injection_flag)),
                processed_via,
                ticket_id,
            ),
        )


def mark_ticket_resolved(ticket_id: str, resolution_notes: str):
    with get_db() as conn:
        conn.execute(
            """
            UPDATE tickets
            SET status = 'RESOLVED', resolution_notes = ?, resolved_at = ?
            WHERE ticket_id = ?
            """,
            (resolution_notes, _now_ms(), ticket_id),
        )
    return fetch_kanban_state()


def clear_tickets_by_status(status_name: str):
    status = status_name.upper()
    with get_db() as conn:
        conn.execute(
            "DELETE FROM messages WHERE ticket_id IN (SELECT ticket_id FROM tickets WHERE status = ?)",
            (status,),
        )
        conn.execute("DELETE FROM tickets WHERE status = ?", (status,))
    return fetch_kanban_state()


def clear_flagged_tickets():
    with get_db() as conn:
        conn.execute(
            "DELETE FROM messages WHERE ticket_id IN (SELECT ticket_id FROM tickets WHERE injection_flag = 1)"
        )
        conn.execute("DELETE FROM tickets WHERE injection_flag = 1")
    return fetch_kanban_state()


def insert_message(
    ticket_id: str,
    sender_role: str,
    body: str,
    is_internal_note: bool = False,
    is_ai_draft: bool = False,
) -> dict:
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO messages (ticket_id, sender_role, body, is_internal_note, is_ai_draft, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (ticket_id, sender_role, body, int(is_internal_note), int(is_ai_draft), _now_ms()),
        )
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row) if row else {}


def fetch_ticket_messages(ticket_id: str) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE ticket_id = ? ORDER BY created_at ASC, id ASC",
            (ticket_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def log_audit(action: str, ticket_id: Optional[str], details: dict):
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (action, ticket_id, details, timestamp)
            VALUES (?, ?, ?, ?)
            """,
            (action, ticket_id, json.dumps(details), _now_ms()),
        )


def fetch_audit_logs(limit: int = 200) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY timestamp DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def generate_demo_tickets():
    now_ms = _now_ms()

    sample_tickets = [
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Dave Kowalski",
            "submitter": "dave.k@company.com",
            "department": "Infrastructure & Ops",
            "subject": "URGENT: Entire West Wing network and VoIP down",
            "body": "All workstations and VoIP phones in the West Wing lost connectivity simultaneously about 5 minutes ago. Core switches in closet 2B show solid amber uplink lights.",
            "created_at": now_ms - 300000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Priya Nair",
            "submitter": "finance@company.com",
            "department": "Finance & Accounting",
            "subject": "Suspicious email requesting urgent wire transfer change",
            "body": "Our controller received an email from a lookalike external domain posing as a vendor and asking to update ACH/wire banking details before 3 PM today. Nobody clicked links yet, looks like BEC/phishing.",
            "created_at": now_ms - 660000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Jordan Brooks",
            "submitter": "jordan.b@company.com",
            "department": "Field Sales",
            "subject": "VPN keeps disconnecting in MFA token loop",
            "body": "I am working remotely before a client demo and my VPN client connects for 10 seconds then drops back to the MFA prompt. Regular internet browsing works fine.",
            "created_at": now_ms - 1080000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Marcus Chen",
            "submitter": "marcus.c@company.com",
            "department": "Customer Support",
            "subject": "Locked out of Active Directory and SSO",
            "body": "My account locked right after I changed my password on my laptop—my phone mail app may still have the old password cached. I cannot sign into Zendesk or email.",
            "created_at": now_ms - 1500000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Sarah Miller",
            "submitter": "sarah.m@company.com",
            "department": "Human Resources",
            "subject": "2nd floor HR printer paper jam error 404",
            "body": "The multifunction printer in the HR copy room is throwing Jam error 404 and the print queue is stuck. We opened tray 2 but did not pull anything yet.",
            "created_at": now_ms - 2100000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Alex Patel",
            "submitter": "alex.p@company.com",
            "department": "Talent & Onboarding",
            "subject": "New hire onboarding setup for Elena Vasquez (starts Monday)",
            "body": "Please provision an encrypted laptop, Active Directory/SSO account, MFA enrollment, email, and VPN profile for Elena Vasquez joining Operations on Monday. Manager approved standard software bundle.",
            "created_at": now_ms - 3300000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Rachel Torres",
            "submitter": "rachel.t@company.com",
            "department": "Marketing & Creative",
            "subject": "Request Adobe Creative Cloud & Figma seat for next week",
            "body": "Not urgent—we have a contract designer starting next Wednesday who will need an Adobe Creative Cloud and Figma editor license once their account is active.",
            "created_at": now_ms - 5400000,
        },
    ]

    with get_db() as conn:
        for t in sample_tickets:
            conn.execute(
                """
                INSERT OR REPLACE INTO tickets (ticket_id, status, submitter_name, submitter, department, subject, body, created_at)
                VALUES (?, 'UNPROCESSED', ?, ?, ?, ?, ?, ?)
                """,
                (
                    t["ticket_id"],
                    t["submitter_name"],
                    t["submitter"],
                    t["department"],
                    t["subject"],
                    t["body"],
                    t["created_at"],
                ),
            )

    return fetch_kanban_state()


def toggle_ticket_working(ticket_id: str):
    with get_db() as conn:
        row = conn.execute("SELECT is_working FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        if row:
            new_val = 0 if (row[0] or 0) else 1
            conn.execute("UPDATE tickets SET is_working = ? WHERE ticket_id = ?", (new_val, ticket_id))
    return fetch_kanban_state()
