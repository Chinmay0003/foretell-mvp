"""Command-line entry point. Commands are implemented in step 4 (spec §6)."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    print("foretell: CLI not implemented yet (build step 4).", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
