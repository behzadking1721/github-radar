from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.prompt_loader import load_channel_prompt
from src.persian_summary import OrcaRouterSummaryProvider, ZaiSummaryProvider, providers_from_env


class Response:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


class PromptLoaderTests(unittest.TestCase):
    def test_github_radar_prompt_profile_composes_all_configured_markdown(self):
        prompt = load_channel_prompt("github-radar")
        self.assertIn("Core System Instructions", prompt)
        self.assertIn("Repository Research Instructions", prompt)
        self.assertIn("Fact-Checking Instructions", prompt)
        self.assertIn("Publication Quality-Control Instructions", prompt)
        self.assertIn("GitHub Radar — Channel Task Prompt", prompt)
        self.assertIn("GitHub Radar — Persian Editorial Style", prompt)
        self.assertIn("GitHub Radar — Topic Priorities", prompt)
        self.assertIn("GitHub Radar — Editorial Examples", prompt)
        self.assertLess(len(prompt), 40_000)

    def test_loader_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel_dir = root / "ai-engine" / "channels" / "github-radar"
            channel_dir.mkdir(parents=True)
            (channel_dir / "config.json").write_text(
                json.dumps({
                    "id": "github-radar",
                    "enabled": True,
                    "prompt_files": ["../../../../outside.md"]
                }),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_channel_prompt("github-radar", root=root)

    def test_loader_rejects_disabled_or_mismatched_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            channel_dir = root / "ai-engine" / "channels" / "github-radar"
            channel_dir.mkdir(parents=True)
            config_path = channel_dir / "config.json"
            config_path.write_text(
                json.dumps({"id": "other-channel", "enabled": True, "prompt_files": ["prompt.md"]}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_channel_prompt("github-radar", root=root)

    def test_orcarouter_request_uses_selected_deepseek_model_and_openai_compatible_endpoint(self):
        custom_prompt = "CUSTOM ORCAROUTER PROMPT"
        captured = {}
        persian = "این پروژه برای خودکارکردن کارهای تکراری ساخته شده و به توسعه‌دهندگان کمک می‌کند زمان کمتری صرف کارهای دستی کنند."

        def opener(request, timeout):
            captured["url"] = request.full_url
            captured["headers"] = dict(request.header_items())
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return Response(json.dumps({
                "choices": [{"message": {"content": persian}}]
            }).encode("utf-8"))

        provider = OrcaRouterSummaryProvider("unit-test-key", opener=opener)
        provider.system_prompt = custom_prompt
        result = provider.summarize({"title": "owner/project", "description": "Automation"})

        self.assertIn("خودکارکردن", result)
        self.assertEqual(captured["url"], "https://api.orcarouter.ai/v1/chat/completions")
        self.assertEqual(captured["payload"]["model"], "deepseek/deepseek-v4.1-flash-1214-free")
        self.assertEqual(captured["payload"]["messages"][0], {"role": "system", "content": custom_prompt})
        self.assertEqual(captured["headers"]["Authorization"], "Bearer unit-test-key")
        self.assertEqual(captured["timeout"], 20)

    def test_orcarouter_can_be_selected_and_is_first_in_auto_chain(self):
        selected = providers_from_env({
            "ORCAROUTER_API_KEY": "orca-test",
            "PERSIAN_SUMMARY_PROVIDER": "orcarouter",
        })
        self.assertEqual(len(selected), 1)
        self.assertIsInstance(selected[0], OrcaRouterSummaryProvider)
        self.assertEqual(selected[0].model, "deepseek/deepseek-v4.1-flash-1214-free")

        automatic = providers_from_env({"ORCAROUTER_API_KEY": "orca-test"})
        self.assertIsInstance(automatic[0], OrcaRouterSummaryProvider)


    def test_zai_request_receives_composed_markdown_prompt_as_system_message(self):
        custom_prompt = "CUSTOM GITHUB RADAR PROMPT BLOCK"
        captured = {}
        persian = "این پروژه برای خودکارکردن کارهای تکراری ساخته شده و به توسعه‌دهندگان کمک می‌کند زمان کمتری صرف کارهای دستی کنند."

        def opener(request, timeout):
            import json
            captured["payload"] = json.loads(request.data.decode("utf-8"))
            captured["timeout"] = timeout
            return Response(json.dumps({
                "choices": [{"message": {"content": persian}}]
            }).encode("utf-8"))

        provider = ZaiSummaryProvider("unit-test-key", opener=opener)
        provider.system_prompt = custom_prompt
        result = provider.summarize({"title": "owner/project", "description": "Automation"})
        self.assertIn("خودکارکردن", result)
        self.assertEqual(
            captured["payload"]["messages"][0],
            {"role": "system", "content": custom_prompt},
        )
        self.assertEqual(captured["payload"]["model"], "glm-4.7-flash")
        self.assertEqual(captured["timeout"], 20)


if __name__ == "__main__":
    unittest.main()
