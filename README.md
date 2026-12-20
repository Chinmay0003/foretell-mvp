# Foretell

Foretell maps an AMR team's existing test results (JUnit XML) and built-in config checks to ISO 3691-4:2023 clauses. It gates pull requests and produces a clause-by-clause evidence report.

**Pre-assessment evidence — not a certification.**

Status: v0.1 in progress. See [docs/SPEC.md](docs/SPEC.md).

## Development

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv -e ".[test]"
.venv/bin/python -m pytest
```
