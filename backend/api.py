import base64
import json
import logging
import os
import re
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from dotenv import load_dotenv

logger = logging.getLogger("api")

# Absolute path to the backend directory — used for credential files
_BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv()


def _get_gmail_service():
    """Return an authenticated Gmail service using existing token only.

    Never launches a browser / blocks. Returns None if credentials are
    missing, expired without a refresh token, or refresh fails.
    """
    creds_file = _BACKEND_DIR / "credentials.json"
    token_file = _BACKEND_DIR / "token.json"

    if not creds_file.exists() or not token_file.exists():
        return None, "Gmail credentials not configured (credentials.json / token.json missing)."

    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        SCOPES = [
            "https://www.googleapis.com/auth/gmail.modify",
            "https://www.googleapis.com/auth/calendar",
        ]
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
                token_file.write_text(creds.to_json())
            else:
                return None, "Gmail token expired and cannot be refreshed without re-authorising."

        service = build("gmail", "v1", credentials=creds)
        return service, None
    except Exception as exc:
        return None, f"Gmail auth error: {exc}"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Eagerly initialize the transcription model on application startup."""
    logger.info("Starting AgentX API — initializing transcription engine …")
    try:
        from backend.live_transcript import get_engine

        engine = get_engine()
        success = engine.ensure_initialized()
        if success:
            logger.info(
                "Transcription engine ready (backend: %s)", engine.backend
            )
        else:
            logger.error(
                "Transcription engine failed to initialize: %s",
                engine._init_error or "unknown error",
            )
    except Exception as exc:
        logger.error("Transcription engine init raised: %s", exc)
    yield
    logger.info("Shutting down AgentX API.")


app = FastAPI(title="AgentX API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register Organization Knowledge Module routes
from modules.organization_knowledge.routes import router as org_knowledge_router
app.include_router(org_knowledge_router)


class ChatMessage(BaseModel):
    role: str = "user"
    content: str


class ChatRequest(BaseModel):
    message: str | None = None
    messages: list[ChatMessage] | list[dict] | None = None


class TranscriptRequest(BaseModel):
    transcript: str


class TopicRequest(BaseModel):
    topic: str


class JournalRequest(BaseModel):
    entry: str


class TaskCreateRequest(BaseModel):
    title: str


class TaskUpdateRequest(BaseModel):
    title: str | None = None
    done: bool | None = None


class EmailRequest(BaseModel):
    action: str | None = None
    email: dict | None = None


class KnowledgeRequest(BaseModel):
    query: str = ""


class PipelineRequest(BaseModel):
    transcript: str = ""
    use_sample: bool = True


class FollowUpCreateRequest(BaseModel):
    title: str
    source: str = "Task"
    due_date: str = ""
    priority: str = "medium"


class FollowUpUpdateRequest(BaseModel):
    priority: str | None = None    # "high" | "medium" | "low"
    status: str | None = None      # "pending" | "completed"


def _decode_email_body(payload):
    body = payload.get("body", {}).get("data")
    if body:
        return base64.urlsafe_b64decode(body).decode(errors="ignore")
    for part in payload.get("parts", []):
        if part.get("mimeType") == "text/plain":
            data = part.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode(errors="ignore")
    return ""


def _email_header(headers, name):
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def _parse_email_details(text, backend_main):
    lowered = text.lower()
    detected_type = backend_main.classify_email_type(text)
    if "exam" in lowered:
        detected_type = "exam"
    elif "meeting" in lowered:
        detected_type = "meeting"
    if detected_type == "none":
        return None
    date_match = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", text)
    if not date_match:
        return None
    date_obj = datetime.strptime(date_match.group(1), "%d/%m/%Y")
    time_match = re.search(r"(\d{1,2}:\d{2}\s*(am|pm))", lowered)
    time_obj = datetime.strptime(time_match.group(1), "%I:%M %p").time() if time_match else datetime.strptime("09:00", "%H:%M").time()
    duration_match = re.search(r"(\d+(\.\d+)?)\s*hour", lowered)
    duration_minutes = int(float(duration_match.group(1)) * 60) if duration_match else 60
    start = datetime.combine(date_obj.date(), time_obj).replace(tzinfo=backend_main.IST)
    return {
        "detected_type": detected_type,
        "title": detected_type.capitalize(),
        "start": start.isoformat(),
        "duration_minutes": duration_minutes,
    }


def _load_json_list(path):
    file_path = Path(path)
    if not file_path.exists():
        return []
    try:
        return json.loads(file_path.read_text(encoding="utf-8"))
    except Exception:
        return []


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/chat")
def chat_endpoint(payload: ChatRequest):
    """Chat endpoint for VAZ using OpenAI with Gemini fallback."""
    user_msg = (payload.message or "").strip()
    history = payload.messages or []

    formatted_messages = []
    for msg in history:
        if isinstance(msg, dict):
            r = msg.get("role", "user")
            c = msg.get("content", "")
        else:
            r = getattr(msg, "role", "user")
            c = getattr(msg, "content", "")
        if c:
            formatted_messages.append({"role": r, "content": c})

    # Ensure current user message is included in conversation history
    if user_msg and (not formatted_messages or formatted_messages[-1]["content"] != user_msg):
        formatted_messages.append({"role": "user", "content": user_msg})

    if not formatted_messages:
        return {"reply": "Hi! How can I help you today?", "role": "assistant"}

    system_prompt = (
        "You are VAZ, an intelligent, concise, and helpful AI assistant for the AgentX workspace. "
        "You assist users with task management, meeting intelligence, research, and general productivity questions. "
        "Keep your responses natural, friendly, accurate, and concise."
    )

    # 1. Try OpenAI if API key is provided
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model = os.getenv("OPENAI_MODEL") or os.getenv("ORG_KNOWLEDGE_OPENAI_LLM_MODEL") or "gpt-4o-mini"
    if openai_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=openai_key)
            api_messages = [{"role": "system", "content": system_prompt}] + formatted_messages
            response = client.chat.completions.create(
                model=openai_model,
                messages=api_messages,
                temperature=0.7,
                max_tokens=800,
            )
            reply_text = response.choices[0].message.content.strip()
            if reply_text:
                return {"reply": reply_text, "role": "assistant"}
        except Exception as exc:
            logger.warning("OpenAI chat error: %s. Trying fallback.", exc)

    # 2. Try Gemini fallback if key is present
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            from google import genai
            client = genai.Client(api_key=gemini_key)
            model_name = os.getenv("GEMINI_MODEL", "models/gemini-flash-lite-latest")

            conversation_str = "\n".join(
                f"{'User' if m['role'] == 'user' else 'VAZ'}: {m['content']}"
                for m in formatted_messages
            )
            full_prompt = f"{system_prompt}\n\nConversation:\n{conversation_str}\n\nVAZ:"

            resp = client.models.generate_content(
                model=model_name,
                contents=full_prompt,
            )
            reply_text = (resp.text or "").strip()
            if reply_text:
                return {"reply": reply_text, "role": "assistant"}
        except Exception as exc:
            logger.error("Gemini chat fallback error: %s", exc)

    # 3. Graceful fallback reply if no API key is active
    last_user_query = formatted_messages[-1]["content"].lower() if formatted_messages else ""
    if any(greeting in last_user_query for greeting in ["hi", "hello", "hey"]):
        return {
            "reply": "Hello! I'm VAZ, your AI assistant. You can ask me to help with tasks, meetings, research, and workspace insights.",
            "role": "assistant",
        }

    return {
        "reply": f"I received your message: \"{formatted_messages[-1]['content']}\". AI chat is ready! (Note: to enable full LLM completions, ensure an OPENAI_API_KEY or GEMINI_API_KEY is configured in your environment).",
        "role": "assistant",
    }


@app.post("/summarize")
def summarize(payload: TranscriptRequest):
    from backend.knowledge_hub import store_meeting
    from backend.meeting_summarizer import summarize_meeting

    result = summarize_meeting(payload.transcript)
    store_meeting(result)
    return result


@app.post("/research")
def research(payload: TopicRequest):
    from backend.research_engine import generate_research_package

    return generate_research_package(payload.topic)


# ------------------------------------------------------------------
# Task Management (Journal AI → Todo List)
# ------------------------------------------------------------------

@app.get("/tasks")
def get_all_tasks():
    """Return all tasks + aggregate stats."""
    from backend.journal_ai import get_task_stats, get_tasks

    return {
        "tasks": get_tasks(),
        "stats": get_task_stats(),
    }


@app.post("/tasks")
def add_task(payload: TaskCreateRequest):
    """Create a new task."""
    from backend.journal_ai import create_task

    return create_task(payload.title)


@app.put("/tasks/{task_id}")
def edit_task(task_id: str, payload: TaskUpdateRequest):
    """Update a task (title and/or done status)."""
    from backend.journal_ai import update_task

    update_data = {}
    if payload.title is not None:
        update_data["title"] = payload.title
    if payload.done is not None:
        update_data["done"] = payload.done

    result = update_task(task_id, update_data)
    if result is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return result


@app.delete("/tasks/{task_id}")
def remove_task(task_id: str):
    """Delete a task."""
    from backend.journal_ai import delete_task

    if not delete_task(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    return {"status": "deleted", "id": task_id}


@app.get("/tasks/stats")
def task_stats():
    """Return only the aggregate statistics."""
    from backend.journal_ai import get_task_stats

    return get_task_stats()


# ------------------------------------------------------------------
# Action Agent — unites pending tasks + unread emails
# ------------------------------------------------------------------

@app.get("/action-agent")
def action_agent():
    """Return pending tasks + unread email count + stats for the Action Agent dashboard."""
    from backend.journal_ai import get_task_stats, get_tasks

    tasks = get_tasks()
    stats = get_task_stats()

    # Try to scan unread emails (gracefully handle missing config)
    unread_count = 0
    unread_emails = []
    email_error = None

    gmail, email_error = _get_gmail_service()
    if gmail:
        try:
            results = gmail.users().messages().list(
                userId="me", labelIds=["UNREAD"], maxResults=10
            ).execute()
            messages = results.get("messages", [])
            unread_count = len(messages)
            for msg in messages:
                msg_data = gmail.users().messages().get(
                    userId="me", id=msg["id"], format="full"
                ).execute()
                payload_data = msg_data.get("payload", {})
                headers = payload_data.get("headers", [])
                text = _decode_email_body(payload_data) or msg_data.get("snippet", "")
                unread_emails.append({
                    "id": msg["id"],
                    "subject": _email_header(headers, "Subject") or "No subject",
                    "sender": _email_header(headers, "From") or "Unknown",
                    "preview": text[:300],
                })
        except Exception as e:
            email_error = str(e)

    return {
        "tasks": [t for t in tasks if not t["done"]],
        "task_stats": stats,
        "unread_count": unread_count,
        "unread_emails": unread_emails,
        "email_error": email_error,
    }


@app.post("/transcribe")
async def transcribe(file: UploadFile = File(...)):
    """Receive browser-recorded audio and return transcribed text."""
    from backend.live_transcript import transcribe_audio_file

    audio_bytes = await file.read()
    print(f"[transcribe] Received {len(audio_bytes)} bytes, filename={file.filename}, content_type={file.content_type}")
    result = transcribe_audio_file(audio_bytes)
    if result.get("error"):
        print(f"[transcribe] Error: {result['error']}")
    else:
        print(f"[transcribe] Transcript ({len(result.get('segments', []))} segments): {result.get('transcript', '')[:100]}")
    return result


@app.post("/knowledge-hub")
def knowledge_hub(payload: KnowledgeRequest):
    query = payload.query.strip().lower()
    entries = _load_json_list("knowledge_base.json")
    if query:
        entries = [entry for entry in entries if query in json.dumps(entry).lower()]
    normalized = []
    for entry in reversed(entries[-20:]):
        data = entry.get("data", {}) if isinstance(entry, dict) else {}

        # Determine source
        raw_source = entry.get("source") or entry.get("type", "Knowledge Hub")
        if raw_source.lower() in ["meeting", "meeting intelligence"]:
            source = "Meeting Intelligence"
        elif raw_source.lower() in ["pipeline", "meeting pipeline"]:
            source = "Meeting Pipeline"
        elif raw_source.lower() in ["research", "research copilot"]:
            source = "Research Copilot"
        elif raw_source.lower() in ["journal", "journal ai"]:
            source = "Journal AI"
        elif raw_source.lower() in ["live transcript", "live transcription"]:
            source = "Live Transcript"
        else:
            source = str(raw_source).title()

        # Determine actual title
        raw_title = data.get("title") or entry.get("title") or ""
        if not raw_title or raw_title.strip().lower() == "short meeting title":
            summary_snippet = (data.get("summary") or "").strip()
            if summary_snippet and summary_snippet.strip().lower() != "short summary":
                raw_title = summary_snippet.split(".")[0][:60]
            else:
                raw_title = f"{source} Entry"

        normalized.append({
            "type": entry.get("type", "entry"),
            "source": source,
            "title": raw_title,
            "summary": data.get("summary") or json.dumps(data or entry, ensure_ascii=False),
        })
    return {"entries": normalized}


@app.post("/scan-emails")
def scan_emails(payload: EmailRequest):
    # Handle actions (calendar / notion) first
    if payload.action and payload.email:
        email = payload.email
        start = email.get("start")
        if not start:
            raise HTTPException(status_code=400, detail="Selected email has no detected date/time.")
        start_time = datetime.fromisoformat(start)
        title = email.get("title") or email.get("subject") or "AgentX Event"
        intent_type = email.get("detected_type") or email.get("type") or "task"
        duration_minutes = int(email.get("duration_minutes") or 60)
        try:
            if payload.action == "calendar":
                from backend.agents.calendar_agent import create_event

                res = create_event(
                    title=title,
                    start_time=start_time,
                    intent_type=intent_type,
                    duration_minutes=duration_minutes,
                    check_conflicts=True,
                )
                if not res.get("success"):
                    raise HTTPException(status_code=400, detail=res.get("error", "Calendar event creation failed."))
                return {"status": "ok", "message": "calendar action completed.", "event": res}
            elif payload.action == "notion":
                from backend.agents.notion_agent import add_event_to_notion

                res = add_event_to_notion(title, start_time)
                return {"status": "ok", "message": "notion action completed.", "notion": res}
            else:
                raise HTTPException(status_code=400, detail="Unsupported action requested.")
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to execute {payload.action} action: {e}")

    # Scan emails — uses safe non-blocking credential loader
    gmail, auth_error = _get_gmail_service()

    if not gmail:
        return {
            "scanned_count": 0,
            "detected_emails": [],
            "upcoming_events": _load_json_list(str(_BACKEND_DIR / "events.json")),
            "error": auth_error or "Gmail not configured.",
        }

    try:
        from backend import main as backend_main
    except Exception:
        sys.path.insert(0, str(_BACKEND_DIR))
        import main as backend_main  # type: ignore

    try:
        results = gmail.users().messages().list(userId="me", labelIds=["UNREAD"], maxResults=5).execute()
        messages = results.get("messages", [])
        detected_emails = []
        for message in messages:
            message_data = gmail.users().messages().get(userId="me", id=message["id"], format="full").execute()
            payload_data = message_data.get("payload", {})
            headers = payload_data.get("headers", [])
            text = _decode_email_body(payload_data) or message_data.get("snippet", "")
            parsed = _parse_email_details(text, backend_main)
            if not parsed:
                continue
            detected_emails.append({
                "id": message["id"],
                "subject": _email_header(headers, "Subject") or parsed["title"],
                "sender": _email_header(headers, "From"),
                "preview": text[:500],
                **parsed,
            })

        return {
            "scanned_count": len(messages),
            "detected_emails": detected_emails,
            "upcoming_events": _load_json_list(str(_BACKEND_DIR / "events.json")),
        }
    except Exception as e:
        return {
            "scanned_count": 0,
            "detected_emails": [],
            "upcoming_events": _load_json_list(str(_BACKEND_DIR / "events.json")),
            "error": f"Gmail scan failed: {e}",
        }


@app.post("/pipeline/run")
def pipeline_run(payload: PipelineRequest):
    from backend.knowledge_hub import store_meeting
    from backend.meeting_summarizer import summarize_meeting

    sample_transcript = (
        "Alice: We need to finish the AgentX meeting summarizer.\n"
        "Bob: I'll integrate the Notion API.\n"
        "Charlie: I'll test the system tomorrow.\n"
        "Alice: Let's present it Friday.\n"
    )

    transcript = payload.transcript if payload.transcript.strip() else sample_transcript

    summary = summarize_meeting(transcript)
    store_meeting(summary)

    notion_status = "Notion token not configured"
    try:
        from backend.agents.notion_agent import write_meeting_summary
        write_meeting_summary(summary)
        notion_status = "Summary saved to Notion"
    except Exception as e:
        notion_status = f"Notion write skipped: {e}"

    return {
        "summary_data": summary,
        "notion": {"message": notion_status},
    }


# ------------------------------------------------------------------
# Insight Agent — AI-generated insights from Email Intelligence, Meeting Intelligence,
# Organizational Knowledge, and Analytics
# ------------------------------------------------------------------

@app.get("/insights")
def get_all_insights():
    """Return all AI-generated insights."""
    from backend.insight_agent import get_all_insights as _get_all, get_insight_stats

    insights = _get_all()
    stats = get_insight_stats()
    return {"insights": insights, "stats": stats}


# ------------------------------------------------------------------
# VAZ Central Orchestrator Endpoints
# ------------------------------------------------------------------

class VazCommandRequest(BaseModel):
    message: str
    session_id: str | None = None


class VazConfirmRequest(BaseModel):
    session_id: str
    approved: bool = True


@app.post("/vaz/command")
def vaz_command(payload: VazCommandRequest):
    """Process a natural-language VAZ command via the Central Orchestrator."""
    from backend.orchestrator import handle_command

    return handle_command(payload.message, session_id=payload.session_id)


@app.post("/vaz/confirm")
def vaz_confirm(payload: VazConfirmRequest):
    """Approve or reject pending orchestrator actions for a session."""
    from backend.orchestrator import confirm_session

    result = confirm_session(payload.session_id, approved=payload.approved)
    if result.get("error") == "Session not found":
        raise HTTPException(status_code=404, detail="Session not found")
    return result


@app.get("/vaz/session/{session_id}")
def vaz_get_session(session_id: str):
    """Retrieve persistent session state and history."""
    from backend.orchestrator import get_session

    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)

