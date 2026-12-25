from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def score_repository(
    item: dict[str, Any],
    rules: dict[str, Any],
    *,
    require_license: bool = False,
    now: datetime | None = None,
) -> tuple[float, list[str]] | None:
    if item.get("archived") is not False or item.get("fork") is not False:
        return None

    topics_value = item.get("topics", [])
    topics = {
        topic.strip().lower()
        for topic in topics_value
        if isinstance(topic, str) and topic.strip()
    } if isinstance(topics_value, list) else set()
    required_any = {
        topic.lower() for topic in rules.get("required_topics_any", []) if isinstance(topic, str)
    }
    required_all = {
        topic.lower() for topic in rules.get("required_topics_all", []) if isinstance(topic, str)
    }
    excluded = {
        topic.lower() for topic in rules.get("excluded_topics", []) if isinstance(topic, str)
    }
    if required_any and not topics.intersection(required_any):
        return None
    if required_all and not required_all.issubset(topics):
        return None
    if topics.intersection(excluded):
        return None
    matching_topics = sorted(topics.intersection(required_any | required_all))

    try:
        stars = max(0, int(item.get("stars", 0)))
        forks = max(0, int(item.get("forks", 0)))
        minimum_stars = max(0, int(rules.get("min_stars", 0)))
        maximum_inactive_days = max(0, int(rules.get("max_inactive_days", 365)))
    except (TypeError, ValueError):
        return None
    if stars < minimum_stars:
        return None

    license_name = item.get("license")
    if require_license and (
        not isinstance(license_name, str)
        or not license_name.strip()
        or license_name.strip().upper() in {"NOASSERTION", "NONE", "NULL"}
    ):
        return None

    pushed_at = _parse_datetime(item.get("pushed_at") or item.get("updated_at"))
    if pushed_at is None:
        return None
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    current_time = current_time.astimezone(timezone.utc)
    inactive_days = max(0, (current_time - pushed_at).days)
    if inactive_days > maximum_inactive_days:
        return None

    created_at = _parse_datetime(item.get("created_at"))
    age_days = max(0, (current_time - created_at).days) if created_at else None
    star_velocity = stars / max(age_days, 30) if age_days is not None else 0.0

    relevance_score = 35.0 if required_any or required_all else 0.0
    star_score = min(20.0, math.log10(stars + 1) * 5)
    fork_score = min(10.0, math.log10(forks + 1) * 2.5)
    if inactive_days <= 7:
        activity_score = 20.0
    elif inactive_days <= 30:
        activity_score = 17.0
    elif inactive_days <= 90:
        activity_score = 13.0
    elif inactive_days <= 180:
        activity_score = 9.0
    else:
        activity_score = 4.0
    velocity_score = min(15.0, math.log10(1 + star_velocity) * 7.5)

    topic_reason = (
        f"topic fit {relevance_score:.1f}/35 ({', '.join(matching_topics)})"
        if matching_topics
        else f"topic fit {relevance_score:.1f}/35 (no topic rule)"
    )
    reasons = [
        topic_reason,
        f"stars {star_score:.1f}/20 ({stars})",
        f"forks {fork_score:.1f}/10 ({forks})",
        f"activity {activity_score:.1f}/20 (pushed {inactive_days}d ago)",
        (
            f"average star velocity {velocity_score:.1f}/15 "
            f"({star_velocity:.2f} stars/day; lifetime proxy)"
            if age_days is not None
            else "average star velocity 0.0/15 (creation date unavailable)"
        ),
    ]
    score = round(
        relevance_score + star_score + fork_score + activity_score + velocity_score,
        2,
    )
    return score, reasons


def score_verified_api(item: dict[str, Any]) -> tuple[float, list[str]]:
    status_scores = {
        "Free public API": 35.0,
        "Free and open source": 30.0,
        "Free tier with limitations": 25.0,
    }
    status = str(item.get("free_status", ""))
    status_score = status_scores.get(status, 0.0)
    applications = item.get("applications")
    application_count = len(applications) if isinstance(applications, list) else 0
    application_score = min(20.0, application_count * 4.0)
    evidence_score = (
        20.0
        if item.get("pricing_evidence_url") and item.get("docs_url") and item.get("url")
        else 0.0
    )
    registration_score = 0.0 if item.get("registration_required") is True else 10.0
    api_key_score = 0.0 if item.get("api_key_required") is True else 10.0
    limits_score = 5.0 if isinstance(item.get("request_limits"), str) and item["request_limits"] else 0.0

    reasons = [
        f"verified free status {status_score:.1f}/35",
        f"documented applications {application_score:.1f}/20 ({application_count})",
        f"official evidence and docs {evidence_score:.1f}/20",
        f"no-registration access {registration_score:.1f}/10",
        f"no-key access {api_key_score:.1f}/10",
        f"published rate limits {limits_score:.1f}/5",
    ]
    return round(
        status_score
        + application_score
        + evidence_score
        + registration_score
        + api_key_score
        + limits_score,
        2,
    ), reasons
