"""Command line: `sidecar validate` and `sidecar stamp`."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .core import HASH_ALGORITHMS, SPEC_VERSION, stamp, validate_file


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sidecar", description=f"Agentic Sidecar tools (spec {SPEC_VERSION})")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="check sidecars against the schema and spec rules")
    v.add_argument("sidecars", nargs="+")
    v.add_argument("--check-parent", choices=["none", "quick", "full"], default="none",
                   help="none: sidecar only. quick: size+mtime. full: also re-hash the parent.")
    v.add_argument("--strict", action="store_true", help="treat warnings as failures")
    v.add_argument("--json", action="store_true", help="machine-readable output")

    s = sub.add_parser("stamp", help="create or refresh a sidecar's identity block (maintainer job)")
    s.add_argument("parents", nargs="+")
    s.add_argument("--algorithm", choices=HASH_ALGORITHMS, default="sha256")
    s.add_argument("--mime-type")
    s.add_argument("--prune-stale", action="store_true", help="drop inspections made against an older hash")

    args = ap.parse_args(argv)

    if args.cmd == "validate":
        failed = False
        report = {}
        for path in args.sidecars:
            findings = validate_file(path, args.check_parent)
            bad = any(f.level == "error" or (args.strict and f.level == "warning") for f in findings)
            failed |= bad
            if args.json:
                report[path] = {"ok": not bad, "findings": [asdict(f) for f in findings]}
            else:
                print(f"{'FAIL' if bad else 'OK  '} {path}")
                for f in findings:
                    print(f"     {f}")
        if args.json:
            json.dump(report, sys.stdout, indent=2)
            print()
        return 1 if failed else 0

    for parent in args.parents:
        side, _ = stamp(parent, args.algorithm, mime_type=args.mime_type, prune_stale=args.prune_stale)
        print(f"stamped {side}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
