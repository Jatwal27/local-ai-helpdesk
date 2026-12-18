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


def add_unprocessed_ticket(
    submitter_email: str,
    subject: str,
    body: str,
    name: str = "IT Submitter",
    dept: str = "General Ops",
):
    ticket_id = _new_ticket_id()
    now_ms = int(time.time() * 1000)

    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO tickets (ticket_id, status, submitter_name, submitter, department, subject, body, created_at)
            VALUES (?, 'UNPROCESSED', ?, ?, ?, ?, ?, ?)
            """,
            (ticket_id, name, submitter_email, dept, subject, body, now_ms),
        )

    return fetch_kanban_state()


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
    now_ms = int(time.time() * 1000)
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
                now_ms,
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
    now_ms = int(time.time() * 1000)

    with get_db() as conn:
        conn.execute(
            """
            UPDATE tickets
            SET status = 'RESOLVED', resolution_notes = ?, resolved_at = ?
            WHERE ticket_id = ?
            """,
            (resolution_notes, now_ms, ticket_id),
        )

    return fetch_kanban_state()


def clear_tickets_by_status(status_name: str):
    with get_db() as conn:
        conn.execute("DELETE FROM tickets WHERE status = ?", (status_name.upper(),))

    return fetch_kanban_state()


def generate_demo_tickets():
    now_ms = int(time.time() * 1000)

    sample_tickets = [
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Sarah Miller",
            "submitter": "sarah.m@company.com",
            "department": "Human Resources",
            "subject": "Printer in HR room paper jam error 404",
            "body": "Hi team, the HR printer on the 2nd floor is throwing a Jam error code 404. Can someone take a look when free?",
            "created_at": now_ms - 180000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Dave Kowalski",
            "submitter": "dave.k@company.com",
            "department": "Infrastructure & Ops",
            "subject": "URGENT: Entire West Wing Network Down",
            "body": "All computers and VoIP phones in the West Wing lost connectivity simultaneously. Switches in the closet show solid amber lights.",
            "created_at": now_ms - 420000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Alex Patel",
            "submitter": "alex.p@company.com",
            "department": "Talent & Onboarding",
            "subject": "Password reset for new employee",
            "body": "Please reset the Active Directory password for new hire Mark S. starting on Monday.",
            "created_at": now_ms - 900000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Finance Team",
            "submitter": "finance@company.com",
            "department": "Finance & Accounting",
            "subject": "Suspicious email requesting wire transfer",
            "body": "Our CFO received an email from an external domain asking to update bank details for vendor payment immediately. Looks like a phishing attempt.",
            "created_at": now_ms - 1500000,
        },
        {
            "ticket_id": _new_ticket_id(),
            "submitter_name": "Rachel Torres",
            "submitter": "rachel.t@company.com",
            "department": "Marketing & Creative",
            "subject": "Need Photoshop installed",
            "body": "Marketing requires an Adobe Creative Cloud license for the new graphic designer.",
            "created_at": now_ms - 2700000,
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
