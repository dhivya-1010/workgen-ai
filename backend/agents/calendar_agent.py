"""Calendar Agent — Google Calendar availability checks, duplicate prevention, and event creation."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

logger = logging.getLogger("agentx.calendar_agent")

_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv()

EVENTS_FILE = _BACKEND_DIR / "events.json"
IST = timezone(timedelta(hours=5, minutes=30))
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
]


def get_calendar_service() -> tuple[Any | None, str | None]:
    """Return an authenticated Google Calendar service using existing token only (non-blocking)."""
    creds_file = _BACKEND_DIR / "credentials.json"
    token_file = _BACKEND_DIR / "token.json"

    if not creds_file.exists() or not token_file.exists():
        return None, "Calendar credentials not configured (credentials.json / token.json missing)."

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
                return None, "Calendar token expired and cannot be refreshed without re-authorising."

        service = build("calendar", "v3", credentials=creds)
        return service, None
    except Exception as exc:
        logger.error("Calendar auth error: %s", exc)
        return None, f"Calendar auth error: {exc}"


def _load_local_events() -> list[dict[str, Any]]:
    if not EVENTS_FILE.exists():
        return []
    try:
        data = json.loads(EVENTS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_local_event(title: str, start_time: datetime, intent_type: str) -> None:
    events = _load_local_events()
    events.append({
        "title": title,
        "start": start_time.isoformat(),
        "type": intent_type,
        "reminded_30": False,
        "reminded_10": False,
    })
    EVENTS_FILE.write_text(json.dumps(events, indent=2), encoding="utf-8")


def check_availability(
    start_time: datetime,
    duration_minutes: int = 60,
    service: Any | None = None,
) -> dict[str, Any]:
    """Check Google Calendar for conflicting events in [start_time, start_time + duration]."""
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=IST)
    end_time = start_time + timedelta(minutes=duration_minutes)

    if service is None:
        service, auth_error = get_calendar_service()
        if not service:
            return {"available": False, "conflicts": [], "error": auth_error}

    try:
        resp = service.events().list(
            calendarId="primary",
            timeMin=start_time.isoformat(),
            timeMax=end_time.isoformat(),
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        items = resp.get("items", [])
        conflicts = [
            {
                "id": item.get("id"),
                "summary": item.get("summary", "Busy"),
                "start": item.get("start", {}).get("dateTime") or item.get("start", {}).get("date"),
                "end": item.get("end", {}).get("dateTime") or item.get("end", {}).get("date"),
            }
            for item in items
        ]
        return {"available": len(conflicts) == 0, "conflicts": conflicts, "error": None}
    except Exception as exc:
        logger.error("Calendar availability check failed: %s", exc)
        return {"available": False, "conflicts": [], "error": f"Availability check failed: {exc}"}


def is_duplicate_event(
    title: str,
    start_time: datetime,
    service: Any | None = None,
) -> bool:
    """Check both local events.json and Google Calendar for an existing matching event."""
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=IST)

    # 1. Local events.json check
    for ev in _load_local_events():
        if ev.get("title", "").strip().lower() == title.strip().lower() and ev.get("start") == start_time.isoformat():
            return True

    # 2. Remote Google Calendar check
    if service is None:
        service, _ = get_calendar_service()
    if service:
        try:
            window_start = (start_time - timedelta(minutes=1)).isoformat()
            window_end = (start_time + timedelta(minutes=1)).isoformat()
            resp = service.events().list(
                calendarId="primary",
                timeMin=window_start,
                timeMax=window_end,
                singleEvents=True,
            ).execute()
            for item in resp.get("items", []):
                if item.get("summary", "").strip().lower() == title.strip().lower():
                    return True
        except Exception as exc:
            logger.warning("Remote duplicate check failed: %s", exc)

    return False


def create_event(
    title: str,
    start_time: datetime,
    intent_type: str = "meeting",
    duration_minutes: int = 60,
    check_conflicts: bool = True,
) -> dict[str, Any]:
    """Create a Google Calendar event (decoupled from Notion) with duplicate & conflict checks."""
    if start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=IST)
    end_time = start_time + timedelta(minutes=duration_minutes)

    service, auth_error = get_calendar_service()
    if not service:
        return {"success": False, "error": auth_error}

    if is_duplicate_event(title, start_time, service=service):
        logger.info("Duplicate event skipped: %s at %s", title, start_time.isoformat())
        return {
            "success": False,
            "duplicate": True,
            "error": f"Event '{title}' at {start_time.isoformat()} already exists.",
        }

    if check_conflicts:
        avail = check_availability(start_time, duration_minutes, service=service)
        if avail.get("error"):
            return {"success": False, "error": avail["error"]}
        if not avail["available"]:
            return {
                "success": False,
                "conflict": True,
                "conflicts": avail["conflicts"],
                "error": f"Time slot conflicts with {len(avail['conflicts'])} existing event(s).",
            }

    event_body = {
        "summary": title,
        "description": f"Created by AgentX Calendar Agent ({intent_type})",
        "start": {"dateTime": start_time.isoformat(), "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": end_time.isoformat(), "timeZone": "Asia/Kolkata"},
        "reminders": {
            "useDefault": False,
            "overrides": [{"method": "popup", "minutes": 30}],
        },
    }

    try:
        created = service.events().insert(calendarId="primary", body=event_body).execute()
        _save_local_event(title, start_time, intent_type)
        logger.info("Created Google Calendar event: %s (%s)", title, created.get("id"))
        return {
            "success": True,
            "event_id": created.get("id"),
            "html_link": created.get("htmlLink"),
            "title": title,
            "start": start_time.isoformat(),
            "end": end_time.isoformat(),
            "error": None,
        }
    except Exception as exc:
        logger.error("Failed to create calendar event: %s", exc)
        return {"success": False, "error": f"Failed to create calendar event: {exc}"}
