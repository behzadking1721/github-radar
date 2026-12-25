from __future__ import annotations

import html
from typing import Any
from urllib.parse import urlparse

from src.readme_evidence import extract_readme_evidence
from src.utils import required_text

UNKNOWN = "در اطلاعات عمومی این مخزن اعلام نشده است."


def _escape(value: Any, limit: int = 600) -> str:
    text = str(value).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return html.escape(text, quote=True)


def _escape_excerpt(value: str, limit: int = 220) -> str:
    text = html.escape(value.strip(), quote=True)
    if len(text) <= limit:
        return text
    text = text[: limit - 1]
    if text.rfind("&") > text.rfind(";"):
        text = text[: text.rfind("&")]
    return text.rstrip() + "…"


def _safe_url(value: Any) -> str:
    url = required_text(value, "item.url")
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("Content links must be valid HTTPS URLs")
    return html.escape(url, quote=True)


def _link(label: str, url: str) -> str:
    return f'<a href="{_safe_url(url)}">{_escape(label, 120)}</a>'


def _topics(item: dict[str, Any]) -> list[str]:
    topics = item.get("topics", [])
    return [str(topic).strip() for topic in topics[:8] if str(topic).strip()] if isinstance(topics, list) else []


def _repo_link(item: dict[str, Any]) -> str:
    return _link("مشاهدهٔ مخزن GitHub", required_text(item.get("url"), "item.url"))


def _license_text(value: Any) -> str:
    if not value or str(value).strip().upper() in {"NOASSERTION", "NONE", "NULL"}:
        return "مجوز از طریق اطلاعات عمومی GitHub قابل تأیید نیست؛ پیش از استفاده، فایل LICENSE مخزن را بررسی کنید."
    return _escape(value, 100)


README_SECTION_LABELS = (
    ("problem", "🎯 مسئله‌ای که README بیان می‌کند:"),
    ("overview", "📖 معرفی در README:"),
    ("features", "⚙️ امکاناتی که README مستند کرده است:"),
    ("usage", "🚀 روش یا نمونهٔ استفاده در README:"),
    ("audience", "👥 مخاطب اعلام‌شده در README:"),
    ("limitations", "⚠️ محدودیت‌ها و پیش‌نیازهای ذکرشده:"),
    ("experimental", "🧪 موارد آزمایشی یا ناپایدار، طبق README:"),
    ("planned", "🗺 برنامه‌های آینده (نه قابلیت فعلی):"),
)


def _readme_link(item: dict[str, Any]) -> str:
    readme_url = item.get("readme_url")
    if isinstance(readme_url, str) and readme_url.strip():
        return _link("مشاهدهٔ README رسمی", readme_url)
    return _link("مشاهدهٔ مخزن رسمی (README در آن)", required_text(item.get("url"), "item.url"))


def _append_github_description(lines: list[str], item: dict[str, Any]) -> None:
    description = item.get("description")
    if isinstance(description, str) and description.strip():
        lines.extend(
            [
                "📝 توضیح رسمی ثبت‌شده در GitHub (نقل‌قول):",
                f"«{_escape(description)}»",
            ]
        )
    else:
        lines.append("📝 توضیح رسمی کوتاهی برای این مخزن در GitHub ثبت نشده است.")


def _append_readme_evidence(lines: list[str], item: dict[str, Any]) -> bool:
    evidence = extract_readme_evidence(item.get("readme_text"))
    has_evidence = False
    for key, label in README_SECTION_LABELS:
        excerpts = evidence[key]
        if not excerpts:
            continue
        has_evidence = True
        lines.extend(["", label])
        lines.append(f"• «{_escape_excerpt(excerpts[0])}»")
    if not has_evidence:
        lines.extend(
            [
                "",
                "⚠️ README در دسترس نبود یا بخش‌های توضیحی کافی نداشت؛ "
                "کاربرد عملی و امکانات پروژه از شواهد موجود قابل تأیید نیست.",
            ]
        )
    return has_evidence


def _github_hashtags(topics: list[str]) -> str:
    import re

    tags = ["#GitHubRadar", "#OpenSource"]
    for topic in topics:
        tag = re.sub(r"[^A-Za-z0-9_\u0600-\u06FF]", "", topic.replace("-", "_"))
        if tag:
            candidate = "#" + tag
            if candidate.lower() not in {value.lower() for value in tags}:
                tags.append(candidate)
        if len(tags) >= 6:
            break
    return " ".join(tags)


def format_github(item: dict[str, Any], channel_title: str) -> str:
    raw_topics = _topics(item)
    topics = "، ".join(_escape(topic, 60) for topic in raw_topics[:6]) if raw_topics else UNKNOWN
    language = _escape(item.get("language") or UNKNOWN, 100)
    stats = []
    for key, label in (("stars", "ستاره"), ("forks", "انشعاب")):
        value = item.get(key)
        if isinstance(value, int) and value >= 0:
            stats.append(f"{label}: {value:,}")

    project = required_text(item.get("title"), "item.title")
    project_url = required_text(item.get("url"), "item.url")
    lines = [
        f"<b>🔎 {_escape(project, 160)}</b>",
        _safe_url(project_url),
        "",
        f"<b>{_escape(channel_title, 100)}</b>",
        "",
    ]
    _append_github_description(lines, item)
    _append_readme_evidence(lines, item)
    lines.extend(
        [
            "",
            f"🛠 زبان اصلی ثبت‌شده در GitHub: {language}",
            f"📄 مجوز: {_license_text(item.get('license'))}",
            f"🧩 برچسب‌های رسمی GitHub (نه شرح قابلیت): {topics}",
            f"⭐ آمار GitHub: {_escape(' | '.join(stats) if stats else UNKNOWN, 120)}",
            "",
            f"📚 {_readme_link(item)}",
            _repo_link(item),
            "",
            _github_hashtags(raw_topics),
        ]
    )
    return "\n".join(lines)


def format_api(item: dict[str, Any], channel_title: str) -> str:
    if item.get("source") == "verified_external_api":
        return _format_verified_external_api(item, channel_title)
    license_name = _escape(required_text(item.get("license"), "item.license"), 100)
    lines = [
        f"<b>{_escape(channel_title, 100)}</b>",
        "",
        f"📌 پروژهٔ API: <b>{_escape(required_text(item.get('title'), 'item.title'), 160)}</b>",
        "",
    ]
    _append_github_description(lines, item)
    _append_readme_evidence(lines, item)
    lines.extend(
        [
            "",
            "💳 وضعیت هزینه:",
            f"کد مخزن با مجوز {license_name} مشخص شده است؛ این موضوع به‌تنهایی "
            "رایگان‌بودن یک سرویس میزبانی‌شده را تأیید نمی‌کند.",
            "🪪 ثبت‌نام و کلید API:",
            "برای سرویس میزبانی‌شده از این مخزن قابل تأیید نیست.",
            "⏱ محدودیت درخواست و شرایط سرویس میزبانی‌شده نیز در این مخزن تأیید نشده است.",
            "",
            f"📚 {_readme_link(item)}",
            _repo_link(item),
        ]
    )
    return "\n".join(lines)


def _format_verified_external_api(item: dict[str, Any], channel_title: str) -> str:
    description = _escape(required_text(item.get("description"), "item.description"))
    applications = item.get("applications", [])
    if not isinstance(applications, list) or not applications:
        raise ValueError("Verified API must list its practical applications")
    uses = "، ".join(_escape(value, 100) for value in applications[:5])
    limits = item.get("request_limits")
    limits_text = (
        _escape(limits, 300)
        if isinstance(limits, str) and limits.strip()
        else "Pricing or free-tier limits could not be verified."
    )
    registration = "بله" if item.get("registration_required") else "خیر"
    api_key = "بله" if item.get("api_key_required") else "خیر"
    docs = _link("مستندات رسمی", required_text(item.get("docs_url"), "item.docs_url"))
    api_link = _link("وب‌سایت/API", required_text(item.get("url"), "item.url"))
    evidence = _link(
        "منبع وضعیت هزینه",
        required_text(item.get("pricing_evidence_url"), "item.pricing_evidence_url"),
    )
    return "\n".join(
        [
            f"<b>{_escape(channel_title, 100)}</b>",
            "",
            f"📌 API: <b>{_escape(required_text(item.get('title'), 'item.title'), 160)}</b>",
            "",
            "📝 کارکرد:",
            description,
            f"⚙️ کاربردها: {uses}",
            f"💳 وضعیت: {_escape(required_text(item.get('free_status'), 'item.free_status'), 100)}",
            f"🔎 پشتوانهٔ قیمت: {_escape(required_text(item.get('pricing_evidence'), 'item.pricing_evidence'))} ({evidence})",
            f"🪪 ثبت‌نام لازم است؟ {registration} | کلید API لازم است؟ {api_key}",
            f"⏱ محدودیت رسمی: {limits_text}",
            f"⚠️ محدودیت‌های مهم: {_escape(required_text(item.get('restrictions'), 'item.restrictions'))}",
            f"📚 {docs}",
            f"🔗 {api_link}",
        ]
    )


def format_future_tech(item: dict[str, Any], channel_title: str) -> str:
    topics = "، ".join(_escape(topic, 60) for topic in _topics(item)[:6]) or UNKNOWN
    lines = [
        f"<b>{_escape(channel_title, 100)}</b>",
        "",
        f"📌 پروژه: <b>{_escape(required_text(item.get('title'), 'item.title'), 160)}</b>",
        "",
    ]
    _append_github_description(lines, item)
    _append_readme_evidence(lines, item)
    lines.extend(
        [
            "",
            f"🧩 موضوع‌های ثبت‌شده در GitHub (نه اثبات کاربرد): {topics}",
            f"📄 مجوز ثبت‌شده: {_license_text(item.get('license'))}",
            "",
            f"📚 {_readme_link(item)}",
            _repo_link(item),
        ]
    )
    return "\n".join(lines)


def format_post(
    channel_id: str,
    item: dict[str, Any],
    channel_title: str,
    max_chars: int = 3900,
) -> str:
    formatters = {
        "github-radar": format_github,
        "free-api-radar": format_api,
        "future-tech-radar": format_future_tech,
    }
    try:
        formatter = formatters[channel_id]
    except KeyError as error:
        raise ValueError(f"Unsupported channel: {channel_id}") from error
    text = formatter(item, channel_title)
    if len(text) > min(max_chars, 3900):
        raise ValueError("Formatted message exceeds Telegram's safe character limit")
    return text
