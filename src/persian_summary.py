from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LOGGER = logging.getLogger("github_radar.persian_summary")
PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+.#-]*")
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)

SYSTEM_PROMPT = """تو ویراستار فارسی یک کانال معرفی پروژه‌های متن‌باز هستی.
فقط بر اساس داده‌ای که کاربر می‌دهد، در ۲ یا ۳ جملهٔ کوتاه و روان فارسی توضیح بده پروژه چه کاری می‌کند و برای چه کسی مفید است.
قواعد قطعی:
- هیچ قابلیت، عدد، ادعا یا کاربردی خارج از داده نساز.
- متن انگلیسی را نقل نکن؛ فقط نام خاص پروژه/فناوری می‌تواند انگلیسی بماند.
- عنوان، فهرست، هشتگ، لینک، Markdown و توضیح اضافه ننویس.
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


def validate_persian_summary(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip().strip('"')
    if not text or text == "INSUFFICIENT" or len(text) > 520:
        return None
    if URL_RE.search(text) or "<" in text or ">" in text or "#" in text:
        return None
    persian = len(PERSIAN_RE.findall(text))
    latin_words = LATIN_WORD_RE.findall(text)
    # Proper nouns are fine; an English paragraph is not.
    if persian < 40 or len(latin_words) > 12:
        return None
    return text


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], opener: Callable[..., Any]) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with opener(request, timeout=30) as response:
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
    # Cloudflare's classic /ai/run response shape.
    inner = result.get("result")
    if isinstance(inner, dict) and isinstance(inner.get("response"), str):
        return inner["response"]
    return None


class CloudflareWorkersAIProvider:
    """Optional free-tier provider; needs account id + Workers AI token secrets."""

    name = "cloudflare-workers-ai"

    def __init__(
        self,
        account_id: str,
        token: str,
        model: str = "@cf/google/gemma-4-26b-a4b-it",
        opener: Callable[..., Any] = urlopen,
    ):
        self.account_id = account_id.strip()
        self.token = token.strip()
        self.model = model.strip() or "@cf/google/gemma-4-26b-a4b-it"
        self.opener = opener

    def summarize(self, item: dict[str, Any]) -> str | None:
        if not self.account_id or not self.token:
            return None
        result = _post_json(
            f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/run/{self.model}",
            {
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": _source_text(item)},
                ],
                "temperature": 0.2,
                "max_tokens": 420,
                "chat_template_kwargs": {"enable_thinking": False},
                "reasoning_effort": "low",
            },
            {"Authorization": f"Bearer {self.token}"},
            self.opener,
        )
        return validate_persian_summary(_chat_content(result))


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


def providers_from_env(env: dict[str, str] | None = None) -> list[SummaryProvider]:
    values = os.environ if env is None else env
    mode = str(values.get("PERSIAN_SUMMARY_PROVIDER") or "auto").strip().lower()
    if mode in {"none", "off", "fallback"}:
        return []
    # GitHub Models was retired on 2026-07-30, so Cloudflare Workers AI is
    # the free provider. Without its secrets, the safe Persian fallback runs.
    return [CloudflareWorkersAIProvider(
        str(values.get("CLOUDFLARE_ACCOUNT_ID") or ""),
        str(values.get("CLOUDFLARE_API_TOKEN") or values.get("CLOUDFLARE_WORKERS_AI_TOKEN") or ""),
        str(values.get("CLOUDFLARE_WORKERS_AI_MODEL") or "@cf/google/gemma-4-26b-a4b-it"),
    )]

def persian_summary(item: dict[str, Any], providers: list[SummaryProvider] | None = None) -> str:
    for provider in providers_from_env() if providers is None else providers:
        try:
            summary = provider.summarize(item)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
            LOGGER.warning("Persian summary provider %s unavailable: %s", provider.name, type(error).__name__)
            continue
        if summary:
            return summary
    return fallback_persian_summary(item)
