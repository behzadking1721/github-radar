from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src.api_collector import load_verified_apis
from src.content_formatter import format_post
from src.duplicate_checker import DuplicateChecker, fingerprint
from src.github_collector import GitHubCollector
from src.schedule import tehran_time_to_utc_hour_minute
from src.telegram_sender import (
    TelegramDeliveryUncertainError,
    TelegramRejectedError,
    TelegramSender,
)


class Response:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


SAMPLE_REPO = {
    "full_name": "example/project",
    "html_url": "https://github.com/example/project",
    "description": "A useful open source project.",
    "language": "Python",
    "stargazers_count": 123,
    "forks_count": 4,
    "open_issues_count": 2,
    "license": {"spdx_id": "MIT"},
    "topics": ["automation", "python"],
}


class AutomationTests(unittest.TestCase):
    def test_json_configuration_files_are_valid_and_independent(self):
        root = Path(__file__).resolve().parents[1]
        expected = {
            "github_radar.json": "github-radar",
            "free_api_radar.json": "free-api-radar",
            "future_tech_radar.json": "future-tech-radar",
        }
        for filename, channel_id in expected.items():
            with self.subTest(filename=filename):
                config = json.loads((root / "config" / filename).read_text(encoding="utf-8"))
                self.assertEqual(config["id"], channel_id)
                self.assertTrue(config["enabled"])
                self.assertTrue(config["collector"]["query"])

    def test_channel_chat_id_names_match_config_workflow_and_docs(self):
        root = Path(__file__).resolve().parents[1]
        channels = {
            "github_radar.json": ("github-radar", "github-radar.yml"),
            "free_api_radar.json": ("free-api-radar", "free-api-radar.yml"),
            "future_tech_radar.json": ("future-tech-radar", "future-tech-radar.yml"),
        }
        env_example = (root / ".env.example").read_text(encoding="utf-8")
        readme = (root / "README.md").read_text(encoding="utf-8")

        for config_name, (channel_id, workflow_name) in channels.items():
            with self.subTest(channel=channel_id):
                config = json.loads((root / "config" / config_name).read_text(encoding="utf-8"))
                chat_id_env = config["chat_id_env"]
                workflow = (root / ".github" / "workflows" / workflow_name).read_text(
                    encoding="utf-8"
                )

                self.assertIn(f"{chat_id_env}=", env_example)
                self.assertIn(f"`{chat_id_env}`", readme)
                self.assertIn(
                    f"{chat_id_env}: ${{{{ secrets.{chat_id_env} }}}}",
                    workflow,
                )

    def test_github_collector_uses_search_metadata_without_fabrication(self):
        calls = []

        def fetch(url):
            calls.append(url)
            return {"items": [SAMPLE_REPO]}

        items = GitHubCollector({"query": "topic:python", "per_page": 30}, fetch).collect()
        self.assertEqual(items[0]["description"], SAMPLE_REPO["description"])
        self.assertEqual(items[0]["license"], "MIT")
        self.assertIn("api.github.com/search/repositories", calls[0])

    def test_github_collector_fetches_readme_only_when_enrich_is_called(self):
        import base64

        readme = "# Demo\\n\\nA detailed project overview explaining what it does and who can use it."
        calls = []

        def fetch(url):
            calls.append(url)
            return {"content": base64.b64encode(readme.encode()).decode()}

        collector = GitHubCollector({"query": "topic:python"}, fetch)
        item = {"title": "example/project"}
        collector.enrich(item)
        self.assertIn("A detailed project overview", item["readme_text"])
        self.assertIn("/repos/example/project/readme", calls[0])

    def test_github_formatter_uses_readme_evidence(self):
        repo = {
            "id": "corsairdev/corsair",
            "title": "corsairdev/corsair",
            "url": "https://github.com/corsairdev/corsair",
            "description": "Connect your users to their apps",
            "language": "TypeScript",
            "license": "Apache-2.0",
            "stars": 15548,
            "forks": 762,
            "topics": ["agents", "api-integration"],
            "readme_text": (
                "Corsair is a fully-featured product integration platform with a seamless DX. "
                "Build anything, from an agent working across all your integrations to a "
                "multi-tenant dashboard for your users to connect to anything.\\n\\n"
                "Most agent integration tools are MCP-only. Corsair is built on a REST API, "
                "so the same integration layer works for agents, backend services, and dashboards."
            ),
        }
        text = format_post("github-radar", repo, "GitHub Radar")
        self.assertIn("لایهٔ اتصال میان نرم‌افزارها و سرویس‌های مختلف", text)
        self.assertIn("REST API", text)
        self.assertNotIn("از توضیح سازنده و برچسب‌های مخزن", text)

    def test_each_channel_formats_safe_persian_html(self):
        repo = {
            "id": "example/project",
            "title": "example/project <demo>",
            "url": "https://github.com/example/project",
            "description": "Description with <tag> & details.",
            "language": "Python",
            "license": "MIT",
            "stars": 12,
            "forks": 3,
            "topics": ["automation"],
        }
        for channel in ("github-radar", "free-api-radar", "future-tech-radar"):
            with self.subTest(channel=channel):
                text = format_post(channel, repo, "عنوان کانال")
                self.assertIn("&lt;tag&gt; &amp; details.", text)
                if channel == "github-radar":
                    self.assertIn("https://github.com/example/project", text.splitlines()[1])
                else:
                    self.assertIn('<a href="https://github.com/example/project">', text)
                self.assertLessEqual(len(text), 3900)
        api_text = format_post("free-api-radar", repo, "عنوان کانال")
        self.assertIn("Pricing or free-tier limits could not be verified.", api_text)
        self.assertIn("Free and open source", api_text)

    def test_github_post_has_prominent_clickable_project_and_clear_sections(self):
        repo = {
            "id": "example/project",
            "title": "example/project",
            "url": "https://github.com/example/project",
            "description": "A useful open source project.",
            "language": "Python",
            "license": "NOASSERTION",
            "stars": 123,
            "forks": 4,
            "topics": ["automation", "agents"],
        }
        text = format_post("github-radar", repo, "GitHub Radar")
        self.assertEqual(text.splitlines()[:2], ["<b>🔎 example/project</b>", "https://github.com/example/project"])
        self.assertIn("📝 معرفی پروژه:", text)
        self.assertIn("⚙️ چه کاری انجام می‌دهد؟", text)
        self.assertIn("🎯 مناسب چه کسانی است؟", text)
        self.assertIn("🛠 زبان برنامه‌نویسی: Python", text)
        self.assertIn("مجوز از طریق اطلاعات عمومی GitHub قابل تأیید نیست", text)
        self.assertIn("https://github.com/example/project", text.splitlines()[1])
        self.assertIn("#GitHubRadar", text)
        self.assertIn("#OpenSource", text)
        self.assertEqual(text.count("A useful open source project."), 1)
        self.assertNotIn("کاربرد عملی را با توجه به توضیح", text)

    def test_external_api_catalog_requires_verifiable_free_status(self):
        record = {
            "id": "sample-service",
            "name": "Sample service",
            "description": "A service description.",
            "applications": ["Learning"],
            "free_status": "Free public API",
            "pricing_evidence": "The official page states the service is free.",
            "pricing_evidence_url": "https://example.org/pricing",
            "registration_required": False,
            "api_key_required": False,
            "request_limits": None,
            "restrictions": "Use subject to the linked terms.",
            "docs_url": "https://example.org/docs",
            "api_url": "https://example.org",
        }
        with tempfile.TemporaryDirectory() as directory:
            catalog = Path(directory) / "apis.json"
            catalog.write_text(json.dumps({"apis": [record]}), encoding="utf-8")
            item = load_verified_apis(catalog)[0]
            text = format_post("free-api-radar", item, "رادار")
            self.assertIn("Free public API", text)
            self.assertIn("Pricing or free-tier limits could not be verified.", text)
            record["free_status"] = "Trial credits only"
            catalog.write_text(json.dumps({"apis": [record]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_verified_apis(catalog)

    def test_duplicate_history_is_scoped_per_channel(self):
        history = {"version": 1, "channels": {}}
        item = {"id": "Example/Project", "title": "Example", "url": "https://github.com/example/project"}
        github = DuplicateChecker(history, "github-radar")
        api = DuplicateChecker(history, "free-api-radar")
        self.assertFalse(github.contains(item))
        github.record(item)
        self.assertTrue(github.contains(item))
        self.assertFalse(api.contains(item))

    def test_duplicate_reservations_preserve_legacy_history_and_channel_scope(self):
        legacy_item = {"id": "legacy/project", "title": "Legacy", "url": "https://github.com/legacy/project"}
        legacy_record = {
            "id": "legacy/project",
            "title": "Legacy",
            "url": "https://github.com/legacy/project",
            "published_at": "2026-01-01T00:00:00+00:00",
        }
        history = {
            "version": 1,
            "channels": {
                "github-radar": {fingerprint(legacy_item): dict(legacy_record)},
                "free-api-radar": {"other-entry": {"id": "other/project"}},
            },
        }
        original_legacy_record = dict(legacy_record)
        other_channel_history = dict(history["channels"]["free-api-radar"])
        item = {"id": "new/project", "title": "New", "url": "https://github.com/new/project"}
        checker = DuplicateChecker(history, "github-radar")

        self.assertTrue(checker.contains(legacy_item))
        checker.reserve(item)
        self.assertEqual(checker.items[fingerprint(item)]["status"], "pending")
        self.assertTrue(checker.contains(item))
        checker.mark_uncertain(item)
        self.assertEqual(checker.items[fingerprint(item)]["status"], "uncertain")
        checker.record(item, message_id=42)
        self.assertEqual(checker.items[fingerprint(item)]["status"], "published")
        self.assertEqual(checker.items[fingerprint(item)]["telegram_message_id"], 42)
        self.assertEqual(checker.items[fingerprint(legacy_item)], original_legacy_record)
        self.assertEqual(history["channels"]["free-api-radar"], other_channel_history)

        retryable_item = {"id": "retry/project", "url": "https://github.com/retry/project"}
        checker.reserve(retryable_item)
        checker.release(retryable_item)
        self.assertFalse(checker.contains(retryable_item))

    def test_uncertain_telegram_delivery_is_persisted_and_not_retried(self):
        from src import main

        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            history_path.write_text(
                json.dumps({"version": 1, "channels": {"free-api-radar": {"keep": {"id": "kept"}}}}),
                encoding="utf-8",
            )
            repo = {
                "id": "example/uncertain",
                "title": "example/uncertain",
                "url": "https://github.com/example/uncertain",
                "description": "A useful open source project.",
                "language": "Python",
                "license": "MIT",
                "topics": ["automation"],
            }
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.object(main, "TelegramSender") as sender,
                patch.dict(
                    os.environ,
                    {
                        "TELEGRAM_BOT_TOKEN": "test-token",
                        "RADAR_GITHUB_CHAT_ID": "-100123",
                    },
                    clear=True,
                ),
            ):
                collector.return_value.collect.return_value = [repo]

                def uncertain_send(*_args, **_kwargs):
                    history_before_request = json.loads(history_path.read_text(encoding="utf-8"))
                    key = fingerprint(repo)
                    self.assertEqual(
                        history_before_request["channels"]["github-radar"][key]["status"],
                        "pending",
                    )
                    raise TelegramDeliveryUncertainError("delivery status is uncertain")

                sender.return_value.send.side_effect = uncertain_send

                with self.assertRaises(TelegramDeliveryUncertainError):
                    main.run_channel("github-radar")

                history = json.loads(history_path.read_text(encoding="utf-8"))
                key = fingerprint(repo)
                self.assertEqual(history["channels"]["github-radar"][key]["status"], "uncertain")
                self.assertEqual(history["channels"]["free-api-radar"], {"keep": {"id": "kept"}})

                self.assertFalse(main.run_channel("github-radar"))
                sender.assert_called_once_with("test-token")
                sender.return_value.send.assert_called_once()

    def test_definite_telegram_rejection_releases_reservation(self):
        from src import main

        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            history_path.write_text('{"version":1,"channels":{}}', encoding="utf-8")
            repo = {
                "id": "example/rejected",
                "title": "example/rejected",
                "url": "https://github.com/example/rejected",
                "description": "A useful open source project.",
                "language": "Python",
                "license": "MIT",
                "topics": ["automation"],
            }
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.object(main, "TelegramSender") as sender,
                patch.dict(
                    os.environ,
                    {
                        "TELEGRAM_BOT_TOKEN": "test-token",
                        "RADAR_GITHUB_CHAT_ID": "-100123",
                    },
                    clear=True,
                ),
            ):
                collector.return_value.collect.return_value = [repo]
                sender.return_value.send.side_effect = [
                    TelegramRejectedError("Telegram rejected the message"),
                    {"ok": True, "result": {"message_id": 99}},
                ]

                with self.assertRaises(TelegramRejectedError):
                    main.run_channel("github-radar")

                history = json.loads(history_path.read_text(encoding="utf-8"))
                key = fingerprint(repo)
                self.assertNotIn(key, history["channels"]["github-radar"])

                self.assertTrue(main.run_channel("github-radar"))
                history = json.loads(history_path.read_text(encoding="utf-8"))
                self.assertEqual(history["channels"]["github-radar"][key]["status"], "published")
                self.assertEqual(
                    history["channels"]["github-radar"][key]["telegram_message_id"],
                    99,
                )
                self.assertEqual(sender.return_value.send.call_count, 2)

    def test_telegram_sender_posts_json_and_never_logs_token(self):
        seen = {}
        token = "unit-test-token"

        def opener(request, timeout):
            seen["url"] = request.full_url
            seen["payload"] = json.loads(request.data)
            seen["timeout"] = timeout
            return Response(b'{"ok":true,"result":{"message_id":1}}')

        result = TelegramSender(token, opener=opener, sleep=lambda _delay: None).send("-100123", "<b>سلام</b>")
        self.assertTrue(result["ok"])
        self.assertIn(token, seen["url"])
        self.assertEqual(seen["payload"]["chat_id"], "-100123")
        self.assertEqual(seen["payload"]["parse_mode"], "HTML")
        self.assertFalse(seen["payload"]["disable_web_page_preview"])
        self.assertEqual(seen["timeout"], 20)

    def test_telegram_sender_retries_temporary_api_errors(self):
        calls = []
        delays = []

        def opener(_request, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                return Response(b'{"ok":false,"error_code":429,"parameters":{"retry_after":3}}')
            return Response(b'{"ok":true}')

        TelegramSender("test-token", opener=opener, sleep=delays.append).send("chat", "text")
        self.assertEqual(len(calls), 2)
        self.assertEqual(delays, [3])

    def test_telegram_sender_does_not_retry_uncertain_timeout_or_server_error(self):
        from urllib.error import HTTPError

        for failure in (
            TimeoutError("request timed out"),
            HTTPError("https://api.telegram.org/bot/token/sendMessage", 500, "server error", {}, None),
            Response(b"not-json"),
        ):
            with self.subTest(failure=type(failure).__name__):
                calls = []

                def opener(_request, timeout):
                    calls.append(timeout)
                    if isinstance(failure, Exception):
                        raise failure
                    return failure

                with self.assertRaises(TelegramDeliveryUncertainError):
                    TelegramSender(
                        "test-token",
                        opener=opener,
                        sleep=lambda _delay: None,
                    ).send("chat", "text")
                self.assertEqual(len(calls), 1)

    def test_telegram_sender_defers_long_retry_after_without_early_retry(self):
        calls = []
        delays = []

        def opener(_request, timeout):
            calls.append(timeout)
            return Response(b'{"ok":false,"error_code":429,"parameters":{"retry_after":121}}')

        with self.assertRaises(TelegramRejectedError):
            TelegramSender("test-token", opener=opener, sleep=delays.append).send("chat", "text")
        self.assertEqual(len(calls), 1)
        self.assertEqual(delays, [])

    def test_telegram_sender_obeys_retry_after_http_header(self):
        from urllib.error import HTTPError

        calls = []
        delays = []

        def opener(_request, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                raise HTTPError(
                    "https://api.telegram.org/bot/token/sendMessage",
                    429,
                    "rate limited",
                    {"Retry-After": "4"},
                    None,
                )
            return Response(b'{"ok":true}')

        TelegramSender("test-token", opener=opener, sleep=delays.append).send("chat", "text")
        self.assertEqual(len(calls), 2)
        self.assertEqual(delays, [4])

    def test_workflows_persist_uncertain_history_after_publish_failure(self):
        root = Path(__file__).resolve().parents[1]
        for workflow_name in (
            "github-radar.yml",
            "free-api-radar.yml",
            "future-tech-radar.yml",
        ):
            with self.subTest(workflow=workflow_name):
                workflow = (
                    root / ".github" / "workflows" / workflow_name
                ).read_text(encoding="utf-8")
                save_step = workflow.split("      - name: Save duplicate history", 1)[1]
                self.assertTrue(save_step.lstrip().startswith("if: always()"))

    def test_all_three_channels_support_dry_run_without_secrets(self):
        from src import main

        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            history_path.write_text('{"version":1,"channels":{}}', encoding="utf-8")
            repo = {
                **SAMPLE_REPO,
                "id": "example/project",
                "title": "example/project",
                "url": SAMPLE_REPO["html_url"],
                "license": "MIT",
                "source": "github",
            }
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.dict(os.environ, {}, clear=True),
                patch("builtins.print") as print_mock,
            ):
                collector.return_value.collect.return_value = [repo]
                for channel in main.CONFIGS:
                    with self.subTest(channel=channel):
                        self.assertFalse(main.run_channel(channel, dry_run=True))
                self.assertEqual(print_mock.call_count, 3)
                self.assertEqual(json.loads(history_path.read_text(encoding="utf-8"))["channels"], {})

    def test_missing_channel_secret_skips_without_crashing(self):
        from src import main

        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            history_path.write_text('{"version":1,"channels":{}}', encoding="utf-8")
            repo = {
                **SAMPLE_REPO,
                "id": "example/project",
                "title": "example/project",
                "url": SAMPLE_REPO["html_url"],
                "license": "MIT",
            }
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.dict(os.environ, {}, clear=True),
            ):
                collector.return_value.collect.return_value = [repo]
                self.assertFalse(main.run_channel("github-radar"))
                self.assertEqual(json.loads(history_path.read_text(encoding="utf-8"))["channels"], {})

    def test_missing_channel_id_skips_without_crashing(self):
        from src import main

        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            history_path.write_text('{"version":1,"channels":{}}', encoding="utf-8")
            repo = {
                **SAMPLE_REPO,
                "id": "example/project",
                "title": "example/project",
                "url": SAMPLE_REPO["html_url"],
                "license": "MIT",
            }
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "test-token"}, clear=True),
            ):
                collector.return_value.collect.return_value = [repo]
                self.assertFalse(main.run_channel("github-radar"))
                self.assertEqual(json.loads(history_path.read_text(encoding="utf-8"))["channels"], {})

    def test_tehran_schedule_conversion_to_utc(self):
        day = date(2026, 12, 25)
        expected = {
            (9, 0): (5, 30),
            (15, 0): (11, 30),
            (21, 0): (17, 30),
            (11, 0): (7, 30),
            (18, 0): (14, 30),
            (10, 0): (6, 30),
            (19, 0): (15, 30),
        }
        for local, utc in expected.items():
            with self.subTest(local=local):
                self.assertEqual(tehran_time_to_utc_hour_minute(*local, day), utc)


if __name__ == "__main__":
    unittest.main()
