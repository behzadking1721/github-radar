from __future__ import annotations

import html
import re
from typing import Any

SECTION_HEADINGS = {
    "problem": ("problem", "motivation", "why", "use cases", "use case", "مسئله", "کاربردها"),
    "overview": ("overview", "introduction", "about", "what is", "summary", "معرفی", "درباره", "چیست"),
    "features": ("features", "capabilities", "what it does", "highlights", "امکانات", "ویژگی", "قابلیت"),
    "usage": (
        "usage",
        "getting started",
        "quick start",
        "quickstart",
        "installation",
        "examples",
        "example",
        "نحوه استفاده",
        "شروع سریع",
        "نصب",
        "مثال",
    ),
    "audience": ("target audience", "who is it for", "intended audience", "for whom", "مخاطب"),
    "limitations": ("limitations", "caveats", "known issues", "requirements", "محدودیت", "پیش نیاز"),
    "planned": (
        "roadmap",
        "planned",
        "future work",
        "coming soon",
        "upcoming",
        "next steps",
        "todo",
        "نقشه راه",
        "برنامه آینده",
        "در آینده",
    ),
    "experimental": ("experimental", "alpha", "beta", "preview", "unstable", "آزمایشی", "ناپایدار", "نسخه بتا"),
}
MAX_ITEMS_PER_SECTION = 3
MAX_ITEM_CHARS = 320


def _section_for_heading(heading: str) -> str | None:
    normalized = re.sub(r"[^\w ]", " ", heading.lower())
    normalized = normalized.replace("\u200c", " ")
    normalized = " ".join(normalized.split())
    for section in ("planned", "experimental"):
        if any(term in normalized for term in SECTION_HEADINGS[section]):
            return section
    for section, terms in SECTION_HEADINGS.items():
        if section in {"planned", "experimental"}:
            continue
        if any(term in normalized for term in terms):
            return section
    return None


def _clean_block(lines: list[str]) -> str:
    text = "\n".join(lines)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    text = re.sub(r"!\[[^]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"`{1,3}", "", text)
    text = re.sub(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s{0,3}>\s?", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_~]{1,3}", "", text)
    text = html.unescape(text)
    return " ".join(text.split()).strip()


def _status_section(section: str, text: str) -> str:
    lowered = text.lower()
    normalized = lowered.replace("\u200c", " ")
    if section == "planned" or re.search(
        r"\b(planned|roadmap|coming soon|future work|upcoming|not yet|not implemented|"
        r"will add|will support|will be|will provide|will offer|will implement|will include|"
        r"to be added|to be implemented|todo)\b",
        lowered,
    ) or any(
        marker in normalized
        for marker in ("برنامه ریزی شده", "در آینده", "اضافه خواهد شد", "پیاده سازی خواهد شد", "هنوز پیاده نشده")
    ):
        return "planned"
    if section == "experimental" or re.search(
        r"\b(experimental|alpha|beta|preview|unstable|work in progress|wip)\b",
        lowered,
    ) or any(marker in normalized for marker in ("آزمایشی", "نسخه بتا", "پیش نمایش", "ناپایدار")):
        return "experimental"
    return section


def extract_readme_evidence(readme: Any) -> dict[str, list[str]]:
    sections = {
        "overview": [],
        "problem": [],
        "features": [],
        "usage": [],
        "audience": [],
        "limitations": [],
        "experimental": [],
        "planned": [],
    }
    if not isinstance(readme, str) or not readme.strip():
        return sections

    text = re.sub(r"<!--.*?-->", "", readme[:30000], flags=re.DOTALL)
    lines = text.replace("\r", "").splitlines()
    heading_stack: dict[int, str | None] = {}
    current_section: str | None = "overview"
    pending: list[str] = []
    in_code_block = False
    capture_code_block = False

    def flush() -> None:
        nonlocal pending
        if not pending or current_section is None:
            pending = []
            return
        block = _clean_block(pending)
        pending = []
        if len(block) < 12 or block.startswith(("http://", "https://")):
            return
        target = _status_section(current_section, block)
        if target not in sections:
            return
        if len(sections[target]) >= MAX_ITEMS_PER_SECTION:
            return
        if block not in sections[target]:
            sections[target].append(block[:MAX_ITEM_CHARS].rstrip())

    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            if in_code_block:
                if capture_code_block:
                    flush()
                in_code_block = False
                capture_code_block = False
            else:
                flush()
                in_code_block = True
                capture_code_block = current_section == "usage"
            continue
        if in_code_block:
            if capture_code_block:
                pending.append(line)
            continue
        heading = re.match(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading:
            flush()
            level = len(heading.group(1))
            heading_section = _section_for_heading(heading.group(2))
            parent_headings = [
                (depth, section) for depth, section in heading_stack.items() if depth < level
            ]
            parent_depth, parent_section = parent_headings[-1] if parent_headings else (None, None)
            if parent_section in {"planned", "experimental"}:
                current_section = parent_section
            elif heading_section is not None:
                current_section = heading_section
            elif level == 1:
                current_section = "overview"
            elif parent_section is None or (level == 2 and parent_depth == 1):
                current_section = None
            else:
                current_section = parent_section
            heading_stack = {
                depth: section for depth, section in heading_stack.items() if depth < level
            }
            heading_stack[level] = current_section
            continue
        if not stripped or stripped.startswith("|") or re.fullmatch(r"[-|:\s]+", stripped):
            flush()
            continue
        if stripped.startswith(("<!--", "<!--")):
            continue
        if re.match(r"^\s{0,3}(?:[-*+]|\d+[.)])\s+", line):
            flush()
            pending.append(line)
            flush()
            continue
        pending.append(line)
    flush()
    return sections
