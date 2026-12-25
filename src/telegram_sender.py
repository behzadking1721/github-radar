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


class TelegramRejectedError(TelegramError):
    pass


class TelegramDeliveryUncertainError(TelegramError):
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
    ) -> dict[str, Any]:
        if not chat_id.strip():
            raise ValueError("Telegram channel ID is missing")
        if not text or len(text) > 4096:
            raise ValueError("Telegram message must contain 1 to 4096 characters")
        endpoint = f"https://api.telegram.org/bot{self._token}/sendMessage"
        payload = json.dumps(
            {
                "chat_id": chat_id.strip(),
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": disable_web_page_preview,
            }
        ).encode("utf-8")
        request = Request(
            endpoint,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        for attempt in range(self._max_attempts):
            try:
                with self._opener(request, timeout=20) as response:
                    body = response.read()
                result = json.loads(body.decode("utf-8"))
            except HTTPError as error:
                if error.code == 429:
                    retry_after = self._retry_after(error)
                    if retry_after is not None and retry_after > 120:
                        raise TelegramRejectedError(
                            "Telegram rate limit exceeds the automatic retry window"
                        ) from None
                    if attempt + 1 < self._max_attempts:
                        self._pause(attempt, retry_after)
                        continue
                    raise TelegramRejectedError("Telegram rate limit retry attempts were exhausted") from None
                if error.code == 408 or error.code >= 500:
                    raise TelegramDeliveryUncertainError(
                        f"Telegram returned HTTP {error.code}; delivery status is uncertain"
                    ) from None
                raise TelegramRejectedError(f"Telegram returned HTTP {error.code}") from None
            except (URLError, TimeoutError, OSError):
                raise TelegramDeliveryUncertainError(
                    "Could not confirm the Telegram request result; delivery status is uncertain"
                ) from None
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise TelegramDeliveryUncertainError(
                    "Telegram returned an invalid response; delivery status is uncertain"
                ) from None

            if not isinstance(result, dict):
                raise TelegramDeliveryUncertainError(
                    "Telegram returned an invalid response; delivery status is uncertain"
                )
            if result.get("ok") is True:
                return result
            code = result.get("error_code")
            parameters = result.get("parameters")
            retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
            if isinstance(code, int) and code == 429:
                try:
                    retry_after_seconds = max(0, int(retry_after))
                except (TypeError, ValueError):
                    retry_after_seconds = None
                if retry_after_seconds is not None and retry_after_seconds > 120:
                    raise TelegramRejectedError(
                        "Telegram rate limit exceeds the automatic retry window"
                    )
                if attempt + 1 < self._max_attempts:
                    self._pause(attempt, retry_after_seconds)
                    continue
                raise TelegramRejectedError("Telegram rate limit retry attempts were exhausted")
            if not isinstance(code, int) or code == 408 or code >= 500:
                raise TelegramDeliveryUncertainError(
                    f"Telegram returned error code {code or 'unknown'}; delivery status is uncertain"
                )
            raise TelegramRejectedError(f"Telegram rejected the message (error code: {code})")
        raise TelegramRejectedError("Telegram retry attempts were exhausted")

    @staticmethod
    def _retry_after(error: HTTPError) -> int | None:
        if error.headers is None:
            return None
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
