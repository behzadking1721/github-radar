from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from src.content_formatter import format_post, github_project_buttons, github_project_image_url
from src.persian_summary import SYSTEM_PROMPT, fallback_persian_summary


class FriendlyGitHubCaptionTests(unittest.TestCase):
    def setUp(self):
        self.repo = {
            "id": "Sma1lboy/rove",
            "title": "Sma1lboy/rove",
            "url": "https://github.com/Sma1lboy/rove",
            "description": "An AI coding assistant for developers.",
            "language": "TypeScript",
            "license": "MIT",
            "stars": 204,
            "forks": 15,
            "topics": ["ai", "agents", "developer-tools"],
        }

    def test_ai_project_gets_relevant_emoji_and_friendly_summary(self):
        with patch.dict(os.environ, {"PERSIAN_SUMMARY_PROVIDER": "none"}, clear=False):
            caption = format_post("github-radar", self.repo, "GitHub Radar")

        self.assertIn("\n🤖 ", caption)
        self.assertIn("ایجنت برنامه‌نویسی", caption)
        self.assertIn("⭐ 204", caption)
        self.assertIn("🍴 15", caption)
        self.assertIn("🛠 TypeScript", caption)
        self.assertIn("📄 MIT", caption)
        self.assertIn("#GitHubRadar", caption)
        self.assertNotIn("این پروژه چیه؟", caption)
        self.assertNotIn("چه کاربردی داره؟", caption)
        self.assertNotIn("چرا ارزش بررسی داره؟", caption)
        self.assertLessEqual(len(caption), 1024)

    def test_emoji_is_selected_from_project_topic(self):
        cases = [
            (["security"], "🔐"),
            (["automation"], "🔄"),
            (["data"], "📊"),
            (["database"], "🗄️"),
            (["testing"], "🧪"),
            (["documentation"], "📚"),
            (["frontend"], "🌐"),
            (["developer-tools"], "⚙️"),
        ]
        for topics, emoji in cases:
            with self.subTest(topics=topics):
                item = {**self.repo, "topics": topics, "description": "A useful open source project."}
                with patch.dict(os.environ, {"PERSIAN_SUMMARY_PROVIDER": "none"}, clear=False):
                    caption = format_post("github-radar", item, "GitHub Radar")
                self.assertIn("\n" + emoji + " ", caption)

    def test_ai_prompt_requires_friendly_evidence_based_copy(self):
        self.assertIn("خودمانی", SYSTEM_PROMPT)
        self.assertIn("چیزی را حدس نزن", SYSTEM_PROMPT)
        self.assertIn("۳ تا ۴ بخش کوتاه", SYSTEM_PROMPT)
        self.assertIn("README", SYSTEM_PROMPT)
        self.assertIn("ایموجی مرتبط و متفاوت", SYSTEM_PROMPT)

    def test_fallback_is_friendly_and_does_not_overclaim_topics(self):
        summary = fallback_persian_summary({"topics": ["automation"], "language": "Python"})
        self.assertIn("اگر با این حوزه سروکار دارید", summary)
        self.assertIn("README", summary)
        self.assertNotIn("💡", summary)

    def test_agent_summary_uses_multiple_readme_backed_sections(self):
        item = {
            "description": "An autonomous multi-agent AI system.",
            "readme_text": (
                "Ouroboros is a self-evolving AI agent with persistent memory across sessions. "
                "It can coordinate multiple specialized agents, modify its own tools and code, "
                "and run as a desktop app or command-line interface (CLI)."
            ),
        }
        summary = fallback_persian_summary(item)
        self.assertIn("🤖", summary)
        self.assertIn("🧠", summary)
        self.assertIn("⚙️", summary)
        self.assertIn("💻", summary)
        self.assertIn("\n", summary)
        self.assertLessEqual(len(summary), 520)

    def test_image_and_buttons_remain_unchanged(self):
        self.assertEqual(
            github_project_image_url(self.repo),
            "https://opengraph.githubassets.com/1/Sma1lboy/rove",
        )
        buttons = github_project_buttons(self.repo)["inline_keyboard"][0]
        self.assertEqual([button["text"] for button in buttons], ["مشاهده پروژه", "↗️ اشتراک‌گذاری"])


if __name__ == "__main__":
    unittest.main()
