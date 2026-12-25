from __future__ import annotations

import base64
from typing import Any
from urllib.parse import quote

from src.project_selector import score_repository
from src.utils import required_text


class GitHubCollector:
    def __init__(
        self,
        config: dict[str, Any],
        request_json: Any,
    ):
        self.config = config
        self.request_json = request_json

    def collect(self, exclude_ids: set[str] | None = None) -> list[dict[str, Any]]:
        query = required_text(self.config.get("query"), "collector.query")
        per_page = min(max(int(self.config.get("per_page", 30)), 1), 100)
        max_pages = min(max(int(self.config.get("max_pages", 1)), 1), 3)
        selection = self.config.get("selection", {})
        if not isinstance(selection, dict):
            raise ValueError("collector.selection must be an object")
        candidate_limit = min(
            max(int(self.config.get("candidate_pool", per_page)), 1),
            per_page * max_pages,
        )
        excluded_ids = {item.strip().lower() for item in (exclude_ids or set()) if isinstance(item, str)}
        seen_ids: set[str] = set()
        collected: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            response = self.request_json(
                "https://api.github.com/search/repositories"
                f"?q={quote(query)}"
                f"&sort=stars&order=desc&per_page={per_page}&page={page}"
            )
            items = response.get("items", [])
            if not isinstance(items, list):
                raise ValueError("GitHub repository search returned an invalid item list")

            for repo in items:
                if not isinstance(repo, dict):
                    continue
                full_name = repo.get("full_name")
                url = repo.get("html_url")
                description = repo.get("description")
                if not all(
                    isinstance(value, str) and value.strip()
                    for value in (full_name, url, description)
                ):
                    continue
                identity = full_name.strip().lower()
                if identity in excluded_ids or identity in seen_ids:
                    continue
                seen_ids.add(identity)

                license_info = repo.get("license") or {}
                license_name = license_info.get("spdx_id") if isinstance(license_info, dict) else None
                topics = repo.get("topics", [])
                item = {
                    "id": identity,
                    "title": full_name.strip(),
                    "url": url.strip(),
                    "description": description.strip(),
                    "language": repo.get("language"),
                    "stars": repo.get("stargazers_count"),
                    "forks": repo.get("forks_count"),
                    "open_issues": repo.get("open_issues_count"),
                    "license": license_name,
                    "topics": [topic for topic in topics if isinstance(topic, str)][:8]
                    if isinstance(topics, list)
                    else [],
                    "created_at": repo.get("created_at"),
                    "pushed_at": repo.get("pushed_at"),
                    "updated_at": repo.get("updated_at"),
                    "archived": repo.get("archived"),
                    "fork": repo.get("fork"),
                    "source": "github",
                }
                score = score_repository(
                    item,
                    selection,
                    require_license=bool(self.config.get("require_license")),
                )
                if score is None:
                    continue
                item["selection_score"], item["selection_reasons"] = score
                collected.append(item)
                if len(collected) >= candidate_limit:
                    break

            if len(collected) >= candidate_limit or len(items) < per_page:
                break

        return sorted(
            collected,
            key=lambda item: (
                -item["selection_score"],
                -(item["stars"] if isinstance(item["stars"], int) else 0),
                item["id"],
            ),
        )

    def enrich(self, item: dict[str, Any]) -> dict[str, Any]:
        """Fetch README only for the single selected repository."""
        full_name = required_text(item.get("title"), "item.title")
        response = self.request_json(f"https://api.github.com/repos/{full_name}/readme")
        encoded = response.get("content", "")
        readme_url = response.get("html_url")
        if isinstance(readme_url, str) and readme_url.startswith("https://"):
            item["readme_url"] = readme_url
        if isinstance(encoded, str) and encoded.strip():
            try:
                payload = base64.b64decode("".join(encoded.split()), validate=True)
                readme = payload.decode("utf-8")
            except (ValueError, UnicodeError):
                return item
            if readme.strip():
                item["readme_text"] = readme[:30000]
        return item


def request_github_json(url: str, token: str = "") -> dict[str, Any]:
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen
    import json

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "github-radar-telegram-automation",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(f"GitHub API returned HTTP {error.code}") from None
    except (URLError, TimeoutError, OSError):
        raise RuntimeError("Could not reach the GitHub API") from None
    if not isinstance(result, dict):
        raise RuntimeError("GitHub API returned an unexpected response")
    return result
