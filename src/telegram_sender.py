from __future__ import annotations

import json
import logging
import random
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LOGGER = logging.getLogger("github_radar.telegram")


class TelegramError(RuntimeError):
    pass


class TelegramSender:
    def __init__(
        self,
        token: str,
        opener: Callable[..., Any] = urlopen,
        sleep: Callable[[float], None] = time.sleep,
        max_attempts: int = 4,
    ):
        if not token.strip():
            raise ValueError("Telegram bot token is missing")
        self._token = token.strip()
        self._opener = opener
        self._sleep = sleep
        self._max_attempts = max_attempts

    def send(
        self,
        chat_id: str,
        text: str,
        disable_web_page_preview: bool = False,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not text or len(text) > 4096:
            raise ValueError("Telegram message must contain 1 to 4096 characters")
        payload: dict[str, Any] = {
            "chat_id": chat_id.strip(),
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._post("sendMessage", chat_id, payload)

    def send_photo(
        self,
        chat_id: str,
        photo_url: str,
        caption: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not photo_url.startswith("https://"):
            raise ValueError("Telegram photo URL must use HTTPS")
        if not caption or len(caption) > 1024:
            raise ValueError("Telegram photo caption must contain 1 to 1024 characters")
        payload: dict[str, Any] = {
            "chat_id": chat_id.strip(),
            "photo": photo_url,
            "caption": caption,
            "parse_mode": "HTML",
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._post("sendPhoto", chat_id, payload)

    def _post(self, method: str, chat_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not chat_id.strip():
            raise ValueError("Telegram channel ID is missing")
        endpoint = f"https://api.telegram.org/bot{self._token}/{method}"
        request = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        for attempt in range(self._max_attempts):
            try:
                with self._opener(request, timeout=20) as response:
                    body = response.read()
                result = json.loads(body.decode("utf-8"))
            except HTTPError as error:
                retry_after = self._retry_after(error)
                if self._retryable(error.code) and attempt + 1 < self._max_attempts:
                    self._pause(attempt, retry_after)
                    continue
                raise TelegramError(f"Telegram returned HTTP {error.code}") from None
            except (URLError, TimeoutError, OSError):
                if attempt + 1 < self._max_attempts:
                    self._pause(attempt)
                    continue
                raise TelegramError("Could not reach the Telegram Bot API") from None
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise TelegramError("Telegram returned an invalid response") from None

            if not isinstance(result, dict):
                raise TelegramError("Telegram returned an invalid response")
            if result.get("ok") is True:
                return result
            code = result.get("error_code")
            retry_after = (result.get("parameters") or {}).get("retry_after")
            if isinstance(code, int) and self._retryable(code) and attempt + 1 < self._max_attempts:
                self._pause(attempt, retry_after)
                continue
            raise TelegramError(f"Telegram rejected the message (error code: {code or 'unknown'})")
        raise TelegramError("Telegram retries were exhausted")

    @staticmethod
    def _retryable(status: int) -> bool:
        return status == 429 or status >= 500

    @staticmethod
    def _retry_after(error: HTTPError) -> int | None:
        try:
            return max(0, int(error.headers.get("Retry-After", "")))
        except (TypeError, ValueError):
            return None

    def _pause(self, attempt: int, retry_after: Any = None) -> None:
        try:
            requested = int(retry_after)
        except (TypeError, ValueError):
            requested = 0
        delay = min(max(requested, 2**attempt + random.uniform(0, 1)), 120)
        LOGGER.warning("Telegram request failed temporarily; retrying in %d seconds", delay)
        self._sleep(delay)
