from __future__ import annotations

import unittest
from unittest.mock import Mock

from src.api_collector import ApiCollector
from src.content_formatter import format_post
from src.readme_evidence import extract_readme_evidence


class ReadmeEvidenceTests(unittest.TestCase):
    def test_extracts_documented_sections_and_keeps_roadmap_separate(self):
        readme = """# Sample tool

An open source command line tool for validating configuration files.

## Problem
Configuration errors are difficult to find before deployment.

## Features
- Validates YAML and JSON files against a supplied schema.
- Prints the path and line number for each validation error.

## Usage
Run `sample-tool check settings.yaml` to validate a configuration file.
```bash
sample-tool check settings.yaml
```

## Experimental features
- Preview mode displays a proposed change without writing the file.

## Roadmap
- Support for TOML files is planned.

```text
This undocumented example is not a supported feature.
```
"""
        evidence = extract_readme_evidence(readme)
        self.assertEqual(len(evidence["problem"]), 1)
        self.assertIn("Validates YAML and JSON", evidence["features"][0])
        self.assertIn("Prints the path and line number", evidence["features"][1])
        self.assertIn("sample-tool check settings.yaml", evidence["usage"][0])
        self.assertIn("Preview mode", evidence["experimental"][0])
        self.assertIn("Support for TOML", evidence["planned"][0])
        self.assertFalse(any("undocumented example" in value for values in evidence.values() for value in values))
        self.assertFalse(any("Support for TOML" in value for value in evidence["features"]))

    def test_empty_and_insufficient_readmes_produce_no_evidence(self):
        for readme in (None, "", "# Project\n\nHi."):
            with self.subTest(readme=readme):
                evidence = extract_readme_evidence(readme)
                self.assertFalse(any(evidence.values()))

    def test_unclassified_sections_do_not_become_project_overview(self):
        evidence = extract_readme_evidence(
            """# Project

A tool that validates config files before deployment.

## Contributing
Please open an issue before proposing a change to the project.

## Features
### Validation
Checks configuration files against the provided schema.
"""
        )
        self.assertEqual(evidence["overview"], ["A tool that validates config files before deployment."])
        self.assertFalse(any("open an issue" in value for values in evidence.values() for value in values))
        self.assertTrue(any("provided schema" in value for value in evidence["features"]))

    def test_future_and_experimental_phrases_are_not_current_features(self):
        evidence = extract_readme_evidence(
            """## Features
- Supports exporting reports to CSV.
- OAuth support will be added in a future release.
- Experimental: the live preview may change without notice.
"""
        )
        self.assertEqual(len(evidence["features"]), 1)
        self.assertIn("Supports exporting", evidence["features"][0])
        self.assertEqual(len(evidence["planned"]), 1)
        self.assertIn("OAuth support", evidence["planned"][0])
        self.assertEqual(len(evidence["experimental"]), 1)
        self.assertIn("live preview", evidence["experimental"][0])

    def test_persian_readme_headings_and_statuses_are_supported(self):
        evidence = extract_readme_evidence(
            """## معرفی
این ابزار برای بررسی پرونده‌های پیکربندی ساخته شده است.

## ویژگی‌ها
- فایل‌های JSON را با یک schema مشخص بررسی می‌کند.
- پشتیبانی از YAML در آینده اضافه خواهد شد.

## امکانات آزمایشی
- پیش‌نمایش آزمایشی تغییرات را بدون ذخیره نشان می‌دهد.
"""
        )
        self.assertIn("این ابزار برای بررسی پرونده‌های پیکربندی", evidence["overview"][0])
        self.assertEqual(len(evidence["features"]), 1)
        self.assertIn("فایل‌های JSON", evidence["features"][0])
        self.assertEqual(len(evidence["planned"]), 1)
        self.assertIn("YAML", evidence["planned"][0])
        self.assertEqual(len(evidence["experimental"]), 1)
        self.assertIn("پیش‌نمایش آزمایشی", evidence["experimental"][0])

    def test_formatters_quote_sources_and_keep_channel_facts_distinct(self):
        repo = {
            "id": "example/project",
            "title": "example/project",
            "url": "https://github.com/example/project",
            "readme_url": "https://github.com/example/project/blob/main/README.md",
            "description": "Official GitHub summary.",
            "readme_text": (
                "## Features\n"
                "- Converts OpenAPI documents into a local client library.\n\n"
                "## Limitations\n"
                "- The generated client does not support streaming responses.\n\n"
                "## Roadmap\n"
                "- Async client generation is planned.\n"
            ),
            "language": "Python",
            "license": "MIT",
            "topics": ["api", "automation"],
            "stars": 100,
            "forks": 10,
        }
        github = format_post("github-radar", repo, "GitHub Radar")
        api = format_post("free-api-radar", {**repo, "source": "github_api_project"}, "Free API Radar")
        future = format_post("future-tech-radar", repo, "Future Tech Radar")

        for message in (github, api, future):
            self.assertIn("Converts OpenAPI documents into a local client library", message)
            self.assertIn("Async client generation is planned", message)
            self.assertIn(repo["readme_url"], message)
            self.assertIn(repo["url"], message)
        self.assertIn("کد مخزن با مجوز MIT", api)
        self.assertIn("رایگان\u200cبودن یک سرویس میزبانی\u200cشده را تأیید نمی\u200cکند", api)
        self.assertNotIn("Free public API", api)
        self.assertIn("موضوع\u200cهای ثبت\u200cشده در GitHub (نه اثبات کاربرد)", future)
        self.assertNotIn("مناسب چه کسانی است", github)
        self.assertIn("محدودیت\u200cها و پیش\u200cنیازهای ذکرشده", github)

    def test_missing_license_and_readme_are_reported_without_invented_features(self):
        repo = {
            "id": "example/no-docs",
            "title": "example/no-docs",
            "url": "https://github.com/example/no-docs",
            "description": "A concise official repository description.",
            "readme_text": "",
            "license": None,
        }
        post = format_post("github-radar", repo, "GitHub Radar")
        self.assertIn("کاربرد عملی و امکانات پروژه از شواهد موجود قابل تأیید نیست", post)
        self.assertIn("مجوز از طریق اطلاعات عمومی GitHub قابل تأیید نیست", post)
        self.assertNotIn("این پروژه ابزار", post)

    def test_long_readme_keeps_formatted_message_under_telegram_limit(self):
        excerpt = "Documented detail with & escaped content. " * 10
        readme = "\n\n".join(
            (
                f"## {heading}\n{excerpt}"
                for heading in (
                    "Overview",
                    "Problem",
                    "Features",
                    "Usage",
                    "Target audience",
                    "Limitations",
                    "Experimental",
                    "Roadmap",
                )
            )
        )
        item = {
            "id": "example/long",
            "title": "example/long",
            "url": "https://github.com/example/long",
            "readme_url": "https://github.com/example/long/blob/main/README.md",
            "description": "A documented project.",
            "readme_text": readme,
            "license": "MIT",
            "topics": ["tools"],
        }
        post = format_post("github-radar", item, "GitHub Radar")
        self.assertLessEqual(len(post), 3900)
        self.assertIn("برنامه‌های آینده (نه قابلیت فعلی)", post)

    def test_api_catalog_items_are_not_enriched_from_github(self):
        collector = ApiCollector({"query": "topic:api"}, Mock())
        item = {"id": "external-api", "source": "verified_external_api"}
        self.assertIs(collector.enrich(item), item)
        collector.collector.enrich = Mock(side_effect=AssertionError("unexpected GitHub request"))
        self.assertIs(collector.enrich(item), item)
        collector.collector.enrich.assert_not_called()

if __name__ == "__main__":
    unittest.main()
