"""Notion Agent — Notion integration for meeting events and summaries with strict error handling."""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

logger = logging.getLogger("agentx.notion_agent")

_BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(_BACKEND_DIR / ".env")
load_dotenv()

NOTION_API_URL = "https://api.notion.com/v1/pages"
NOTION_VERSION = "2022-06-28"
DEFAULT_MEETING_DB_ID = "31461e925a9480d29a9fefc14d9ac655"


def add_event_to_notion(title: str, start_time: datetime) -> dict[str, Any]:
    """Create a meeting/event entry in Notion. Raises RuntimeError on missing config or API error."""
    token = os.getenv("NOTION_MEETING_TOKEN", "").strip()
    if not token:
        raise RuntimeError("NOTION_MEETING_TOKEN is not configured.")

    database_id = os.getenv("NOTION_DATABASE_ID", DEFAULT_MEETING_DB_ID).strip()
    try:
        from notion_client import Client

        notion = Client(auth=token)
        response = notion.pages.create(
            parent={"database_id": database_id},
            properties={
                "Name": {"title": [{"text": {"content": title[:200]}}]},
                "Date": {"date": {"start": start_time.isoformat()}},
                "Status": {"select": {"name": "Scheduled"}},
            },
        )
        logger.info("Saved event '%s' to Notion.", title)
        return {"success": True, "page_id": response.get("id")}
    except Exception as exc:
        logger.error("Notion event creation failed: %s", exc)
        raise RuntimeError(f"Notion event creation failed: {exc}") from exc


def write_meeting_summary(summary: dict[str, Any]) -> dict[str, Any]:
    """Write a structured meeting summary to Notion. Raises RuntimeError on failure."""
    token = os.getenv("NOTION_SUMMARY_TOKEN", "").strip()
    database_id = os.getenv("MEETING_DATABASE_ID", "").strip()

    if not token:
        raise RuntimeError("NOTION_SUMMARY_TOKEN is not configured.")
    if not database_id:
        raise RuntimeError("MEETING_DATABASE_ID is not configured.")

    title = str(summary.get("title") or "Meeting Summary")[:200]
    summary_text = str(summary.get("summary") or "")[:2000]
    decisions = summary.get("decisions") or []
    actions = summary.get("actions") or []
    next_steps = summary.get("next_steps") or []

    decisions_text = "\n".join(str(d) for d in decisions)[:2000]
    actions_text = "\n".join(
        f"{a.get('owner', 'Unassigned')} - {a.get('task', '')} ({a.get('deadline', 'TBD')})"
        if isinstance(a, dict)
        else str(a)
        for a in actions
    )[:2000]
    next_steps_text = "\n".join(str(s) for s in next_steps)[:2000]

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Notion-Version": NOTION_VERSION,
    }
    payload = {
        "parent": {"database_id": database_id},
        "properties": {
            "Name": {"title": [{"text": {"content": title}}]},
            "Summary": {"rich_text": [{"text": {"content": summary_text}}]},
            "Decisions": {"rich_text": [{"text": {"content": decisions_text}}]},
            "Actions": {"rich_text": [{"text": {"content": actions_text}}]},
            "Next Steps": {"rich_text": [{"text": {"content": next_steps_text}}]},
        },
    }

    try:
        response = requests.post(NOTION_API_URL, headers=headers, json=payload, timeout=15)
    except requests.RequestException as exc:
        logger.error("Notion API request failed: %s", exc)
        raise RuntimeError(f"Notion API request failed: {exc}") from exc

    if response.status_code not in (200, 201):
        logger.error("Notion API returned %d: %s", response.status_code, response.text[:300])
        raise RuntimeError(f"Notion API error ({response.status_code}): {response.text[:200]}")

    data = response.json()
    logger.info("Saved meeting summary '%s' to Notion (%s).", title, data.get("id"))
    return {"success": True, "page_id": data.get("id")}
