#!/usr/bin/env python3
"""Read-only watchdog for scheduled Toobit data collectors.

It inspects GitHub Actions run metadata and maintains one GitHub issue when
either scheduled collector fails or stops producing runs. It never accesses
Supabase, exchange credentials, or trading endpoints.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = "https://api.github.com"
ISSUE_TITLE = "Automation watchdog: Toobit collectors stale"
MAX_AGE_MINUTES = 20
COLLECTORS = (
    ("Prospective holdout collector", "collect-prospective-toobit-holdout.yml"),
    ("General OHLCV collector", "collect-toobit-supabase.yml"),
)


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def assess_run(label: str, run: dict | None, now: datetime, max_age_minutes: int = MAX_AGE_MINUTES) -> dict:
    if not run:
        return {"label": label, "state": "missing", "detail": "No scheduled run found."}

    created = parse_time(run["created_at"])
    age = max(0.0, (now - created).total_seconds() / 60.0)
    status = run.get("status", "unknown")
    conclusion = run.get("conclusion")
    detail = (
        f"run #{run.get('id')} status={status} conclusion={conclusion} "
        f"age={age:.1f}m created_at={run['created_at']}"
    )

    if status == "completed" and conclusion != "success":
        state = "failed"
    elif age > max_age_minutes:
        state = "stale"
    elif status not in ("completed", "in_progress"):
        state = "unknown"
    else:
        state = "healthy"
    return {"label": label, "state": state, "detail": detail, "html_url": run.get("html_url")}


def build_report(results: list[dict], now: datetime) -> str:
    lines = [
        "The scheduled Toobit collector watchdog detected an unhealthy collector.",
        "",
        f"Checked at: {now.astimezone(timezone.utc).isoformat()}",
        f"Staleness threshold: {MAX_AGE_MINUTES} minutes",
        "Expected collection/watchdog cadence: every 5 minutes (GitHub schedules are best-effort).",
        "",
    ]
    for item in results:
        url = item.get("html_url")
        suffix = f" — {url}" if url else ""
        lines.append(f"- **{item['label']}**: {item['state']} — {item['detail']}{suffix}")
    lines.extend([
        "",
        "This watchdog reads GitHub Actions metadata only. It does not repair or modify datasets,",
        "call Toobit, access Supabase, deploy application code, or submit orders.",
        "The collectors retry transient failures up to three times and resume from their stored cursor.",
        "A healthy watchdog schedule does not guarantee that GitHub itself will never delay scheduled events.",
    ])
    return "\n".join(lines)


class GitHub:
    def __init__(self, token: str, repository: str):
        self.token = token
        self.repository = repository

    def request(self, method: str, path: str, payload: dict | None = None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            f"{API}/repos/{self.repository}/{path.lstrip('/')}",
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=20) as response:
                raw = response.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except HTTPError as exc:
            raise RuntimeError(f"GitHub API request failed with HTTP {exc.code}") from None
        except (URLError, TimeoutError, json.JSONDecodeError):
            raise RuntimeError("GitHub API request failed") from None

    def latest_scheduled_run(self, workflow_file: str):
        result = self.request(
            "GET",
            f"actions/workflows/{workflow_file}/runs?branch=main&event=schedule&per_page=1",
        )
        runs = result.get("workflow_runs", [])
        return runs[0] if runs else None

    def open_watchdog_issue(self):
        issues = self.request("GET", "issues?state=open&per_page=100")
        for issue in issues or []:
            if issue.get("title") == ISSUE_TITLE and "pull_request" not in issue:
                return issue
        return None

    def sync_issue(self, report: str | None):
        issue = self.open_watchdog_issue()
        if report is not None:
            if issue:
                self.request("PATCH", f"issues/{issue['number']}", {"body": report})
                return f"updated issue #{issue['number']}"
            created = self.request("POST", "issues", {"title": ISSUE_TITLE, "body": report})
            return f"opened issue #{created['number']}"
        if issue:
            self.request("PATCH", f"issues/{issue['number']}", {
                "state": "closed",
                "state_reason": "completed",
                "body": (issue.get("body") or "") + "\n\nRecovered: both scheduled collectors are healthy again.",
            })
            return f"closed recovered issue #{issue['number']}"
        return "no alert issue required"


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token or not repository or "/" not in repository:
        raise SystemExit("Missing GitHub Actions token or repository context")

    github = GitHub(token, repository)
    now = datetime.now(timezone.utc)
    results = [
        assess_run(label, github.latest_scheduled_run(workflow), now)
        for label, workflow in COLLECTORS
    ]
    unhealthy = [item for item in results if item["state"] != "healthy"]
    report = build_report(unhealthy, now) if unhealthy else None
    action = github.sync_issue(report)
    print(json.dumps({"status": "alert" if unhealthy else "healthy", "collectors": results, "issue_action": action}, indent=2))
    return 1 if unhealthy else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
