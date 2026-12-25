from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any


def fingerprint(item: dict[str, Any]) -> str:
    identity = str(item.get("id") or item.get("url") or "").strip().lower()
    if not identity:
        raise ValueError("A content item must have a stable id or URL")
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


class DuplicateChecker:
    def __init__(self, history: dict[str, Any], channel_id: str):
        self.history = history
        self.channel_id = channel_id
        channels = history.setdefault("channels", {})
        if not isinstance(channels, dict):
            raise ValueError("Published history 'channels' must be an object")
        channel_history = channels.setdefault(channel_id, {})
        if not isinstance(channel_history, dict):
            raise ValueError(f"Published history for {channel_id} must be an object")
        self.items: dict[str, Any] = channel_history

    def contains(self, item: dict[str, Any]) -> bool:
        return fingerprint(item) in self.items

    @property
    def known_ids(self) -> set[str]:
        return {
            record["id"].strip().lower()
            for record in self.items.values()
            if isinstance(record, dict)
            and isinstance(record.get("id"), str)
            and record["id"].strip()
        }

    def reserve(self, item: dict[str, Any]) -> None:
        key = fingerprint(item)
        if key in self.items:
            raise ValueError("Cannot reserve an item already present in published history")
        self.items[key] = {
            "id": str(item.get("id") or item.get("url")),
            "title": str(item.get("title", ""))[:250],
            "url": str(item.get("url", ""))[:1000],
            "status": "pending",
            "attempted_at": datetime.now(timezone.utc).isoformat(),
        }

    def record(self, item: dict[str, Any], message_id: int | None = None) -> None:
        key = fingerprint(item)
        record = self.items.get(key, {})
        record.update(
            {
                "id": str(item.get("id") or item.get("url")),
                "title": str(item.get("title", ""))[:250],
                "url": str(item.get("url", ""))[:1000],
                "status": "published",
                "published_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        if message_id is not None:
            record["telegram_message_id"] = message_id
        self.items[key] = record

    def mark_uncertain(self, item: dict[str, Any]) -> None:
        key = fingerprint(item)
        record = self.items.get(key)
        if not isinstance(record, dict):
            raise ValueError("Cannot mark an unreserved item as uncertain")
        record["status"] = "uncertain"
        record["last_attempt_at"] = datetime.now(timezone.utc).isoformat()

    def release(self, item: dict[str, Any]) -> None:
        key = fingerprint(item)
        record = self.items.get(key)
        if isinstance(record, dict) and record.get("status") == "pending":
            del self.items[key]
