"""Auto-update recent public repositories, releases, and commits in README.md.

Uses only the Python standard library and GitHub's public REST API so the
profile stays self-contained, fast, and independent of third-party widgets.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

USERNAME = os.environ.get("GITHUB_PROFILE_USER", "zh683")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
README_PATH = Path(__file__).resolve().parent.parent / "README.md"
API_BASE = "https://api.github.com"

MAX_REPOS = 5
MAX_ACTIVITY = 6
BOILERPLATE_PREFIXES = (
    "merge ",
    "add files via upload",
    "initial commit",
    "create readme",
    "update readme",
    "chore(profile):",
)


def gh_get(path: str, retries: int = 3) -> Any:
    url = f"{API_BASE}{path}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 409):
                return []
            if attempt == retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    return []


def fetch_public_repos() -> list[dict[str, Any]]:
    repos = gh_get(f"/users/{USERNAME}/repos?type=owner&sort=pushed&per_page=30")
    filtered = [
        r
        for r in repos
        if not r.get("private")
        and not r.get("fork")
        and not r.get("archived")
        and r.get("name", "").lower() != USERNAME.lower()
    ]
    filtered.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)
    return filtered


def format_date(iso_ts: str | None) -> str:
    if not iso_ts:
        return ""
    # Use non-breaking hyphen (U+2011) so dates never split mid-token on narrow tables.
    return iso_ts[:10].replace("-", "\u2011")


def truncate(text: str, limit: int = 56) -> str:
    clean = " ".join(text.splitlines()[0].split())
    if len(clean) > limit:
        clean = clean[: limit - 1].rstrip() + "…"
    return clean.replace("<", "&lt;").replace(">", "&gt;")


def build_recent_repos_md(repos: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for repo in repos[:MAX_REPOS]:
        name = repo["name"]
        url = repo["html_url"]
        lang = repo.get("language") or "Code"
        stars = repo.get("stargazers_count", 0)
        pushed = format_date(repo.get("pushed_at"))
        parts = [f"`{lang}`"]
        if stars > 0:
            parts.append(f"★ {stars}")
        if pushed:
            parts.append(f"updated {pushed}")
        lines.append(f"- [**{name}**]({url})<br /><sub>{' · '.join(parts)}</sub>")
    return "\n".join(lines) if lines else "- _No public repositories yet._"


def build_recent_activity_md(repos: list[dict[str, Any]]) -> str:
    items: list[tuple[str, str]] = []

    for repo in repos[:MAX_REPOS]:
        name = repo["name"]

        # Releases (high-signal milestones)
        releases = gh_get(f"/repos/{USERNAME}/{name}/releases?per_page=3")
        for rel in releases:
            if rel.get("draft"):
                continue
            ts = rel.get("published_at") or rel.get("created_at") or ""
            tag = rel.get("tag_name") or rel.get("name") or "release"
            url = rel.get("html_url") or repo["html_url"]
            line = f"- **Release** [{name} `{tag}`]({url}) · <sub>{format_date(ts)}</sub>"
            items.append((ts, line))

        # Prefer merged PRs when available (cleaner engineering summaries)
        pulls = gh_get(f"/repos/{USERNAME}/{name}/pulls?state=closed&per_page=6")
        merged_prs = [p for p in pulls if p.get("merged_at")]
        if merged_prs:
            for pr in merged_prs[:2]:
                ts = pr["merged_at"]
                num = pr["number"]
                url = pr.get("html_url") or repo["html_url"]
                title = truncate(pr.get("title") or f"PR #{num}", 50)
                line = f"- [`{name}#{num}`]({url}) {title} · <sub>{format_date(ts)}</sub>"
                items.append((ts, line))
            continue

        # Fall back to meaningful commits when no merged PRs exist
        commits = gh_get(f"/repos/{USERNAME}/{name}/commits?per_page=6")
        seen_for_repo = 0
        for c in commits:
            msg = (c.get("commit", {}).get("message") or "").strip()
            first_line = msg.splitlines()[0] if msg else ""
            lowered = first_line.lower()
            if not first_line or any(lowered.startswith(p) for p in BOILERPLATE_PREFIXES):
                continue
            ts = (
                c.get("commit", {}).get("committer", {}).get("date")
                or c.get("commit", {}).get("author", {}).get("date")
                or ""
            )
            url = c.get("html_url") or repo["html_url"]
            summary = truncate(first_line, 48)
            line = f"- [`{name}`]({url}) {summary} · <sub>{format_date(ts)}</sub>"
            items.append((ts, line))
            seen_for_repo += 1
            if seen_for_repo >= 2:
                break

    items.sort(key=lambda pair: pair[0], reverse=True)
    lines = [line for _, line in items[:MAX_ACTIVITY]]
    return "\n".join(lines) if lines else "- _No recent public activity yet._"


def replace_section(content: str, marker: str, body: str) -> str:
    pattern = re.compile(
        rf"(<!--\s*{re.escape(marker)}\s+starts\s*-->)(.*?)(<!--\s*{re.escape(marker)}\s+ends\s*-->)",
        re.DOTALL,
    )
    replacement = f"\\1\n{body}\n\\3"
    updated, count = pattern.subn(replacement, content, count=1)
    if count != 1:
        raise RuntimeError(f"Marker '{marker}' not found in {README_PATH}")
    return updated


def main() -> None:
    repos = fetch_public_repos()
    repos_md = build_recent_repos_md(repos)
    activity_md = build_recent_activity_md(repos)

    original = README_PATH.read_text(encoding="utf-8")
    updated = replace_section(original, "recent_repos", repos_md)
    updated = replace_section(updated, "recent_activity", activity_md)

    if updated != original:
        README_PATH.write_text(updated, encoding="utf-8", newline="\n")
        print("README.md updated.")
    else:
        print("README.md already up to date.")


if __name__ == "__main__":
    main()
