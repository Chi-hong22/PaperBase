#!/usr/bin/env python3
"""Batch ingest helper script.

Thin wrapper forwarding batch files to `paperbase ingest --batch`.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def _detect_base_dir(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    cwd = Path.cwd()
    if (cwd / "library").is_dir():
        return cwd
    if (cwd.parent / "library").is_dir():
        return cwd.parent
    return Path(__file__).resolve().parents[3]


def build_command(
    batch_file: Path,
    extra_args: list[str] | None = None,
    *,
    base_dir: Path | None = None,
) -> list[str]:
    cmd = ["uv", "run", "paperbase"]
    if base_dir is not None:
        cmd.extend(["--base-dir", str(base_dir)])
    cmd.extend(["ingest", "--batch", str(batch_file)])
    forwarded = list(extra_args or [])
    if "--no-graph" not in forwarded and "--headless-graph" not in forwarded:
        forwarded.append("--no-graph")
    cmd.extend(forwarded)
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Forward a batch file to `paperbase ingest --batch`."
    )
    parser.add_argument("batch_file", type=Path, help="Path to batch targets file")
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=None,
        help="PaperBase library root directory",
    )
    args, extra_args = parser.parse_known_args(argv)

    if not args.batch_file.is_file():
        print(f"文件不存在: {args.batch_file}", file=sys.stderr)
        return 1

    base_dir = _detect_base_dir(args.base_dir)
    cmd = build_command(args.batch_file.resolve(), extra_args, base_dir=base_dir)
    completed = subprocess.run(cmd, cwd=base_dir, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
