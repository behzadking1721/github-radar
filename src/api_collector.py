from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.github_collector import GitHubCollector
from src.project_selector import score_verified_api
from src.utils import load_json, required_text

VERIFIED_FREE_STATUSES = {
    "Free and open source",
    "Free public API",
    "Free tier with limitations",
}


def _https_url(value: Any, field: str) -> str:
    url = required_text(value, field)
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or len(url) > 1000:
        raise ValueError(f"{field} must be an HTTPS URL")
    return url


def load_verified_apis(path: Path) -> list[dict[str, Any]]:
    data = load_json(path)
    records = data.get("apis")
    if not isinstance(records, list):
        raise ValueError("Verified API catalog must contain an 'apis' list")
    validated = []
    for index, api in enumerate(records):
        field = f"apis[{index}]"
        if not isinstance(api, dict):
            raise ValueError(f"{field} must be an object")
        status = required_text(api.get("free_status"), f"{field}.free_status")
        if status not in VERIFIED_FREE_STATUSES:
            raise ValueError(f"{field} is not verified as an eligible free service")
        applications = api.get("applications")
        if (
            not isinstance(applications, list)
            or not applications
            or any(not isinstance(value, str) or not value.strip() for value in applications)
        ):
            raise ValueError(f"{field}.applications must be a non-empty list of strings")
        for key in ("registration_required", "api_key_required"):
            if not isinstance(api.get(key), bool):
                raise ValueError(f"{field}.{key} must be true or false")
        limits = api.get("request_limits")
        if limits is not None and (not isinstance(limits, str) or not limits.strip()):
            raise ValueError(f"{field}.request_limits must be text or null")
        validated.append(
            {
                "id": required_text(api.get("id"), f"{field}.id").lower(),
                "title": required_text(api.get("name"), f"{field}.name"),
                "description": required_text(api.get("description"), f"{field}.description"),
                "applications": applications,
                "free_status": status,
                "pricing_evidence": required_text(
                    api.get("pricing_evidence"), f"{field}.pricing_evidence"
                ),
                "pricing_evidence_url": _https_url(
                    api.get("pricing_evidence_url"), f"{field}.pricing_evidence_url"
                ),
                "registration_required": api["registration_required"],
                "api_key_required": api["api_key_required"],
                "request_limits": limits,
                "restrictions": required_text(api.get("restrictions"), f"{field}.restrictions"),
                "docs_url": _https_url(api.get("docs_url"), f"{field}.docs_url"),
                "url": _https_url(api.get("api_url"), f"{field}.api_url"),
                "source": "verified_external_api",
            }
        )
    return validated


class ApiCollector:
    """Find verified external APIs and licensed self-hostable API projects."""

    def __init__(
        self,
        config: dict[str, Any],
        request_json: Any,
        catalog_path: Path | None = None,
    ):
        self.config = config
        self.collector = GitHubCollector(
            {**config, "require_license": True},
            request_json,
        )
        self.catalog_path = catalog_path

    def collect(self, exclude_ids: set[str] | None = None) -> list[dict[str, Any]]:
        excluded_ids = {item.strip().lower() for item in (exclude_ids or set())}
        external = load_verified_apis(self.catalog_path) if self.catalog_path else []
        external = [item for item in external if item["id"] not in excluded_ids]
        for item in external:
            item["selection_score"], item["selection_reasons"] = score_verified_api(item)
        github = [
            {**item, "source": "github_api_project"}
            for item in self.collector.collect(exclude_ids=excluded_ids)
            if item.get("license")
        ]
        return sorted(
            external + github,
            key=lambda item: (-item["selection_score"], item["id"]),
        )

    def enrich(self, item: dict[str, Any]) -> dict[str, Any]:
        if item.get("source") == "github_api_project":
            return self.collector.enrich(item)
        return item
