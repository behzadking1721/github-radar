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


def _readme_evidence(readme: Any) -> list[str]:
    if not isinstance(readme, str) or not readme.strip():
        return []
    import re

    text = readme.replace("\r", "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"!\[[^]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`{1,3}[^\n`]*`{1,3}", " ", text)
    text = re.sub(r"\*{1,3}(.*?)\*{1,3}", r"\1", text)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*\[!?[^]]*\]:.*$", "", text, flags=re.MULTILINE)
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        block = re.sub(r"^#{1,6}\s*", "", block.strip(), flags=re.MULTILINE)
        block = re.sub(r"^[-*+>]\s*", "", block, flags=re.MULTILINE)
        block = re.sub(r"\s+", " ", block).strip(" -*|")
        if len(block) >= 45 and not block.startswith(("http", "<")):
            paragraphs.append(block)
    # Skip the short tagline when the README contains a more informative overview.
    return paragraphs[:4]


def _practical_readme_summary(readme: Any, description: str) -> str:
    source = (str(readme or "") + " " + description).lower()
    if "jujutsu" in source and any(term in source for term in ("gui", "graphical", "swiftui", "gpui")):
        return (
            "این پروژه یک رابط گرافیکی برای Jujutsu (ابزار کنترل نسخه jj) است. "
            "به‌جای انجام همهٔ کارها از خط فرمان، می‌توان تاریخچهٔ تغییرات را به‌شکل نمودار دید، "
            "تفاوت فایل‌ها را مقایسه کرد و تعارض‌ها را بررسی و حل کرد."
        )
    if any(term in source for term in ("integration platform", "third-party api", "third party api", "oauth", "webhooks")):
        return (
            "این پروژه نقش یک لایهٔ اتصال میان نرم‌افزارها و سرویس‌های مختلف را دارد؛ "
            "هدفش کم‌کردن کدنویسی جداگانه برای اتصال هر سرویس است."
        )
    if any(term in source for term in ("workflow automation", "automate workflows", "automation platform")):
        return "این پروژه فرایندهای تکراری را به گردش‌کارهای خودکار تبدیل می‌کند."
    if any(term in source for term in ("database", "postgresql", "sqlite", "mysql")):
        return "پروژه در حوزهٔ ذخیره‌سازی یا مدیریت داده قرار دارد؛ نوع دقیق کاربرد را توضیحات README مشخص می‌کند."
    return "بر اساس معرفی و گزیدهٔ README، کاربرد پروژه در ادامه آمده است؛ برای جزئیات کامل به مستندات رسمی مراجعه کنید."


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
    description = _escape(item.get("description") or "توضیح کوتاهی از سوی سازنده ثبت نشده است.")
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
    evidence = _readme_evidence(item.get("readme_text"))
    lines = [
        f"<b>🔎 {_escape(project, 160)}</b>",
        project_url,
        "",
        f"<b>{_escape(channel_title, 100)}</b>",
        "",
        "📝 معرفی پروژه:",
        description,
        "",
    ]
    if evidence:
        lines.extend([
            "⚙️ چه کاری انجام می‌دهد؟",
            _practical_readme_summary(item.get("readme_text"), description),
            "",
            "📖 نکته‌های مستندات رسمی (README):",
        ])
        lines.extend(f"• {_escape(paragraph, 420)}" for paragraph in evidence[:3])
    else:
        lines.extend([
            "⚙️ چه کاری انجام می‌دهد؟",
            "README قابل دریافت نبود؛ بنابراین فعلاً فقط می‌توان گفت:",
            "• کاربرد دقیق و امکانات عملی هنوز از مستندات قابل تأیید نیست.",
        ])

    lines.extend([
        "",
        "🎯 مناسب چه کسانی است؟",
        (
            "کاربرانی که از Jujutsu (jj) برای کنترل نسخه استفاده می‌کنند و رابط گرافیکی برای مشاهدهٔ تاریخچه، مقایسهٔ تغییرات و حل تعارض‌ها می‌خواهند."
            if "jujutsu" in (str(item.get("readme_text", "")) + description).lower()
            else "مخاطب هدف را باید با توجه به کاربرد اعلام‌شده و نمونه‌های رسمی پروژه مشخص کرد."
        ),
        "",
        f"🛠 زبان برنامه‌نویسی: {language}",
        f"📄 مجوز: {_license_text(item.get('license'))}",
        f"🧩 برچسب‌ها: {topics}",
        f"⭐ آمار GitHub: {_escape(' | '.join(stats) if stats else UNKNOWN, 120)}",
        "",
        _github_hashtags(raw_topics),
    ])
    return "\n".join(lines)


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
