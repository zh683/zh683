"""Dynamic Monochrome Sketchbook GitHub Profile Generator for Zeno (@zh683).

Unified around the hand-drawn monochrome melting-blob-bear avatar aesthetic:
1. Renders dark/light sketchbook `neofetch` terminal SVGs (`assets/terminal-*.svg`)
   featuring the hand-drawn melting bear mascot + live GraphQL telemetry.
2. Renders 2x2 monochrome ink-and-paper Bento project cards (`assets/card-*.svg`)
   with tactile offset shadows, hand-drawn line-art icons, and live stars.
3. Syncs the live shipping log markers inside `README.md`.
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
from xml.sax.saxutils import escape

USERNAME = os.environ.get("GITHUB_PROFILE_USER", "zh683")
DISPLAY_NAME = os.environ.get("GITHUB_DISPLAY_NAME", "Zeno")
TOKEN = os.environ.get("GITHUB_TOKEN", "")

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
README_PATH = ROOT / "README.md"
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


def _headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-generator",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    return headers


def gh_get(path: str, retries: int = 3) -> Any:
    url = f"{API_BASE}{path}"
    req = urllib.request.Request(url, headers=_headers())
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


def gh_graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    if not TOKEN:
        return {}
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    headers = _headers()
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{API_BASE}/graphql", data=payload, headers=headers, method="POST")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("data") or {}
        except Exception:
            if attempt == 2:
                return {}
            time.sleep(1.5 * (attempt + 1))
    return {}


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


def fetch_telemetry(repos: list[dict[str, Any]]) -> dict[str, Any]:
    query = """
    query($login: String!) {
      user(login: $login) {
        repositories(first: 25, privacy: PUBLIC, ownerAffiliations: OWNER) {
          nodes {
            name
            isFork
            isArchived
            stargazerCount
            forkCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name color }
              }
            }
          }
        }
        contributionsCollection {
          totalCommitContributions
          totalPullRequestContributions
          contributionCalendar {
            totalContributions
          }
        }
      }
    }
    """
    data = gh_graphql(query, {"login": USERNAME})
    user = data.get("user") or {}

    lang_bytes: dict[str, int] = {}
    total_stars = sum(r.get("stargazers_count", 0) for r in repos)
    total_forks = sum(r.get("forks_count", 0) for r in repos)

    gql_repos = (user.get("repositories") or {}).get("nodes") or []
    if gql_repos:
        for node in gql_repos:
            if node.get("isFork") or node.get("isArchived"):
                continue
            if (node.get("name") or "").lower() == USERNAME.lower():
                continue
            for edge in (node.get("languages") or {}).get("edges") or []:
                lname = edge["node"]["name"]
                lang_bytes[lname] = lang_bytes.get(lname, 0) + int(edge["size"])
    else:
        for r in repos:
            langs = gh_get(f"/repos/{USERNAME}/{r['name']}/languages")
            if isinstance(langs, dict):
                for lname, sz in langs.items():
                    lang_bytes[lname] = lang_bytes.get(lname, 0) + int(sz)

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
    top_langs: list[tuple[str, float]] = []
    used_pct = 0.0
    for lname, sz in sorted_langs[:3]:
        pct = round((sz / total_bytes) * 100.0, 1)
        used_pct += pct
        top_langs.append((lname, pct))
    if len(sorted_langs) > 3:
        rem = round(max(0.1, 100.0 - used_pct), 1)
        top_langs.append(("Other", rem))

    contrib = user.get("contributionsCollection") or {}
    cal = contrib.get("contributionCalendar") or {}

    return {
        "repo_count": len(repos),
        "stars": total_stars,
        "forks": total_forks,
        "contributions": int(cal.get("totalContributions") or 0),
        "commits": int(contrib.get("totalCommitContributions") or 0),
        "prs": int(contrib.get("totalPullRequestContributions") or 0),
        "total_mb": total_bytes / (1024 * 1024),
        "top_langs": top_langs,
    }


def format_date(iso_ts: str | None) -> str:
    if not iso_ts:
        return ""
    return iso_ts[:10].replace("-", "\u2011")


def truncate(text: str, limit: int = 56) -> str:
    clean = " ".join(text.splitlines()[0].split())
    if len(clean) > limit:
        clean = clean[: limit - 1].rstrip() + "…"
    return clean.replace("<", "&lt;").replace(">", "&gt;")


def render_terminal_svg(telemetry: dict[str, Any], dark: bool) -> str:
    if dark:
        shadow = "#27272a"
        bg = "#121316"
        chrome_bg = "#18191d"
        border = "#d4d4d8"
        border_op = "0.68"
        divider = "#3f3f46"
        fg = "#fafafa"
        fg_soft = "#e4e4e7"
        muted = "#a1a1aa"
        key_c = "#fafafa"
        bar_bg = "#27272a"
        lang_tones = ["#fafafa", "#a1a1aa", "#71717a", "#52525b"]
        swatches = ["#fafafa", "#e4e4e7", "#d4d4d8", "#a1a1aa", "#71717a", "#52525b", "#3f3f46", "#27272a"]
        dot_color = "#e4e4e7"
        dot_op = "0.10"
        bubble_fill = "#1c1e22"
        bubble_stroke = "#71717a"
    else:
        shadow = "#18181b"
        bg = "#ffffff"
        chrome_bg = "#f4f4f5"
        border = "#18181b"
        border_op = "1"
        divider = "#d4d4d8"
        fg = "#18181b"
        fg_soft = "#27272a"
        muted = "#71717a"
        key_c = "#18181b"
        bar_bg = "#e4e4e7"
        lang_tones = ["#18181b", "#52525b", "#71717a", "#a1a1aa"]
        swatches = ["#18181b", "#27272a", "#3f3f46", "#52525b", "#71717a", "#a1a1aa", "#d4d4d8", "#f4f4f5"]
        dot_color = "#18181b"
        dot_op = "0.09"
        bubble_fill = "#fafafa"
        bubble_stroke = "#18181b"

    # Build monochrome tonal language bar segments (width = 406px)
    bar_x = 436.0
    bar_w = 406.0
    langs = telemetry["top_langs"] or [("Python", 100.0)]
    bar_rects: list[str] = []
    cur_x = bar_x
    total_pct = sum(p for _, p in langs) or 100.0
    for idx, (lname, pct) in enumerate(langs):
        seg_w = (pct / total_pct) * bar_w
        if idx == len(langs) - 1:
            seg_w = max(2.0, bar_x + bar_w - cur_x)
        else:
            seg_w = max(5.0, seg_w)
        tone = lang_tones[min(idx, len(lang_tones) - 1)]
        bar_rects.append(
            f'<rect x="{cur_x:.1f}" y="220" width="{seg_w:.1f}" height="9" fill="{tone}" />'
        )
        cur_x += seg_w

    # Compact legend guaranteed to fit well inside x=842
    legend_items: list[str] = []
    leg_x = 436.0
    for idx, (lname, pct) in enumerate(langs):
        tone = lang_tones[min(idx, len(lang_tones) - 1)]
        label = f"{lname} {pct:.1f}%"
        legend_items.append(
            f'<circle cx="{leg_x + 3.5:.1f}" cy="245" r="3.2" fill="{tone}" stroke="{border}" stroke-opacity="0.35" stroke-width="0.6" />'
            f'<text x="{leg_x + 11.5:.1f}" y="248.5" fill="{muted}" font-family="\'JetBrains Mono\', Consolas, monospace" font-size="10.2">{escape(label)}</text>'
        )
        leg_x += max(74.0, len(label) * 6.2 + 20.0)

    swatch_rects = "\n".join(
        f'  <rect x="{316 + i * 32}" y="280" width="24" height="11" rx="3" fill="{c}" stroke="{border}" stroke-opacity="0.3" stroke-width="0.8" />'
        for i, c in enumerate(swatches)
    )

    mb_str = f"{telemetry['total_mb']:.1f} MB"
    repo_str = f"{telemetry['repo_count']} public repos"
    act_parts = []
    if telemetry["contributions"] > 0:
        act_parts.append(f"{telemetry['contributions']} contributions")
    if telemetry["commits"] > 0:
        act_parts.append(f"{telemetry['commits']} commits")
    if telemetry["prs"] > 0:
        act_parts.append(f"{telemetry['prs']} PRs")
    act_parts.append(f"★ {telemetry['stars']}")
    activity_str = "  ·  ".join(act_parts)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="324" viewBox="0 0 880 324" role="img" aria-label="{escape(DISPLAY_NAME)} sketchbook telemetry card">
  <defs>
    <pattern id="tdots" x="0" y="0" width="20" height="20" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="0.85" fill="{dot_color}" fill-opacity="{dot_op}" />
    </pattern>
    <clipPath id="win-clip">
      <rect x="2" y="2" width="872" height="316" rx="14" />
    </clipPath>
    <clipPath id="lang-clip">
      <rect x="436" y="220" width="406" height="9" rx="4.5" />
    </clipPath>
    <style>
      @keyframes bobBear {{
        0%, 100% {{ transform: translateY(0px); }}
        50% {{ transform: translateY(2px); }}
      }}
      @keyframes bobBubble {{
        0%, 100% {{ transform: translateY(0px); }}
        50% {{ transform: translateY(-2.5px); }}
      }}
      .bear-mascot {{ animation: bobBear 3.6s ease-in-out infinite; }}
      .thought {{ animation: bobBubble 3.2s ease-in-out infinite; }}
    </style>
  </defs>

  <!-- Tactile Offset Shadow -->
  <rect x="6" y="6" width="872" height="316" rx="14" fill="{shadow}" />
  <g clip-path="url(#win-clip)">
    <rect x="2" y="2" width="872" height="316" fill="{bg}" />
    <rect x="2" y="2" width="872" height="316" fill="url(#tdots)" />
    <rect x="2" y="2" width="872" height="38" fill="{chrome_bg}" />
    <line x1="2" y1="40" x2="874" y2="40" stroke="{divider}" stroke-width="1.2" />
  </g>
  <rect x="2" y="2" width="872" height="316" rx="14" fill="none" stroke="{border}" stroke-opacity="{border_op}" stroke-width="1.6" />

  <!-- Minimalist Monochrome Window Controls -->
  <circle cx="24" cy="21" r="4.8" fill="none" stroke="{muted}" stroke-width="1.3" />
  <circle cx="40" cy="21" r="4.8" fill="none" stroke="{muted}" stroke-width="1.3" />
  <circle cx="56" cy="21" r="4.8" fill="{fg}" />
  <text x="440" y="25" text-anchor="middle" fill="{muted}" font-family="'JetBrains Mono', 'SFMono-Regular', Consolas, monospace" font-size="11.5">{escape(DISPLAY_NAME.lower())}@{escape(USERNAME)} — neofetch --sketchbook</text>

  <!-- Left Panel: Hand-Drawn Melting Blob Bear Mascot + Thought Doodle -->
  <g class="thought">
    <rect x="80" y="68" width="136" height="28" rx="14" fill="{bubble_fill}" stroke="{bubble_stroke}" stroke-width="1.2" />
    <text x="148" y="86" text-anchor="middle" fill="{fg_soft}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">zZz... qa passed</text>
    <circle cx="132" cy="105" r="3" fill="{bubble_fill}" stroke="{bubble_stroke}" stroke-width="1.1" />
    <circle cx="126" cy="114" r="2" fill="{bubble_fill}" stroke="{bubble_stroke}" stroke-width="1.1" />
  </g>

  <!-- Melting Bear Sticker baked in native absolute coordinates (centered at x=148, y=178, scale=1.42) -->
  <g class="bear-mascot">
    <path d="M 74.2 197.9 C 71.3 185.1 82.7 172.3 95.5 168.1 C 89.8 155.3 105.4 143.9 119.6 153.9 C 133.8 146.8 152.3 145.3 163.6 148.2 C 169.3 134.0 187.8 136.8 189.2 153.9 C 206.2 159.5 226.1 170.9 236.0 187.9 C 241.7 196.5 234.6 203.6 221.8 203.6 C 190.6 205.0 99.7 206.4 79.8 203.6 C 75.6 202.1 74.2 200.7 74.2 197.9 Z" fill="#ffffff" stroke="#18181b" stroke-width="4.0" stroke-linecap="round" stroke-linejoin="round" />
    <circle cx="129.5" cy="175.2" r="3.1" fill="#18181b" />
    <circle cx="165.0" cy="170.9" r="3.1" fill="#18181b" />
    <ellipse cx="148.0" cy="183.7" rx="9.9" ry="4.8" transform="rotate(-8 148 183.7)" fill="#ffffff" stroke="#18181b" stroke-width="3.1" />
    <path d="M 118.2 175.2 Q 131.0 182.3 139.5 192.2" fill="none" stroke="#18181b" stroke-width="3.4" stroke-linecap="round" />
  </g>
  <!-- Subtle hand-drawn ground doodle line -->
  <path d="M 56 212 Q 148 208 240 213" fill="none" stroke="{divider}" stroke-width="1.4" stroke-linecap="round" stroke-dasharray="6 4" />

  <text x="148" y="256" text-anchor="middle" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700" letter-spacing="1.2">{escape(DISPLAY_NAME.upper())} // @{escape(USERNAME)}</text>
  <text x="148" y="276" text-anchor="middle" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">● chill mode · high signal</text>

  <!-- Vertical Sketch Divider -->
  <line x1="290" y1="58" x2="290" y2="298" stroke="{divider}" stroke-width="1.2" stroke-dasharray="4 4" />

  <!-- Right Panel: Live System Telemetry -->
  <text x="316" y="74" font-family="'JetBrains Mono', 'SFMono-Regular', Consolas, monospace" font-size="14" font-weight="700">
    <tspan fill="{fg}">{escape(DISPLAY_NAME.lower())}</tspan><tspan fill="{muted}">@</tspan><tspan fill="{fg}">github</tspan>
  </text>
  <text x="842" y="74" text-anchor="end" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="11">edition: ink-sketchbook</text>
  <line x1="316" y1="86" x2="842" y2="86" stroke="{divider}" stroke-width="1" />

  <text x="316" y="110" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700">Role</text>
  <text x="436" y="110" fill="{fg_soft}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">AI Agent &amp; Systems Engineer</text>

  <text x="316" y="133" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700">Focus</text>
  <text x="436" y="133" fill="{fg_soft}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">Multi-Agent Pipelines · Contracts · QA · MCP</text>

  <text x="316" y="156" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700">Flagship</text>
  <text x="436" y="156" fill="{fg_soft}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">Narrascape (v0.2.0-beta.1) · EchoRetro</text>

  <text x="316" y="179" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700">Codebase</text>
  <text x="436" y="179" fill="{fg_soft}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">{escape(mb_str)} open-source  ·  {escape(repo_str)}</text>

  <text x="316" y="202" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700">Activity</text>
  <text x="436" y="202" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">{escape(activity_str)}</text>

  <text x="316" y="229" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700">Languages</text>
  <rect x="436" y="220" width="406" height="9" rx="4.5" fill="{bar_bg}" />
  <g clip-path="url(#lang-clip)">
    {"".join(bar_rects)}
  </g>
  {"".join(legend_items)}

  <line x1="316" y1="266" x2="842" y2="266" stroke="{divider}" stroke-width="1" />
{swatch_rects}
  <text x="842" y="290" text-anchor="end" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">synced daily via Actions</text>
</svg>
"""


def _render_pills(tags: list[str], dark: bool) -> str:
    pill_bg = "#1c1e22" if dark else "#f4f4f5"
    pill_border = "#52525b" if dark else "#18181b"
    pill_fg = "#e4e4e7" if dark else "#18181b"
    parts: list[str] = []
    x = 22
    for tag in tags:
        w = max(46, len(tag) * 7 + 18)
        parts.append(
            f'<rect x="{x}" y="148" width="{w}" height="22" rx="6" fill="{pill_bg}" stroke="{pill_border}" stroke-opacity="0.7" stroke-width="1" />'
            f'<text x="{x + w / 2:.1f}" y="162.5" text-anchor="middle" fill="{pill_fg}" font-family="\'JetBrains Mono\', Consolas, monospace" font-size="10.5">{escape(tag)}</text>'
        )
        x += w + 8
    return "\n  ".join(parts)


def render_bento_card_svg(
    *,
    index_num: str,
    title: str,
    subtitle: str,
    badge: str,
    body_lines: list[str],
    tags: list[str],
    icon_svg: str,
    dark: bool,
    numbered_rows: list[tuple[str, str]] | None = None,
) -> str:
    shadow = "#27272a" if dark else "#18181b"
    bg = "#121316" if dark else "#ffffff"
    border = "#d4d4d8" if dark else "#18181b"
    border_op = "0.68" if dark else "1"
    fg = "#fafafa" if dark else "#18181b"
    body_c = "#a1a1aa" if dark else "#52525b"
    muted = "#a1a1aa" if dark else "#71717a"
    icon_bg = "#1c1e22" if dark else "#f4f4f5"
    badge_bg = "#fafafa" if dark else "#18181b"
    badge_fg = "#121316" if dark else "#ffffff"
    dot_c = "#e4e4e7" if dark else "#18181b"
    dot_op = "0.09" if dark else "0.08"
    divider = "#27272a" if dark else "#e4e4e7"

    badge_w = max(62, len(badge) * 7 + 20)
    badge_x = 404 - badge_w

    if numbered_rows:
        body_svg = "\n  ".join(
            f'<text x="24" y="{88 + idx * 22}" font-family="\'JetBrains Mono\', Consolas, monospace" font-size="11.5">'
            f'<tspan fill="{fg}" font-weight="700">{escape(num)}</tspan>'
            f'<tspan fill="{body_c}" dx="10" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" font-size="12">{escape(txt)}</tspan>'
            f"</text>"
            for idx, (num, txt) in enumerate(numbered_rows)
        )
    else:
        body_svg = "\n  ".join(
            f'<text x="22" y="{90 + idx * 20}" fill="{body_c}" font-family="-apple-system, BlinkMacSystemFont, \'Segoe UI\', Helvetica, Arial, sans-serif" font-size="12.5">{escape(line)}</text>'
            for idx, line in enumerate(body_lines)
        )

    pills_svg = _render_pills(tags, dark)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="430" height="196" viewBox="0 0 430 196" role="img" aria-label="{escape(title)}">
  <defs>
    <pattern id="cdots" x="0" y="0" width="18" height="18" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="0.8" fill="{dot_c}" fill-opacity="{dot_op}" />
    </pattern>
    <clipPath id="cclip">
      <rect x="2" y="2" width="422" height="188" rx="14" />
    </clipPath>
  </defs>

  <!-- Tactile Sketchbook Offset Shadow -->
  <rect x="6" y="6" width="422" height="188" rx="14" fill="{shadow}" />
  <g clip-path="url(#cclip)">
    <rect x="2" y="2" width="422" height="188" fill="{bg}" />
    <rect x="2" y="2" width="422" height="188" fill="url(#cdots)" />
  </g>
  <rect x="2" y="2" width="422" height="188" rx="14" fill="none" stroke="{border}" stroke-opacity="{border_op}" stroke-width="1.6" />

  <!-- Line-Art Icon Tile -->
  <rect x="22" y="22" width="36" height="36" rx="9" fill="{icon_bg}" stroke="{border}" stroke-opacity="{border_op}" stroke-width="1.3" />
  {icon_svg}

  <!-- Title & Subtitle -->
  <text x="68" y="38" fill="{fg}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif" font-size="16" font-weight="700">{escape(title)}</text>
  <text x="68" y="54" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">{escape(index_num)} · {escape(subtitle)}</text>

  <!-- Crisp High-Contrast Ink Badge -->
  <rect x="{badge_x}" y="24" width="{badge_w}" height="22" rx="11" fill="{badge_bg}" />
  <text x="{badge_x + badge_w / 2:.1f}" y="38.5" text-anchor="middle" fill="{badge_fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5" font-weight="700">{escape(badge)}</text>

  <line x1="22" y1="68" x2="404" y2="68" stroke="{divider}" stroke-width="1" stroke-dasharray="3 3" />

  <!-- Body -->
  {body_svg}

  <!-- Footer Pills & Arrow -->
  {pills_svg}
  <text x="404" y="164" text-anchor="end" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="14" font-weight="700">↗</text>
</svg>
"""


def generate_all_svgs(repos: list[dict[str, Any]], telemetry: dict[str, Any]) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    repo_map = {r["name"].lower(): r for r in repos}

    for dark, suffix in ((True, "dark"), (False, "light")):
        svg = render_terminal_svg(telemetry, dark=dark)
        (ASSETS_DIR / f"terminal-ink-{suffix}.svg").write_text(svg, encoding="utf-8", newline="\n")

    narra = repo_map.get("narrascape", {})
    narra_stars = narra.get("stargazers_count", 0)
    narra_forks = narra.get("forks_count", 0)
    narra_badge = f"★ {narra_stars} · ⑂ {narra_forks}" if narra_stars else "v0.2.0-beta.1"

    echo = repo_map.get("echoretro", {})
    echo_stars = echo.get("stargazers_count", 0)
    echo_badge = f"★ {echo_stars} · MCP" if echo_stars else "MCP · HITL"

    rle = repo_map.get("makefun-rle-decoder", {})
    rle_stars = rle.get("stargazers_count", 0)
    rle_badge = f"★ {rle_stars} · Py3.13" if rle_stars else "Bounty · Py3.13"

    cards = [
        (
            "card-narrascape",
            dict(
                index_num="01",
                title="Narrascape",
                subtitle="ai-film-pipeline · v0.2.0-beta.1",
                badge=narra_badge,
                body_lines=[
                    "Staged AI film-production pipeline with AI Director,",
                    "executable continuity contracts, film-timeline assembly,",
                    "visual semantic QA, and automated rework loops.",
                ],
                tags=["Python", "TypeScript", "Docker", "FFmpeg"],
                icon_svg=(
                    '<g stroke="__INK__" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round">'
                    '<rect x="30" y="31" width="20" height="18" rx="3" />'
                    '<line x1="30" y1="36" x2="50" y2="36" />'
                    '<polygon points="38,40 44,43 38,46" fill="__INK__" stroke="none" />'
                    "</g>"
                ),
            ),
        ),
        (
            "card-echoretro",
            dict(
                index_num="02",
                title="EchoRetro",
                subtitle="plannotator · dual-track retro",
                badge=echo_badge,
                body_lines=[
                    "AI-assisted event retrospective workbench separating",
                    "single-event Plan Patches from evidence-backed KB",
                    "Rules — human-reviewed & served via read-only MCP.",
                ],
                tags=["Python", "JavaScript", "SQLite", "MCP"],
                icon_svg=(
                    '<g stroke="__INK__" stroke-width="1.7" fill="none" stroke-linecap="round">'
                    '<circle cx="34" cy="35" r="2.5" fill="__INK__" />'
                    '<circle cx="46" cy="35" r="2.5" />'
                    '<circle cx="46" cy="45" r="2.5" fill="__INK__" />'
                    '<path d="M 36.5 35 L 43.5 35 M 34 37.5 L 34 42 Q 34 45 37 45 L 43.5 45" />'
                    "</g>"
                ),
            ),
        ),
        (
            "card-rle",
            dict(
                index_num="03",
                title="makefun-rle-decoder",
                subtitle="autonomous agent bounty",
                badge=rle_badge,
                body_lines=[
                    "High-throughput Python 3.13 run-length decoder",
                    "engineered and benchmarked through an autonomous",
                    "AI agent workflow for the make.fun coding bounty.",
                ],
                tags=["Python 3.13", "AI Agents", "Performance"],
                icon_svg=(
                    '<polygon points="41,29 33,41 39,41 38,51 47,38 41,38" '
                    'fill="__INK__" stroke="__INK__" stroke-width="1" stroke-linejoin="round" />'
                ),
            ),
        ),
        (
            "card-principles",
            dict(
                index_num="04",
                title="How I Engineer",
                subtitle="systems notes · 3 laws",
                badge="Notes",
                body_lines=[],
                numbered_rows=[
                    ("01", "Inspectable contracts over opaque prompt chains"),
                    ("02", "Closed-loop QA with automated bounded rework"),
                    ("03", "Human-gated knowledge & strictly scoped MCP"),
                ],
                tags=["mypy strict", "Pydantic v2", "pytest", "CI"],
                icon_svg=(
                    '<g stroke="__INK__" stroke-width="1.7" fill="none" stroke-linecap="round" stroke-linejoin="round">'
                    '<polygon points="40,30 49,40 40,50 31,40" />'
                    '<circle cx="40" cy="40" r="2.5" fill="__INK__" />'
                    "</g>"
                ),
            ),
        ),
    ]

    for stem, cfg in cards:
        for dark, suffix in ((True, "dark"), (False, "light")):
            ink = "#fafafa" if dark else "#18181b"
            card_cfg = dict(cfg)
            card_cfg["icon_svg"] = card_cfg["icon_svg"].replace("__INK__", ink)
            svg = render_bento_card_svg(dark=dark, **card_cfg)
            (ASSETS_DIR / f"{stem}-{suffix}.svg").write_text(svg, encoding="utf-8", newline="\n")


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

        releases = gh_get(f"/repos/{USERNAME}/{name}/releases?per_page=3")
        for rel in releases:
            if rel.get("draft"):
                continue
            ts = rel.get("published_at") or rel.get("created_at") or ""
            tag = rel.get("tag_name") or rel.get("name") or "release"
            url = rel.get("html_url") or repo["html_url"]
            line = f"- **Release** [{name} `{tag}`]({url}) · <sub>{format_date(ts)}</sub>"
            items.append((ts, line))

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
    telemetry = fetch_telemetry(repos)
    generate_all_svgs(repos, telemetry)

    repos_md = build_recent_repos_md(repos)
    activity_md = build_recent_activity_md(repos)

    original = README_PATH.read_text(encoding="utf-8")
    updated = replace_section(original, "recent_repos", repos_md)
    updated = replace_section(updated, "recent_activity", activity_md)

    if updated != original:
        README_PATH.write_text(updated, encoding="utf-8", newline="\n")
        print("README.md and SVG assets updated.")
    else:
        print("SVG assets refreshed; README.md already up to date.")


if __name__ == "__main__":
    main()
