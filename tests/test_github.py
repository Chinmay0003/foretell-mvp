import json
from urllib.parse import parse_qs, urlparse

import pytest

from foretell.github import GitHub, next_link, post_sticky_comment, pr_number_from_event

MARKER = "<!-- foretell -->"
BOT = "github-actions[bot]"
API = "https://api.github.com"


class FakeGitHub:
    """In-memory issue comments with GitHub-style pagination."""

    def __init__(self, comments=None, per_page=2, fail=None):
        self.comments = list(comments or [])
        self.per_page = per_page
        self.fail = fail  # (method, status)
        self.calls = []
        self.next_id = 1000

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        assert headers["Authorization"] == "Bearer tok"
        if self.fail and self.fail[0] == method:
            return self.fail[1], {}, json.dumps({"message": "Resource not accessible by integration"}).encode()
        if method == "GET":
            page = int(parse_qs(urlparse(url).query).get("page", ["1"])[0])
            start = (page - 1) * self.per_page
            items = self.comments[start:start + self.per_page]
            headers = {}
            if start + self.per_page < len(self.comments):
                headers["Link"] = (f'<{API}/repos/acme/amr/issues/7/comments?per_page=100&page={page + 1}>; rel="next", '
                                   f'<{API}/repos/acme/amr/issues/7/comments?per_page=100&page=9>; rel="last"')
            return 200, headers, json.dumps(items).encode()
        payload = json.loads(body)
        if method == "PATCH":
            cid = int(url.rsplit("/", 1)[1])
            for c in self.comments:
                if c["id"] == cid:
                    c["body"] = payload["body"]
            return 200, {}, json.dumps({"id": cid}).encode()
        if method == "POST":
            self.next_id += 1
            c = {"id": self.next_id, "body": payload["body"], "user": {"login": BOT}, "created_at": "2026-12-21T00:00:00Z"}
            self.comments.append(c)
            return 201, {}, json.dumps(c).encode()
        raise AssertionError(method)


def comment(cid, body, login=BOT, created="2026-12-20T00:00:00Z"):
    return {"id": cid, "body": body, "user": {"login": login}, "created_at": created}


def gh(fake):
    return GitHub("tok", "acme/amr", API, transport=fake)


def test_next_link():
    assert next_link('<https://x/2>; rel="next", <https://x/5>; rel="last"') == "https://x/2"
    assert next_link('<https://x/5>; rel="last"') is None and next_link(None) is None


def test_creates_comment_when_none():
    fake = FakeGitHub([comment(1, "LGTM", "alice")])
    assert gh(fake).upsert_comment(7, f"{MARKER}\nnew") == ("created", 1001)
    assert fake.comments[-1]["body"] == f"{MARKER}\nnew"


def test_updates_marker_comment_on_second_page():
    fake = FakeGitHub([comment(1, "a", "alice"), comment(2, "b", "bob"), comment(3, f"{MARKER}\nold")], per_page=2)
    assert gh(fake).upsert_comment(7, f"{MARKER}\nnew") == ("updated", 3)
    assert fake.comments[2]["body"] == f"{MARKER}\nnew"
    assert [m for m, _ in fake.calls] == ["GET", "GET", "PATCH"]
    assert "page=2" in fake.calls[1][1]


def test_ignores_marker_quoted_by_a_person():
    fake = FakeGitHub([comment(1, f"{MARKER}\nquoting the bot", "alice")])
    assert gh(fake).upsert_comment(7, f"{MARKER}\nnew")[0] == "created"
    assert fake.comments[0]["body"] == f"{MARKER}\nquoting the bot"


def test_updates_newest_of_several():
    fake = FakeGitHub([comment(1, f"{MARKER}\nold", created="2026-12-01T00:00:00Z"),
                       comment(2, f"{MARKER}\nnewer", created="2026-12-05T00:00:00Z")], per_page=100)
    assert gh(fake).upsert_comment(7, f"{MARKER}\nx") == ("updated", 2)
    assert fake.comments[0]["body"] == f"{MARKER}\nold"


def test_custom_author():
    fake = FakeGitHub([comment(1, f"{MARKER}\nold", "foretell-app[bot]")])
    assert gh(fake).upsert_comment(7, f"{MARKER}\nx", author="foretell-app[bot]") == ("updated", 1)


@pytest.fixture
def env(tmp_path):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 7}}))
    summary = tmp_path / "summary.md"
    return {"GITHUB_TOKEN": "tok", "GITHUB_REPOSITORY": "acme/amr", "GITHUB_EVENT_PATH": str(event),
            "GITHUB_STEP_SUMMARY": str(summary), "GITHUB_API_URL": API}


def test_post_writes_summary_and_comment(env):
    fake = FakeGitHub()
    log = post_sticky_comment(f"{MARKER}\nresult", env=env, transport=fake)
    assert open(env["GITHUB_STEP_SUMMARY"]).read() == f"{MARKER}\nresult\n\n"
    assert log[-1] == "Created the Foretell comment on PR #7 (comment 1001)."
    # Second push: updated in place, not duplicated.
    log = post_sticky_comment(f"{MARKER}\nresult 2", env=env, transport=fake)
    assert log[-1] == "Updated the Foretell comment on PR #7 (comment 1001)."
    assert len(fake.comments) == 1


def test_fork_pr_read_only_token_warns_but_keeps_summary(env):
    fake = FakeGitHub(fail=("POST", 403))
    log = post_sticky_comment(f"{MARKER}\nresult", env=env, transport=fake)
    assert "result" in open(env["GITHUB_STEP_SUMMARY"]).read()
    assert log[-1].startswith("::warning::Could not post the PR comment")
    assert "PRs from forks get a read-only token" in log[-1] and "job summary" in log[-1]


def test_network_error_never_raises(env):
    def boom(*a):
        raise OSError("connection reset")
    log = post_sticky_comment("x", env=env, transport=boom)
    assert log[-1].startswith("::warning::") and "connection reset" in log[-1]


def test_no_token_and_no_pr(env):
    no_token = dict(env, GITHUB_TOKEN="")
    assert "no GITHUB_TOKEN" in post_sticky_comment("x", env=no_token, transport=FakeGitHub())[-1]
    no_pr = dict(env, GITHUB_EVENT_PATH="")
    assert "not running for a pull request" in post_sticky_comment("x", env=no_pr, transport=FakeGitHub())[-1]


def test_summary_only_makes_no_api_calls(env):
    fake = FakeGitHub()
    post_sticky_comment("main result", env=env, transport=fake, summary_only=True)
    assert fake.calls == [] and "main result" in open(env["GITHUB_STEP_SUMMARY"]).read()


def test_pr_number_from_event(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"number": 12, "pull_request": {"number": 12}}))
    assert pr_number_from_event(str(p)) == 12
    p.write_text(json.dumps({"ref": "refs/heads/main"}))
    assert pr_number_from_event(str(p)) is None
    assert pr_number_from_event(None) is None
