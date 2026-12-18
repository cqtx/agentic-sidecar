"""Agentic Sidecar: agent-facing companion files, spec v0.3 (reads 0.2 files)."""

from .core import (
    BASE_SPEC_VERSION,
    SPEC_VERSION,
    SIDECAR_SUFFIX,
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
    set_data,
    sidecar_lock,
    sidecar_path_for,
    stamp,
    validate,
    validate_file,
)

__version__ = "0.3.0"
__all__ = [
    "BASE_SPEC_VERSION", "SPEC_VERSION", "SIDECAR_SUFFIX", "Finding", "LockTimeout", "SidecarError",
    "append_inspection", "canonical_json", "hash_file", "hash_rows", "load_schema", "parent_path_for",
    "prepare_data", "set_data", "sidecar_lock", "sidecar_path_for", "stamp", "validate", "validate_file",
]
