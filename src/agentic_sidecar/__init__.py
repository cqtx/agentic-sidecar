"""Agentic Sidecar: agent-facing companion files, spec v0.4."""

from .core import (
    META_SPEC_VERSION,
    REPORT_SPEC_VERSION,
    REPORT_SUFFIX,
    SIDECAR_SUFFIX,
    SPEC_VERSION,
    Finding,
    LockTimeout,
    SidecarError,
    append_inspection,
    canonical_json,
    hash_file,
    hash_rows,
    load_schema,
    parent_path_for,
    prepare_data,
    report_path_for,
    set_report,
    sidecar_lock,
    sidecar_path_for,
    split_legacy,
    stamp,
    validate,
    validate_file,
)
from .inspect import inspect_ai, inspect_file

__version__ = "0.4.0"
__all__ = [
    "META_SPEC_VERSION", "REPORT_SPEC_VERSION", "REPORT_SUFFIX", "SIDECAR_SUFFIX", "SPEC_VERSION",
    "Finding", "LockTimeout", "SidecarError", "append_inspection", "canonical_json", "hash_file", "hash_rows",
    "inspect_ai", "inspect_file", "load_schema", "parent_path_for", "prepare_data", "report_path_for",
    "set_report", "sidecar_lock", "sidecar_path_for", "split_legacy", "stamp", "validate", "validate_file",
]
