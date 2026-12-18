"""Agentic Sidecar: agent-facing companion files, spec v0.2."""

from .core import (
    SPEC_VERSION,
    SIDECAR_SUFFIX,
    Finding,
    LockTimeout,
    SidecarError,
    append_inspection,
    hash_file,
    load_schema,
    parent_path_for,
    sidecar_lock,
    sidecar_path_for,
    stamp,
    validate,
    validate_file,
)

__version__ = "0.2.2"
__all__ = [
    "SPEC_VERSION", "SIDECAR_SUFFIX", "Finding", "LockTimeout", "SidecarError", "append_inspection", "sidecar_lock", "hash_file", "load_schema",
    "parent_path_for", "sidecar_path_for", "stamp", "validate", "validate_file",
]
