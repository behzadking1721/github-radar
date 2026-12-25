from __future__ import annotations

import html
from typing import Any
from urllib.parse import urlparse

from src.utils import required_text

UNKNOWN = "در اطلاعات عمومی این مخزن اعلام نشده است."


def _escape(value: Any, limit: int = 600) -> str:
    text = str(value).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return html.escape(text, quote=True)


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


def format_github(item: dict[str, Any], channel_title: str) -> str:
    description = _escape(required_text(item.get("description"), "item.description"))
    raw_topics = _topics(item)
    topics = "، ".join(_escape(topic, 60) for topic in raw_topics) if raw_topics else UNKNOWN
    topic_text = "، ".join(raw_topics[:5]) if raw_topics else ""
    language = _escape(item.get("language") or UNKNOWN, 100)
    stats = []
    for key, label in (("stars", "ستاره"), ("forks", "انشعاب")):
        value = item.get(key)
        if isinstance(value, int) and value >= 0:
            stats.append(f"{label}: {value:,}")

    # The collector currently uses GitHub search metadata only. Keep interpretations
    # explicitly qualified until README/documentation evidence is collected.
    interpretation = (
        f"از توضیح سازنده و برچسب‌های مخزن، پروژه در حوزهٔ «{_escape(topic_text, 240)}» قرار می‌گیرد."
        if topic_text
        else "بر اساس توضیح کوتاه سازنده، کاربرد دقیق هنوز به‌طور مستقل قابل تشخیص نیست."
    )
    suitable = (
        f"احتمالاً برای توسعه‌دهندگان یا افرادی مناسب است که با موضوعات «{_escape(topic_text, 240)}» کار می‌کنند."
        if topic_text
        else "مخاطب هدف از اطلاعات فعلی GitHub مشخص نیست."
    )

    # Make the repository name itself the first, prominent, clickable element.
    project = required_text(item.get("title"), "item.title")
    project_link = _link(project, required_text(item.get("url"), "item.url"))
    return "\n".join(
        [
            f"<b>🔎 {project_link}</b>",
            "",
            f"<b>{_escape(channel_title, 100)}</b>",
            "",
            "📝 معرفی پروژه:",
            description,
            "",
            "⚙️ چه کاری انجام می‌دهد؟",
            interpretation,
            "این برداشت اولیه است؛ برای توضیح دقیق قابلیت‌ها باید README و نمونه‌های رسمی پروژه بررسی شوند.",
            "",
            "🎯 مناسب چه کسانی است؟",
            suitable,
            "",
            f"🛠 زبان برنامه‌نویسی: {language}",
            f"📄 مجوز: {_license_text(item.get('license'))}",
            f"🧩 موضوعات GitHub: {topics}",
            f"⭐ آمار: {_escape(' | '.join(stats) if stats else UNKNOWN, 120)}",
            f"🔗 لینک مخزن: {_repo_link(item)}",
        ]
    )


def format_api(item: dict[str, Any], channel_title: str) -> str:
    if item.get("source") == "verified_external_api":
        return _format_verified_external_api(item, channel_title)
    description = _escape(required_text(item.get("description"), "item.description"))
    license_name = _escape(required_text(item.get("license"), "item.license"), 100)
    return "\n".join(
        [
            f"<b>{_escape(channel_title, 100)}</b>",
            "",
            f"📌 پروژهٔ API: <b>{_escape(required_text(item.get('title'), 'item.title'), 160)}</b>",
            "",
            "📝 کارکرد و کاربرد:",
            f"توضیح ثبت‌شده در GitHub: {description}",
            "این مخزن برای بررسی یا میزبانی شخصی پروژه است؛ وجود سرویس عمومیِ رایگان از این اطلاعات نتیجه نمی‌شود.",
            "",
            "💳 وضعیت هزینه:",
            f"Free and open source (کد پروژه، مجوز {license_name}).",
            "هزینهٔ میزبانی و استفاده از سرویس‌های شخص ثالث جداگانه است.",
            "",
            "🪪 ثبت‌نام و کلید API:",
            "برای سرویس میزبانی‌شده قابل‌تأیید نیست؛ تنظیمات اجرای شخصی به مستندات پروژه بستگی دارد.",
            "⏱ محدودیت و شرایط استفاده:",
            "Pricing or free-tier limits could not be verified.",
            "",
            f"📚 مستندات و مخزن: {_repo_link(item)}",
        ]
    )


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
    description = _escape(required_text(item.get("description"), "item.description"))
    license_name = _escape(required_text(item.get("license"), "item.license"), 100)
    return "\n".join(
        [
            f"<b>{_escape(channel_title, 100)}</b>",
            "",
            f"📌 ابزار: <b>{_escape(required_text(item.get('title'), 'item.title'), 160)}</b>",
            "",
            "📝 چه می‌کند؟",
            f"طبق توضیح ثبت‌شده در GitHub: {description}",
            "",
            "💡 چرا و برای چه کسی؟",
            f"برای کسانی که موضوع «{_escape('، '.join(_topics(item)), 300)}» برایشان کاربرد دارد؛ توضیحات و نمونه‌های رسمی پروژه را پیش از استفاده ببینید.",
            "",
            "💳 هزینه و محدودیت:",
            f"کد مخزن با مجوز {license_name} منتشر شده است؛ رایگان‌بودن میزبانی یا سرویس‌های جانبی از این موضوع نتیجه نمی‌شود.",
            "محدودیت‌های استفاده در فرادادهٔ GitHub مشخص نشده است.",
            f"🔗 سایت/مخزن رسمی: {_repo_link(item)}",
        ]
    )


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
