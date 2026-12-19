"""
Zero-dependency SVG generator for github.com/tgollick.
Fetches live GitHub stats via GraphQL (when GITHUB_TOKEN is set) and renders
light/dark animated SVGs for the hero terminal, schematic project cards,
and 52-week contribution heatmap.
"""

from __future__ import annotations

import html
import json
import os
import sys
from typing import Any
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = "tgollick"
OUT_DIR = Path(__file__).resolve().parent.parent / "assets"

THEMES = {
    "dark": {
        "bg": "#1c1b1e",
        "surface": "#242226",
        "surface_alt": "#2b292e",
        "border": "#36333a",
        "border_subtle": "#2d2a31",
        "text": "#e6e2dc",
        "muted": "#9c968e",
        "dim": "#6b655f",
        "accent": "#6ba4ff",
        "amber": "#ebb666",
        "mint": "#6ee097",
        "coral": "#f27979",
        "purple": "#b596f5",
        "pill_bg": "#2c2930",
        "pill_text": "#cbc5bc",
        "heat": ["#26242a", "#3d3426", "#6b532c", "#a87e38", "#ebb666"],
    },
    "light": {
        "bg": "#faf9f7",
        "surface": "#ffffff",
        "surface_alt": "#f3f1ed",
        "border": "#dfdcd6",
        "border_subtle": "#eae7e1",
        "text": "#1f1d1b",
        "muted": "#5c5750",
        "dim": "#8f8980",
        "accent": "#1d63dc",
        "amber": "#b87414",
        "mint": "#1a7f4b",
        "coral": "#c93b3b",
        "purple": "#6e42c1",
        "pill_bg": "#f0ede8",
        "pill_text": "#3a3632",
        "heat": ["#eeebe5", "#f6dfb6", "#ebb966", "#d4912a", "#9c610e"],
    },
}

LANG_COLOR_KEYS = {
    "Python": "accent",
    "TypeScript": "purple",
    "JavaScript": "amber",
    "Go": "mint",
    "C": "coral",
}

PROJECTS = [
    {
        "slug": "paceon",
        "name": "paceon",
        "status": "ACTIVE",
        "status_color": "mint",
        "lines": [
            "Running analytics & training-plan platform",
            "comparing target vs. actual pacing, RPE,",
            "and 1Hz telemetry in a modular monolith.",
        ],
        "tags": ["Python", "FastAPI", "React", "PostgreSQL"],
        "diagram": "pace",
    },
    {
        "slug": "triage",
        "name": "multi-agency-triage",
        "status": "ACTIVE",
        "status_color": "mint",
        "lines": [
            "Containerized operational triage hub with",
            "PySpark pipelines, entity resolution, RLS,",
            "typed action APIs, and Next.js workbench.",
        ],
        "tags": ["PySpark", "FastAPI", "Next.js", "PostgreSQL"],
        "diagram": "pipeline",
    },
    {
        "slug": "copilot",
        "name": "career-copilot",
        "status": "SHIPPED",
        "status_color": "accent",
        "lines": [
            "Job-matching platform using custom TF-IDF,",
            "cosine similarity, and spaCy NLP to score",
            "CV alignment with AI cover letters.",
        ],
        "tags": ["Next.js", "FastAPI", "spaCy", "PostgreSQL"],
        "diagram": "vectors",
    },
    {
        "slug": "fsm",
        "name": "c-state-machine",
        "status": "SHIPPED",
        "status_color": "amber",
        "lines": [
            "Deterministic embedded state-machine engine",
            "in C with 2D dispatch table, ring-buffer",
            "event queue, and tick-based watchdog.",
        ],
        "tags": ["C", "GCC", "Linux"],
        "diagram": "fsm",
    },
]

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name }
          }
        }
      }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_github_stats(username: str) -> dict:
    token = os.environ.get("GH_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN")
    in_ci = os.environ.get("GITHUB_ACTIONS") == "true"

    if not token:
        if in_ci:
            raise SystemExit("Error: GH_STATS_TOKEN secret is missing.")
        print("No token set locally — using preview fallback stats.", file=sys.stderr)
        return fallback_stats()

    payload = json.dumps(
        {"query": GRAPHQL_QUERY, "variables": {"login": username}}
    ).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "tgollick-profile-builder",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        if in_ci:
            raise SystemExit(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc
        print(
            f"GitHub GraphQL HTTP {exc.code} — using fallback: {detail}",
            file=sys.stderr,
        )
        return fallback_stats()
    except (urllib.error.URLError, ValueError) as exc:
        if in_ci:
            raise SystemExit(f"GitHub GraphQL request failed: {exc}") from exc
        print(f"Request failed ({exc}) — using fallback.", file=sys.stderr)
        return fallback_stats()

    if body.get("errors"):
        msg = json.dumps(body["errors"], indent=2)
        if in_ci:
            raise SystemExit(f"GitHub GraphQL errors:\n{msg}")
        print(f"GitHub GraphQL errors — using fallback:\n{msg}", file=sys.stderr)
        return fallback_stats()

    user = (body.get("data") or {}).get("user")
    if not user:
        if in_ci:
            raise SystemExit(f"GitHub GraphQL returned no user data for '{username}'.")
        return fallback_stats()

    repos_data = user["repositories"]
    repo_count = repos_data["totalCount"]
    stars = sum(n["stargazerCount"] for n in repos_data["nodes"])

    lang_totals: dict[str, int] = {}
    for repo in repos_data["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in {"HTML", "CSS", "SCSS", "Makefile", "Shell", "Dockerfile"}:
                continue
            lang_totals[name] = lang_totals.get(name, 0) + edge["size"]

    total_bytes = sum(lang_totals.values()) or 1
    top_langs = sorted(lang_totals.items(), key=lambda kv: kv[1], reverse=True)[:4]
    langs = [(name, round((size / total_bytes) * 100, 1)) for name, size in top_langs]

    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"][-52:]
    streak = compute_streak(weeks)

    return {
        "commits_year": cal["totalContributions"],
        "repos": repo_count,
        "stars": stars,
        "streak": streak,
        "langs": langs or fallback_stats()["langs"],
        "weeks": weeks,
    }


def compute_streak(weeks: list[dict]) -> int:
    days = [d["contributionCount"] for w in weeks for d in w["contributionDays"]]
    if not days:
        return 0
    # Allow today to be 0 if yesterday had activity
    idx = len(days) - 1
    if days[idx] == 0 and idx > 0 and days[idx - 1] > 0:
        idx -= 1
    streak = 0
    while idx >= 0 and days[idx] > 0:
        streak += 1
        idx -= 1
    return streak


def fallback_stats() -> dict:
    """Deterministic local preview data when no GITHUB_TOKEN is provided."""
    weeks = []
    for w in range(52):
        days = []
        for d in range(7):
            val = ((w * 7 + d * 3) % 11) if (w + d) % 3 != 0 else 0
            days.append({"date": f"2026-W{w:02d}-{d}", "contributionCount": val})
        weeks.append({"contributionDays": days})
    return {
        "commits_year": 482,
        "repos": 18,
        "stars": 24,
        "streak": 12,
        "langs": [("Python", 42.0), ("TypeScript", 28.0), ("C", 16.0), ("Go", 14.0)],
        "weeks": weeks,
    }


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def render_hero(t: dict, stats: dict) -> str:
    # Language bar segments across 488px width
    bar_x = 324
    bar_w = 488
    total_pct = sum(pct for _, pct in stats["langs"]) or 100.0
    bar_rects = []
    legend_items = []
    cursor_x = float(bar_x)
    legend_x = bar_x
    fallback_palette = ["accent", "purple", "amber", "mint"]

    for i, (lang, pct) in enumerate(stats["langs"]):
        color_key = LANG_COLOR_KEYS.get(
            lang, fallback_palette[i % len(fallback_palette)]
        )
        color = t[color_key]
        seg_w = (pct / total_pct) * bar_w
        if i == len(stats["langs"]) - 1:
            seg_w = (bar_x + bar_w) - cursor_x
        bar_rects.append(
            f'<rect x="{cursor_x:.1f}" y="256" width="{max(seg_w, 2):.1f}" height="8" fill="{color}" />'
        )
        cursor_x += seg_w

        legend_items.append(
            f'<circle cx="{legend_x + 4}" cy="279" r="3.5" fill="{color}" />'
            f'<text x="{legend_x + 13}" y="283" class="mono muted" font-size="11">'
            f'{esc(lang)} <tspan fill="{t["dim"]}">{pct:.0f}%</tspan></text>'
        )
        legend_x += 122

    rows = [
        ("role", "Software Engineer"),
        ("focus", "Data Pipelines · Backends · Full-Stack"),
        ("stack", "Python · TypeScript · Go · C"),
        ("systems", "FastAPI · Next.js · PySpark · PostgreSQL"),
        ("degree", "BSc Computer Science (1st Class Hons)"),
        ("github", f"github.com/{USERNAME}"),
    ]

    row_svg = []
    for idx, (key, val) in enumerate(rows):
        y = 114 + idx * 21
        delay = 0.15 + idx * 0.08
        row_svg.append(
            f'<g class="fade" style="animation-delay:{delay:.2f}s">'
            f'<text x="324" y="{y}" class="mono" font-size="12" fill="{t["amber"]}">{esc(key)}</text>'
            f'<text x="406" y="{y}" class="mono" font-size="12" fill="{t["dim"]}">:</text>'
            f'<text x="420" y="{y}" class="mono" font-size="12" fill="{t["text"]}">{esc(val)}</text>'
            f"</g>"
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="840" height="310" viewBox="0 0 840 310" role="img" aria-label="Tom Gollick — Software Engineer">
  <defs>
    <clipPath id="langBarClip">
      <rect x="324" y="256" width="488" height="8" rx="4" />
    </clipPath>
    <linearGradient id="waveGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="{t["accent"]}" />
      <stop offset="55%" stop-color="{t["mint"]}" />
      <stop offset="100%" stop-color="{t["amber"]}" />
    </linearGradient>
    <linearGradient id="waveFill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.20" />
      <stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0.0" />
    </linearGradient>
  </defs>
  <style>
    .mono {{ font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
    .muted {{ fill: {t["muted"]}; }}
    .fade {{ opacity: 0; animation: fadeIn 0.45s ease forwards; }}
    .draw {{ stroke-dasharray: 420; stroke-dashoffset: 420; animation: drawLine 1.8s cubic-bezier(.22,1,.36,1) 0.2s forwards; }}
    .pulse {{ animation: pulseDot 2.4s ease-in-out infinite; }}
    .cursor {{ animation: blink 1.1s step-end infinite; }}
    @keyframes fadeIn {{ from {{ opacity: 0; transform: translateY(3px); }} to {{ opacity: 1; transform: translateY(0); }} }}
    @keyframes drawLine {{ to {{ stroke-dashoffset: 0; }} }}
    @keyframes pulseDot {{ 0%, 100% {{ opacity: 1; }} 50% {{ opacity: 0.35; }} }}
    @keyframes blink {{ 0%, 49% {{ opacity: 1; }} 50%, 100% {{ opacity: 0; }} }}
  </style>

  <!-- Terminal Frame -->
  <rect x="1" y="1" width="838" height="308" rx="14" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1.2" />
  <line x1="1" y1="39" x2="839" y2="39" stroke="{t["border_subtle"]}" stroke-width="1" />

  <!-- Window Controls -->
  <circle cx="22" cy="20" r="5" fill="{t["coral"]}" opacity="0.85" />
  <circle cx="39" cy="20" r="5" fill="{t["amber"]}" opacity="0.85" />
  <circle cx="56" cy="20" r="5" fill="{t["mint"]}" opacity="0.85" />
  <text x="420" y="24" text-anchor="middle" class="mono" font-size="11.5" fill="{t["dim"]}">tom@tgollick — profile.sh</text>

  <!-- Left Panel: System Telemetry -->
  <rect x="24" y="56" width="272" height="232" rx="10" fill="{t["surface"]}" stroke="{t["border_subtle"]}" stroke-width="1" />
  <text x="40" y="78" class="mono" font-size="10" letter-spacing="1.2" fill="{t["muted"]}">SYSTEM TELEMETRY</text>
  <circle cx="278" cy="74" r="3.5" fill="{t["mint"]}" class="pulse" />

  <!-- Subtle Grid -->
  <g stroke="{t["border_subtle"]}" stroke-width="1" stroke-dasharray="3 3">
    <line x1="40" y1="104" x2="280" y2="104" />
    <line x1="40" y1="138" x2="280" y2="138" />
    <line x1="40" y1="172" x2="280" y2="172" />
    <line x1="40" y1="204" x2="280" y2="204" />
  </g>

  <!-- Animated Telemetry / Pipeline Curve -->
  <path d="M 40 184 C 72 182, 82 146, 112 148 C 142 150, 152 114, 184 120 C 216 126, 232 152, 254 118 C 264 103, 272 98, 280 96 L 280 204 L 40 204 Z" fill="url(#waveFill)" />
  <path d="M 40 184 C 72 182, 82 146, 112 148 C 142 150, 152 114, 184 120 C 216 126, 232 152, 254 118 C 264 103, 272 98, 280 96" fill="none" stroke="url(#waveGrad)" stroke-width="2.2" stroke-linecap="round" class="draw" />

  <!-- Key Nodes on Curve -->
  <circle cx="112" cy="148" r="3.5" fill="{t["surface"]}" stroke="{t["accent"]}" stroke-width="2" />
  <circle cx="184" cy="120" r="3.5" fill="{t["surface"]}" stroke="{t["mint"]}" stroke-width="2" />
  <circle cx="254" cy="118" r="3.5" fill="{t["surface"]}" stroke="{t["amber"]}" stroke-width="2" />

  <!-- KPI Row -->
  <line x1="40" y1="222" x2="280" y2="222" stroke="{t["border_subtle"]}" stroke-width="1" />
  <text x="40" y="242" class="mono" font-size="9.5" letter-spacing="0.8" fill="{t["dim"]}">CONTRIBS / 1Y</text>
  <text x="40" y="264" class="mono" font-size="18" font-weight="600" fill="{t["text"]}">{stats["commits_year"]}</text>

  <text x="148" y="242" class="mono" font-size="9.5" letter-spacing="0.8" fill="{t["dim"]}">REPOS</text>
  <text x="148" y="264" class="mono" font-size="18" font-weight="600" fill="{t["text"]}">{stats["repos"]}</text>

  <text x="224" y="242" class="mono" font-size="9.5" letter-spacing="0.8" fill="{t["dim"]}">STARS</text>
  <text x="224" y="264" class="mono" font-size="18" font-weight="600" fill="{t["text"]}">{stats["stars"]}</text>

  <!-- Right Panel: devfetch Readout -->
  <text x="324" y="75" class="mono" font-size="13" font-weight="600">
    <tspan fill="{t["mint"]}">❯</tspan>
    <tspan fill="{t["text"]}"> devfetch </tspan>
    <tspan fill="{t["accent"]}">--user</tspan>
    <tspan fill="{t["text"]}"> {USERNAME}</tspan>
  </text>
  <rect x="530" y="63" width="7.5" height="14" rx="1.5" fill="{t["amber"]}" class="cursor" />
  <line x1="324" y1="90" x2="812" y2="90" stroke="{t["border_subtle"]}" stroke-width="1" stroke-dasharray="4 4" />

  {"".join(row_svg)}

  <!-- Language Breakdown -->
  <text x="324" y="245" class="mono" font-size="10" letter-spacing="1.2" fill="{t["muted"]}">PRIMARY LANGUAGES</text>
  <g clip-path="url(#langBarClip)">
    {"".join(bar_rects)}
  </g>
  {"".join(legend_items)}
</svg>
'''


def micro_diagram(kind: str, t: dict) -> str:
    if kind == "pace":
        return f'''
  <g transform="translate(296, 54)">
    <rect x="0" y="0" width="94" height="72" rx="8" fill="{t["surface_alt"]}" stroke="{t["border_subtle"]}" stroke-width="1" />
    <line x1="10" y1="48" x2="84" y2="30" stroke="{t["dim"]}" stroke-width="1.2" stroke-dasharray="3 3" />
    <path d="M 10 52 C 24 50, 30 34, 44 38 C 56 42, 66 20, 84 22" fill="none" stroke="{t["mint"]}" stroke-width="2" stroke-linecap="round" />
    <circle cx="44" cy="38" r="2.8" fill="{t["amber"]}" />
    <circle cx="84" cy="22" r="2.8" fill="{t["mint"]}" />
    <text x="10" y="64" class="mono" font-size="8" fill="{t["dim"]}">1Hz PACE</text>
  </g>'''

    if kind == "pipeline":
        return f'''
  <g transform="translate(296, 54)">
    <rect x="0" y="0" width="94" height="72" rx="8" fill="{t["surface_alt"]}" stroke="{t["border_subtle"]}" stroke-width="1" />
    <line x1="20" y1="18" x2="48" y2="34" stroke="{t["dim"]}" stroke-width="1.3" />
    <line x1="20" y1="50" x2="48" y2="34" stroke="{t["dim"]}" stroke-width="1.3" />
    <line x1="48" y1="34" x2="78" y2="34" stroke="{t["accent"]}" stroke-width="1.6" />
    <circle cx="20" cy="18" r="4.5" fill="{t["surface"]}" stroke="{t["amber"]}" stroke-width="1.6" />
    <circle cx="20" cy="50" r="4.5" fill="{t["surface"]}" stroke="{t["coral"]}" stroke-width="1.6" />
    <rect x="41" y="27" width="14" height="14" rx="3" fill="{t["surface"]}" stroke="{t["accent"]}" stroke-width="1.8" />
    <circle cx="78" cy="34" r="4.5" fill="{t["mint"]}" />
    <text x="10" y="64" class="mono" font-size="8" fill="{t["dim"]}">RESOLVE</text>
  </g>'''

    if kind == "vectors":
        return f'''
  <g transform="translate(296, 54)">
    <rect x="0" y="0" width="94" height="72" rx="8" fill="{t["surface_alt"]}" stroke="{t["border_subtle"]}" stroke-width="1" />
    <line x1="16" y1="52" x2="78" y2="52" stroke="{t["border"]}" stroke-width="1" />
    <line x1="16" y1="52" x2="16" y2="12" stroke="{t["border"]}" stroke-width="1" />
    <line x1="16" y1="52" x2="72" y2="20" stroke="{t["accent"]}" stroke-width="1.8" stroke-linecap="round" />
    <line x1="16" y1="52" x2="76" y2="38" stroke="{t["purple"]}" stroke-width="1.8" stroke-linecap="round" />
    <path d="M 38 39 A 24 24 0 0 1 40 46" fill="none" stroke="{t["amber"]}" stroke-width="1.5" />
    <text x="45" y="45" class="mono" font-size="8.5" fill="{t["amber"]}">cos θ</text>
    <text x="10" y="64" class="mono" font-size="8" fill="{t["dim"]}">TF-IDF</text>
  </g>'''

    # fsm
    return f'''
  <g transform="translate(296, 54)">
    <rect x="0" y="0" width="94" height="72" rx="8" fill="{t["surface_alt"]}" stroke="{t["border_subtle"]}" stroke-width="1" />
    <path d="M 30 22 Q 48 12 64 22" fill="none" stroke="{t["amber"]}" stroke-width="1.4" />
    <path d="M 67 28 Q 70 46 52 50" fill="none" stroke="{t["dim"]}" stroke-width="1.4" />
    <path d="M 42 50 Q 24 46 27 28" fill="none" stroke="{t["dim"]}" stroke-width="1.4" />
    <circle cx="26" cy="24" r="5" fill="{t["surface"]}" stroke="{t["amber"]}" stroke-width="1.8" />
    <circle cx="68" cy="24" r="5" fill="{t["surface"]}" stroke="{t["coral"]}" stroke-width="1.8" />
    <circle cx="47" cy="50" r="5" fill="{t["surface"]}" stroke="{t["mint"]}" stroke-width="1.8" />
    <text x="10" y="64" class="mono" font-size="8" fill="{t["dim"]}">FSM TICK</text>
  </g>'''


def render_project_card(project: dict, t: dict) -> str:
    status_hex = t[project["status_color"]]
    desc_svg = []
    for i, line in enumerate(project["lines"]):
        y = 68 + i * 19
        desc_svg.append(
            f'<text x="22" y="{y}" class="sans" font-size="12" fill="{t["muted"]}">{esc(line)}</text>'
        )

    pills_svg = []
    px = 22
    for tag in project["tags"]:
        w = len(tag) * 6.8 + 18
        pills_svg.append(
            f'<rect x="{px:.0f}" y="156" width="{w:.0f}" height="22" rx="5" fill="{t["pill_bg"]}" stroke="{t["border_subtle"]}" stroke-width="1" />'
            f'<text x="{px + w / 2:.1f}" y="170.5" text-anchor="middle" class="mono" font-size="10.5" fill="{t["pill_text"]}">{esc(tag)}</text>'
        )
        px += w + 8

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="412" height="196" viewBox="0 0 412 196" role="img" aria-label="{esc(project["name"])}">
  <style>
    .mono {{ font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; }}
  </style>

  <rect x="1" y="1" width="410" height="194" rx="12" fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1.2" />

  <!-- Header -->
  <text x="22" y="34" class="mono" font-size="15" font-weight="600" fill="{t["text"]}">{esc(project["name"])}</text>
  <rect x="314" y="19" width="76" height="20" rx="10" fill="{t["surface_alt"]}" stroke="{t["border_subtle"]}" stroke-width="1" />
  <circle cx="326" cy="29" r="3" fill="{status_hex}" />
  <text x="335" y="32.5" class="mono" font-size="9.5" letter-spacing="0.6" fill="{t["muted"]}">{esc(project["status"])}</text>

  <!-- Description -->
  {"".join(desc_svg)}

  <!-- Domain Schematic -->
  {micro_diagram(project["diagram"], t)}

  <!-- Footer Pills -->
  <line x1="22" y1="143" x2="390" y2="143" stroke="{t["border_subtle"]}" stroke-width="1" />
  {"".join(pills_svg)}
  <text x="390" y="171" text-anchor="end" class="mono" font-size="13" fill="{t["dim"]}">↗</text>
</svg>
'''


def render_activity(t: dict, stats: dict) -> str:
    weeks = stats["weeks"][-52:]
    counts = [d["contributionCount"] for w in weeks for d in w["contributionDays"]]
    max_c = max(counts) if counts else 1

    def heat_color(c: int) -> str:
        if c == 0:
            return t["heat"][0]
        ratio = c / max(max_c, 1)
        if ratio <= 0.25:
            return t["heat"][1]
        if ratio <= 0.50:
            return t["heat"][2]
        if ratio <= 0.75:
            return t["heat"][3]
        return t["heat"][4]

    cells = []
    start_x = 43
    start_y = 44
    cell = 11
    gap = 3.5

    for wi, week in enumerate(weeks):
        for di, day in enumerate(week["contributionDays"]):
            x = start_x + wi * (cell + gap)
            y = start_y + di * (cell + gap)
            c = day["contributionCount"]
            fill = heat_color(c)
            cells.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}" />'
            )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="840" height="162" viewBox="0 0 840 162" role="img" aria-label="52-week contribution activity">
  <style>
    .mono {{ font-family: 'JetBrains Mono', ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, monospace; }}
  </style>

  <rect x="1" y="1" width="838" height="160" rx="12" fill="{t["surface"]}" stroke="{t["border"]}" stroke-width="1.2" />

  <text x="43" y="28" class="mono" font-size="10.5" letter-spacing="1.1" fill="{t["muted"]}">CONTRIBUTION CADENCE · LAST 52 WEEKS</text>
  <text x="795" y="28" text-anchor="end" class="mono" font-size="11" fill="{t["text"]}">
    <tspan fill="{t["amber"]}">{stats["commits_year"]}</tspan>
    <tspan fill="{t["muted"]}"> contributions · </tspan>
    <tspan fill="{t["mint"]}">{stats["streak"]}d</tspan>
    <tspan fill="{t["muted"]}"> streak</tspan>
  </text>

  {"".join(cells)}
</svg>
'''


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stats = fetch_github_stats(USERNAME)

    for theme_name, palette in THEMES.items():
        (OUT_DIR / f"hero-{theme_name}.svg").write_text(
            render_hero(palette, stats), encoding="utf-8"
        )
        (OUT_DIR / f"activity-{theme_name}.svg").write_text(
            render_activity(palette, stats), encoding="utf-8"
        )
        for proj in PROJECTS:
            (OUT_DIR / f"card-{proj['slug']}-{theme_name}.svg").write_text(
                render_project_card(proj, palette), encoding="utf-8"
            )

    print(f"Generated {len(list(OUT_DIR.glob('*.svg')))} SVGs in {OUT_DIR}")


if __name__ == "__main__":
    main()
