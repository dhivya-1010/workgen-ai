"""Email Agent — Gmail integration, email parsing, and intent classification."""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

logger = logging.getLogger("agentx.email_agent")

_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv()

IST = timezone(timedelta(hours=5, minutes=30))
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]


def get_gmail_service() -> tuple[Any | None, str | None]:
    """Return an authenticated Gmail service using existing token only (non-blocking)."""
    creds_file = _BACKEND_DIR / "credentials.json"
    token_file = _BACKEND_DIR / "token.json"

    if not creds_file.exists() or not token_file.exists():
        return None, "Gmail credentials not configured (credentials.json / token.json missing)."

    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                token_file.write_text(creds.to_json(), encoding="utf-8")
            else:
                return None, "Gmail token expired and cannot be refreshed without re-authorising."

        service = build("gmail", "v1", credentials=creds)
        return service, None
    except Exception as exc:
        logger.error("Gmail auth error: %s", exc)
        return None, f"Gmail auth error: {exc}"


def decode_email_body(payload: dict) -> str:
    """Extract plain-text body from a Gmail message payload."""
    body = payload.get("body", {}).get("data")
    if body:
        return base64.urlsafe_b64decode(body).decode(errors="ignore")
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain":
            data = part.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode(errors="ignore")
    return ""


def get_email_header(headers: list[dict], name: str) -> str:
    """Return the value of a specific email header (case-insensitive)."""
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def classify_email_intent(text: str) -> str:
    """Classify email intent into 'exam', 'meeting', 'deadline', or 'none'."""
    lowered = text.lower()
    if "exam" in lowered:
        return "exam"
    if "meeting" in lowered or "sync" in lowered or "call" in lowered:
        return "meeting"

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return "none"

    try:
        from google import genai

        client = genai.Client(api_key=gemini_key)
        model_name = os.getenv("GEMINI_MODEL", "models/gemini-2.5-flash-lite")
        prompt = (
            "Classify this email into one of: exam, meeting, deadline, none.\n"
            'Return JSON only: {"type": "exam | meeting | deadline | none"}\n\n'
            f"Email:\n{text[:1500]}"
        )
        response = client.models.generate_content(model=model_name, contents=prompt)
        raw = (response.text or "").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
        data = json.loads(raw)
        return str(data.get("type", "none")).lower()
    except Exception as exc:
        logger.warning("Gemini email classification failed: %s", exc)
        return "none"


def parse_email_details(text: str) -> dict[str, Any] | None:
    """Extract structured meeting/event details from email text."""
    lowered = text.lower()
    detected_type = classify_email_intent(text)
    if detected_type == "none":
        return None

    date_match = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", text)
    if not date_match:
        return None

    try:
        date_obj = datetime.strptime(date_match.group(1), "%d/%m/%Y")
    except ValueError:
        return None

    time_match = re.search(r"(\d{1,2}:\d{2}\s*(am|pm))", lowered)
    if time_match:
        try:
            time_obj = datetime.strptime(time_match.group(1), "%I:%M %p").time()
        except ValueError:
            time_obj = datetime.strptime("09:00", "%H:%M").time()
    else:
        time_obj = datetime.strptime("09:00", "%H:%M").time()

    duration_match = re.search(r"(\d+(\.\d+)?)\s*hour", lowered)
    duration_minutes = int(float(duration_match.group(1)) * 60) if duration_match else 60
    start = datetime.combine(date_obj.date(), time_obj).replace(tzinfo=IST)

    return {
        "detected_type": detected_type,
        "title": detected_type.capitalize(),
        "start": start.isoformat(),
        "duration_minutes": duration_minutes,
    }


def scan_unread_emails(max_results: int = 10) -> dict[str, Any]:
    """Scan unread Gmail messages and return parsed meeting/event candidates."""
    gmail, auth_error = get_gmail_service()
    if not gmail:
        return {"scanned_count": 0, "emails": [], "error": auth_error}

    try:
        results = gmail.users().messages().list(
            userId="me", labelIds=["UNREAD"], maxResults=max_results
        ).execute()
        messages = results.get("messages", [])
        parsed_emails = []

        for msg in messages:
            msg_data = gmail.users().messages().get(
                userId="me", id=msg["id"], format="full"
            ).execute()
            payload_data = msg_data.get("payload", {})
            headers = payload_data.get("headers", [])
            text = decode_email_body(payload_data) or msg_data.get("snippet", "")
            parsed = parse_email_details(text)
            if not parsed:
                continue
            parsed_emails.append({
                "id": msg["id"],
                "subject": get_email_header(headers, "Subject") or parsed["title"],
                "sender": get_email_header(headers, "From") or "Unknown",
                "preview": text[:500],
                **parsed,
            })

        logger.info("Scanned %d unread emails, found %d actionable items.", len(messages), len(parsed_emails))
        return {"scanned_count": len(messages), "emails": parsed_emails, "error": None}
    except Exception as exc:
        logger.error("Gmail scan failed: %s", exc)
        return {"scanned_count": 0, "emails": [], "error": f"Gmail scan failed: {exc}"}


def mark_email_read(message_id: str) -> bool:
    """Remove UNREAD label from a Gmail message."""
    gmail, auth_error = get_gmail_service()
    if not gmail:
        logger.warning("Cannot mark email read: %s", auth_error)
        return False
    try:
        gmail.users().messages().modify(
            userId="me", id=message_id, body={"removeLabelIds": ["UNREAD"]}
        ).execute()
        logger.info("Marked email %s as read.", message_id)
        return True
    except Exception as exc:
        logger.error("Failed to mark email %s as read: %s", message_id, exc)
        return False


def send_email(to: str, subject: str, body: str) -> dict[str, Any]:
    """Send an email via Gmail API. Should only be called after explicit user confirmation."""
    if not to or not to.strip():
        return {"success": False, "error": "Recipient email address is required."}

    gmail, auth_error = get_gmail_service()
    if not gmail:
        return {"success": False, "error": auth_error}

    try:
        from email.mime.text import MIMEText

        mime_msg = MIMEText(body or "")
        mime_msg["to"] = to.strip()
        mime_msg["subject"] = subject or "Message from AgentX"
        raw = base64.urlsafe_b64encode(mime_msg.as_bytes()).decode("utf-8")

        sent = gmail.users().messages().send(userId="me", body={"raw": raw}).execute()
        logger.info("Sent email to %s (id=%s)", to, sent.get("id"))
        return {"success": True, "message_id": sent.get("id"), "error": None}
    except Exception as exc:
        logger.error("Failed to send email to %s: %s", to, exc)
        return {"success": False, "error": f"Failed to send email: {exc}"}
