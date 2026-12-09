"""Unit tests for Phase 2 Central Orchestrator."""

from unittest.mock import patch

from backend import orchestrator


def test_intent_recognition_multi_agent(monkeypatch):
    monkeypatch.setattr(orchestrator, "_parse_intent_with_llm", lambda m, h: None)
    plan = orchestrator.parse_intent("VAZ, check my emails and schedule any important meetings and log to Notion")
    assert plan["intent"] == "multi_agent"
    assert "email_scan" in plan["steps"]
    assert "calendar_check" in plan["steps"]
    assert "calendar_create" in plan["steps"]
    assert "notion_save" in plan["steps"]
    assert plan["requires_confirmation"] is True


def test_single_agent_routing_email_scan(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(orchestrator, "_parse_intent_with_llm", lambda m, h: None)

    with patch.object(
        orchestrator.email_agent,
        "scan_unread_emails",
        return_value={"scanned_count": 2, "emails": [], "error": None},
    ):
        res = orchestrator.handle_command("Check my emails")
        assert res["state"] == "completed"
        assert "Found 0 actionable email(s)" in res["reply"]


def test_multi_agent_confirmation_and_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(orchestrator, "_parse_intent_with_llm", lambda m, h: None)

    mock_emails = [
        {
            "id": "m1",
            "subject": "Architecture Sync",
            "title": "Meeting",
            "start": "2026-12-15T10:00:00+05:30",
            "duration_minutes": 60,
            "detected_type": "meeting",
        }
    ]

    with (
        patch.object(
            orchestrator.email_agent,
            "scan_unread_emails",
            return_value={"scanned_count": 1, "emails": mock_emails, "error": None},
        ),
        patch.object(
            orchestrator.calendar_agent,
            "check_availability",
            return_value={"available": True, "conflicts": [], "error": None},
        ),
        patch.object(
            orchestrator.calendar_agent,
            "create_event",
            return_value={"success": True, "event_id": "evt_1"},
        ) as mock_cal_create,
        patch.object(
            orchestrator.notion_agent,
            "add_event_to_notion",
            return_value={"success": True, "page_id": "page_1"},
        ) as mock_notion,
    ):
        # 1. Command -> awaiting_confirmation
        res1 = orchestrator.handle_command(
            "Check my emails, schedule meetings, and record in Notion",
            session_id="sess-1",
        )
        assert res1["state"] == "awaiting_confirmation"
        assert len(res1["pending_actions"]) == 2

        # 2. Session persisted on disk
        loaded = orchestrator.get_session("sess-1")
        assert loaded is not None
        assert loaded["state"] == "awaiting_confirmation"

        # 3. Confirm -> executes Calendar + Notion
        res2 = orchestrator.confirm_session("sess-1", approved=True)
        assert res2["state"] == "completed"
        assert len(res2["executed"]) == 2
        mock_cal_create.assert_called_once()
        mock_notion.assert_called_once()


def test_agent_failure_handling(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(orchestrator, "_parse_intent_with_llm", lambda m, h: None)

    with patch.object(
        orchestrator.email_agent,
        "scan_unread_emails",
        return_value={"scanned_count": 0, "emails": [], "error": "Gmail token expired"},
    ):
        res = orchestrator.handle_command("Check my emails", session_id="sess-err")
        assert res["state"] == "failed"
        assert "Gmail token expired" in res["reply"]


def test_duplicate_execution_prevention(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    session = orchestrator.get_or_create_session("sess-dup")
    action = {
        "type": "calendar_create",
        "title": "Sync",
        "start": "2026-12-15T10:00:00+05:30",
        "duration_minutes": 60,
    }
    session["pending_actions"] = [action, action]
    session["state"] = "awaiting_confirmation"
    orchestrator._save_session(session)

    with patch.object(
        orchestrator.calendar_agent,
        "create_event",
        return_value={"success": True, "event_id": "evt_dup"},
    ) as mock_cal:
        res = orchestrator.confirm_session("sess-dup", approved=True)
        assert res["state"] == "completed"
        mock_cal.assert_called_once()
        assert res["executed"][1]["status"] == "skipped_duplicate"


def test_email_send_requires_confirmation_and_executes_on_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(orchestrator, "_parse_intent_with_llm", lambda m, h: None)

    with patch.object(
        orchestrator.email_agent,
        "send_email",
        return_value={"success": True, "message_id": "msg_1", "error": None},
    ) as mock_send:
        res1 = orchestrator.handle_command(
            "Send email to alice@example.com about tomorrow's sync",
            session_id="sess-email-1",
        )
        assert res1["state"] == "awaiting_confirmation"
        assert len(res1["pending_actions"]) == 1
        assert res1["pending_actions"][0]["type"] == "email_send"
        mock_send.assert_not_called()

        res2 = orchestrator.confirm_session("sess-email-1", approved=True)
        assert res2["state"] == "completed"
        mock_send.assert_called_once()


def test_email_send_rejection_cancels_without_sending(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(orchestrator, "_parse_intent_with_llm", lambda m, h: None)

    with patch.object(orchestrator.email_agent, "send_email") as mock_send:
        orchestrator.handle_command(
            "Send email to bob@example.com",
            session_id="sess-email-rej",
        )
        res = orchestrator.confirm_session("sess-email-rej", approved=False)
        assert res["state"] == "idle"
        mock_send.assert_not_called()


def test_email_send_duplicate_prevention(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrator, "SESSIONS_FILE", tmp_path / "sessions.json")
    session = orchestrator.get_or_create_session("sess-email-dup")
    action = {
        "type": "email_send",
        "to": "alice@example.com",
        "subject": "Sync",
        "body": "Hello",
    }
    session["pending_actions"] = [action, action]
    session["state"] = "awaiting_confirmation"
    orchestrator._save_session(session)

    with patch.object(
        orchestrator.email_agent,
        "send_email",
        return_value={"success": True, "message_id": "msg_dup", "error": None},
    ) as mock_send:
        res = orchestrator.confirm_session("sess-email-dup", approved=True)
        assert res["state"] == "completed"
        mock_send.assert_called_once()
        assert res["executed"][1]["status"] == "skipped_duplicate"
