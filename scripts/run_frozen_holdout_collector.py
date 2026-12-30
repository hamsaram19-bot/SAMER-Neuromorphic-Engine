#!/usr/bin/env python3
"""Run the immutable holdout collector with its manifest-pinned commit identity.

GitHub reserves GITHUB_SHA in workflow configuration. This launcher maps the
explicit HOLDOUT_FROZEN_COMMIT_SHA into the child Python process only, leaving
the runner's default environment untouched.
"""
from __future__ import annotations

import os
import re
import runpy
import sys
from pathlib import Path


def frozen_commit_sha() -> str:
    value = os.environ.get("HOLDOUT_FROZEN_COMMIT_SHA", "").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise SystemExit("HOLDOUT_FROZEN_COMMIT_SHA must be an exact 40-character lowercase commit SHA")
    return value


def run_collector(source_path: str) -> None:
    source = Path(source_path).resolve()
    if not source.is_file():
        raise SystemExit("Frozen holdout collector source file is missing")
    os.environ["GITHUB_SHA"] = frozen_commit_sha()
    sys.argv = [str(source)]
    runpy.run_path(str(source), run_name="__main__")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: run_frozen_holdout_collector.py <frozen collector path>")
    run_collector(sys.argv[1])


if __name__ == "__main__":
    main()
