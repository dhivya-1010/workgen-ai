"""Unit tests for Phase 1 stabilized agents (Email, Calendar, Notion)."""

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from backend.agents import calendar_agent, email_agent, notion_agent


def test_parse_email_details_meeting():
    text = "Hi team, let's have a meeting on 15/12/2026 at 10:30 am for 1.5 hours."
    parsed = email_agent.parse_email_details(text)
    assert parsed is not None
    assert parsed["detected_type"] == "meeting"
    assert parsed["duration_minutes"] == 90
    assert "2026-12-15T10:30:00" in parsed["start"]


def test_scan_unread_emails_missing_credentials(tmp_path, monkeypatch):
    monkeypatch.setattr(email_agent, "_BACKEND_DIR", tmp_path)
    res = email_agent.scan_unread_emails()
    assert res["scanned_count"] == 0
    assert res["emails"] == []
    assert "missing" in res["error"].lower()


def test_calendar_check_availability_conflict():
    mock_service = MagicMock()
    mock_service.events().list().execute.return_value = {
        "items": [{"id": "1", "summary": "Existing Sync", "start": {"dateTime": "2026-12-15T10:00:00+05:30"}}]
    }
    dt = datetime(2026, 12, 15, 10, 0, tzinfo=calendar_agent.IST)
    res = calendar_agent.check_availability(dt, 60, service=mock_service)
    assert res["available"] is False
    assert len(res["conflicts"]) == 1
    assert res["conflicts"][0]["summary"] == "Existing Sync"


def test_calendar_create_event_decoupled_and_duplicate_blocked(tmp_path, monkeypatch):
    events_file = tmp_path / "events.json"
    monkeypatch.setattr(calendar_agent, "EVENTS_FILE", events_file)

    mock_service = MagicMock()
    mock_service.events().list().execute.return_value = {"items": []}
    mock_service.events().insert().execute.return_value = {"id": "evt_123", "htmlLink": "https://cal.test/evt_123"}

    dt = datetime(2026, 12, 15, 14, 0, tzinfo=calendar_agent.IST)
    with patch.object(calendar_agent, "get_calendar_service", return_value=(mock_service, None)):
        res1 = calendar_agent.create_event("Project Sync", dt, "meeting", 60, check_conflicts=True)
        assert res1["success"] is True
        assert res1["event_id"] == "evt_123"

        # Second call with same title + time should be blocked as duplicate
        res2 = calendar_agent.create_event("Project Sync", dt, "meeting", 60, check_conflicts=True)
        assert res2["success"] is False
        assert res2.get("duplicate") is True


def test_notion_write_summary_raises_on_missing_token(monkeypatch):
    monkeypatch.delenv("NOTION_SUMMARY_TOKEN", raising=False)
    monkeypatch.delenv("MEETING_DATABASE_ID", raising=False)
    with pytest.raises(RuntimeError, match="NOTION_SUMMARY_TOKEN"):
        notion_agent.write_meeting_summary({"title": "Test", "summary": "Hello"})


def test_notion_write_summary_raises_on_http_error(monkeypatch):
    monkeypatch.setenv("NOTION_SUMMARY_TOKEN", "secret_test")
    monkeypatch.setenv("MEETING_DATABASE_ID", "db_test")
    mock_resp = MagicMock(status_code=401, text="Unauthorized")
    with patch("backend.agents.notion_agent.requests.post", return_value=mock_resp):
        with pytest.raises(RuntimeError, match="401"):
            notion_agent.write_meeting_summary({"title": "Test", "summary": "Hello"})
