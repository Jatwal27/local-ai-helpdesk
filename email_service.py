import os
import imaplib
import email
from email.header import decode_header
from dotenv import load_dotenv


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
            cdispo = str(part.get('Content-Disposition'))

            if ctype == 'text/plain' and 'attachment' not in cdispo:
                payload = part.get_payload(decode=True)
                if payload:
                    body += payload.decode(errors='ignore')
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            body = payload.decode(errors='ignore')
    return body.strip()


def fetch_unread_emails() -> tuple[list, str | None]:
    """Connect to email server, fetch unread emails. Returns (emails_list, error_message)."""
    load_dotenv(override=True)

    server = os.getenv("IMAP_SERVER", "imap.zoho.ca").strip()
    port = int(os.getenv("IMAP_PORT", "993"))
    user = os.getenv("IMAP_USER", "").strip()
    password = os.getenv("IMAP_PASSWORD", "").strip()

    if not user or not password:
        return [], "No email credentials configured in .env file (IMAP_USER / IMAP_PASSWORD missing)."

    emails_data = []

    try:
        mail = imaplib.IMAP4_SSL(server, port, timeout=8)
        mail.login(user, password)
        mail.select("inbox")

        status, response = mail.search(None, 'UNSEEN')
        if status == 'OK' and response[0]:
            for num in response[0].split():
                typ, msg_data = mail.fetch(num, '(RFC822)')
                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])
                        subject = _decode_str(msg.get("Subject", "No Subject"))
                        from_header = _decode_str(msg.get("From", "unknown@domain.com"))

                        submitter = from_header
                        if "<" in from_header and ">" in from_header:
                            submitter = from_header.split("<")[1].split(">")[0]

                        body = get_email_body(msg) or "(No readable text body provided)"

                        emails_data.append({
                            "subject": subject[:200],
                            "submitter": submitter,
                            "body": body[:2000]
                        })

                mail.store(num, '+FLAGS', '\\Seen')

        mail.logout()
        return emails_data, None
    except Exception as e:
        err_msg = str(e)
        if "AUTHENTICATIONFAILED" in err_msg:
            err_msg = f"Zoho Authentication Failed: Check password or enable IMAP access in Zoho settings."
        return [], f"IMAP Error ({server}:{port}): {err_msg}"
