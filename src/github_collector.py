from __future__ import annotations

import base64
from typing import Any
from urllib.parse import quote

from src.utils import required_text


class GitHubCollector:
    def __init__(
        self,
        config: dict[str, Any],
        request_json: Any,
        post_json: Any = None,
    ):
        self.config = config
        self.request_json = request_json
        self.post_json = post_json

    def collect(self) -> list[dict[str, Any]]:
        query = required_text(self.config.get("query"), "collector.query")
        per_page = min(max(int(self.config.get("per_page", 30)), 1), 100)
        response = self.request_json(
            "https://api.github.com/search/repositories"
            f"?q={quote(query)}"
            f"&sort=updated&order=desc&per_page={per_page}"
        )
        items = response.get("items", [])
        if not isinstance(items, list):
            raise ValueError("GitHub repository search returned an invalid item list")

        collected: list[dict[str, Any]] = []
        for repo in items:
            if not isinstance(repo, dict):
                continue
            full_name = repo.get("full_name")
            url = repo.get("html_url")
            description = repo.get("description")
            if not all(isinstance(value, str) and value.strip() for value in (full_name, url, description)):
                continue
            license_info = repo.get("license") or {}
            license_name = license_info.get("spdx_id") if isinstance(license_info, dict) else None
            if self.config.get("require_license") and (not license_name or license_name == "NOASSERTION"):
                continue
            topics = repo.get("topics", [])
            collected.append(
                {
                    "id": full_name.lower(),
                    "title": full_name,
                    "url": url,
                    "description": description.strip(),
                    "language": repo.get("language"),
                    "stars": repo.get("stargazers_count"),
                    "forks": repo.get("forks_count"),
                    "open_issues": repo.get("open_issues_count"),
                    "license": license_name,
                    "topics": [topic for topic in topics if isinstance(topic, str)][:8]
                    if isinstance(topics, list)
                    else [],
                    "updated_at": repo.get("updated_at"),
                    "source": "github",
                }
            )
        return collected

    def enrich(self, item: dict[str, Any]) -> dict[str, Any]:
        """Fetch README only for the single selected repository."""
        full_name = required_text(item.get("title"), "item.title")
        response = self.request_json(f"https://api.github.com/repos/{full_name}/readme")
        encoded = response.get("content", "")
        if isinstance(encoded, str) and encoded.strip():
            try:
                readme = base64.b64decode(encoded).decode("utf-8", errors="replace")
            except (ValueError, UnicodeError):
                readme = ""
            if readme.strip():
                item["readme_text"] = readme[:30000]
        # Documented GraphQL social-preview URL; formatter falls back to the
        # generated opengraph card if this is unavailable.
        if callable(self.post_json) and "/" in full_name:
            owner, repo = full_name.split("/", 1)
            try:
                result = self.post_json(
                    "https://api.github.com/graphql",
                    {
                        "query": "query($owner:String!,$repo:String!){repository(owner:$owner,name:$repo){openGraphImageUrl}}",
                        "variables": {"owner": owner, "repo": repo},
                    },
                )
                image_url = (((result.get("data") or {}).get("repository") or {}).get("openGraphImageUrl"))
                if isinstance(image_url, str) and image_url.startswith("https://"):
                    item["image_url"] = image_url
            except Exception:
                pass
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


def post_github_json(url: str, payload: dict[str, Any], token: str = "") -> dict[str, Any]:
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen
    import json

    headers = {
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "github-radar-telegram-automation",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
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
