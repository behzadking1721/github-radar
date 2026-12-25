from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any

from src.api_collector import ApiCollector
from src.content_formatter import format_post
from src.duplicate_checker import DuplicateChecker
from src.future_tech_collector import FutureTechCollector
from src.github_collector import GitHubCollector, request_github_json
from src.telegram_sender import (
    TelegramDeliveryUncertainError,
    TelegramError,
    TelegramRejectedError,
    TelegramSender,
)
from src.utils import LOGGER, ROOT, env_value, load_json, write_json

CONFIGS = {
    "github-radar": ROOT / "config" / "github_radar.json",
    "free-api-radar": ROOT / "config" / "free_api_radar.json",
    "future-tech-radar": ROOT / "config" / "future_tech_radar.json",
}
HISTORY_PATH = ROOT / "data" / "published.json"


def _collector(channel_id: str, config: dict[str, Any], token: str) -> Any:
    collector_type = config.get("collector", {}).get("type")
    request_json = lambda url: request_github_json(url, token)
    collector_config = config["collector"]
    if collector_type == "github_search":
        return GitHubCollector(collector_config, request_json)
    if collector_type == "github_api_projects":
        catalog = collector_config.get("verified_catalog")
        catalog_path = ROOT / catalog if isinstance(catalog, str) and catalog else None
        return ApiCollector(collector_config, request_json, catalog_path)
    raise ValueError(f"Unsupported collector for {channel_id}")


def run_channel(channel_id: str, dry_run: bool = False) -> bool:
    config = load_json(CONFIGS[channel_id])
    if config.get("id") != channel_id:
        raise ValueError(f"Channel ID does not match configuration for {channel_id}")
    if config.get("enabled") is not True:
        LOGGER.info("Channel %s is disabled; skipped", channel_id)
        return False

    history = load_json(HISTORY_PATH)
    checker = DuplicateChecker(history, channel_id)
    collector = _collector(channel_id, config, env_value("GITHUB_TOKEN"))
    candidates = collector.collect(exclude_ids=checker.known_ids)
    item = next((candidate for candidate in candidates if not checker.contains(candidate)), None)
    if item is None:
        LOGGER.info("Channel %s has no new items; nothing published", channel_id)
        return False
    if "selection_score" in item:
        reasons = "; ".join(item.get("selection_reasons", []))
        LOGGER.info(
            "Selected %s for %s with score %.2f/100 (%s)",
            item.get("title", item.get("id")),
            channel_id,
            item["selection_score"],
            reasons,
        )

    # README is fetched only for the one item selected for publication.
    enrich = getattr(collector, "enrich", None)
    if channel_id == "github-radar" and callable(enrich):
        try:
            enriched_item = enrich(item)
            if isinstance(enriched_item, dict):
                item = enriched_item
        except (OSError, RuntimeError, ValueError) as error:
            LOGGER.warning("Could not fetch README for %s: %s", item.get("title"), error)

    text = format_post(
        channel_id,
        item,
        str(config.get("title", channel_id)),
        int(config.get("max_post_chars", 3900)),
    )
    if dry_run:
        print(text)
        LOGGER.info("Dry run for %s; no message sent and no history recorded", channel_id)
        return False

    token = env_value("TELEGRAM_BOT_TOKEN")
    chat_env = str(config.get("chat_id_env", ""))
    chat_id = env_value(chat_env) if chat_env else ""
    if not token:
        LOGGER.error("Channel %s skipped: TELEGRAM_BOT_TOKEN is not configured", channel_id)
        return False
    if not chat_id:
        LOGGER.error("Channel %s skipped: %s is not configured", channel_id, chat_env or "channel ID")
        return False

    sender = TelegramSender(token)
    checker.reserve(item)
    write_json(HISTORY_PATH, history)

    try:
        result = sender.send(
            chat_id,
            text,
            disable_web_page_preview=(channel_id != "github-radar"),
        )
    except TelegramDeliveryUncertainError as error:
        checker.mark_uncertain(item)
        write_json(HISTORY_PATH, history)
        LOGGER.error(
            "Channel %s delivery status is uncertain; item will not be resent automatically: %s",
            channel_id,
            error,
        )
        raise
    except TelegramRejectedError as error:
        checker.release(item)
        write_json(HISTORY_PATH, history)
        LOGGER.error("Channel %s was rejected by Telegram: %s", channel_id, error)
        raise
    except TelegramError as error:
        checker.mark_uncertain(item)
        write_json(HISTORY_PATH, history)
        LOGGER.error(
            "Channel %s delivery status is uncertain; item will not be resent automatically: %s",
            channel_id,
            error,
        )
        raise

    result_data = result.get("result")
    message_id = result_data.get("message_id") if isinstance(result_data, dict) else None
    checker.record(item, message_id if isinstance(message_id, int) else None)
    write_json(HISTORY_PATH, history)
    LOGGER.info("Published one item to channel %s", channel_id)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish one metadata-based post to one Telegram channel.")
    parser.add_argument("--channel", required=True, choices=sorted(CONFIGS))
    parser.add_argument("--dry-run", action="store_true", help="Print the post without sending or recording it.")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        run_channel(args.channel, args.dry_run)
    except (OSError, ValueError, RuntimeError) as error:
        LOGGER.error("Channel %s failed: %s", args.channel, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
