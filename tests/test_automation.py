from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from src.api_collector import load_verified_apis
from src.content_formatter import format_post
from src.duplicate_checker import DuplicateChecker, fingerprint
from src.github_collector import GitHubCollector
from src.project_selector import score_repository, score_verified_api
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
    "created_at": "2025-01-01T00:00:00Z",
    "pushed_at": "2026-12-24T00:00:00Z",
    "updated_at": "2026-12-24T00:00:00Z",
    "archived": False,
    "fork": False,
}


def github_repo(name: str, **updates):
    repo = {
        **SAMPLE_REPO,
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "topics": ["developer-tools"],
    }
    repo.update(updates)
    return repo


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
                self.assertGreaterEqual(config["collector"]["max_pages"], 1)
                self.assertLessEqual(config["collector"]["max_pages"], 3)
                self.assertTrue(config["collector"]["selection"])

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
        self.assertIn("&page=1", calls[0])
        self.assertEqual(items[0]["archived"], False)
        self.assertIn("selection_score", items[0])

    def test_github_collector_pages_past_duplicates_and_irrelevant_results(self):
        calls = []
        pages = {
            1: [
                github_repo("known/tool"),
                github_repo("irrelevant/repo", topics=["api", "self-hosted"]),
            ],
            2: [
                github_repo("fresh/two", stargazers_count=400),
                github_repo("fresh/one", stargazers_count=900),
            ],
        }

        def fetch(url):
            calls.append(url)
            page = int(url.rsplit("page=", 1)[1])
            return {"items": pages[page]}

        collector = GitHubCollector(
            {
                "query": "topic:developer-tools",
                "per_page": 2,
                "max_pages": 3,
                "candidate_pool": 2,
                "selection": {
                    "min_stars": 100,
                    "max_inactive_days": 365,
                    "required_topics_any": ["developer-tools"],
                },
            },
            fetch,
        )
        items = collector.collect(exclude_ids={"KNOWN/TOOL"})

        self.assertEqual([item["id"] for item in items], ["fresh/one", "fresh/two"])
        self.assertEqual(len(calls), 2)
        self.assertIn("&page=1", calls[0])
        self.assertIn("&page=2", calls[1])

    def test_github_search_page_count_has_a_hard_limit(self):
        calls = []

        def fetch(url):
            calls.append(url)
            page = int(url.rsplit("page=", 1)[1])
            return {"items": [github_repo(f"archived/repo-{page}", archived=True)]}

        collector = GitHubCollector(
            {
                "query": "topic:developer-tools",
                "per_page": 1,
                "max_pages": 99,
                "candidate_pool": 99,
                "selection": {"required_topics_any": ["developer-tools"]},
            },
            fetch,
        )

        self.assertEqual(collector.collect(), [])
        self.assertEqual(len(calls), 3)

    def test_repository_filters_archived_forks_stale_and_unqualified_projects(self):
        now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        rules = {
            "min_stars": 100,
            "max_inactive_days": 365,
            "required_topics_any": ["developer-tools"],
            "excluded_topics": ["api", "self-hosted"],
        }
        eligible = {
            "stars": 500,
            "forks": 100,
            "license": "MIT",
            "topics": ["developer-tools"],
            "created_at": "2025-01-01T00:00:00Z",
            "pushed_at": "2026-12-20T00:00:00Z",
            "archived": False,
            "fork": False,
        }
        self.assertIsNotNone(score_repository(eligible, rules, require_license=True, now=now))

        invalid_items = {
            "archived": {**eligible, "archived": True},
            "fork": {**eligible, "fork": True},
            "stale": {**eligible, "pushed_at": "2024-01-01T00:00:00Z"},
            "too_few_stars": {**eligible, "stars": 99},
            "no_license": {**eligible, "license": "NOASSERTION"},
            "wrong_topic": {**eligible, "topics": ["api"]},
            "excluded_topic": {**eligible, "topics": ["developer-tools", "self-hosted"]},
            "missing_push_date": {**eligible, "pushed_at": None},
        }
        for label, item in invalid_items.items():
            with self.subTest(reason=label):
                self.assertIsNone(
                    score_repository(item, rules, require_license=True, now=now)
                )

    def test_repository_score_is_deterministic_and_explains_its_factors(self):
        now = datetime(2026, 12, 25, tzinfo=timezone.utc)
        rules = {"required_topics_any": ["developer-tools"]}
        popular = {
            "stars": 10000,
            "forks": 1200,
            "topics": ["developer-tools"],
            "created_at": "2026-01-01T00:00:00Z",
            "pushed_at": "2026-12-24T00:00:00Z",
            "archived": False,
            "fork": False,
        }
        modest = {
            **popular,
            "stars": 500,
            "forks": 20,
            "created_at": "2024-01-01T00:00:00Z",
            "pushed_at": "2026-09-01T00:00:00Z",
        }

        popular_result = score_repository(popular, rules, now=now)
        modest_result = score_repository(modest, rules, now=now)
        self.assertIsNotNone(popular_result)
        self.assertIsNotNone(modest_result)
        self.assertEqual(popular_result, score_repository(popular, rules, now=now))
        self.assertGreater(popular_result[0], modest_result[0])
        self.assertLessEqual(popular_result[0], 100)
        self.assertTrue(any("stars" in reason for reason in popular_result[1]))
        self.assertTrue(any("forks" in reason for reason in popular_result[1]))
        self.assertTrue(any("activity" in reason for reason in popular_result[1]))
        self.assertTrue(any("average star velocity" in reason for reason in popular_result[1]))

    def test_channel_selection_policies_accept_only_their_topics(self):
        root = Path(__file__).resolve().parents[1]
        configs = {
            filename: json.loads((root / "config" / filename).read_text(encoding="utf-8"))
            for filename in (
                "github_radar.json",
                "free_api_radar.json",
                "future_tech_radar.json",
            )
        }
        candidates = {
            "github": {"topics": ["developer-tools"]},
            "api": {"topics": ["api", "self-hosted"]},
            "future": {"topics": ["llm"]},
        }
        expected_channels = {"github": "github_radar.json", "api": "free_api_radar.json", "future": "future_tech_radar.json"}
        base = {
            "stars": 1000,
            "forks": 50,
            "license": "MIT",
            "created_at": "2025-01-01T00:00:00Z",
            "pushed_at": "2026-12-24T00:00:00Z",
            "archived": False,
            "fork": False,
        }
        now = datetime(2026, 12, 25, tzinfo=timezone.utc)

        for candidate_name, topics in candidates.items():
            item = {**base, **topics}
            expected = expected_channels[candidate_name]
            for config_name, config in configs.items():
                collector_config = config["collector"]
                selected = score_repository(
                    item,
                    collector_config["selection"],
                    require_license=collector_config["require_license"],
                    now=now,
                )
                with self.subTest(candidate=candidate_name, channel=config_name):
                    self.assertEqual(selected is not None, config_name == expected)

    def test_github_collector_fetches_readme_only_when_enrich_is_called(self):
        import base64

        readme = "# Demo\n\nA detailed project overview explaining what it does and who can use it."
        calls = []

        def fetch(url):
            calls.append(url)
            return {
                "content": base64.b64encode(readme.encode()).decode(),
                "html_url": "https://github.com/example/project/blob/main/README.md",
            }

        collector = GitHubCollector({"query": "topic:python"}, fetch)
        item = {"title": "example/project"}
        collector.enrich(item)
        self.assertIn("A detailed project overview", item["readme_text"])
        self.assertEqual(
            item["readme_url"],
            "https://github.com/example/project/blob/main/README.md",
        )
        self.assertIn("/repos/example/project/readme", calls[0])

    def test_github_collector_rejects_invalid_readme_content(self):
        collector = GitHubCollector(
            {"query": "topic:python"},
            lambda _url: {
                "content": "not base64!",
                "html_url": "https://github.com/example/project/blob/main/README.md",
            },
        )
        item = {"title": "example/project"}
        collector.enrich(item)
        self.assertNotIn("readme_text", item)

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
                "## Overview\n"
                "Corsair is a fully-featured product integration platform with a seamless DX. "
                "Build anything, from an agent working across all your integrations to a "
                "multi-tenant dashboard for your users to connect to anything.\n\n"
                "## Features\n"
                "- Most agent integration tools are MCP-only. Corsair is built on a REST API, "
                "so the same integration layer works for agents, backend services, and dashboards."
            ),
        }
        text = format_post("github-radar", repo, "GitHub Radar")
        self.assertIn("Corsair is a fully-featured product integration platform", text)
        self.assertIn("REST API", text)
        self.assertIn("نقل\u200cقول", text)
        self.assertNotIn("لایهٔ اتصال میان نرم\u200cافزارها", text)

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
        self.assertIn("رایگان\u200cبودن یک سرویس میزبانی\u200cشده را تأیید نمی\u200cکند", api_text)
        self.assertIn("محدودیت درخواست و شرایط سرویس میزبانی\u200cشده نیز", api_text)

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
        self.assertIn("توضیح رسمی ثبت\u200cشده در GitHub", text)
        self.assertIn("README در دسترس نبود", text)
        self.assertNotIn("🎯 مناسب چه کسانی است؟", text)
        self.assertIn("🛠 زبان اصلی ثبت\u200cشده در GitHub: Python", text)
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
            score, reasons = score_verified_api(item)
            self.assertEqual(score, 79.0)
            self.assertTrue(any("verified free status" in reason for reason in reasons))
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
        self.assertEqual(github.known_ids, {"example/project"})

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

    def test_main_excludes_only_the_current_channels_history_from_search(self):
        from src import main

        github_item = {"id": "published/tool", "url": "https://github.com/published/tool"}
        api_item = {"id": "api/source", "url": "https://github.com/api/source"}
        history = {
            "version": 1,
            "channels": {
                "github-radar": {
                    fingerprint(github_item): {"id": github_item["id"]},
                },
                "free-api-radar": {
                    fingerprint(api_item): {"id": api_item["id"]},
                },
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            history_path.write_text(json.dumps(history), encoding="utf-8")
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.dict(os.environ, {}, clear=True),
            ):
                collector.return_value.collect.return_value = []
                self.assertFalse(main.run_channel("github-radar"))
                collector.return_value.collect.assert_called_once_with(
                    exclude_ids={"published/tool"}
                )

    def test_published_item_is_not_enriched_or_sent_again(self):
        from src import main

        repo = {
            "id": "published/project",
            "title": "published/project",
            "url": "https://github.com/published/project",
            "description": "Already published.",
        }
        history = {
            "version": 1,
            "channels": {
                "github-radar": {
                    fingerprint(repo): {
                        "id": repo["id"],
                        "status": "published",
                    }
                }
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            history_path = Path(directory) / "published.json"
            original = json.dumps(history)
            history_path.write_text(original, encoding="utf-8")
            with (
                patch.object(main, "HISTORY_PATH", history_path),
                patch.object(main, "_collector") as collector,
                patch.object(main, "TelegramSender") as sender,
                patch.dict(os.environ, {}, clear=True),
            ):
                collector.return_value.collect.return_value = [repo]
                self.assertFalse(main.run_channel("github-radar"))
                collector.return_value.enrich.assert_not_called()
                sender.assert_not_called()
                self.assertEqual(history_path.read_text(encoding="utf-8"), original)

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
