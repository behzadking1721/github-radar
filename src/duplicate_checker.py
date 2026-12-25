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

    def record(self, item: dict[str, Any]) -> None:
        self.items[fingerprint(item)] = {
            "id": str(item.get("id") or item.get("url")),
            "title": str(item.get("title", ""))[:250],
            "url": str(item.get("url", ""))[:1000],
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
