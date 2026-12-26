from __future__ import annotations

import html
from typing import Any
from urllib.parse import quote, urlparse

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


def github_project_image_url(item: dict[str, Any]) -> str:
    """GitHub-generated social preview for the repository."""
    if isinstance(item.get("image_url"), str) and item["image_url"].startswith("https://"):
        return item["image_url"]
    title = required_text(item.get("title"), "item.title").strip("/")
    parts = title.split("/")
    if len(parts) != 2 or not all(parts):
        raise ValueError("GitHub project title must be owner/repository")
    return "https://opengraph.githubassets.com/1/" + "/".join(quote(part, safe="") for part in parts)


def github_project_buttons(item: dict[str, Any]) -> dict[str, Any]:
    project_url = required_text(item.get("url"), "item.url")
    _safe_url(project_url)
    title = required_text(item.get("title"), "item.title")
    share_url = "https://t.me/share/url?url=" + quote(project_url, safe="") + "&text=" + quote(title, safe="")
    return {
        "inline_keyboard": [[
            {"text": "مشاهده پروژه", "url": project_url},
            {"text": "↗️ اشتراک‌گذاری", "url": share_url},
        ]]
    }


def _github_summary_emoji(item: dict[str, Any]) -> str:
    """Choose one clear, topic-relevant emoji for the GitHub Radar introduction."""
    topics = {topic.lower().replace("_", "-") for topic in _topics(item)}
    source = " ".join(
        str(item.get(key) or "") for key in ("description", "readme_text", "title")
    ).lower()

    if topics & {"ai", "agents", "ai-agents", "llm", "machine-learning", "coding-agent"} or any(
        term in source for term in ("artificial intelligence", "coding agent", "code assistant", "large language model")
    ):
        return "🤖"
    if topics & {"security", "cybersecurity", "authentication", "encryption"} or any(
        term in source for term in ("cybersecurity", "vulnerability scanner", "security tool")
    ):
        return "🔐"
    if topics & {"automation", "workflow-automation", "workflow"} or "automation" in source:
        return "🔄"
    if topics & {"data", "analytics", "machine-learning", "data-science"} or any(
        term in source for term in ("data analytics", "data pipeline", "data processing")
    ):
        return "📊"
    if topics & {"database", "postgresql", "sqlite", "mysql"}:
        return "🗄️"
    if topics & {"testing", "test-automation", "qa"}:
        return "🧪"
    if topics & {"documentation", "docs"}:
        return "📚"
    if topics & {"web", "frontend", "backend", "web-development"}:
        return "🌐"
    if topics & {"developer-tools", "cli", "devtools"}:
        return "⚙️"
    return "💡"


def format_github(item: dict[str, Any], channel_title: str) -> str:
    """Friendly, evidence-based Persian photo caption (<=1024 chars) for GitHub Radar."""
    from src.persian_summary import persian_summary

    project = required_text(item.get("title"), "item.title")
    raw_topics = _topics(item)
    language = _escape(item.get("language") or "اعلام نشده", 60)
    license_name = _escape(item.get("license"), 60) if item.get("license") and str(item["license"]).upper() not in {"NOASSERTION", "NONE", "NULL"} else "بررسی در مخزن"
    stats = []
    if isinstance(item.get("stars"), int):
        stats.append(f"⭐ {item['stars']:,}")
    if isinstance(item.get("forks"), int):
        stats.append(f"🍴 {item['forks']:,}")
    summary = _escape(item.get("persian_summary") or persian_summary(item), 520)
    emoji = _github_summary_emoji(item)
    leading_emojis = ("🤖", "🔐", "🔄", "📊", "🗄️", "🧪", "📚", "🌐", "⚙️", "💡", "🖥️", "🧭", "🔗", "⌨️", "🧩")
    if not summary.startswith(leading_emojis):
        summary = f"{emoji} {summary}"
    hashtags = _github_hashtags(raw_topics)
    lines = [
        f"<b>🔎 {_escape(project, 160)}</b>",
        "",
        summary,
        "",
        "<blockquote>" + "  ·  ".join(stats or ["آمار اعلام نشده"]) + f"\n🛠 {language}  ·  📄 {license_name}</blockquote>",
        "",
        hashtags,
    ]
    text = "\n".join(lines)
    # Telegram photo captions are limited to 1024 characters. Trim the
    # summary first so a long model answer can never break publishing.
    while len(text) > 1024 and len(summary) > 80:
        summary = summary[: max(80, len(summary) - 80)].rstrip(" ،؛") + "…"
        lines[2] = summary
        text = "\n".join(lines)
    if len(text) > 1024:
        lines = lines[:-2]
        text = "\n".join(lines)
    return text[:1024]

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
    limit = 1024 if channel_id == "github-radar" else min(max_chars, 3900)
    if len(text) > limit:
        raise ValueError("Formatted message exceeds Telegram's safe character limit")
    return text
