from __future__ import annotations

from typing import Any

from src.github_collector import GitHubCollector


class FutureTechCollector:
    def __init__(self, config: dict[str, Any], request_json: Any):
        self.collector = GitHubCollector(config, request_json)

    def collect(self) -> list[dict[str, Any]]:
        return [
            {**item, "source": "future_tech"}
            for item in self.collector.collect()
            if item.get("license")
        ]
