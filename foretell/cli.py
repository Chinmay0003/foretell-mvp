"""Command-line interface (spec §6).

Exit codes: 0 = no clause status is in block_on; 1 = a clause status is in block_on;
2 = Foretell could not evaluate (invalid config, missing or unreadable test results, usage errors,
or an unexpected error). A crash must never look like exit 1 ("a clause failed").
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

from . import DISCLAIMER, __version__
from .catalogue import CatalogueError, available_catalogues, load_catalogue
from .config import ROBOT_TYPES, ConfigError, load_config
from .engine import evaluate, load_baseline
from .init import next_steps, starter_config
from .junit import ResultsError
from .baseline import BaselineError, dumps, fetch_baseline, make_baseline, publish_baseline, unchanged
from .github import DEFAULT_AUTHOR, post_sticky_comment
from .report import (COMMENT_MARKER, render_comment, render_error_comment, render_terminal, write_error_outputs,
                     write_outputs)

EXIT_OK, EXIT_BLOCK, EXIT_ERROR = 0, 1, 2

EXIT_CODES_HELP = """\
exit codes:
  0  no clause status is in block_on
  1  a clause status is in block_on (e.g. a clause FAILs and block_on is [fail])
  2  Foretell could not evaluate: invalid foretell.yaml, no test results found for a
     results glob, an unreadable results file, or an unexpected error

""" + DISCLAIMER


class CliError(Exception):
    """A handled error: exit code 2 with a reason and a hint."""

    def __init__(self, reason: str, hint: str | None = None, details: list[str] | None = None):
        super().__init__(reason)
        self.reason, self.hint, self.details = reason, hint, details or []


def _print_err(reason: str, hint: str | None = None, details: list[str] | None = None) -> None:
    print(f"foretell: could not evaluate — {reason}", file=sys.stderr)
    for d in details or []:
        print(f"  - {d}", file=sys.stderr)
    if hint:
        print(f"Check: {hint}", file=sys.stderr)


# ---------------------------------------------------------------- init


def cmd_init(args) -> int:
    path = Path(args.config)
    if path.exists() and not args.force:
        _print_err(f"{path} already exists", "use --force to overwrite it")
        return EXIT_ERROR
    catalogue = load_catalogue(args.standard)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(starter_config(catalogue, model=args.model, robot_type=args.type), encoding="utf-8")
    load_config(path, catalogue)  # the starter file must always validate
    print(next_steps(str(path), catalogue), end="")
    return EXIT_OK


# ---------------------------------------------------------------- evaluate


def _github_file_url_base(commit: str | None) -> str | None:
    server, repo = os.environ.get("GITHUB_SERVER_URL"), os.environ.get("GITHUB_REPOSITORY")
    if server and repo and commit:
        return f"{server}/{repo}/blob/{commit}"
    return None


def _github_run_url() -> str | None:
    server, repo, run = (os.environ.get(k) for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
    if server and repo and run:
        return f"{server}/{repo}/actions/runs/{run}"
    return None


def cmd_evaluate(args) -> int:
    out_dir = Path(args.out)
    try:
        config_path = Path(args.config)
        try:
            config = load_config(config_path)
        except ConfigError as e:
            n = len(e.errors)
            raise CliError(f"{config_path} has {n} problem{'s' if n != 1 else ''}",
                           f"fix {config_path.name} and run `foretell evaluate` locally to check it.",
                           e.errors) from None
        root = config_path.resolve().parent
        baseline_path = Path(args.baseline) if args.baseline else root / ".foretell" / "baseline.json"
        baseline, baseline_warning = load_baseline(baseline_path)
        try:
            report = evaluate(config, root, baseline=baseline)
        except ResultsError as e:
            raise CliError(str(e), e.hint) from None
        if baseline_warning:
            report.warnings.insert(0, baseline_warning)
        d = report.to_dict()
        paths = write_outputs(
            d, out_dir,
            report_url=args.report_url or _github_run_url(),
            csv_delimiter=args.csv_delimiter or config.csv_delimiter,
            file_url_base=args.file_url_base or _github_file_url_base(report.commit))
    except CliError as e:
        write_error_outputs(out_dir, e.reason, e.hint, e.details)
        _print_err(e.reason, e.hint, e.details)
        print(f"foretell: could not evaluate — exit 2 (wrote {out_dir / 'comment.md'})")
        return EXIT_ERROR
    print(render_terminal(d, paths, quiet=args.quiet), end="")
    return report.exit_code


# ---------------------------------------------------------------- baseline update


def cmd_baseline_update(args) -> int:
    report_path, baseline_path = Path(args.report), Path(args.baseline)
    if not report_path.is_file():
        _print_err(f"no report at {report_path}", "run `foretell evaluate` first.")
        return EXIT_ERROR
    new, problem = load_baseline(report_path)
    if new is None:
        _print_err(problem or f"{report_path} is not a Foretell report", "re-run `foretell evaluate`.")
        return EXIT_ERROR

    old, _ = load_baseline(baseline_path)
    if not args.force and unchanged(old, new):
        sha = (old.get("baseline_record") or {}).get("commit") or "unknown commit"
        print(f"Baseline unchanged: results match {baseline_path} (from main at {sha[:7]}). Nothing written.")
        return EXIT_OK
    baseline = make_baseline(new)
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    baseline_path.write_text(dumps(baseline), encoding="utf-8")
    sha = (baseline["baseline_record"].get("commit") or "unknown commit")[:7]
    print(f"Baseline updated: {baseline_path} now holds results from {sha}.")
    return EXIT_OK


def cmd_baseline_fetch(args) -> int:
    try:
        found = fetch_baseline(args.repo, args.branch, args.to, remote=args.remote)
    except BaselineError as e:
        _print_err(str(e), "check that the workflow checked out the repo with actions/checkout.")
        return EXIT_ERROR
    if found:
        print(f"Fetched the baseline from branch {args.branch} to {args.to}.")
    else:
        Path(args.to).unlink(missing_ok=True)
        print(f"No baseline yet: branch {args.branch} doesn't exist on {args.remote}. "
              "The first push to main creates it.")
    return EXIT_OK


def cmd_baseline_publish(args) -> int:
    try:
        _changed, message = publish_baseline(args.repo, args.branch, args.report, remote=args.remote,
                                             report_html=args.report_html, force=args.force)
    except BaselineError as e:
        _print_err(str(e), "the job needs `permissions: contents: write` to push the baseline branch.")
        return EXIT_ERROR
    print(message)
    return EXIT_OK


# ---------------------------------------------------------------- CI helpers


def cmd_ci_comment(args) -> int:
    """Re-render comment.md with the artifact link (written after the upload)."""
    out = Path(args.out)
    report_path = out / "report.json"
    if report_path.is_file():
        d = json.loads(report_path.read_text(encoding="utf-8"))
        (out / "comment.md").write_text(render_comment(d, report_url=args.report_url or None, context=args.context),
                                        encoding="utf-8")
        print(f"Wrote {out / 'comment.md'}" + (f" with link {args.report_url}" if args.report_url else ""))
        return EXIT_OK
    comment = out / "comment.md"
    run_url = _github_run_url()
    if comment.is_file() and run_url:
        # Exit-2 run: keep the error comment and add a link to the logs.
        text = comment.read_text(encoding="utf-8")
        if run_url not in text:
            text = text.replace("\n\n_", f"\n[Workflow run and logs]({run_url})\n\n_", 1)
            comment.write_text(text, encoding="utf-8")
    elif not comment.is_file():
        comment.parent.mkdir(parents=True, exist_ok=True)
        comment.write_text(render_error_comment("Foretell did not run", "see the workflow logs.", run_url=run_url),
                           encoding="utf-8")
    print(f"Kept the error comment in {comment}")
    return EXIT_OK


def cmd_ci_post_comment(args) -> int:
    path = Path(args.comment)
    body = path.read_text(encoding="utf-8") if path.is_file() else render_error_comment(
        "no comment.md was written", "see the workflow logs.", run_url=_github_run_url())
    if not body.lstrip().startswith(COMMENT_MARKER):
        body = f"{COMMENT_MARKER}\n{body}"
    for line in post_sticky_comment(body, author=args.author, summary_only=args.summary_only):
        print(line)
    return EXIT_OK  # posting never fails the job


# ---------------------------------------------------------------- catalogue


def cmd_catalogue(args) -> int:
    cat = load_catalogue(args.standard)
    if args.json:
        print(json.dumps({"standard": cat.standard, "key": cat.name,
                          "clauses": [{"id": c.id, "topic": c.topic, "route": c.route} for c in cat.clauses.values()]},
                         indent=2, ensure_ascii=False))
        return EXIT_OK
    print(f"{cat.standard} ({cat.name}): {len(cat.clauses)} clauses. Short topics only, no text from the standard.")
    print(f"{'clause':<8}{'route':<10}topic")
    for c in cat.clauses.values():
        print(f"{c.id:<8}{c.route:<10}{c.topic}")
    return EXIT_OK


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    fmt = argparse.RawDescriptionHelpFormatter
    p = argparse.ArgumentParser(
        prog="foretell", formatter_class=fmt, epilog=EXIT_CODES_HELP,
        description="Map an AMR team's test results and config checks to ISO 3691-4 clauses.")
    p.add_argument("--version", action="version", version=f"foretell {__version__}")
    p.add_argument("--debug", action="store_true", help="show a traceback on unexpected errors")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    s = sub.add_parser("init", help="write a starter foretell.yaml from the catalogue", formatter_class=fmt,
                       epilog=EXIT_CODES_HELP)
    s.add_argument("--config", default="foretell.yaml", help="where to write it (default: foretell.yaml)")
    s.add_argument("--model", default="CHANGE ME: robot model", help="robot model name")
    s.add_argument("--type", default="other", choices=ROBOT_TYPES, help="robot type (default: other)")
    s.add_argument("--standard", default="iso3691_4_2023", choices=available_catalogues())
    s.add_argument("--force", action="store_true", help="overwrite an existing file")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("evaluate", help="evaluate clauses and write foretell-report/", formatter_class=fmt,
                       epilog=EXIT_CODES_HELP)
    s.add_argument("--config", default="foretell.yaml", help="project config (default: foretell.yaml)")
    s.add_argument("--out", default="foretell-report", help="output folder (default: foretell-report)")
    s.add_argument("--baseline", help="baseline file (default: .foretell/baseline.json next to the config)")
    s.add_argument("--csv-delimiter", choices=[",", ";"], help="overrides csv_delimiter in foretell.yaml")
    s.add_argument("--report-url", help="link to the report artifact, used in comment.md")
    s.add_argument("--file-url-base", help="base URL for file links in the HTML, e.g. .../blob/<sha>")
    s.add_argument("--quiet", action="store_true", help="print only the verdict and exit reason")
    s.set_defaults(func=cmd_evaluate)

    s = sub.add_parser("baseline", help="manage the baseline from main", formatter_class=fmt, epilog=EXIT_CODES_HELP)
    bsub = s.add_subparsers(dest="baseline_command", required=True, metavar="action")
    b = bsub.add_parser("update", help="copy report.json to .foretell/baseline.json if results changed",
                        formatter_class=fmt, epilog=EXIT_CODES_HELP)
    b.add_argument("--report", default="foretell-report/report.json")
    b.add_argument("--baseline", default=".foretell/baseline.json")
    b.add_argument("--force", action="store_true", help="write even if only run details changed")
    b.set_defaults(func=cmd_baseline_update)
    b = bsub.add_parser("fetch", help="CI: copy baseline.json from the baseline branch", formatter_class=fmt,
                        epilog=EXIT_CODES_HELP)
    b.add_argument("--branch", default="foretell-baseline")
    b.add_argument("--remote", default="origin")
    b.add_argument("--repo", default=".", help="git repository (default: current folder)")
    b.add_argument("--to", required=True, help="where to write baseline.json")
    b.set_defaults(func=cmd_baseline_fetch)
    b = bsub.add_parser("publish", help="CI: commit the report to the baseline branch if results changed",
                        formatter_class=fmt, epilog=EXIT_CODES_HELP)
    b.add_argument("--branch", default="foretell-baseline")
    b.add_argument("--remote", default="origin")
    b.add_argument("--repo", default=".")
    b.add_argument("--report", default="foretell-report/report.json")
    b.add_argument("--report-html", help="also publish this report as index.html (for GitHub Pages)")
    b.add_argument("--force", action="store_true")
    b.set_defaults(func=cmd_baseline_publish)

    s = sub.add_parser("ci", help="CI helpers used by the GitHub action", formatter_class=fmt, epilog=EXIT_CODES_HELP)
    csub = s.add_subparsers(dest="ci_command", required=True, metavar="action")
    c = csub.add_parser("comment", help="re-render comment.md with the report artifact link", formatter_class=fmt)
    c.add_argument("--out", default="foretell-report")
    c.add_argument("--report-url", default="")
    c.add_argument("--context", choices=["pr", "main"], default="pr")
    c.set_defaults(func=cmd_ci_comment)
    c = csub.add_parser("post-comment", help="post or update the sticky PR comment; never fails the job",
                        formatter_class=fmt)
    c.add_argument("--comment", default="foretell-report/comment.md")
    c.add_argument("--author", default=DEFAULT_AUTHOR, help="account that posts the comment")
    c.add_argument("--summary-only", action="store_true", help="only write the job summary (main branch)")
    c.set_defaults(func=cmd_ci_post_comment)

    s = sub.add_parser("catalogue", help="print clauses and routes", formatter_class=fmt, epilog=EXIT_CODES_HELP)
    s.add_argument("--standard", default="iso3691_4_2023", choices=available_catalogues())
    s.add_argument("--json", action="store_true", help="print JSON instead of a table")
    s.set_defaults(func=cmd_catalogue)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)  # usage errors exit 2 (argparse)
    try:
        return args.func(args)
    except (CatalogueError, ConfigError) as e:
        _print_err(str(e))
        return EXIT_ERROR
    except Exception as e:  # never let a crash exit 1, which means "a clause failed"
        reason = f"internal error: {type(e).__name__}: {e}"
        hint = "re-run with --debug and report the issue."
        if args.command == "evaluate":
            write_error_outputs(Path(args.out), reason, hint)
        _print_err(reason, hint)
        if args.debug:
            traceback.print_exc()
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
