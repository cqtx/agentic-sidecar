"""Command line: `sidecar inspect | stamp | add-inspection | set-report | split | validate`."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict

from .core import (
    HASH_ALGORITHMS, SPEC_VERSION, SidecarError, append_inspection, set_report, split_legacy, stamp, validate_file,
)
from .inspect import AI_ID, BASIC_ID, DEFAULT_MODEL, MAX_EXCERPTS, inspect_ai, inspect_file, iter_files


def _err(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)


def _why(e: OSError | SidecarError) -> str:
    return (e.strerror or str(e)) if isinstance(e, OSError) else str(e)


def _positive(value: str) -> int:
    n = int(value)
    if n < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return n


def _describe(doc: dict) -> str:
    """One line for the terminal, e.g. `application/pdf, 3 pages, 3 excerpts`."""
    c = doc.get("container", {})
    basic = next(i for i in doc["inspections"] if i["id"] == BASIC_ID)
    parts = [doc["identity"].get("mime_type", "unknown type")]
    if "dimensions" in c:
        parts.append(f"{c['dimensions']['width']}x{c['dimensions']['height']}")
    if "page_count" in c:
        parts.append(f"{c['page_count']} page(s)")
    parts.append(f"{len(basic.get('content', {}).get('excerpts', []))} excerpt(s)")
    return ", ".join(parts)


def _inspect(args: argparse.Namespace) -> int:
    failed, no_privacy, count = False, 0, 0
    for path in iter_files(args.paths, args.recursive):  # one bad file must not stop the batch
        count += 1
        try:
            side, doc = inspect_file(path, args.max_excerpts, args.pii, args.algorithm)
            print(f"inspected {path}: {_describe(doc)}")
            no_privacy += "privacy" not in doc and any(
                e.get("text") for i in doc["inspections"] for e in i.get("content", {}).get("excerpts", []))
            if args.ai:
                _, doc = inspect_ai(path, args.model)
                print(f"  summary: {next(i for i in doc['inspections'] if i['id'] == AI_ID)['content']['summary']}")
        except (OSError, SidecarError) as e:
            failed = True
            _err(f"{path}: {_why(e)}")
    if not count:
        _err("no files to inspect")
        return 1
    if no_privacy:
        print(f"note: {no_privacy} sidecar(s) hold text samples and don't say whether the file has personal data. "
              "Run again with --pii (stores no text) or --no-pii.")
    return 1 if failed else 0


def _load_json(path: str):
    """Read a JSON file (or - for stdin). Prints one line and returns None on failure."""
    try:
        raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        return json.loads(raw)
    except json.JSONDecodeError as e:
        _err(f"{path} is not valid JSON: {e}")
    except OSError as e:
        _err(f"{e.filename or path}: {e.strerror or e}")
    return None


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

    n = sub.add_parser("inspect", help="stamp files and fill in the basics: type, dimensions or pages, text samples")
    n.add_argument("paths", nargs="+", help="files or folders (sidecars in a folder are skipped)")
    n.add_argument("-r", "--recursive", action="store_true", help="go into subfolders")
    n.add_argument("--max-excerpts", type=_positive, default=MAX_EXCERPTS, metavar="N",
                   help=f"text samples to store per file, up to 1000 characters each (default {MAX_EXCERPTS})")
    n.add_argument("--algorithm", choices=HASH_ALGORITHMS, help="default: what the sidecar uses, else sha256")
    pii = n.add_mutually_exclusive_group()
    pii.add_argument("--pii", action="store_true", default=None, help="the files hold personal data: store no text")
    pii.add_argument("--no-pii", dest="pii", action="store_false", help="the files hold no personal data")
    n.add_argument("--ai", action="store_true",
                   help="also add a summary, language and tags. SENDS FILE CONTENT to the Claude API")
    n.add_argument("--model", default=os.environ.get("SIDECAR_AI_MODEL", DEFAULT_MODEL),
                   help=f"for --ai (default {DEFAULT_MODEL}, or $SIDECAR_AI_MODEL)")

    d = sub.add_parser("set-report", help="create or replace a file's .report.json from a JSON file")
    d.add_argument("target", help="the parent file (the report)")
    d.add_argument("report", help="JSON file with the rows, fields and privacy record, or - for stdin")
    d.add_argument("--algorithm", choices=HASH_ALGORITHMS, default="sha256")

    p = sub.add_parser("split", help="move the data section of 0.3 sidecars into .report.json files")
    p.add_argument("targets", nargs="+", help="parent files or their .meta.json")
    p.add_argument("--audience", help="who the copy is for, when the old data section doesn't say")

    a = sub.add_parser("add-inspection", help="append one inspection safely (locked, atomic, validated)")
    a.add_argument("target", help="the parent file or its sidecar")
    a.add_argument("inspection", help="JSON file holding one inspection object, or - for stdin")
    a.add_argument("--allow-stale", action="store_true",
                   help="keep it even if parent_hash is not the current hash (it will show as stale)")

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

    if args.cmd == "inspect":
        return _inspect(args)

    if args.cmd == "stamp":
        failed = False
        for parent in args.parents:  # one bad path must not stop the batch
            try:
                side, _ = stamp(parent, args.algorithm, mime_type=args.mime_type, prune_stale=args.prune_stale)
                print(f"stamped {side}")
            except (OSError, SidecarError) as e:
                failed = True
                _err(f"{parent}: {_why(e)}")
        return 1 if failed else 0

    if args.cmd == "set-report":
        report = _load_json(args.report)
        if report is None:
            return 1
        try:
            side, _ = set_report(args.target, report, args.algorithm)
        except (OSError, SidecarError) as e:
            _err(f"{args.target}: {_why(e)}")
            return 1
        print(f"wrote {side}")
        return 0

    if args.cmd == "split":
        failed = False
        for target in args.targets:
            try:
                side, report_side = split_legacy(target, args.audience)
                print(f"split {side} -> {report_side}")
            except (OSError, SidecarError) as e:
                failed = True
                _err(f"{target}: {_why(e)}")
        return 1 if failed else 0

    try:
        raw = sys.stdin.read() if args.inspection == "-" else open(args.inspection, encoding="utf-8").read()
        inspection = json.loads(raw)
        side, _ = append_inspection(args.target, inspection, allow_stale=args.allow_stale)
    except json.JSONDecodeError as e:
        _err(f"inspection is not valid JSON: {e}")
        return 1
    except OSError as e:
        _err(f"{e.filename or args.inspection}: {e.strerror or e}")
        return 1
    except SidecarError as e:
        _err(str(e))
        return 1
    print(f"appended {inspection.get('id')} to {side}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
