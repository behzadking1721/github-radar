from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from src.api_collector import load_verified_apis
from src.content_formatter import format_post, github_project_buttons, github_project_image_url
from src.persian_summary import GeminiSummaryProvider, GroqSummaryProvider, OpenRouterSummaryProvider, ZaiSummaryProvider, fallback_persian_summary, persian_summary, providers_from_env, validate_persian_summary
from src.duplicate_checker import DuplicateChecker
from src.github_collector import GitHubCollector
from src.schedule import tehran_time_to_utc_hour_minute
from src.telegram_sender import TelegramSender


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
        self.assertIn("اتصال نرم‌افزارها و سرویس‌های مختلف", text)
        self.assertNotIn("Connect your users", text)
        self.assertNotIn("fully-featured", text)
        self.assertLessEqual(len(text), 1024)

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
                if channel == "github-radar":
                    self.assertNotIn("Description with", text)
                    self.assertNotIn("https://github.com/example/project", text)
                    self.assertLessEqual(len(text), 1024)
                else:
                    self.assertIn("&lt;tag&gt; &amp; details.", text)
                    self.assertIn('<a href="https://github.com/example/project">', text)
                    self.assertLessEqual(len(text), 3900)
        api_text = format_post("free-api-radar", repo, "عنوان کانال")
        self.assertIn("رایگان بودن API عمومی", api_text)
        self.assertIn("مجوز کد: MIT", api_text)
        self.assertIn("میزبانی شخصی", api_text)

    def test_github_caption_is_persian_photo_ready(self):
        repo = {
            "id": "example/project", "title": "example/project",
            "url": "https://github.com/example/project",
            "description": "A useful open source project.", "language": "Python",
            "license": "NOASSERTION", "stars": 123, "forks": 4,
            "topics": ["automation", "agents"],
        }
        with patch.dict(os.environ, {"PERSIAN_SUMMARY_PROVIDER": "none"}, clear=False):
            text = format_post("github-radar", repo, "GitHub Radar")
        self.assertTrue(text.startswith("<b>🔎 example/project</b>"))
        self.assertNotIn("A useful open source project.", text)
        self.assertNotIn("https://github.com/example/project", text)
        self.assertIn("⭐ 123", text)
        self.assertIn("🛠 Python", text)
        self.assertIn("#GitHubRadar", text)
        self.assertLessEqual(len(text), 1024)
        self.assertEqual(github_project_image_url(repo), "https://opengraph.githubassets.com/1/example/project")
        buttons = github_project_buttons(repo)["inline_keyboard"][0]
        self.assertEqual([b["text"] for b in buttons], ["مشاهده پروژه", "↗️ اشتراک‌گذاری"])
        self.assertIn("t.me/share/url", buttons[1]["url"])

    def test_persian_summary_validation_and_fallback(self):
        self.assertIsNone(validate_persian_summary("This is a long English summary that should never be published in the channel."))
        self.assertIsNotNone(validate_persian_summary("این پروژه برای خودکارکردن کارهای تکراری ساخته شده و به توسعه‌دهندگان کمک می‌کند زمان کمتری صرف کارهای دستی کنند."))
        summary = fallback_persian_summary({"topics": ["automation"], "language": "Python"})
        self.assertIn("مستندات رسمی", summary)
        self.assertNotIn("useful", summary)

    def test_github_radar_metadata_fallback_is_readable_and_safe(self):
        repo = {
            "id": "brunnojob/reporelief",
            "title": "brunnojob/reporelief",
            "url": "https://github.com/brunnojob/reporelief",
            "description": "An English description that must not be published verbatim.",
            "language": "JavaScript",
            "license": "MIT",
            "stars": 466,
            "forks": 4,
            "topics": ["automation", "code-review", "developer-tools"],
        }
        with patch.dict(os.environ, {"PERSIAN_SUMMARY_PROVIDER": "none"}, clear=False):
            summary = fallback_persian_summary(repo)
            caption = format_post("github-radar", repo, "GitHub Radar")

        self.assertIn("خودکارسازی", summary)
        self.assertIn("بازبینی کد", summary)
        self.assertIn("توسعه‌دهندگان", summary)
        self.assertNotIn("An English description", summary)
        self.assertNotIn("An English description", caption)
        self.assertIn("⭐ 466", caption)
        self.assertIn("🍴 4", caption)
        self.assertIn("🛠 JavaScript", caption)
        self.assertIn("📄 MIT", caption)
        self.assertLessEqual(len(caption), 1024)
        buttons = github_project_buttons(repo)["inline_keyboard"][0]
        self.assertEqual([button["text"] for button in buttons], ["مشاهده پروژه", "↗️ اشتراک‌گذاری"])

    def test_groq_openrouter_and_gemini_provider_requests(self):
        seen = []
        persian = "این پروژه برای خودکارکردن کارهای تکراری ساخته شده و به توسعه‌دهندگان کمک می‌کند زمان کمتری صرف کارهای دستی کنند."

        def opener(request, timeout):
            seen.append({
                "url": request.full_url,
                "payload": json.loads(request.data),
                "auth": request.headers.get("Authorization"),
                "gemini_key": request.headers.get("X-goog-api-key"),
                "timeout": timeout,
            })
            if "generativelanguage.googleapis.com" in request.full_url:
                body = {"candidates": [{"content": {"parts": [{"text": persian}]}}]}
            else:
                body = {"choices": [{"message": {"content": persian}}]}
            return Response(json.dumps(body).encode())

        item = {"title": "example/project", "description": "Automation"}
        summary = GroqSummaryProvider("groq-test-key", opener=opener).summarize(item)
        self.assertIn("خودکارکردن", summary)
        self.assertEqual(seen[-1]["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(seen[-1]["payload"]["model"], "openai/gpt-oss-20b")
        self.assertEqual(seen[-1]["payload"]["reasoning_effort"], "low")
        self.assertEqual(seen[-1]["auth"], "Bearer " + "groq-test-key")
        self.assertEqual(seen[-1]["timeout"], 20)

        summary = OpenRouterSummaryProvider("openrouter-test-key", opener=opener).summarize(item)
        self.assertIn("خودکارکردن", summary)
        self.assertEqual(seen[-1]["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(seen[-1]["payload"]["model"], "openrouter/free")
        self.assertEqual(seen[-1]["auth"], "Bearer " + "openrouter-test-key")

        summary = GeminiSummaryProvider("gemini-test-key", opener=opener).summarize(item)
        self.assertIn("خودکارکردن", summary)
        self.assertEqual(
            seen[-1]["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
        )
        self.assertNotIn("gemini-test-key", seen[-1]["url"])
        self.assertEqual(seen[-1]["gemini_key"], "gemini-test-key")
        self.assertEqual(seen[-1]["timeout"], 20)
        self.assertIn("systemInstruction", seen[-1]["payload"])
        self.assertEqual(seen[-1]["payload"]["generationConfig"]["maxOutputTokens"], 420)

        summary = ZaiSummaryProvider("zai-test-key", opener=opener).summarize(item)
        self.assertIn("خودکارکردن", summary)
        self.assertEqual(seen[-1]["url"], "https://api.z.ai/api/paas/v4/chat/completions")
        self.assertEqual(seen[-1]["payload"]["model"], "glm-4.7-flash")
        self.assertEqual(seen[-1]["auth"], "Bearer zai-test-key")

    def test_persian_summary_provider_order_and_fallback(self):
        providers = providers_from_env({
            "PERSIAN_SUMMARY_PROVIDER": "auto",
            "GROQ_API_KEY": "groq-test-key",
            "OPENROUTER_API_KEY": "openrouter-test-key",
            "GEMINI_API_KEY": "gemini-test-key",
            "ZAI_API_KEY": "zai-test-key",
        })
        self.assertEqual(
            [provider.name for provider in providers],
            ["groq", "openrouter", "gemini", "zai"],
        )
        gemini_only = providers_from_env({
            "PERSIAN_SUMMARY_PROVIDER": "gemini",
            "GEMINI_API_KEY": "gemini-test-key",
        })
        self.assertEqual([provider.name for provider in gemini_only], ["gemini"])
        self.assertEqual(providers_from_env({"PERSIAN_SUMMARY_PROVIDER": "none"}), [])

        class FailingProvider:
            name = "failing"

            def summarize(self, _item):
                raise OSError("mock failure")

        class PersianProvider:
            name = "persian"

            def summarize(self, _item):
                return "این پروژه برای خودکارکردن کارهای تکراری ساخته شده و به توسعه‌دهندگان کمک می‌کند زمان کمتری صرف کارهای دستی کنند."

        item = {"title": "example/project", "description": "Automation", "topics": ["automation"], "language": "Python"}
        # The chain must skip failures and use the first valid summary.
        self.assertIn("خودکارکردن", persian_summary(item, [FailingProvider(), PersianProvider()]))
        self.assertIn("مستندات رسمی", persian_summary(item, [FailingProvider()]))
        with self.assertLogs("github_radar.persian_summary", level="WARNING") as logs:
            self.assertIn("مستندات رسمی", persian_summary(item, [GeminiSummaryProvider("")]))
        self.assertTrue(any("gemini skipped: not_configured" in line for line in logs.output))

    def test_telegram_sender_send_photo_with_buttons(self):
        seen = {}
        def opener(request, timeout):
            seen["url"] = request.full_url; seen["payload"] = json.loads(request.data)
            return Response(b'{"ok":true,"result":{"message_id":2}}')
        buttons = {"inline_keyboard": [[{"text": "مشاهده پروژه", "url": "https://github.com/example/project"}]]}
        TelegramSender("test-token", opener=opener, sleep=lambda _d: None).send_photo("-1001", "https://opengraph.githubassets.com/1/example/project", "<b>سلام</b>", reply_markup=buttons)
        self.assertIn("/sendPhoto", seen["url"])
        self.assertEqual(seen["payload"]["caption"], "<b>سلام</b>")
        self.assertEqual(seen["payload"]["reply_markup"], buttons)

    def test_external_api_catalog_requires_verifiable_free_status(self):
        record = {
            "id": "sample-service",
            "category": "ai",
            "name": "Sample service",
            "description": "A service description.",
            "applications": ["Learning"],
            "free_status": "Free public API",
            "pricing_evidence": "The official page states the service is free.",
            "pricing_evidence_url": "https://example.org/pricing",
            "registration_required": False,
            "api_key_required": False,
            "request_limits": None,
            "free_quota": "۱۰۰ هزار درخواست در ماه",
            "quota_period": "ماهانه",
            "token_quota": 1000000,
            "token_quota_period": "ماهانه",
            "context_window": "۱۲۸ هزار توکن برای هر درخواست",
            "rate_limits": "۶۰ درخواست در دقیقه",
            "card_required": None,
            "setup_steps": ["در سایت ثبت‌نام کن", "از داشبورد یک API Key بساز", "کلید را در برنامه قرار بده"],
            "signup_url": "https://example.org/signup",
            "region_restrictions": "در کشورهای پشتیبانی‌شده قابل استفاده است.",
            "commercial_use": "طبق شرایط استفادهٔ رسمی مجاز است.",
            "last_verified": "2026-12-26",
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
            self.assertIn("۱۰۰ هزار درخواست در ماه", text)
            self.assertIn("۱,۰۰۰,۰۰۰", text)
            self.assertIn("اندازهٔ Context Window", text)
            self.assertIn("برای شروع:", text)
            self.assertIn("به درد این کارها می‌خوره", text)
            self.assertNotIn(chr(10) + chr(10), text)
            self.assertIn("کارت بانکی: مشخص نشده", text)
            self.assertIn("ثبت‌نام و دریافت کلید", text)
            self.assertIn("آخرین بررسی: 2026-12-26", text)
            self.assertNotIn(chr(92) + "n", text)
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

        def opener(_request, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                return Response(b'{"ok":false,"error_code":429,"parameters":{"retry_after":1}}')
            return Response(b'{"ok":true}')

        TelegramSender("test-token", opener=opener, sleep=lambda _delay: None).send("chat", "text")
        self.assertEqual(len(calls), 2)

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
                self.assertEqual(print_mock.call_count, 5)  # GitHub dry-run also prints image + buttons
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
