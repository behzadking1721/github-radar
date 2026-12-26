from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.github_collector import GitHubCollector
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
        category = required_text(api.get("category"), f"{field}.category").lower()
        if category not in {"ai", "developer", "infrastructure", "data", "other"}:
            raise ValueError(f"{field}.category must be ai, developer, infrastructure, data, or other")
        free_quota = required_text(api.get("free_quota"), f"{field}.free_quota")
        quota_period = required_text(api.get("quota_period"), f"{field}.quota_period")
        if api.get("card_required") not in (True, False, None):
            raise ValueError(f"{field}.card_required must be true, false, or null")
        setup_steps = api.get("setup_steps")
        if (
            not isinstance(setup_steps, list)
            or not setup_steps
            or any(not isinstance(value, str) or not value.strip() for value in setup_steps)
        ):
            raise ValueError(f"{field}.setup_steps must be a non-empty list of strings")
        last_verified = required_text(api.get("last_verified"), f"{field}.last_verified")
        from datetime import date
        try:
            date.fromisoformat(last_verified)
        except ValueError as error:
            raise ValueError(f"{field}.last_verified must use YYYY-MM-DD") from error
        token_quota = api.get("token_quota")
        if token_quota is not None and (
            isinstance(token_quota, bool) or not isinstance(token_quota, int) or token_quota < 0
        ):
            raise ValueError(f"{field}.token_quota must be a non-negative integer or null")
        for key in ("context_window", "token_quota_period", "rate_limits", "region_restrictions", "commercial_use"):
            value = api.get(key)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field}.{key} must be text or null")
        validated.append(
            {
                "id": required_text(api.get("id"), f"{field}.id").lower(),
                "title": required_text(api.get("name"), f"{field}.name"),
                "category": category,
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
                "free_quota": free_quota,
                "quota_period": quota_period,
                "token_quota": token_quota,
                "token_quota_period": api.get("token_quota_period"),
                "context_window": api.get("context_window"),
                "rate_limits": api.get("rate_limits"),
                "card_required": api.get("card_required"),
                "setup_steps": setup_steps,
                "signup_url": _https_url(api["signup_url"], f"{field}.signup_url") if api.get("signup_url") else None,
                "region_restrictions": api.get("region_restrictions"),
                "commercial_use": api.get("commercial_use"),
                "last_verified": last_verified,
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

    def collect(self) -> list[dict[str, Any]]:
        external = load_verified_apis(self.catalog_path) if self.catalog_path else []
        github = [
            {**item, "source": "github_api_project"}
            for item in self.collector.collect()
            if item.get("license")
        ]
        return external + github
