"""Sticky PR comment and job summary, through the GitHub REST API (stdlib only).

Posting never fails the job: a fork PR's read-only token, a network error or a missing token
gives a warning, and the result is still in the job summary.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .report import COMMENT_MARKER

DEFAULT_AUTHOR = "github-actions[bot]"

# transport(method, url, headers, body) -> (status, response headers, response body)
Transport = Callable[[str, str, dict, bytes | None], tuple[int, dict, bytes]]


class GitHubError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


def next_link(link_header: str | None) -> str | None:
    """URL of rel="next" in a GitHub Link header."""
    for part in (link_header or "").split(","):
        m = re.search(r'<([^>]+)>\s*;\s*rel="next"', part)
        if m:
            return m.group(1)
    return None


class GitHub:
    def __init__(self, token: str, repo: str, api_url: str = "https://api.github.com",
                 transport: Transport = urllib_transport):
        self.token, self.repo, self.api = token, repo, api_url.rstrip("/")
        self.transport = transport

    def _call(self, method: str, url: str, payload: Any = None) -> tuple[Any, dict]:
        if not url.startswith("http"):
            url = f"{self.api}{url}"
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "foretell"}
        body = None
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, resp_headers, data = self.transport(method, url, headers, body)
        if status >= 300:
            try:
                msg = json.loads(data or b"{}").get("message", "")
            except ValueError:
                msg = (data or b"")[:200].decode(errors="replace")
            raise GitHubError(status, msg)
        resp_headers = {k.lower(): v for k, v in (resp_headers or {}).items()}
        return (json.loads(data) if data else None), resp_headers

    def list_comments(self, pr: int) -> list[dict]:
        url: str | None = f"/repos/{self.repo}/issues/{pr}/comments?per_page=100"
        comments: list[dict] = []
        while url:
            page, headers = self._call("GET", url)
            comments.extend(page or [])
            url = next_link(headers.get("link"))
        return comments

    def upsert_comment(self, pr: int, body: str, author: str = DEFAULT_AUTHOR,
                       marker: str = COMMENT_MARKER) -> tuple[str, int]:
        """Update the newest comment by `author` that starts with the marker, or create one."""
        mine = [c for c in self.list_comments(pr)
                if (c.get("body") or "").lstrip().startswith(marker)
                and (c.get("user") or {}).get("login") == author]
        if mine:
            newest = max(mine, key=lambda c: (c.get("created_at") or "", c.get("id", 0)))
            self._call("PATCH", f"/repos/{self.repo}/issues/comments/{newest['id']}", {"body": body})
            return "updated", newest["id"]
        created, _ = self._call("POST", f"/repos/{self.repo}/issues/{pr}/comments", {"body": body})
        return "created", created["id"]


def pr_number_from_event(event_path: str | None) -> int | None:
    if not event_path:
        return None
    try:
        event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pr = event.get("pull_request") or {}
    number = pr.get("number") or event.get("number")
    return int(number) if number else None


def write_step_summary(text: str, env: dict | None = None) -> bool:
    path = (env if env is not None else os.environ).get("GITHUB_STEP_SUMMARY")
    if not path:
        return False
    with open(path, "a", encoding="utf-8") as f:
        f.write(text.rstrip("\n") + "\n\n")
    return True


def post_sticky_comment(body: str, *, env: dict | None = None, transport: Transport = urllib_transport,
                        author: str = DEFAULT_AUTHOR, summary_only: bool = False) -> list[str]:
    """Write the job summary, then create or update the sticky PR comment.
    Returns log lines (warnings use the ::warning:: workflow command). Never raises."""
    env = env if env is not None else dict(os.environ)
    log: list[str] = []
    try:
        if write_step_summary(body, env):
            log.append("Wrote the result to the job summary.")
        else:
            log.append("No GITHUB_STEP_SUMMARY set (not on GitHub Actions); job summary skipped.")
    except OSError as e:
        log.append(f"::warning::Could not write the job summary: {e}")
    if summary_only:
        return log

    def warn(why: str) -> list[str]:
        log.append(f"::warning::Could not post the PR comment ({why}); the result is in the job summary.")
        return log

    token, repo = env.get("GITHUB_TOKEN"), env.get("GITHUB_REPOSITORY")
    pr = pr_number_from_event(env.get("GITHUB_EVENT_PATH"))
    if not token:
        return warn("no GITHUB_TOKEN")
    if not repo or pr is None:
        return warn("not running for a pull request")
    try:
        gh = GitHub(token, repo, env.get("GITHUB_API_URL") or "https://api.github.com", transport)
        action, cid = gh.upsert_comment(pr, body, author=author)
        log.append(f"{action.capitalize()} the Foretell comment on PR #{pr} (comment {cid}).")
    except GitHubError as e:
        hint = "PRs from forks get a read-only token" if e.status in (401, 403, 404) else str(e)
        return warn(f"{e}; {hint}" if hint != str(e) else hint)
    except Exception as e:  # network errors and anything else: never fail the job
        return warn(f"{type(e).__name__}: {e}")
    return log
