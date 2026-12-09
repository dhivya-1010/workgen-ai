"""Central Orchestrator — coordinates Email, Calendar, and Notion agents with persistent sessions and approval workflows."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

from backend.agents import calendar_agent, email_agent, notion_agent

logger = logging.getLogger("agentx.orchestrator")

_BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv()

SESSIONS_FILE = _BACKEND_DIR / "vaz_sessions.json"

VALID_STATES = {
    "idle",
    "planning",
    "awaiting_confirmation",
    "executing",
    "completed",
    "failed",
}


# ------------------------------------------------------------------
# Persistent Session Store
# ------------------------------------------------------------------

def _load_sessions() -> dict[str, dict[str, Any]]:
    if not SESSIONS_FILE.exists():
        return {}
    try:
        data = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Failed to load sessions file: %s", exc)
        return {}


def _save_sessions(sessions: dict[str, dict[str, Any]]) -> None:
    SESSIONS_FILE.write_text(json.dumps(sessions, indent=2), encoding="utf-8")


def get_or_create_session(session_id: str | None = None) -> dict[str, Any]:
    """Load an existing session or create a new persistent one."""
    sessions = _load_sessions()
    sid = (session_id or "").strip() or str(uuid4())
    if sid not in sessions:
        sessions[sid] = {
            "session_id": sid,
            "state": "idle",
            "history": [],
            "context": {},
            "pending_actions": [],
            "executed_keys": [],
            "last_result": None,
            "updated_at": datetime.now(calendar_agent.IST).isoformat(),
        }
        _save_sessions(sessions)
    return sessions[sid]


def get_session(session_id: str) -> dict[str, Any] | None:
    """Return a session by ID, or None if not found."""
    return _load_sessions().get(session_id)


def _save_session(session: dict[str, Any]) -> None:
    sessions = _load_sessions()
    session["updated_at"] = datetime.now(calendar_agent.IST).isoformat()
    sessions[session["session_id"]] = session
    _save_sessions(sessions)


# ------------------------------------------------------------------
# Intent Recognition & Planning (OpenAI -> Gemini -> Deterministic)
# ------------------------------------------------------------------

def _parse_intent_with_llm(message: str, history: list[dict[str, str]]) -> dict[str, Any] | None:
    """Use OpenAI or Gemini to classify intent and extract multi-step plan."""
    system_prompt = (
        "You are the AgentX Central Orchestrator. Analyze the user's request and return JSON ONLY.\n"
        "Allowed agents: email, calendar, notion, chat.\n"
        "Return schema:\n"
        '{"intent": "email_to_calendar|email_to_notion|calendar_to_notion|notion_to_email|multi_agent|scan_emails|check_calendar|create_event|save_notion|chat", '
        '"steps": ["email_scan", "calendar_check", "calendar_create", "notion_save"], '
        '"requires_confirmation": true|false, '
        '"params": {"title": "", "date": "", "time": "", "duration_minutes": 60}}\n'
    )
    recent = "\n".join(f"{m['role']}: {m['content']}" for m in history[-4:])
    user_prompt = f"Recent context:\n{recent}\n\nCurrent request: {message}"

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=openai_key)
            model = os.getenv("OPENAI_MODEL") or "gpt-4o-mini"
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                max_tokens=300,
            )
            raw = (resp.choices[0].message.content or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning("OpenAI intent parsing failed: %s", exc)

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            from google import genai

            client = genai.Client(api_key=gemini_key)
            model = os.getenv("GEMINI_MODEL", "models/gemini-2.5-flash-lite")
            resp = client.models.generate_content(
                model=model,
                contents=f"{system_prompt}\n\n{user_prompt}",
            )
            raw = (resp.text or "").strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
            return json.loads(raw)
        except Exception as exc:
            logger.warning("Gemini intent parsing failed: %s", exc)

    return None


def parse_intent(message: str, history: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Parse user message into structured intent, steps, and parameters."""
    llm_plan = _parse_intent_with_llm(message, history or [])
    if llm_plan and isinstance(llm_plan, dict) and llm_plan.get("intent"):
        return llm_plan

    # Deterministic fallback
    lowered = message.lower()
    has_send_email = any(k in lowered for k in ("send email", "send an email", "email to ", "mail to "))
    has_email = any(k in lowered for k in ("email", "emails", "inbox", "gmail", "mail"))
    has_cal = any(k in lowered for k in ("schedule", "calendar", "meeting", "meetings", "availability", "book"))
    has_notion = any(k in lowered for k in ("notion", "record", "log", "notes", "task"))

    steps: list[str] = []
    if has_send_email:
        intent = "email_send"
        steps = ["email_send"]
    elif has_email and has_cal and has_notion:
        intent = "multi_agent"
        steps = ["email_scan", "calendar_check", "calendar_create", "notion_save"]
    elif has_email and has_cal:
        intent = "email_to_calendar"
        steps = ["email_scan", "calendar_check", "calendar_create"]
    elif has_email and has_notion:
        intent = "email_to_notion"
        steps = ["email_scan", "notion_save"]
    elif has_cal and has_notion:
        intent = "calendar_to_notion"
        steps = ["calendar_check", "calendar_create", "notion_save"]
    elif has_email:
        intent = "scan_emails"
        steps = ["email_scan"]
    elif has_cal:
        intent = "check_calendar"
        steps = ["calendar_check"]
    elif has_notion:
        intent = "save_notion"
        steps = ["notion_save"]
    else:
        intent = "chat"
        steps = ["chat"]

    requires_confirmation = any(s in steps for s in ("calendar_create", "email_send"))
    return {
        "intent": intent,
        "steps": steps,
        "requires_confirmation": requires_confirmation,
        "params": {},
    }


# ------------------------------------------------------------------
# Workflow Execution & Confirmation
# ------------------------------------------------------------------

def _action_key(action: dict[str, Any]) -> str:
    if action.get("type") == "email_send":
        return f"email_send:{action.get('to', '').strip().lower()}:{action.get('subject', '').strip().lower()}"
    return f"{action.get('type')}:{action.get('title', '').strip().lower()}:{action.get('start', '')}"


def _execute_pending_actions(session: dict[str, Any]) -> dict[str, Any]:
    """Execute approved pending_actions with duplicate prevention."""
    session["state"] = "executing"
    _save_session(session)

    executed: list[dict[str, Any]] = []
    errors: list[str] = []
    executed_keys = set(session.get("executed_keys", []))

    for action in session.get("pending_actions", []):
        key = _action_key(action)
        if key in executed_keys:
            executed.append({"action": action.get("type"), "status": "skipped_duplicate", "title": action.get("title")})
            continue

        atype = action.get("type")
        try:
            if atype == "calendar_create":
                start_dt = datetime.fromisoformat(action["start"])
                res = calendar_agent.create_event(
                    title=action.get("title", "AgentX Meeting"),
                    start_time=start_dt,
                    intent_type=action.get("intent_type", "meeting"),
                    duration_minutes=int(action.get("duration_minutes", 60)),
                    check_conflicts=True,
                )
                if res.get("success"):
                    executed_keys.add(key)
                    executed.append({"action": "calendar_create", "status": "completed", "result": res})
                else:
                    errors.append(res.get("error", "Calendar creation failed"))
            elif atype == "email_send":
                res = email_agent.send_email(
                    to=action.get("to", ""),
                    subject=action.get("subject", "Message from AgentX"),
                    body=action.get("body", ""),
                )
                if res.get("success"):
                    executed_keys.add(key)
                    executed.append({"action": "email_send", "status": "completed", "result": res})
                else:
                    errors.append(res.get("error", "Email send failed"))
            elif atype == "notion_save":
                start_dt = datetime.fromisoformat(action["start"])
                res = notion_agent.add_event_to_notion(
                    title=action.get("title", "AgentX Meeting"),
                    start_time=start_dt,
                )
                executed_keys.add(key)
                executed.append({"action": "notion_save", "status": "completed", "result": res})
            elif atype == "email_send":
                res = email_agent.send_email(
                    to=action.get("to", ""),
                    subject=action.get("subject", "Message from AgentX"),
                    body=action.get("body", ""),
                )
                if res.get("success"):
                    executed_keys.add(key)
                    executed.append({"action": "email_send", "status": "completed", "result": res})
                else:
                    errors.append(res.get("error", "Email send failed"))
            else:
                errors.append(f"Unsupported action type: {atype}")
        except Exception as exc:
            logger.error("Action %s failed: %s", atype, exc)
            errors.append(str(exc))

    session["executed_keys"] = list(executed_keys)
    session["pending_actions"] = []
    session["state"] = "failed" if errors and not executed else "completed"
    reply = (
        f"Completed {len(executed)} action(s)."
        + (f" Issues: {'; '.join(errors)}" if errors else "")
    )
    session["last_result"] = {"executed": executed, "errors": errors, "reply": reply}
    session["history"].append({"role": "assistant", "content": reply})
    _save_session(session)

    return {
        "session_id": session["session_id"],
        "state": session["state"],
        "reply": reply,
        "executed": executed,
        "errors": errors,
    }


def handle_command(message: str, session_id: str | None = None) -> dict[str, Any]:
    """Process a natural-language VAZ command through the Central Orchestrator."""
    session = get_or_create_session(session_id)
    session["history"].append({"role": "user", "content": message})

    # Handle inline confirmation if session is awaiting_confirmation
    lowered = message.strip().lower()
    if session["state"] == "awaiting_confirmation":
        if any(w in lowered for w in ("yes", "approve", "confirm", "go ahead", "proceed", "do it")):
            return _execute_pending_actions(session)
        if any(w in lowered for w in ("no", "cancel", "stop", "abort", "reject")):
            session["pending_actions"] = []
            session["state"] = "idle"
            reply = "Cancelled the pending actions."
            session["history"].append({"role": "assistant", "content": reply})
            _save_session(session)
            return {"session_id": session["session_id"], "state": "idle", "reply": reply, "pending_actions": []}

    session["state"] = "planning"
    _save_session(session)

    plan = parse_intent(message, session["history"])
    steps = plan.get("steps", [])
    context = session.get("context", {})
    pending: list[dict[str, Any]] = []
    notes: list[str] = []

    # Step 1: Email Scan
    if "email_scan" in steps:
        scan_res = email_agent.scan_unread_emails(max_results=10)
        if scan_res.get("error"):
            session["state"] = "failed"
            reply = f"Email scan failed: {scan_res['error']}"
            session["history"].append({"role": "assistant", "content": reply})
            _save_session(session)
            return {"session_id": session["session_id"], "state": "failed", "reply": reply, "error": scan_res["error"]}

        emails = scan_res.get("emails", [])
        context["last_emails"] = emails
        notes.append(f"Found {len(emails)} actionable email(s) out of {scan_res.get('scanned_count', 0)} unread.")

        # Step 2: Calendar Availability Check for each detected email
        if "calendar_check" in steps or "calendar_create" in steps:
            for em in emails:
                start_str = em.get("start")
                if not start_str:
                    continue
                start_dt = datetime.fromisoformat(start_str)
                dur = int(em.get("duration_minutes", 60))
                avail = calendar_agent.check_availability(start_dt, dur)
                em["available"] = avail.get("available", False)
                em["conflicts"] = avail.get("conflicts", [])
                if "calendar_create" in steps and avail.get("available"):
                    pending.append({
                        "type": "calendar_create",
                        "title": em.get("subject") or em.get("title") or "Meeting",
                        "start": start_str,
                        "duration_minutes": dur,
                        "intent_type": em.get("detected_type", "meeting"),
                    })
                if "notion_save" in steps:
                    pending.append({
                        "type": "notion_save",
                        "title": em.get("subject") or em.get("title") or "Meeting",
                        "start": start_str,
                    })
        elif "notion_save" in steps:
            for em in emails:
                if em.get("start"):
                    pending.append({
                        "type": "notion_save",
                        "title": em.get("subject") or em.get("title") or "Email Task",
                        "start": em["start"],
                    })

    # Step 1b: Email Send (always requires confirmation)
    if "email_send" in steps:
        params = plan.get("params") or {}
        to_addr = params.get("to") or ""
        if not to_addr:
            match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", message)
            to_addr = match.group(0) if match else ""
        pending.append({
            "type": "email_send",
            "to": to_addr,
            "subject": params.get("subject") or "Message from AgentX",
            "body": params.get("body") or message,
            "title": f"Email to {to_addr or 'recipient'}",
        })

    session["context"] = context

    if pending:
        session["pending_actions"] = pending
        session["state"] = "awaiting_confirmation"
        summary_lines = [
            f"- {a['type']}: {a['title']}" + (f" at {a['start']}" if a.get("start") else "")
            for a in pending
        ]
        reply = (
            " ".join(notes)
            + f" I have {len(pending)} proposed action(s):\n"
            + "\n".join(summary_lines)
            + "\nShould I proceed?"
        )
        session["history"].append({"role": "assistant", "content": reply})
        _save_session(session)
        return {
            "session_id": session["session_id"],
            "state": "awaiting_confirmation",
            "reply": reply,
            "pending_actions": pending,
            "intent": plan.get("intent"),
        }

    session["state"] = "completed"
    reply = " ".join(notes) if notes else "No actionable items found."
    session["history"].append({"role": "assistant", "content": reply})
    _save_session(session)
    return {
        "session_id": session["session_id"],
        "state": "completed",
        "reply": reply,
        "pending_actions": [],
        "intent": plan.get("intent"),
    }


def confirm_session(session_id: str, approved: bool = True) -> dict[str, Any]:
    """Explicitly approve or reject pending actions for a session."""
    session = get_session(session_id)
    if not session:
        return {"error": "Session not found", "state": "failed"}

    if session["state"] != "awaiting_confirmation":
        return {
            "session_id": session_id,
            "state": session["state"],
            "reply": "No actions awaiting confirmation.",
        }

    if not approved:
        session["pending_actions"] = []
        session["state"] = "idle"
        reply = "Pending actions rejected."
        session["history"].append({"role": "assistant", "content": reply})
        _save_session(session)
        return {"session_id": session_id, "state": "idle", "reply": reply}

    return _execute_pending_actions(session)
