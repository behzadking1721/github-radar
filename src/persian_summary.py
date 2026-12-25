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

SYSTEM_PROMPT = """تو نویسندهٔ فارسی یک کانال تلگرامی معرفی پروژه‌های جالب GitHub هستی.
فقط بر اساس شواهدی که به تو داده می‌شود، یک پاراگراف ۶ تا ۸ جمله‌ای کوتاه، روان و خودمانی بنویس؛ مثل یک دوست آگاه که یک ابزار جالب را معرفی می‌کند.
متن باید حدود ۵۰۰ تا ۷۰۰ نویسه باشد و از ۷۰۰ نویسه بیشتر نشود؛ تقریباً نصف یک معرفی مفصل. جمله‌ها کوتاه و ساده باشند تا خواننده با یک بار خواندن بفهمد پروژه چه می‌کند.
ترتیب پیشنهادی: پروژه چیست و چه مشکلی را حل می‌کند؛ دو قابلیت کاربردی مهم؛ یک مثال کوتاه از استفاده؛ مناسب چه کسانی است؛ و فقط در صورت وجود شواهد، یک محدودیت یا پیش‌نیاز مهم.
قواعد قطعی:
- هیچ قابلیت، عدد، ادعا یا کاربردی خارج از داده نساز.
- اصطلاح فنی را با زبان روزمره توضیح بده؛ متن انگلیسی را نقل نکن.
- از تکرار، جمله‌های تبلیغاتی، لحن رسمی و پرکردن متن برای رسیدن به تعداد کلمات خودداری کن.
- عنوان، فهرست، هشتگ، لینک، ایموجی، Markdown و توضیح اضافه ننویس.
- اطلاعات ستاره، فورک، زبان و مجوز را تکرار نکن؛ قالب‌ساز آن‌ها را اضافه می‌کند.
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


def validate_persian_summary(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip().strip('"')
    if not text or text == "INSUFFICIENT" or len(text) > 700:
        return None
    if URL_RE.search(text) or "<" in text or ">" in text or "#" in text:
        return None
    persian = len(PERSIAN_RE.findall(text))
    latin_words = LATIN_WORD_RE.findall(text)
    # Proper nouns are fine; an English paragraph is not.
    if persian < 40 or len(latin_words) > 12:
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
                {"role": "system", "content": getattr(self, "system_prompt", SYSTEM_PROMPT)},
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
        return validate_persian_summary(_chat_content(result))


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


class OrcaRouterSummaryProvider(OpenAICompatibleSummaryProvider):
    """OpenAI-compatible gateway for the selected OrcaRouter model."""

    name = "orcarouter"
    endpoint = "https://api.orcarouter.ai/v1/chat/completions"
    default_model = "z-ai/glm-5.3-flash-free"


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
            "systemInstruction": {"parts": [{"text": getattr(self, "system_prompt", SYSTEM_PROMPT)}]},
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
        return validate_persian_summary(_gemini_content(result))


def fallback_persian_summary(item: dict[str, Any]) -> str:
    """Safe Persian text from metadata only; never invents a use case."""
    topics = [str(topic).strip() for topic in item.get("topics") or [] if str(topic).strip()][:3]
    language = str(item.get("language") or "").strip()
    source = (str(item.get("description") or "") + " " + str(item.get("readme_text") or "")).lower()
    if "jujutsu" in source and any(term in source for term in ("gui", "graphical", "swiftui", "gpui")):
        return (
            "این پروژه یک رابط گرافیکی برای Jujutsu، ابزار کنترل نسخه، است؛ "
            "با آن می‌توان تاریخچهٔ تغییرات را دید، تفاوت فایل‌ها را مقایسه کرد و تعارض‌ها را بررسی کرد."
        )
    if any(term in source for term in ("integration platform", "third-party api", "third party api")):
        return "این پروژه برای اتصال نرم‌افزارها و سرویس‌های مختلف ساخته شده و هدفش کم‌کردن کدنویسی جداگانه برای هر اتصال است."
    if any(term in source for term in ("workflow automation", "automate workflows", "automation platform")):
        return "این پروژه برای خودکارکردن فرایندهای تکراری و ساخت گردش‌کارهای خودکار کاربرد دارد."
    if any(term in source for term in ("coding agent", "ai coding", "code assistant", "terminal agent")):
        return "این پروژه یک دستیار برنامه‌نویسی مبتنی بر هوش مصنوعی است و برای کمک به نوشتن، بررسی یا اصلاح کد در محیط توسعه کاربرد دارد."
    details = []
    if topics:
        details.append("موضوع‌های ثبت‌شدهٔ آن " + "، ".join(topics) + " است")
    if language:
        details.append(f"زبان اصلی آن {language} است")
    if details:
        return "این پروژهٔ متن‌باز در GitHub معرفی شده است؛ " + " و ".join(details) + ". برای شناخت کاربرد دقیق، مستندات رسمی پروژه را ببینید."
    return "این پروژهٔ متن‌باز در GitHub معرفی شده است؛ برای شناخت کاربرد دقیق و امکانات آن، مستندات رسمی پروژه را ببینید."


def providers_from_env(
    env: dict[str, str] | None = None,
    system_prompt: str | None = None,
) -> list[SummaryProvider]:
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
    orcarouter = OrcaRouterSummaryProvider(
        str(values.get("ORCAROUTER_API_KEY") or ""),
        str(values.get("ORCAROUTER_MODEL") or ""),
    )
    if mode == "groq":
        selected = [groq]
    elif mode == "openrouter":
        selected = [openrouter]
    elif mode == "gemini":
        selected = [gemini]
    elif mode == "zai":
        selected = [zai]
    elif mode in {"orcarouter", "orca"}:
        selected = [orcarouter]
    else:
        # OrcaRouter first because it is the currently configured preferred
        # model; existing providers remain available as fallbacks.
        selected = [orcarouter, groq, openrouter, gemini, zai]

    if system_prompt:
        for provider in selected:
            setattr(provider, "system_prompt", system_prompt)
    return selected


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


def persian_summary(
    item: dict[str, Any],
    providers: list[SummaryProvider] | None = None,
    system_prompt: str | None = None,
) -> str:
    active_providers = (
        providers_from_env(system_prompt=system_prompt)
        if providers is None
        else providers
    )
    if system_prompt and providers is not None:
        for provider in active_providers:
            setattr(provider, "system_prompt", system_prompt)

    for provider in active_providers:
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
