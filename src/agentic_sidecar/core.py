"""Reference implementation for Agentic Sidecar spec v0.2."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any, Iterable, Literal

from jsonschema import Draft202012Validator

SPEC_VERSION = "0.2.0"
SIDECAR_SUFFIX = ".meta.json"
SCHEMA_ID = "https://raw.githubusercontent.com/cqtx/agentic-sidecar/v0.2.0/src/agentic_sidecar/schema/sidecar-0.2.0.schema.json"
HASH_ALGORITHMS = ("sha256", "blake3")
DTYPE_SIZES = {"float32": 4, "float16": 2, "int8": 1}
MTIME_TOLERANCE_S = 2.0  # FAT/exFAT store mtime with 2 s resolution
CHUNK = 1 << 20

CheckParent = Literal["none", "quick", "full"]


# --------------------------------------------------------------------------- paths

def sidecar_path_for(parent: str | os.PathLike) -> Path:
    """photo.jpg -> photo.jpg.meta.json (full parent name is kept, so no collisions)."""
    p = Path(parent)
    return p.with_name(p.name + SIDECAR_SUFFIX)


def parent_path_for(sidecar: str | os.PathLike) -> Path:
    s = Path(sidecar)
    if not s.name.endswith(SIDECAR_SUFFIX) or s.name == SIDECAR_SUFFIX:
        raise ValueError(f"not a sidecar name: {s.name}")
    return s.with_name(s.name[: -len(SIDECAR_SUFFIX)])


# --------------------------------------------------------------------------- hashing

def hash_file(path: str | os.PathLike, algorithm: str = "sha256") -> str:
    if algorithm == "sha256":
        h: Any = hashlib.sha256()
    elif algorithm == "blake3":
        try:
            from blake3 import blake3  # type: ignore
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("blake3 not installed: pip install agentic-sidecar[blake3]") from e
        h = blake3(max_threads=blake3.AUTO)
    else:
        raise ValueError(f"unsupported hash algorithm: {algorithm}")
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------- schema

def load_schema() -> dict:
    text = resources.files("agentic_sidecar").joinpath("schema/sidecar-0.2.0.schema.json").read_text("utf-8")
    return json.loads(text)


_validator: Draft202012Validator | None = None


def _schema_validator() -> Draft202012Validator:
    global _validator
    if _validator is None:
        schema = load_schema()
        Draft202012Validator.check_schema(schema)
        _validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    return _validator


# --------------------------------------------------------------------------- findings

@dataclass(frozen=True)
class Finding:
    level: Literal["error", "warning"]
    code: str
    path: str  # JSON pointer into the sidecar, "" for the whole file
    message: str

    def __str__(self) -> str:
        loc = self.path or "/"
        return f"{self.level.upper():7} {self.code:22} {loc}: {self.message}"


def _ptr(parts: Iterable[Any]) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# --------------------------------------------------------------------------- validation

def validate(
    doc: dict,
    sidecar_path: str | os.PathLike | None = None,
    check_parent: CheckParent = "none",
) -> list[Finding]:
    """Validate a parsed sidecar. Errors mean invalid or stale; warnings are advice.

    check_parent:
      none  - sidecar only, no parent access (what most agents should do).
      quick - compare parent size and mtime with identity (cheap, no hashing).
      full  - also recompute the parent hash (maintainer/CI use).
    """
    findings: list[Finding] = []

    schema_errors = sorted(_schema_validator().iter_errors(doc), key=lambda e: list(e.absolute_path))
    for e in schema_errors:
        findings.append(Finding("error", "schema", _ptr(e.absolute_path), e.message))
    if schema_errors:
        return findings  # semantic checks assume a schema-valid document

    identity = doc["identity"]
    current_hash = identity["hash"]["value"]
    sidecar = Path(sidecar_path) if sidecar_path is not None else None

    # naming rule
    if sidecar is not None:
        expected = identity["parent_name"] + SIDECAR_SUFFIX
        if sidecar.name != expected:
            findings.append(Finding("error", "naming", "/identity/parent_name",
                                    f"sidecar file is '{sidecar.name}', expected '{expected}'"))

    # inspections
    seen: set[str] = set()
    privacy = doc.get("privacy")
    any_excerpt_text = False
    for i, insp in enumerate(doc["inspections"]):
        base = ["inspections", i]
        if insp["id"] in seen:
            findings.append(Finding("error", "duplicate-id", _ptr(base + ["id"]), f"inspection id '{insp['id']}' repeats"))
        seen.add(insp["id"])

        if insp["parent_hash"] != current_hash:
            findings.append(Finding("warning", "stale-inspection", _ptr(base + ["parent_hash"]),
                                    "made against an older version of the parent; ignore its layers"))

        for j, ex in enumerate(insp.get("content", {}).get("excerpts", [])):
            ex_path = base + ["content", "excerpts", j]
            if ex.get("text"):
                any_excerpt_text = True
                if privacy and privacy["redaction_policy"] == "omit-excerpts":
                    findings.append(Finding("error", "privacy", _ptr(ex_path + ["text"]),
                                            "redaction_policy is omit-excerpts but excerpt text is stored"))
            br = ex.get("byte_range")
            if br and br[0] > br[1]:
                findings.append(Finding("error", "byte-range", _ptr(ex_path + ["byte_range"]), "start is after end"))
            findings += _check_metrics(ex, ex_path)

        for j, ent in enumerate(insp.get("semantic", {}).get("entities", [])):
            findings += _check_metrics(ent, base + ["semantic", "entities", j])

        for j, emb in enumerate(insp.get("freeform", {}).get("embeddings", [])):
            findings += _check_embedding(emb, base + ["freeform", "embeddings", j], sidecar)

    if any_excerpt_text and privacy is None:
        findings.append(Finding("warning", "privacy", "/privacy",
                                "excerpts store text but no privacy block declares a redaction policy"))
    if privacy and privacy["contains_pii"] and privacy["redaction_policy"] == "none" and any_excerpt_text:
        findings.append(Finding("warning", "privacy", "/privacy/redaction_policy",
                                "parent contains PII and excerpts are stored unredacted"))

    # parent checks
    if check_parent != "none":
        findings += _check_parent(identity, sidecar, check_parent)

    return findings


def _check_metrics(node: dict, path: list) -> list[Finding]:
    if node.get("source") == "model" and node.get("metrics"):
        return [Finding("warning", "self-rated-metric", _ptr(path + ["metrics"]),
                        "metrics on a model-sourced value look self-rated; keep only machine-measured scores")]
    return []


def _check_embedding(emb: dict, path: list, sidecar: Path | None) -> list[Finding]:
    dims = emb["dimensions"]
    if "vector" in emb:
        if len(emb["vector"]) != dims:
            return [Finding("error", "embedding-dims", _ptr(path + ["vector"]),
                            f"vector has {len(emb['vector'])} values, dimensions says {dims}")]
        return []
    rel = Path(emb["file"])
    if rel.is_absolute() or ".." in rel.parts:
        return [Finding("error", "embedding-file", _ptr(path + ["file"]), "must be a relative path inside the sidecar folder")]
    if sidecar is None:
        return []
    target = sidecar.parent / rel
    if not target.is_file():
        return [Finding("error", "embedding-file", _ptr(path + ["file"]), f"file not found: {rel}")]
    expected = dims * DTYPE_SIZES[emb["dtype"]]
    if target.stat().st_size != expected:
        return [Finding("error", "embedding-file", _ptr(path + ["file"]),
                        f"file is {target.stat().st_size} bytes, expected {expected}")]
    return []


def _check_parent(identity: dict, sidecar: Path | None, mode: CheckParent) -> list[Finding]:
    if sidecar is None:
        return [Finding("error", "parent", "", "cannot check parent without the sidecar's path")]
    parent = sidecar.parent / identity["parent_name"]
    if not parent.is_file():
        return [Finding("error", "parent-missing", "/identity/parent_name", f"parent not found: {parent.name}")]
    st = parent.stat()
    out: list[Finding] = []
    if st.st_size != identity["size_bytes"]:
        out.append(Finding("error", "stale", "/identity/size_bytes",
                           f"parent is {st.st_size} bytes, sidecar says {identity['size_bytes']}"))
    if abs(st.st_mtime - _parse_ts(identity["modified_at"]).timestamp()) > MTIME_TOLERANCE_S:
        out.append(Finding("error", "stale", "/identity/modified_at",
                           f"parent modified {_iso(st.st_mtime)}, sidecar says {identity['modified_at']}"))
    if mode == "full":
        # The hash is authoritative. If it matches, a size/mtime mismatch is only drift
        # (e.g. a git checkout or copy reset the mtime): downgrade to a warning.
        algo = identity["hash"]["algorithm"]
        actual = hash_file(parent, algo)
        if actual != identity["hash"]["value"]:
            out.append(Finding("error", "stale", "/identity/hash/value", f"{algo} of parent does not match"))
        else:
            out = [Finding("warning", "metadata-drift", f.path, f.message + " (hash matches; re-stamp to refresh)")
                   for f in out]
    return out


def validate_file(sidecar_path: str | os.PathLike, check_parent: CheckParent = "none") -> list[Finding]:
    try:
        doc = json.loads(Path(sidecar_path).read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [Finding("error", "read", "", str(e))]
    if not isinstance(doc, dict):
        return [Finding("error", "schema", "", "top level must be an object")]
    return validate(doc, sidecar_path, check_parent)


# --------------------------------------------------------------------------- stamping (maintainer side)

def stamp(
    parent: str | os.PathLike,
    algorithm: str = "sha256",
    stamped_by: dict | None = None,
    mime_type: str | None = None,
    prune_stale: bool = False,
) -> tuple[Path, dict]:
    """Create or refresh a sidecar's identity block. This is the external tool's job, not the agent's.

    Inspections are kept; ones made against an old hash become stale (or are removed with prune_stale).
    """
    parent = Path(parent)
    st = parent.stat()
    side = sidecar_path_for(parent)
    doc: dict = json.loads(side.read_text("utf-8")) if side.exists() else {}

    identity = {
        "parent_name": parent.name,
        **({"mime_type": mime_type} if mime_type else
           ({"mime_type": doc["identity"]["mime_type"]} if doc.get("identity", {}).get("mime_type") else {})),
        "size_bytes": st.st_size,
        "modified_at": _iso(st.st_mtime),
        "hash": {"algorithm": algorithm, "value": hash_file(parent, algorithm)},
        "stamped_at": _iso(datetime.now(timezone.utc).timestamp()),
        "stamped_by": stamped_by or {"name": "agentic-sidecar", "version": SPEC_VERSION},
    }
    inspections = doc.get("inspections", [])
    if prune_stale:
        inspections = [i for i in inspections if i.get("parent_hash") == identity["hash"]["value"]]

    new_doc = {"$schema": SCHEMA_ID, "spec_version": SPEC_VERSION, "identity": identity}
    for key in ("container", "privacy"):
        if key in doc:
            new_doc[key] = doc[key]
    new_doc["inspections"] = inspections
    if "extensions" in doc:
        new_doc["extensions"] = doc["extensions"]

    tmp = side.with_name(side.name + ".tmp")
    tmp.write_text(json.dumps(new_doc, indent=2, ensure_ascii=False) + "\n", "utf-8")
    os.replace(tmp, side)  # atomic swap so readers never see a half-written sidecar
    return side, new_doc
