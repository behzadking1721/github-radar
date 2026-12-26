from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

LOGGER = logging.getLogger("github_radar.persian_summary")
PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+.#-]*")
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)

SYSTEM_PROMPT = """تو نویسندهٔ فارسی یک کانال دوستانه برای معرفی پروژه‌های متن‌باز هستی.
با لحنی خودمانی، گرم و ساده، در ۲ یا ۳ جمله توضیح بده پروژه چه کاری می‌کند، چه کمکی به مخاطب می‌کند و برای چه کسی می‌تواند مفید باشد.
متن باید طبیعی و روان باشد؛ انگار داری یک ابزار جالب را برای دوستت معرفی می‌کنی، نه اینکه گزارش رسمی می‌نویسی.
قواعد قطعی:
- فقط بر اساس اطلاعات ورودی بنویس و هیچ قابلیت، عدد، ادعا یا کاربردی خارج از داده نساز.
- اگر فقط topic یا برچسب در دسترس است، آن را به‌عنوان حوزهٔ کلی معرفی کن، نه قابلیت قطعی پروژه.
- متن انگلیسی را نقل نکن؛ فقط نام خاص پروژه/فناوری می‌تواند انگلیسی بماند.
- تیتر پرسشی، عنوان، فهرست، هشتگ، لینک، ایموجی، Markdown و توضیح اضافه ننویس؛ ایموجی مرتبط را قالب انتشار اضافه می‌کند.
- حداکثر ۴۲۰ نویسه.
- اگر داده برای توضیح مطمئن کافی نیست، دقیقاً بنویس: INSUFFICIENT
"""


class SummaryProvider(Protocol):
    name: str

    def summarize(self, item: dict[str, Any]) -> str | None:
        ...


def _source_text(item: dict[str, Any]) -> str:
    readme = str(item.get("readme_text") or "")
    # Keep the request small and avoid sending a whole README to a free model.
    readme = re.sub(r"!\[[^]]*]\([^)]*\)", " ", readme)
    readme = re.sub(r"\[([^]]+)]\([^)]*\)", r"\1", readme)
    readme = re.sub(r"<[^>]+>", " ", readme)
    readme = re.sub(r"\s+", " ", readme).strip()[:6000]
    payload = {
        "name": item.get("title"),
        "description": item.get("description"),
        "language": item.get("language"),
        "license": item.get("license"),
        "topics": item.get("topics") or [],
        "readme_excerpt": readme,
    }
    return json.dumps(payload, ensure_ascii=False)


def _persian_summary_rejection_reason(value: Any) -> str | None:
    """Return a safe diagnostic category without logging model output."""
    if not isinstance(value, str):
        return "content_not_text"
    text = re.sub(r"\s+", " ", value).strip().strip('"')
    if not text:
        return "empty_output"
    if text == "INSUFFICIENT":
        return "insufficient_source_data"
    if len(text) > 520:
        return "too_long"
    if URL_RE.search(text) or "<" in text or ">" in text or "#" in text:
        return "contains_url_or_markup"
    persian = len(PERSIAN_RE.findall(text))
    latin_words = LATIN_WORD_RE.findall(text)
    if persian < 40:
        return "too_few_persian_characters"
    if len(latin_words) > 12:
        return "too_many_latin_words"
    return None


def validate_persian_summary(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip().strip('"')
    if _persian_summary_rejection_reason(value) is not None:
        return None
    return text

def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], opener: Callable[..., Any], timeout: float = 20) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with opener(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not isinstance(result, dict):
        raise ValueError("AI provider returned an invalid response")
    return result


def _chat_content(result: dict[str, Any]) -> str | None:
    choices = result.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            return message["content"]
    return None


class OpenAICompatibleSummaryProvider:
    """Small adapter shared by Groq and OpenRouter chat-completions APIs."""

    name = "openai-compatible"
    endpoint = ""
    default_model = ""

    def __init__(
        self,
        api_key: str,
        model: str = "",
        opener: Callable[..., Any] = urlopen,
        timeout: float = 20,
    ):
        self.api_key = api_key.strip()
        self.model = model.strip() or self.default_model
        self.opener = opener
        self.timeout = timeout

    def _payload(self, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": _source_text(item)},
            ],
            "temperature": 0.2,
            "max_tokens": 420,
        }

    def summarize(self, item: dict[str, Any]) -> str | None:
        if not self.api_key:
            return None
        result = _post_json(
            self.endpoint,
            self._payload(item),
            {"Authorization": f"Bearer {self.api_key}"},
            self.opener,
            timeout=self.timeout,
        )
        content = _chat_content(result)
        summary = validate_persian_summary(content)
        if summary is None:
            reason = _persian_summary_rejection_reason(content)
            LOGGER.warning("Persian summary provider %s output rejected: %s", self.name, reason or "unknown")
        return summary


class GroqSummaryProvider(OpenAICompatibleSummaryProvider):
    """Primary provider. Free-plan quota is separate from Cloudflare."""

    name = "groq"
    endpoint = "https://api.groq.com/openai/v1/chat/completions"
    default_model = "openai/gpt-oss-20b"

    def _payload(self, item: dict[str, Any]) -> dict[str, Any]:
        payload = super()._payload(item)
        # GPT-OSS is a reasoning model; keep the small caption request cheap
        # and leave enough room for the visible Persian answer.
        if self.model.startswith("openai/gpt-oss"):
            payload["reasoning_effort"] = "low"
        return payload


class OpenRouterSummaryProvider(OpenAICompatibleSummaryProvider):
    """Fallback provider using OpenRouter's free-model router by default."""

    name = "openrouter"
    endpoint = "https://openrouter.ai/api/v1/chat/completions"
    default_model = "openrouter/free"


class ZaiSummaryProvider(OpenAICompatibleSummaryProvider):
    """Fallback provider using Z.ai's OpenAI-compatible GLM API."""

    name = "zai"
    endpoint = "https://api.z.ai/api/paas/v4/chat/completions"
    default_model = "glm-4.7-flash"


def _gemini_content(result: dict[str, Any]) -> str | None:
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return None
    first = candidates[0]
    content = first.get("content") if isinstance(first, dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return None
    texts = [
        part["text"]
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ]
    return "".join(texts) or None


class GeminiSummaryProvider:
    """Third fallback using Google's official Gemini generateContent API."""

    name = "gemini"
    default_model = "gemini-3.5-flash-lite"

    def __init__(
        self,
        api_key: str,
        model: str = "",
        opener: Callable[..., Any] = urlopen,
        timeout: float = 20,
    ):
        self.api_key = api_key.strip()
        selected_model = model.strip() or self.default_model
        # Accept both "gemini-..." and the ListModels form "models/gemini-...".
        self.model = selected_model.removeprefix("models/")
        self.opener = opener
        self.timeout = timeout

    @property
    def endpoint(self) -> str:
        model = quote(self.model, safe="-._~")
        return (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent"
        )

    def summarize(self, item: dict[str, Any]) -> str | None:
        if not self.api_key:
            return None
        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": _source_text(item)}],
                }
            ],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 420,
            },
        }
        result = _post_json(
            self.endpoint,
            payload,
            # The key belongs in this header, never in the URL or logs.
            {"x-goog-api-key": self.api_key},
            self.opener,
            timeout=self.timeout,
        )
        content = _gemini_content(result)
        summary = validate_persian_summary(content)
        if summary is None:
            reason = _persian_summary_rejection_reason(content)
            LOGGER.warning("Persian summary provider %s output rejected: %s", self.name, reason or "unknown")
        return summary


def fallback_persian_summary(item: dict[str, Any]) -> str:
    """Create a readable, cautious Persian summary from public metadata only."""
    topics = [str(topic).strip().lower() for topic in item.get("topics") or [] if str(topic).strip()][:5]
    language = str(item.get("language") or "").strip()
    source = (str(item.get("description") or "") + " " + str(item.get("readme_text") or "")).lower()

    # Evidence-backed patterns from the repository description/README take
    # priority over broad topic labels.
    if "jujutsu" in source and any(term in source for term in ("gui", "graphical", "swiftui", "gpui")):
        return (
            "این پروژه یک رابط گرافیکی برای Jujutsu، ابزار کنترل نسخه، است؛ "
            "با آن می‌توان تاریخچهٔ تغییرات را دید، تفاوت فایل‌ها را مقایسه کرد و تعارض‌ها را بررسی کرد."
        )
    if any(term in source for term in ("integration platform", "third-party api", "third party api")):
        return "این پروژه برای اتصال نرم‌افزارها و سرویس‌های مختلف ساخته شده و هدفش کم‌کردن کدنویسی جداگانه برای هر اتصال است."
    if any(term in source for term in ("workflow automation", "automate workflows", "automation platform")):
        return (
            "اگر کارهای تکراری وقتتان را می‌گیرند، این پروژه برای خودکارکردن فرایندها و ساخت گردش‌کارها ساخته شده است. "
            "می‌تواند برای ساده‌ترکردن کارهای روزمره و کم‌کردن مراحل دستی گزینهٔ کاربردی‌ای باشد."
        )
    if any(term in source for term in ("coding agent", "ai coding", "code assistant", "terminal agent")):
        return (
            "این ابزار مثل یک همکار برنامه‌نویس کنار توسعه‌دهنده‌ها قرار می‌گیرد و با کمک هوش مصنوعی "
            "در نوشتن، بررسی یا اصلاح کد کمک می‌کند. اگر دوست دارید بخشی از کارهای کدنویسی را با کمک "
            "یک دستیار هوشمند انجام دهید، بد نیست نگاهی به آن بیندازید."
        )

    topic_descriptions = {
        "automation": "خودکارسازی فرایندها و کارهای تکراری",
        "code-review": "بازبینی کد و بررسی کیفیت تغییرات",
        "developer-tools": "ساخت ابزارهای کاربردی برای توسعه‌دهندگان",
        "ai": "هوش مصنوعی و کاربردهای آن",
        "agents": "عامل‌های نرم‌افزاری و اجرای وظایف",
        "ai-agents": "عامل‌های هوشمند و اجرای وظایف",
        "cli": "ابزارهای قابل استفاده از خط فرمان",
        "security": "امنیت نرم‌افزار و بررسی ریسک‌ها",
        "database": "ذخیره‌سازی و مدیریت داده‌ها",
        "api": "طراحی و استفاده از رابط‌های برنامه‌نویسی",
        "documentation": "مستندسازی و راهنمای استفاده از نرم‌افزار",
        "testing": "آزمون نرم‌افزار و بررسی درستی عملکرد",
        "devops": "فرایندهای توسعه و استقرار نرم‌افزار",
        "web": "ساخت ابزارها و برنامه‌های تحت وب",
        "frontend": "طراحی و توسعهٔ بخش قابل مشاهدهٔ برنامه‌ها",
        "backend": "منطق داخلی و سرویس‌های سمت سرور",
        "productivity": "افزایش بهره‌وری و ساده‌سازی کارها",
        "monitoring": "پایش وضعیت و عملکرد سامانه‌ها",
        "data": "پردازش و کار با داده‌ها",
        "machine-learning": "یادگیری ماشین و تحلیل داده",
    }
    described_topics = [topic_descriptions[topic] for topic in topics if topic in topic_descriptions]
    if described_topics:
        topic_text = "، ".join(described_topics[:3])
        return (
            f"این پروژه بیشتر در زمینهٔ {topic_text} قرار می‌گیرد. "
            "اگر با این حوزه سروکار دارید، می‌تواند ارزش بررسی داشته باشد؛ "
            "برای اینکه ببینید دقیقاً چه امکاناتی دارد، نگاهی هم به README و نمونه‌های خود پروژه بیندازید."
        )

    details = []
    if topics:
        details.append("موضوع‌های ثبت‌شدهٔ آن " + "، ".join(topics[:3]) + " است")
    if language:
        details.append(f"زبان اصلی آن {language} است")
    if details:
        return "این پروژه در GitHub منتشر شده و " + " و ".join(details) + ". برای آشنایی با کاربرد واقعی و امکاناتش، README مخزن را ببینید."
    return "اطلاعات عمومی این مخزن برای توضیح دقیق کاربردش کافی نیست؛ اگر موضوعش برایتان جالب است، README پروژه بهترین نقطهٔ شروع است."


def providers_from_env(env: dict[str, str] | None = None) -> list[SummaryProvider]:
    values = os.environ if env is None else env
    mode = str(values.get("PERSIAN_SUMMARY_PROVIDER") or "auto").strip().lower()
    if mode in {"none", "off", "fallback"}:
        return []

    groq = GroqSummaryProvider(
        str(values.get("GROQ_API_KEY") or ""),
        str(values.get("GROQ_MODEL") or ""),
    )
    openrouter = OpenRouterSummaryProvider(
        str(values.get("OPENROUTER_API_KEY") or ""),
        str(values.get("OPENROUTER_MODEL") or ""),
    )
    zai = ZaiSummaryProvider(
        str(values.get("ZAI_API_KEY") or ""),
        str(values.get("ZAI_MODEL") or ""),
    )
    gemini = GeminiSummaryProvider(
        str(values.get("GEMINI_API_KEY") or ""),
        str(values.get("GEMINI_MODEL") or ""),
    )
    if mode == "groq":
        return [groq]
    if mode == "openrouter":
        return [openrouter]
    if mode == "gemini":
        return [gemini]
    if mode == "zai":
        return [zai]
    # Auto (and any unknown value) is deliberately safe: Groq first,
    # OpenRouter second, Gemini third, Z.ai fourth, then metadata fallback.
    return [groq, openrouter, gemini, zai]


def _http_error_category(status: int) -> str:
    if status in {401, 403}:
        return "authentication_or_permission"
    if status == 404:
        return "model_not_found"
    if status == 429:
        return "quota_or_rate_limit"
    if status >= 500:
        return "provider_unavailable"
    return "request_rejected"


def persian_summary(item: dict[str, Any], providers: list[SummaryProvider] | None = None) -> str:
    for provider in providers_from_env() if providers is None else providers:
        # Built-in providers expose api_key; an empty value means the secret
        # was not wired/configured, which is different from a provider error.
        if getattr(provider, "api_key", None) == "":
            LOGGER.warning(
                "Persian summary provider %s skipped: not_configured",
                provider.name,
            )
            continue
        try:
            summary = provider.summarize(item)
        except HTTPError as error:
            # Log only a safe category/status; never headers, keys, or bodies.
            LOGGER.warning(
                "Persian summary provider %s unavailable: %s (HTTP %s)",
                provider.name,
                _http_error_category(error.code),
                error.code,
            )
            continue
        except TimeoutError:
            LOGGER.warning(
                "Persian summary provider %s unavailable: timeout",
                provider.name,
            )
            continue
        except (URLError, OSError):
            LOGGER.warning(
                "Persian summary provider %s unavailable: network_error",
                provider.name,
            )
            continue
        except (ValueError, json.JSONDecodeError):
            LOGGER.warning(
                "Persian summary provider %s unavailable: invalid_response",
                provider.name,
            )
            continue
        if summary:
            LOGGER.info("Persian summary provider %s succeeded", provider.name)
            return summary
        LOGGER.warning(
            "Persian summary provider %s returned no valid Persian summary: invalid_or_non_persian_output",
            provider.name,
        )
    LOGGER.warning("No AI provider returned a valid Persian summary; using metadata fallback")
    return fallback_persian_summary(item)
