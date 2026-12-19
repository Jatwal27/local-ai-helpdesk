import email
from email.header import decode_header
from email.utils import parseaddr
import imaplib
import os
import random
import threading
import time
from typing import Callable, Optional

from dotenv import load_dotenv

MAX_EMAILS_PER_POLL = 20
DEFAULT_POLL_INTERVAL_SEC = 60
MIN_POLL_INTERVAL_SEC = 60
MAX_BACKOFF_SEC = 600


def _now_ms() -> int:
    return int(time.time() * 1000)


def _decode_str(s: str) -> str:
    if not s:
        return ""
    decoded_parts = decode_header(s)
    result = ""
    for content, encoding in decoded_parts:
        if isinstance(content, bytes):
            try:
                result += content.decode(encoding or "utf-8", errors="ignore")
            except Exception:
                result += content.decode("utf-8", errors="ignore")
        else:
            result += str(content)
    return result


def get_email_body(msg) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            cdispo = str(part.get("Content-Disposition") or "")
            if ctype == "text/plain" and "attachment" not in cdispo:
                payload = part.get_payload(decode=True)
                if payload:
                    body += payload.decode(errors="ignore")
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            body = payload.decode(errors="ignore")
    return body.strip()


def is_imap_configured() -> bool:
    load_dotenv(override=True)
    return bool(os.getenv("IMAP_USER", "").strip() and os.getenv("IMAP_PASSWORD", "").strip())


def get_imap_settings() -> dict:
    load_dotenv(override=True)
    return {
        "server": os.getenv("IMAP_SERVER", "imap.zohocloud.ca").strip(),
        "port": int(os.getenv("IMAP_PORT", "993") or "993"),
        "user": os.getenv("IMAP_USER", "").strip(),
        "has_password": bool(os.getenv("IMAP_PASSWORD", "").strip()),
        "configured": is_imap_configured(),
    }


def test_imap_connection(
    server: str,
    port: int,
    user: str,
    password: Optional[str] = None,
) -> dict:
    load_dotenv(override=True)
    pwd = (password or "").strip() or os.getenv("IMAP_PASSWORD", "").strip()
    if not server.strip() or not user.strip() or not pwd:
        return {"ok": False, "error": "Server, username, and password are required."}

    mail: Optional[imaplib.IMAP4_SSL] = None
    try:
        mail = imaplib.IMAP4_SSL(server.strip(), int(port), timeout=10)
        mail.login(user.strip(), pwd)
        _, msgs = mail.select("INBOX", readonly=True)
        _, unseen = mail.search(None, "UNSEEN")
        total = int(msgs[0].decode()) if msgs and msgs[0] else 0
        unseen_cnt = len(unseen[0].split()) if unseen and unseen[0] else 0
        return {"ok": True, "total": total, "unseen": unseen_cnt}
    except Exception as e:
        err = str(e)
        if "AUTHENTICATIONFAILED" in err:
            err = "Authentication failed — verify App-Specific Password and IMAP access."
        return {"ok": False, "error": err}
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass


def fetch_unread_emails() -> tuple[list[dict], Optional[str]]:
    """Connect to IMAP over SSL, fetch up to MAX_EMAILS_PER_POLL unread emails, and mark them Seen."""
    load_dotenv(override=True)

    server = os.getenv("IMAP_SERVER", "imap.zohocloud.ca").strip()
    port = int(os.getenv("IMAP_PORT", "993"))
    user = os.getenv("IMAP_USER", "").strip()
    password = os.getenv("IMAP_PASSWORD", "").strip()

    if not user or not password:
        return [], "IMAP credentials not configured in .env."

    emails_data: list[dict] = []
    mail: Optional[imaplib.IMAP4_SSL] = None

    try:
        mail = imaplib.IMAP4_SSL(server, port, timeout=10)
        mail.login(user, password)
        mail.select("INBOX")

        status, response = mail.search(None, "UNSEEN")
        if status == "OK" and response and response[0]:
            msg_nums = response[0].split()[:MAX_EMAILS_PER_POLL]
            for num in msg_nums:
                _, msg_data = mail.fetch(num, "(RFC822)")
                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])
                        subject = _decode_str(msg.get("Subject", "No Subject")).strip() or "No Subject"
                        raw_from = _decode_str(msg.get("From", "unknown@domain.com"))
                        display_name, email_addr = parseaddr(raw_from)
                        submitter = email_addr or raw_from
                        submitter_name = display_name.strip() or submitter.split("@")[0] or "Email Submitter"
                        body = get_email_body(msg) or "(No readable text body provided)"

                        emails_data.append({
                            "submitter_name": submitter_name[:120],
                            "submitter": submitter[:200],
                            "subject": subject[:200],
                            "body": body[:4000],
                        })

                mail.store(num, "+FLAGS", "\\Seen")

        return emails_data, None
    except Exception as e:
        err_msg = str(e)
        if "AUTHENTICATIONFAILED" in err_msg:
            err_msg = "IMAP authentication failed: check App-Specific Password and IMAP access in Zoho."
        return [], f"IMAP Error ({server}:{port}): {err_msg}"
    finally:
        # Always close IMAP session so Zoho concurrent connection limits are never exhausted.
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass


class ImapSyncWorker:
    """Polls IMAP on a gentle 3-minute cadence with jitter and error backoff."""

    def __init__(
        self,
        ingest_fn: Callable[[list[dict]], None],
        fetch_fn: Callable[[], tuple[list[dict], Optional[str]]] = fetch_unread_emails,
        interval_sec: Optional[int] = None,
    ):
        self._ingest_fn = ingest_fn
        self._fetch_fn = fetch_fn
        self._sync_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        env_interval = int(os.getenv("IMAP_POLL_INTERVAL_SEC", str(DEFAULT_POLL_INTERVAL_SEC)))
        base_interval = interval_sec if interval_sec is not None else env_interval
        self.interval_sec: int = max(MIN_POLL_INTERVAL_SEC, base_interval)

        self.consecutive_errors: int = 0
        self.last_sync_at_ms: int = 0
        self.last_ingested_at_ms: int = 0
        self.next_sync_at_ms: int = 0
        self.last_fetched: int = 0
        self.last_error: Optional[str] = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="imap-sync-worker", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def sync_once(self) -> tuple[int, Optional[str]]:
        if not self._sync_lock.acquire(blocking=False):
            return 0, "IMAP sync already in progress."

        try:
            emails, err = self._fetch_fn()
            now_ms = _now_ms()
            self.last_sync_at_ms = now_ms

            if err:
                self.consecutive_errors += 1
                self.last_error = err
                self.last_fetched = 0
                return 0, err

            self.consecutive_errors = 0
            self.last_error = None
            self.last_fetched = len(emails)
            self.next_sync_at_ms = now_ms + self.interval_sec * 1000
            if emails:
                self._ingest_fn(emails)
                self.last_ingested_at_ms = now_ms
            return len(emails), None
        finally:
            self._sync_lock.release()

    def _next_wait_seconds(self) -> float:
        if self.consecutive_errors > 0:
            return min(MAX_BACKOFF_SEC, self.interval_sec * (2 ** min(self.consecutive_errors, 3)))
        jitter = random.uniform(-3.0, 3.0)
        return max(55.0, self.interval_sec + jitter)

    def _loop(self):
        # Short initial delay on startup so Uvicorn finishes booting cleanly.
        self.next_sync_at_ms = _now_ms() + 5000
        if self._stop_event.wait(5.0):
            return
        while not self._stop_event.is_set():
            if is_imap_configured():
                self.sync_once()
            wait_sec = self._next_wait_seconds()
            self.next_sync_at_ms = _now_ms() + int(wait_sec * 1000)
            if self._stop_event.wait(wait_sec):
                break

    def status(self) -> dict:
        now_ms = _now_ms()
        return {
            "configured": is_imap_configured(),
            "interval_sec": self.interval_sec,
            "server_now_ms": now_ms,
            "next_sync_at_ms": self.next_sync_at_ms,
            "last_sync_at_ms": self.last_sync_at_ms,
            "last_ingested_at_ms": self.last_ingested_at_ms,
            "last_fetched": self.last_fetched,
            "last_error": self.last_error,
        }
