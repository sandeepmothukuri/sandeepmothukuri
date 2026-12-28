#!/usr/bin/env python3
"""Calendar-accurate profile metrics renderer.

Also patches the legacy renderer's leaderboard so the profile's Top repositories
section is recalculated every day from the actual 30-day traffic window.
"""
from __future__ import annotations

import datetime
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / ".github" / "scripts" / "render-metrics.py"

spec = importlib.util.spec_from_file_location("legacy_renderer", TARGET)
renderer = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(renderer)


def calendar_window(rows: list[dict], days: int = 30) -> list[dict]:
    today = datetime.datetime.now(datetime.timezone.utc).date()
    by_date: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        d = str(row.get("date", ""))[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            by_date[d] = row
    return [
        by_date.get((today - datetime.timedelta(days=i)).isoformat(), {})
        for i in range(days - 1, -1, -1)
    ]


def repo_traffic_30d(rows: list[dict]) -> tuple[int, int]:
    """Sum daily observations only. Historical aggregates cannot roll off by day."""
    window = calendar_window(rows, 30)
    return (
        sum(int(row.get("views", 0) or 0) for row in window),
        sum(int(row.get("clones", 0) or 0) for row in window),
    )


def render_repo_block(repo: str, rows: list[dict]) -> str:
    window = calendar_window(rows, 30)
    today_row = window[-1] if window else {}
    available = [r for r in window if r]
    latest = available[-1] if available else {}

    views_today = int(today_row.get("views", 0) or 0)
    clones_today = int(today_row.get("clones", 0) or 0)
    views_30d, clones_30d = repo_traffic_30d(rows)

    stars = int(latest.get("stars", 0) or 0)
    forks = int(latest.get("forks", 0) or 0)
    first = available[0] if available else {}
    star_delta = stars - int(first.get("stars", stars) or 0) if first else 0
    fork_delta = forks - int(first.get("forks", forks) or 0) if first else 0

    star_str = f"{stars} (+{star_delta}/30d)" if star_delta >= 0 else f"{stars} ({star_delta}/30d)"
    fork_str = f"{forks} (+{fork_delta}/30d)" if fork_delta >= 0 else f"{forks} ({fork_delta}/30d)"

    return "<sub>" + " ".join([
        renderer.badge("👁 views", f"{views_today} today · {views_30d} / last 30d", "3fb950"),
        renderer.badge("📥 clones", f"{clones_today} today · {clones_30d} / last 30d", "36d1dc"),
        renderer.badge("⭐ stars", star_str, "ffcf5a"),
        renderer.badge("🍴 forks", fork_str, "a371f7"),
    ]) + "</sub>"


def render_top_repo_block(hist: dict) -> str:
    """Render the top three repositories by combined 30-day views + clones.

    The ranking is recalculated every daily run. Ties are resolved by clones,
    then views, then repository name.
    """
    ranked: list[tuple[int, int, int, str]] = []

    for repo, rows in hist.get("repos", {}).items():
        views, clones = repo_traffic_30d(rows)
        if views == 0 and clones == 0:
            continue
        score = views + clones
        ranked.append((score, clones, views, repo))

    if not ranked:
        return "<sub>Leaderboard pending — first traffic snapshot still collecting.</sub>"

    ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3].lower()))
    badges = []
    for rank, (score, clones, views, repo) in enumerate(ranked[:3], start=1):
        metric = f"{views} views · {clones} clones"
        badges.append(
            f'<a href="https://github.com/{renderer.OWNER}/{repo}">'
            f'{renderer.badge(f"#{rank} {repo}", metric, "1f6feb")}</a>'
        )

    return (
        '<p align="center">\n'
        '<sub>🏆 <b>Top repositories</b> · last 30 days · ranked by views + clones</sub><br>\n'
        + "  ".join(badges)
        + '\n</p>'
    )


def _render_lab_card(repo: str, meta: dict, rows: list[dict]) -> str:
    title = meta["title"]
    icon = meta["icon"]
    tech = meta["tech"]
    desc = meta["desc"]
    metrics_inner = render_repo_block(repo, rows)
    return (
        f"### {icon} [{title}](https://github.com/{renderer.OWNER}/{repo})\n"
        f"{tech}\n\n"
        f"{desc}\n"
        f"<!-- REPO-METRICS:{repo} START -->\n"
        f"{metrics_inner}\n"
        f"<!-- REPO-METRICS:{repo} END -->"
    )


def render_top_drivers_block(hist: dict) -> str:
    ranked = []
    for repo, meta in renderer.FEATURED_REPOS_META.items():
        rows = hist.get("repos", {}).get(repo, [])
        views, clones = repo_traffic_30d(rows)
        score = views + clones
        ranked.append((score, clones, views, repo, meta))

    ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3].lower()))

    medals = ["🥇", "🥈", "🥉"]
    rows_md = []
    for idx, (score, clones, views, repo, meta) in enumerate(ranked[:3]):
        medal = medals[idx] if idx < len(medals) else f"#{idx+1}"
        title = meta["title"]
        capability = meta["capability"]
        rows_md.append(
            f"| {medal} | **[{title}](https://github.com/{renderer.OWNER}/{repo})** | "
            f"**{clones:,}** | **{views:,}** | {capability} |"
        )

    rows_str = "\n".join(rows_md)
    return (
        '<div align="center">\n\n'
        '### 🏆 Top 3 Community Drivers (Last 30 Days Telemetry)\n'
        '| Rank | Repository | 30d Git Clones | 30d Views | Core Capability |\n'
        '| :---: | :--- | :---: | :---: | :--- |\n'
        f'{rows_str}\n\n'
        '</div>'
    )


def render_featured_labs_block(hist: dict) -> str:
    ranked = []
    for repo, meta in renderer.FEATURED_REPOS_META.items():
        rows = hist.get("repos", {}).get(repo, [])
        views, clones = repo_traffic_30d(rows)
        score = views + clones
        ranked.append((score, clones, views, repo, meta))

    ranked.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3].lower()))

    lines = ["<table>"]
    for i in range(0, len(ranked), 2):
        lines.append("<tr>")
        score1, c1, v1, repo1, meta1 = ranked[i]
        card1 = _render_lab_card(repo1, meta1, hist.get("repos", {}).get(repo1, []))
        lines.append('<td width="50%" valign="top">\n\n' + card1 + "\n\n</td>")

        if i + 1 < len(ranked):
            score2, c2, v2, repo2, meta2 = ranked[i + 1]
            card2 = _render_lab_card(repo2, meta2, hist.get("repos", {}).get(repo2, []))
            lines.append('<td width="50%" valign="top">\n\n' + card2 + "\n\n</td>")
        else:
            lines.append('<td width="50%" valign="top">\n\n</td>')

        lines.append("</tr>")
    lines.append("</table>")
    return "\n".join(lines)


_render_aggregate = renderer.render_aggregate_block


def render_aggregate_block(hist: dict) -> str:
    recent = {
        name: [row for row in calendar_window(rows, 30) if row]
        for name, rows in hist.get("repos", {}).items()
    }
    return _render_aggregate({"repos": recent})


renderer.render_aggregate_block = render_aggregate_block
renderer.render_repo_block = render_repo_block
renderer.render_top_repo_block = render_top_repo_block
renderer.render_top_drivers_block = render_top_drivers_block
renderer.render_featured_labs_block = render_featured_labs_block
if __name__ == "__main__":
    raise SystemExit(renderer.main())
