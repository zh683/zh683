"""Dynamic GitHub Profile 2.0 Generator for Zeno (@zh683).

Uses only the Python standard library and GitHub REST + GraphQL APIs to:
1. Render dark/light `neofetch` terminal telemetry SVGs (`assets/terminal-*.svg`)
2. Render 2x2 dark/light Bento project showcase SVGs (`assets/card-*.svg`)
3. Sync the live shipping log markers inside `README.md`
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
    lang_colors: dict[str, str] = {}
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
                if edge["node"].get("color"):
                    lang_colors[lname] = edge["node"]["color"]
    else:
        for r in repos:
            langs = gh_get(f"/repos/{USERNAME}/{r['name']}/languages")
            if isinstance(langs, dict):
                for lname, sz in langs.items():
                    lang_bytes[lname] = lang_bytes.get(lname, 0) + int(sz)

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
    top_langs: list[tuple[str, float, str]] = []
    default_colors = {
        "Python": "#3572A5",
        "JavaScript": "#f1e05a",
        "TypeScript": "#3178c6",
        "CSS": "#663399",
        "HTML": "#e34c26",
        "Dockerfile": "#384d54",
    }
    used_pct = 0.0
    for lname, sz in sorted_langs[:3]:
        pct = round((sz / total_bytes) * 100.0, 1)
        used_pct += pct
        color = lang_colors.get(lname) or default_colors.get(lname, "#8b949e")
        top_langs.append((lname, pct, color))
    if len(sorted_langs) > 3:
        rem = round(max(0.1, 100.0 - used_pct), 1)
        top_langs.append(("Other", rem, "#a371f7"))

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
        bg = "#0d1117"
        chrome_bg = "#161b22"
        border = "#30363d"
        divider = "#21262d"
        fg = "#e6edf3"
        muted = "#8b949e"
        key_c = "#ffa657"
        cyan = "#58a6ff"
        green = "#3fb950"
        purple = "#a371f7"
        cat_fill = "#161b22"
        cat_stroke = "#3b434d"
        visor_fill = "#38bdf8"
        bar_bg = "#21262d"
        swatches = ["#58a6ff", "#3fb950", "#a371f7", "#f0883e", "#79c0ff", "#56d364", "#d2a8ff", "#ffa657"]
    else:
        bg = "#ffffff"
        chrome_bg = "#f6f8fa"
        border = "#d0d7de"
        divider = "#eaeef2"
        fg = "#1f2328"
        muted = "#57606a"
        key_c = "#bc4c00"
        cyan = "#0969da"
        green = "#1a7f37"
        purple = "#8250df"
        cat_fill = "#1f2328"
        cat_stroke = "#32383f"
        visor_fill = "#0ea5e9"
        bar_bg = "#eaeef2"
        swatches = ["#0969da", "#1a7f37", "#8250df", "#bc4c00", "#218bff", "#2da44e", "#a475f9", "#fb8f44"]

    # Build proportional language bar segments (width = 406px)
    bar_x = 438.0
    bar_w = 406.0
    langs = telemetry["top_langs"] or [("Python", 100.0, "#3572A5")]
    bar_rects: list[str] = []
    cur_x = bar_x
    total_pct = sum(p for _, p, _ in langs) or 100.0
    for idx, (lname, pct, color) in enumerate(langs):
        seg_w = (pct / total_pct) * bar_w
        if idx == len(langs) - 1:
            seg_w = max(2.0, bar_x + bar_w - cur_x)
        else:
            seg_w = max(4.0, seg_w)
        # Brighter Python blue on dark mode for crisp legibility
        draw_color = "#58a6ff" if (dark and lname == "Python") else color
        bar_rects.append(
            f'<rect x="{cur_x:.1f}" y="220" width="{seg_w:.1f}" height="9" fill="{draw_color}" />'
        )
        cur_x += seg_w

    legend_items: list[str] = []
    leg_x = 438.0
    for lname, pct, color in langs:
        draw_color = "#58a6ff" if (dark and lname == "Python") else color
        label = f"{lname} {pct:.1f}%"
        legend_items.append(
            f'<circle cx="{leg_x + 3.5:.1f}" cy="245" r="3.2" fill="{draw_color}" />'
            f'<text x="{leg_x + 11.5:.1f}" y="248.5" fill="{muted}" font-family="\'JetBrains Mono\', Consolas, monospace" font-size="10.2">{escape(label)}</text>'
        )
        leg_x += max(76.0, len(label) * 6.2 + 20.0)

    swatch_rects = "\n".join(
        f'  <rect x="{316 + i * 32}" y="280" width="24" height="11" rx="3" fill="{c}" />'
        for i, c in enumerate(swatches)
    )

    mb_str = f"{telemetry['total_mb']:.1f} MB"
    repo_str = f"{telemetry['repo_count']} public projects"
    act_parts = []
    if telemetry["contributions"] > 0:
        act_parts.append(f"{telemetry['contributions']} contributions")
    if telemetry["commits"] > 0:
        act_parts.append(f"{telemetry['commits']} commits")
    if telemetry["prs"] > 0:
        act_parts.append(f"{telemetry['prs']} PRs")
    act_parts.append(f"★ {telemetry['stars']}")
    activity_str = "  ·  ".join(act_parts)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="320" viewBox="0 0 880 320" role="img" aria-label="{escape(DISPLAY_NAME)} terminal telemetry card">
  <defs>
    <radialGradient id="cat-aura" cx="50%" cy="46%" r="52%">
      <stop offset="0%" stop-color="{cyan}" stop-opacity="0.22" />
      <stop offset="65%" stop-color="{cyan}" stop-opacity="0.05" />
      <stop offset="100%" stop-color="{cyan}" stop-opacity="0" />
    </radialGradient>
    <linearGradient id="visor-grad" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{visor_fill}" stop-opacity="0.88" />
      <stop offset="100%" stop-color="{cyan}" stop-opacity="0.52" />
    </linearGradient>
    <clipPath id="win-clip">
      <rect x="1" y="1" width="878" height="318" rx="14" />
    </clipPath>
    <clipPath id="lang-clip">
      <rect x="438" y="220" width="406" height="9" rx="4.5" />
    </clipPath>
    <style>
      @keyframes ledPulse {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.35; }}
      }}
      @keyframes visorGlow {{
        0%, 100% {{ opacity: 0.85; }}
        50% {{ opacity: 1; }}
      }}
      .led {{ animation: ledPulse 2s ease-in-out infinite; }}
      .visor {{ animation: visorGlow 3.2s ease-in-out infinite; }}
    </style>
  </defs>

  <g clip-path="url(#win-clip)">
    <rect x="1" y="1" width="878" height="318" fill="{bg}" />
    <!-- Terminal Chrome Bar -->
    <rect x="1" y="1" width="878" height="38" fill="{chrome_bg}" />
    <line x1="1" y1="39" x2="879" y2="39" stroke="{divider}" stroke-width="1" />
  </g>
  <rect x="1" y="1" width="878" height="318" rx="14" fill="none" stroke="{border}" stroke-width="1" />

  <!-- macOS Traffic Lights -->
  <circle cx="24" cy="20" r="5.5" fill="#ff5f56" />
  <circle cx="42" cy="20" r="5.5" fill="#ffbd2e" />
  <circle cx="60" cy="20" r="5.5" fill="#27c93f" />
  <text x="440" y="24" text-anchor="middle" fill="{muted}" font-family="'JetBrains Mono', 'SFMono-Regular', Consolas, monospace" font-size="11.5">{escape(DISPLAY_NAME.lower())}@{escape(USERNAME)} — neofetch --ai-systems</text>

  <!-- Left Panel: Cyber-Cat Emblem echoing the obsidian cyber-cat avatar -->
  <circle cx="148" cy="156" r="88" fill="url(#cat-aura)" />
  <circle cx="148" cy="156" r="72" fill="none" stroke="{cyan}" stroke-opacity="0.16" stroke-width="1" stroke-dasharray="3 4" />

  <!-- Cyber-Cat Vector Silhouette -->
  <g transform="translate(148, 152)">
    <!-- Shoulders / Body -->
    <path d="M -34 62 C -34 40 -22 30 0 30 C 22 30 34 40 34 62 Z" fill="{cat_fill}" stroke="{cat_stroke}" stroke-width="1.5" />
    <!-- Collar + Emerald LED -->
    <rect x="-24" y="25" width="48" height="9" rx="4.5" fill="{chrome_bg}" stroke="{cat_stroke}" stroke-width="1.2" />
    <circle cx="10" cy="29.5" r="5" fill="{green}" fill-opacity="0.28" class="led" />
    <circle cx="10" cy="29.5" r="2.3" fill="{green}" class="led" />
    <!-- Head & Pointed Ears -->
    <path d="M -36 -18 L -42 -58 L -14 -36 C -5 -39 5 -39 14 -36 L 42 -58 L 36 -18 C 43 -8 43 8 34 18 C 24 27 -24 27 -34 18 C -43 8 -43 -8 -36 -18 Z" fill="{cat_fill}" stroke="{cat_stroke}" stroke-width="1.6" />
    <!-- Inner Ears -->
    <polygon points="-33,-24 -36,-47 -19,-33" fill="{cyan}" fill-opacity="0.16" />
    <polygon points="33,-24 36,-47 19,-33" fill="{cyan}" fill-opacity="0.16" />
    <!-- Translucent Cyan Smart Visor -->
    <path d="M -42 -11 L 42 -11 L 39 2 C 35 11 16 11 6 5 L 0 2 L -6 5 C -16 11 -35 11 -39 2 Z" fill="url(#visor-grad)" stroke="#7dd3fc" stroke-width="1.2" class="visor" />
    <!-- Code-line Visor Reflections -->
    <line x1="-29" y1="-4" x2="-15" y2="-4" stroke="#ffffff" stroke-opacity="0.82" stroke-width="1.8" stroke-linecap="round" />
    <line x1="-29" y1="1" x2="-21" y2="1" stroke="#ffffff" stroke-opacity="0.55" stroke-width="1.5" stroke-linecap="round" />
    <line x1="17" y1="-4" x2="29" y2="-4" stroke="#ffffff" stroke-opacity="0.78" stroke-width="1.8" stroke-linecap="round" />
    <!-- Minimalist Mouth Accent -->
    <path d="M -5 14 Q 0 18 5 14" fill="none" stroke="{muted}" stroke-width="1.3" stroke-linecap="round" />
  </g>

  <text x="148" y="258" text-anchor="middle" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="700" letter-spacing="1.2">{escape(DISPLAY_NAME.upper())} // @{escape(USERNAME)}</text>
  <text x="148" y="278" text-anchor="middle" fill="{green}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">● online · shipping agents</text>

  <!-- Vertical Divider -->
  <line x1="290" y1="58" x2="290" y2="298" stroke="{divider}" stroke-width="1" />

  <!-- Right Panel: Live System Telemetry -->
  <text x="316" y="74" font-family="'JetBrains Mono', 'SFMono-Regular', Consolas, monospace" font-size="14" font-weight="700">
    <tspan fill="{cyan}">{escape(DISPLAY_NAME.lower())}</tspan><tspan fill="{muted}">@</tspan><tspan fill="{green}">github</tspan>
  </text>
  <text x="844" y="74" text-anchor="end" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="11">kernel: agentic-systems</text>
  <line x1="316" y1="86" x2="844" y2="86" stroke="{divider}" stroke-width="1" />

  <!-- Key / Value Table -->
  <text x="316" y="110" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">Role</text>
  <text x="438" y="110" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">AI Agent &amp; Systems Engineer</text>

  <text x="316" y="133" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">Focus</text>
  <text x="438" y="133" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">Multi-Agent Pipelines · Contracts · QA Loops · MCP</text>

  <text x="316" y="156" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">Flagship</text>
  <text x="438" y="156" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">Narrascape (v0.2.0-beta.1) · EchoRetro</text>

  <text x="316" y="179" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">Codebase</text>
  <text x="438" y="179" fill="{fg}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">{escape(mb_str)} open-source  ·  {escape(repo_str)}</text>

  <text x="316" y="202" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">Activity</text>
  <text x="438" y="202" fill="{cyan}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12">{escape(activity_str)}</text>

  <text x="316" y="229" fill="{key_c}" font-family="'JetBrains Mono', Consolas, monospace" font-size="12" font-weight="600">Languages</text>
  <rect x="438" y="220" width="406" height="9" rx="4.5" fill="{bar_bg}" />
  <g clip-path="url(#lang-clip)">
    {"".join(bar_rects)}
  </g>
  {"".join(legend_items)}

  <line x1="316" y1="266" x2="844" y2="266" stroke="{divider}" stroke-width="1" />
{swatch_rects}
  <text x="844" y="290" text-anchor="end" fill="{purple}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">synced daily via Actions</text>
</svg>
"""


def _render_pills(tags: list[str], dark: bool) -> str:
    pill_bg = "#161b22" if dark else "#f3f6fa"
    pill_border = "#30363d" if dark else "#d0d7de"
    pill_fg = "#c9d1d9" if dark else "#24292f"
    parts: list[str] = []
    x = 22
    for tag in tags:
        w = max(46, len(tag) * 7 + 18)
        parts.append(
            f'<rect x="{x}" y="148" width="{w}" height="22" rx="6" fill="{pill_bg}" stroke="{pill_border}" stroke-width="1" />'
            f'<text x="{x + w / 2:.1f}" y="163" text-anchor="middle" fill="{pill_fg}" font-family="\'JetBrains Mono\', Consolas, monospace" font-size="10.5">{escape(tag)}</text>'
        )
        x += w + 8
    return "\n  ".join(parts)


def render_bento_card_svg(
    *,
    title: str,
    subtitle: str,
    badge: str,
    body_lines: list[str],
    tags: list[str],
    accent_from: str,
    accent_to: str,
    icon_svg: str,
    dark: bool,
    numbered_rows: list[tuple[str, str]] | None = None,
) -> str:
    bg = "#0d1117" if dark else "#ffffff"
    bg2 = "#111722" if dark else "#f8fafc"
    border = "#30363d" if dark else "#d0d7de"
    fg = "#f0f6fc" if dark else "#1f2328"
    body_c = "#9da7b3" if dark else "#4b5563"
    muted = "#8b949e" if dark else "#57606a"
    badge_bg = "#161b22" if dark else "#f3f6fa"
    badge_w = max(62, len(badge) * 7 + 20)
    badge_x = 408 - badge_w

    if numbered_rows:
        body_svg = "\n  ".join(
            f'<text x="24" y="{88 + idx * 22}" font-family="\'JetBrains Mono\', Consolas, monospace" font-size="11.5">'
            f'<tspan fill="{accent_from}" font-weight="700">{escape(num)}</tspan>'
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
    glow_opacity = "0.14" if dark else "0.09"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="430" height="192" viewBox="0 0 430 192" role="img" aria-label="{escape(title)}">
  <defs>
    <linearGradient id="cbg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{bg}" />
      <stop offset="100%" stop-color="{bg2}" />
    </linearGradient>
    <linearGradient id="bar" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="{accent_from}" />
      <stop offset="100%" stop-color="{accent_to}" />
    </linearGradient>
    <radialGradient id="cglow" cx="12%" cy="14%" r="58%">
      <stop offset="0%" stop-color="{accent_from}" stop-opacity="{glow_opacity}" />
      <stop offset="100%" stop-color="{accent_from}" stop-opacity="0" />
    </radialGradient>
    <clipPath id="cclip">
      <rect x="1" y="1" width="428" height="190" rx="14" />
    </clipPath>
  </defs>

  <g clip-path="url(#cclip)">
    <rect x="1" y="1" width="428" height="190" fill="url(#cbg)" />
    <rect x="1" y="1" width="428" height="190" fill="url(#cglow)" />
    <rect x="1" y="1" width="428" height="3" fill="url(#bar)" />
  </g>
  <rect x="1" y="1" width="428" height="190" rx="14" fill="none" stroke="{border}" stroke-width="1" />

  <!-- Icon Tile -->
  <rect x="22" y="22" width="36" height="36" rx="9" fill="{accent_from}" fill-opacity="0.14" stroke="{accent_from}" stroke-opacity="0.45" stroke-width="1" />
  {icon_svg}

  <!-- Title & Subtitle -->
  <text x="68" y="38" fill="{fg}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif" font-size="16" font-weight="700">{escape(title)}</text>
  <text x="68" y="54" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5">{escape(subtitle)}</text>

  <!-- Top-Right Badge -->
  <rect x="{badge_x}" y="24" width="{badge_w}" height="22" rx="11" fill="{badge_bg}" stroke="{accent_from}" stroke-opacity="0.5" stroke-width="1" />
  <text x="{badge_x + badge_w / 2:.1f}" y="38.5" text-anchor="middle" fill="{accent_from}" font-family="'JetBrains Mono', Consolas, monospace" font-size="10.5" font-weight="600">{escape(badge)}</text>

  <!-- Body -->
  {body_svg}

  <!-- Footer Pills & Arrow -->
  {pills_svg}
  <text x="406" y="164" text-anchor="end" fill="{muted}" font-family="'JetBrains Mono', Consolas, monospace" font-size="14">↗</text>
</svg>
"""


def generate_all_svgs(repos: list[dict[str, Any]], telemetry: dict[str, Any]) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    repo_map = {r["name"].lower(): r for r in repos}

    # 1. Terminal neofetch cards
    for dark, suffix in ((True, "dark"), (False, "light")):
        svg = render_terminal_svg(telemetry, dark=dark)
        (ASSETS_DIR / f"terminal-{suffix}.svg").write_text(svg, encoding="utf-8", newline="\n")

    # 2. Bento cards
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
                title="Narrascape",
                subtitle="ai-film-pipeline · v0.2.0-beta.1",
                badge=narra_badge,
                body_lines=[
                    "Staged AI film-production pipeline with AI Director,",
                    "executable continuity contracts, film-timeline assembly,",
                    "visual semantic QA, and automated rework loops.",
                ],
                tags=["Python", "TypeScript", "Docker", "FFmpeg"],
                accent_from="#58a6ff",
                accent_to="#818cf8",
                icon_svg=(
                    '<g stroke="#58a6ff" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round">'
                    '<rect x="30" y="31" width="20" height="18" rx="3" />'
                    '<line x1="30" y1="36" x2="50" y2="36" />'
                    '<polygon points="38,40 44,43 38,46" fill="#58a6ff" stroke="none" />'
                    "</g>"
                ),
            ),
        ),
        (
            "card-echoretro",
            dict(
                title="EchoRetro",
                subtitle="plannotator · dual-track retrospective",
                badge=echo_badge,
                body_lines=[
                    "AI-assisted event retrospective workbench separating",
                    "single-event Plan Patches from evidence-backed KB",
                    "Rules — human-reviewed & served via read-only MCP.",
                ],
                tags=["Python", "JavaScript", "SQLite", "MCP"],
                accent_from="#3fb950",
                accent_to="#2dd4bf",
                icon_svg=(
                    '<g stroke="#3fb950" stroke-width="1.6" fill="none" stroke-linecap="round">'
                    '<circle cx="34" cy="35" r="2.5" fill="#3fb950" />'
                    '<circle cx="46" cy="35" r="2.5" />'
                    '<circle cx="46" cy="45" r="2.5" fill="#3fb950" />'
                    '<path d="M 36.5 35 L 43.5 35 M 34 37.5 L 34 42 Q 34 45 37 45 L 43.5 45" />'
                    "</g>"
                ),
            ),
        ),
        (
            "card-rle",
            dict(
                title="makefun-rle-decoder",
                subtitle="autonomous agent bounty · speed",
                badge=rle_badge,
                body_lines=[
                    "High-throughput Python 3.13 run-length decoder",
                    "engineered and benchmarked through an autonomous",
                    "AI agent workflow for the make.fun coding bounty.",
                ],
                tags=["Python 3.13", "AI Agents", "Performance"],
                accent_from="#f0883e",
                accent_to="#e3b341",
                icon_svg=(
                    '<polygon points="41,29 33,41 39,41 38,51 47,38 41,38" '
                    'fill="#f0883e" stroke="#f0883e" stroke-width="1" stroke-linejoin="round" />'
                ),
            ),
        ),
        (
            "card-principles",
            dict(
                title="How I Engineer",
                subtitle="systems philosophy · 3 laws",
                badge="Principles",
                body_lines=[],
                numbered_rows=[
                    ("01", "Inspectable contracts over opaque prompt chains"),
                    ("02", "Closed-loop QA with automated bounded rework"),
                    ("03", "Human-gated knowledge & strictly scoped MCP"),
                ],
                tags=["mypy strict", "Pydantic v2", "pytest", "CI"],
                accent_from="#a371f7",
                accent_to="#58a6ff",
                icon_svg=(
                    '<g stroke="#a371f7" stroke-width="1.6" fill="none" stroke-linecap="round" stroke-linejoin="round">'
                    '<polygon points="40,30 49,40 40,50 31,40" />'
                    '<circle cx="40" cy="40" r="2.5" fill="#a371f7" />'
                    "</g>"
                ),
            ),
        ),
    ]

    for stem, cfg in cards:
        for dark, suffix in ((True, "dark"), (False, "light")):
            card_cfg = dict(cfg)
            if not dark:
                # Deepen accents slightly on light backgrounds for WCAG contrast
                palette_map = {
                    "#58a6ff": "#0969da",
                    "#3fb950": "#1a7f37",
                    "#f0883e": "#bc4c00",
                    "#a371f7": "#8250df",
                }
                orig = card_cfg["accent_from"]
                deep = palette_map.get(orig, orig)
                card_cfg["accent_from"] = deep
                card_cfg["icon_svg"] = card_cfg["icon_svg"].replace(orig, deep)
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
