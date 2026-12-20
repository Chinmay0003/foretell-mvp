import csv
import io
import json
import re
from html.parser import HTMLParser

import pytest

from foretell.catalogue import load_catalogue
from foretell.engine import ReviewItem
from foretell.report import CSV_COLUMNS, render_comment, render_csv, render_html, write_outputs

from amr_repo import make_repo, run, team_cases

BANNED = re.compile(r"certified|compliant", re.I)


@pytest.fixture(scope="module")
def scenarios(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("repos")
    base = run(make_repo(tmp / "main"))
    pr1 = run(make_repo(tmp / "pr1", max_vel_x=1.3, doc_max=1.3), baseline=base.to_dict())
    pr2 = run(make_repo(tmp / "pr2", max_vel_x=1.22), baseline=base.to_dict())
    return {"baseline": base, "pr1": pr1, "pr2": pr2}


def lines(text):
    return text.rstrip("\n").split("\n")


# ---------------------------------------------------------------- all outputs


@pytest.mark.parametrize("name", ["baseline", "pr1", "pr2"])
def test_write_outputs_and_wording(scenarios, tmp_path, name):
    paths = write_outputs(scenarios[name], tmp_path)
    assert sorted(p.name for p in paths.values()) == ["comment.md", "report.csv", "report.html", "report.json"]
    for p in paths.values():
        text = p.read_text(encoding="utf-8-sig")
        assert not BANNED.search(text), p.name
        if p.suffix != ".json":
            assert "Pre-assessment evidence — not a certification." in text, p.name
    assert json.loads(paths["json"].read_text(encoding="utf-8")) == scenarios[name].to_dict()


# ---------------------------------------------------------------- comment.md


def test_comment_baseline_no_baseline(scenarios):
    c = render_comment(scenarios["baseline"].to_dict())
    ls = lines(c)
    assert ls[0] == "<!-- foretell -->"
    assert ls[1] == "### ✅ No failing clauses · 15 clauses have no evidence yet"
    assert "no baseline from main yet" in ls[2]
    assert "15 GAP · 3 NEEDS_HARDWARE (needs hardware witness test)  " in ls
    assert ls[-1] == "_Pre-assessment evidence — not a certification._"
    assert len(ls) <= 15


def test_comment_pr1(scenarios):
    c = render_comment(scenarios["pr1"].to_dict(), report_url="https://example.invalid/artifact/1")
    assert "### ❌ 2 clauses regressed · Foretell check failed" in c
    assert "merge blocked" not in c.lower()
    expected = (
        "**Regressed since main**\n"
        "- **4.2** Braking system · **4.8** Protective devices: NEEDS_HARDWARE → FAIL\n"
        "  - speed_field_bands: pass → fail — no protective field covers 1.2–1.3 m/s\n"
        "  - test_braking::test_stop_inside_field: pass → fail — stopping distance 1.467 m exceeds field 1.35 m\n"
        "  - Fix: add a field set for 1.2–1.3 m/s with stop field ≥ 1.52 m, or keep max speed ≤ 1.2 m/s\n")
    assert expected in c
    assert "AssertionError" not in c
    assert "[Full evidence report](https://example.invalid/artifact/1)" in c
    assert "Still failing" not in c
    assert "15 GAP · 1 NEEDS_HARDWARE (needs hardware witness test)  " in lines(c)   # 4.9


def test_comment_count_line_leaves_out_zero_needs_hardware(scenarios):
    d = scenarios["pr1"].to_dict()
    d["summary"]["NEEDS_HARDWARE"] = 0
    c = render_comment(d)
    assert "15 GAP  " in lines(c)
    assert "NEEDS_HARDWARE (needs" not in c


def test_comment_pr2(scenarios):
    c = render_comment(scenarios["pr2"].to_dict())
    assert "### ❌ 1 clause regressed · Foretell check failed" in c
    assert ("  - max_param max_vel_x: pass → fail — configured 1.22 m/s > documented max 1.2 m/s "
            "— source: Technical file TF-02 §3.1") in c
    assert "))" not in c
    assert "4.2" not in c and "4.8" not in c


def test_comment_still_failing_and_needs_review_stay_short(scenarios):
    d = scenarios["pr2"].to_dict()
    # Nothing regressed, but 4.3 is still failing and lots of applicability changes need review.
    d["changes"], d["regressed_count"] = [], 0
    d["needs_review"] = [ReviewItem(f"4.{i}", f"4.{i}", "FAIL", "N/A", None, f"reason {i}", "moved to N/A").to_dict()
                         for i in range(1, 12)]
    c = render_comment(d)
    ls = lines(c)
    assert len(ls) <= 15, c
    assert ls[1] == "### ❌ 1 clause failing · Foretell check failed"
    assert "**Still failing**" in c
    assert "- **4.3** Speed control: max_param max_vel_x — configured 1.22 m/s > documented max 1.2 m/s" in c
    assert "**Needs review: applicability changed**" in c
    assert '- 4.1 FAIL → N/A (reason: "reason 1") — needs safety review' in c
    assert "more in the report" in c


def test_comment_needs_review_shown_when_nothing_regressed(scenarios):
    d = scenarios["baseline"].to_dict()
    d["baseline"] = {"found": True, "commit": "def4567"}
    d["needs_review"] = [ReviewItem("4.12", "4.12", "PASS", "N/A", None, "EMC handled by supplier", "moved to N/A").to_dict()]
    c = render_comment(d)
    assert "### ✅ No failing clauses · 15 clauses have no evidence yet" in c
    assert '- 4.12 PASS → N/A (reason: "EMC handled by supplier") — needs safety review' in c


# ---------------------------------------------------------------- CSV


def parse_csv(text, delimiter=","):
    return list(csv.DictReader(io.StringIO(text), delimiter=delimiter))


def test_csv_written_with_bom_and_crlf(scenarios, tmp_path):
    p = write_outputs(scenarios["pr1"], tmp_path)["csv"]
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.split(b"\r\n")[0].decode("utf-8-sig") == ",".join(CSV_COLUMNS)
    assert b"\r\n" in raw and b"\n\n" not in raw


def test_csv_one_row_per_evidence_item_and_every_clause(scenarios):
    d = scenarios["pr1"].to_dict()
    rows = parse_csv(render_csv(d))
    n_evidence = sum(max(1, len(c["evidence"])) for c in d["clauses"])
    assert len(rows) == n_evidence
    assert {r["clause"] for r in rows} == {c["id"] for c in d["clauses"]}
    sfb = [r for r in rows if r["clause"] == "4.2" and r["evidence_type"] == "speed_field_bands"]
    assert len(sfb) == 1
    assert sfb[0]["result"] == "fail" and sfb[0]["trust"] == "analytic" and sfb[0]["status"] == "FAIL"
    assert sfb[0]["detail"] == "no protective field covers 1.2–1.3 m/s"
    assert sfb[0]["source"] == "Technical file TF-02 §3.1"
    assert sfb[0]["report_date"] == "2026-12-20T12:00:00+00:00"
    na = next(r for r in rows if r["clause"] == "4.10")
    assert na["status"] == "N/A" and na["evidence_type"] == "" and na["notes"] == "N/A: No towing function"
    exc = next(r for r in rows if r["clause"] == "A")
    assert exc["notes"].startswith("Exception: Operating zones")
    test_row = next(r for r in rows if r["name"] == "tests.test_braking::test_stop_inside_field" and r["clause"] == "4.2")
    assert test_row["duration_s"] == "0.01"


def test_csv_semicolon_delimiter(scenarios):
    text = render_csv(scenarios["baseline"].to_dict(), delimiter=";")
    assert text.split("\r\n")[0] == ";".join(CSV_COLUMNS)
    assert len(parse_csv(text, ";")[0]) == len(CSV_COLUMNS)


def test_csv_formula_injection_escaped(tmp_path):
    cases = team_cases(1.0) + [("tests.test_x", "=HYPERLINK(\"http://x\")", "failed", ["4.5"], "-1+1")]
    d = run(make_repo(tmp_path, cases=cases)).to_dict()
    row = next(r for r in parse_csv(render_csv(d)) if r["clause"] == "4.5")
    assert row["name"] == 'tests.test_x::=HYPERLINK("http://x")'  # doesn't start with "=": untouched
    assert row["detail"] == "'-1+1"


# ---------------------------------------------------------------- HTML


class _Checker(HTMLParser):
    VOID = {"meta", "br", "link", "img", "input", "hr"}

    def __init__(self):
        super().__init__()
        self.stack, self.errors, self.rows, self.tightest, self.bad_bands = [], [], [], 0, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr" and "row" in (a.get("class") or "").split():
            self.rows.append(a.get("data-clause"))
        if tag == "tr" and a.get("class") == "tightest":
            self.tightest += 1
        if tag == "tr" and a.get("class") == "bad":
            self.bad_bands += 1
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unexpected </{tag}>, open: {self.stack[-3:]}")
        else:
            self.stack.pop()


def check_html(html):
    p = _Checker()
    p.feed(html)
    assert p.errors == [] and p.stack == []
    return p


@pytest.mark.parametrize("name", ["baseline", "pr1", "pr2"])
def test_html_self_contained_and_well_formed(scenarios, name):
    html = render_html(scenarios[name].to_dict())
    check_html(html)
    assert "<link" not in html and "<script src" not in html and "@import" not in html and "url(" not in html
    assert "http://" not in html and "https://" not in html
    assert "@media print" in html


def test_html_table_has_every_catalogue_clause_plus_subclauses(tmp_path):
    cases = team_cases(1.0) + [("tests.test_rear", "test_rear_field", "passed", ["4.8.2"], "")]
    d = run(make_repo(tmp_path, cases=cases)).to_dict()
    p = check_html(render_html(d))
    assert p.rows == [c["id"] for c in d["clauses"]]
    assert set(load_catalogue().clauses) <= set(p.rows)
    assert p.rows.index("4.8.2") == p.rows.index("4.8") + 1


def test_html_header_and_sections_in_order(scenarios):
    html = render_html(scenarios["pr1"].to_dict())
    for frag in ["Pre-assessment evidence — not a certification.", "PalletRunner 600", "pallet mover",
                 "600 kg max", "automatic 1.3 m/s · manual 0.5 m/s", "source: Technical file TF-02 §3.1",
                 "front: safety laser scanner, PLd", "ISO 3691-4:2023",
                 "Declared with exceptions:</b>", "A (Operating zones prepared by site integrator per handover doc HD-01)",
                 "abc123", "feature/speed", "2026-12-20 12:00 UTC"]:
        assert frag in html, frag
    order = ["<h2>Summary", "<h2>Regressed since main (2)", "<h2>Needs review: applicability changed",
             "<h2>Clauses", "<h2>No evidence yet (15)"]
    positions = [html.index(o) for o in order]
    assert positions == sorted(positions)
    assert "speed_field_bands: pass → fail — no protective field covers 1.2–1.3 m/s" in html


def test_html_gap_rows_and_todo_groups(scenarios):
    html = render_html(scenarios["baseline"].to_dict())
    assert html.count("No evidence yet</td>") == 15
    for group in ("<b>hardware (", "<b>document (", "<b>sim ("):
        assert group in html
    assert 'class="row is-gap"' in html


def test_html_band_table_tightest_highlighted(scenarios):
    p = check_html(render_html(scenarios["baseline"].to_dict()))
    assert p.tightest == 2 and p.bad_bands == 0      # 4.2 and 4.8 each show the band table
    html = render_html(scenarios["baseline"].to_dict())
    assert "Required stopping distance" in html and "0.031 m" in html and "1.319 m" in html


def test_html_band_table_shows_uncovered_range_as_row(scenarios):
    p = check_html(render_html(scenarios["pr1"].to_dict()))
    assert p.bad_bands == 0  # band rows themselves are fine...
    html = render_html(scenarios["pr1"].to_dict())
    assert html.count('<tr class="bad gap">') == 2  # ...the 1.2–1.3 m/s gap row appears in 4.2 and 4.8
    assert "1.2–1.3 m/s</td>" in html


def test_html_lowest_trust_and_legend(scenarios):
    d = scenarios["baseline"].to_dict()
    lowest = {c["id"]: c["lowest_trust"] for c in d["clauses"]}
    assert lowest["4.2"] == "analytic" and lowest["4.3"] == "config" and lowest["6"] == "document"
    assert lowest["4.4"] is None
    html = render_html(d)
    assert "<dt>analytic</dt><dd>calculated from declared values, not measured</dd>" in html


def test_html_escapes_untrusted_text(tmp_path):
    cases = team_cases(1.0) + [("tests.x", "test_<script>alert(1)</script>", "failed", ["4.5"], "<img src=x>")]
    html = render_html(run(make_repo(tmp_path, cases=cases)).to_dict())
    assert "<script>alert(1)" not in html and "<img src=x>" not in html
    assert "&lt;script&gt;" in html


def test_html_file_links_when_base_given(scenarios):
    html = render_html(scenarios["baseline"].to_dict(), file_url_base="https://github.com/acme/amr/blob/abc123/")
    assert 'href="https://github.com/acme/amr/blob/abc123/config/nav2_params.yaml"' in html



def test_comment_groups_only_identical_evidence_changes(scenarios):
    d = scenarios["pr1"].to_dict()
    # Make 4.8's evidence changes differ from 4.2's: they must no longer share an entry.
    ch48 = next(ch for ch in d["changes"] if ch["clause"] == "4.8")
    ch48["evidence_changes"] = ch48["evidence_changes"][:1]
    c = render_comment(d)
    assert "- **4.2** Braking system: NEEDS_HARDWARE → FAIL" in c
    assert "- **4.8** Protective devices: NEEDS_HARDWARE → FAIL" in c


def test_comment_strips_runner_prefixes():
    from foretell.format import clean_failure_line
    assert clean_failure_line("AssertionError: stopping distance 1.467 m") == "stopping distance 1.467 m"
    assert clean_failure_line("assert 1.467 <= 1.35") == "1.467 <= 1.35"
    assert clean_failure_line("Failure: field too short") == "field too short"
    assert clean_failure_line("E   AssertionError: x") == "x"
    assert clean_failure_line("RuntimeError: fixture broke") == "RuntimeError: fixture broke"
    assert clean_failure_line("AssertionError:") == "AssertionError:"


def test_report_keeps_full_failure_text_and_shows_fixes(scenarios):
    html = render_html(scenarios["pr1"].to_dict())
    assert "AssertionError: stopping distance 1.467 m exceeds field 1.35 m" in html
    assert "Fix: add a field set for 1.2–1.3 m/s with stop field ≥ 1.52 m, or keep max speed ≤ 1.2 m/s" in html
    assert "a new field set needs ≥ 1.52 m" in html
    assert "<th>Field supports up to</th>" in html and "1.21 m/s</td>" in html
    assert "Foretell check failed:" in html and "Merge blocked" not in html



# ---------------------------------------------------------------- headline when evidence is missing

from foretell.report import headline, render_terminal  # noqa: E402


def _summary_rows(statuses):
    return [{"id": str(i), "is_subclause": False, "status": st} for i, st in enumerate(statuses)]


def _d(statuses):
    return {"clauses": _summary_rows(statuses), "regressed_count": 0, "exit_code": 0}


def test_headline_all_applicable_clauses_gap_after_init():
    assert headline(_d(["GAP"] * 24)) == "⚠️ No evidence yet for 24 clauses — add evidence in foretell.yaml"
    # N/A and exceptions don't count as applicable evidence gaps
    assert headline(_d(["GAP"] * 22 + ["N/A", "EXCEPTION"])) == \
        "⚠️ No evidence yet for 22 clauses — add evidence in foretell.yaml"


def test_headline_some_gaps_no_failures():
    assert headline(_d(["PASS"] + ["GAP"] * 15)) == "✅ No failing clauses · 15 clauses have no evidence yet"
    assert headline(_d(["PASS", "GAP"])) == "✅ No failing clauses · 1 clause has no evidence yet"
    assert headline(_d(["PASS", "DOC", "N/A"])) == "✅ No failing clauses"


def test_gap_headlines_in_all_outputs(scenarios, tmp_path):
    from foretell.config import load_config
    from foretell.engine import evaluate
    from foretell.init import starter_config
    from foretell.catalogue import load_catalogue
    (tmp_path / "foretell.yaml").write_text(starter_config(load_catalogue()), encoding="utf-8")
    fresh = evaluate(load_config(tmp_path / "foretell.yaml"), tmp_path, git={"commit": None, "branch": None}).to_dict()
    want = "⚠️ No evidence yet for 24 clauses — add evidence in foretell.yaml"
    assert fresh["exit_code"] == 0
    assert f"### {want}" in render_comment(fresh)
    assert render_terminal(fresh, quiet=True).startswith(f"foretell: {want} — exit 0")
    assert f'<p class="verdict">{want}</p>' in render_html(fresh)

    base = scenarios["baseline"].to_dict()
    want = "✅ No failing clauses · 15 clauses have no evidence yet"
    assert f"### {want}" in render_comment(base)
    assert render_terminal(base, quiet=True).startswith(f"foretell: {want} — exit 0")
    assert f'<p class="verdict">{want}</p>' in render_html(base)
