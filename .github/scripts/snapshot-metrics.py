#!/usr/bin/env python3
"""Snapshot profile views + per-repo 14-day traffic into metrics/history.json.

Runs on autopilot (e.g. every 5 hours). Safe and idempotent:
- Pulls live 14-day traffic for every public repository via GitHub API.
- Upserts the 14-day daily data points into history.json, ensuring no historical
  days are lost or zeroed out.
- Updates today's live views, clones, stars, forks, and releases on every run.
- Preserves all existing records older than 14 days.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

OWNER = "sandeepmothukuri"
ROOT = Path(__file__).resolve().parents[2]
HIST_PATH = ROOT / "metrics" / "history.json"


def get_public_repos() -> list[str]:
    cmd = [
        "gh", "api", "--paginate",
        "-H", "Accept: application/vnd.github+json",
        f"/users/{OWNER}/repos?type=public&per_page=100",
        "--jq", f'.[] | select(.name != "{OWNER}") | .name'
    ]
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode("utf-8").strip()
        repos = [r.strip() for r in out.splitlines() if r.strip()]
        return sorted(list(set(repos)))
    except Exception as e:
        print(f"Error fetching repo list: {e}", file=sys.stderr)
        return []


def update_profile_views(hist: dict, today_str: str) -> None:
    try:
        req = urllib.request.Request(
            f"https://hits.sh/github.com/{OWNER}.svg",
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            svg = resp.read().decode("utf-8", errors="replace")
        
        matches = re.findall(r">([0-9]+)<", svg)
        total = int(matches[0]) if matches else 0
    except Exception as e:
        print(f"Warn: unable to fetch hits.sh profile views: {e}", file=sys.stderr)
        return

    if total <= 0:
        return

    views = hist.setdefault("profile_views", [])
    
    # Find last total before today
    yesterday_totals = [entry.get("total", 0) for entry in views if entry.get("date") != today_str]
    prev_total = yesterday_totals[-1] if yesterday_totals else (views[-1].get("total", 0) if views else 0)
    daily = max(0, total - prev_total)

    existing_idx = next((i for i, entry in enumerate(views) if entry.get("date") == today_str), None)
    if existing_idx is not None:
        views[existing_idx]["total"] = total
        views[existing_idx]["daily"] = daily
        print(f"profile_views: updated date={today_str} total={total} daily={daily}")
    else:
        views.append({"date": today_str, "total": total, "daily": daily})
        print(f"profile_views: appended date={today_str} total={total} daily={daily}")


def update_repos(hist: dict, repos: list[str], today_str: str) -> None:
    repos_dict = hist.setdefault("repos", {})

    for repo in repos:
        # 1. Views
        try:
            v_out = subprocess.check_output(
                ["gh", "api", "-H", "Accept: application/vnd.github+json", f"/repos/{OWNER}/{repo}/traffic/views"],
                stderr=subprocess.DEVNULL
            )
            v_json = json.loads(v_out)
        except Exception:
            v_json = {"views": []}

        # 2. Clones
        try:
            c_out = subprocess.check_output(
                ["gh", "api", "-H", "Accept: application/vnd.github+json", f"/repos/{OWNER}/{repo}/traffic/clones"],
                stderr=subprocess.DEVNULL
            )
            c_json = json.loads(c_out)
        except Exception:
            c_json = {"clones": []}

        # 3. Meta
        try:
            m_out = subprocess.check_output(
                ["gh", "api", "-H", "Accept: application/vnd.github+json", f"/repos/{OWNER}/{repo}"],
                stderr=subprocess.DEVNULL
            )
            meta = json.loads(m_out)
        except Exception:
            meta = {}

        # 4. Releases
        try:
            rel_out = subprocess.check_output(
                ["gh", "api", "--paginate", "--slurp", "-H", "Accept: application/vnd.github+json", f"/repos/{OWNER}/{repo}/releases?per_page=100"],
                stderr=subprocess.DEVNULL
            )
            rel_data = json.loads(rel_out)
            release_downloads = sum(
                a.get("download_count", 0)
                for page in rel_data
                for r in page
                for a in r.get("assets", [])
            )
        except Exception:
            release_downloads = None

        # Traffic timestamps refer to the observation day in UTC. Never
        # copy a partial day into tomorrow or rewrite past popularity counts.
        row_map = {r["date"]: r for r in repos_dict.get(repo, [])
                   if isinstance(r, dict) and "date" in r and r["date"] <= today_str}
        today = row_map.setdefault(today_str, {"date": today_str})
        for response, field, unique_field in (
            (v_json, "views", "unique"), (c_json, "clones", "unique_cloners")
        ):
            for item in response.get(field, []):
                day = item["timestamp"][:10]
                try:
                    datetime.date.fromisoformat(day)
                except ValueError:
                    continue
                if day > today_str:
                    continue
                row = row_map.setdefault(day, {"date": day})
                row[field] = int(item["count"])
                row[unique_field] = int(item["uniques"])

        if "stargazers_count" in meta:
            today["stars"] = int(meta["stargazers_count"])
        if "forks_count" in meta:
            today["forks"] = int(meta["forks_count"])
        if release_downloads is not None:
            today["release_downloads"] = release_downloads

        # Sort all rows by date
        repos_dict[repo] = [row_map[k] for k in sorted(row_map.keys())]
        print(f"{repo}: refreshed daily snapshot for {today_str}")


def main() -> None:
    today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    HIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    if HIST_PATH.exists():
        try:
            with open(HIST_PATH, "r", encoding="utf-8") as f:
                hist = json.load(f)
        except (OSError, ValueError) as exc:
            raise RuntimeError("Unable to load existing metrics history") from exc
    else:
        hist = {"profile_views": [], "repos": {}}

    repos = get_public_repos()
    print(f"Discovered {len(repos)} public repositories for {OWNER}.")

    update_profile_views(hist, today_str)
    update_repos(hist, repos, today_str)

    with open(HIST_PATH, "w", encoding="utf-8") as f:
        json.dump(hist, f, indent=2)

    print("Snapshot complete.")


if __name__ == "__main__":
    main()
