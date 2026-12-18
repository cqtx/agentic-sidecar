import copy
import json
import os
import struct
from pathlib import Path

import pytest

from agentic_sidecar import (
    hash_file, parent_path_for, sidecar_path_for, stamp, validate, validate_file,
)
from agentic_sidecar.cli import main

EXAMPLE = Path(__file__).parent.parent / "examples" / "invoice" / "invoice-scan.txt.meta.json"


def codes(findings, level=None):
    return [f.code for f in findings if level is None or f.level == level]


@pytest.fixture
def pair(tmp_path):
    parent = tmp_path / "photo.jpg"
    parent.write_bytes(b"fake jpeg bytes")
    side, doc = stamp(parent)
    return parent, side, doc


def add_inspection(side, doc, **extra):
    insp = {"id": "p1", "inspector": {"name": "t"}, "created_at": "2026-12-17T00:00:00Z",
            "parent_hash": doc["identity"]["hash"]["value"], **extra}
    doc["inspections"].append(insp)
    side.write_text(json.dumps(doc))
    return insp


# ---- naming (fix #2) ------------------------------------------------------------

def test_sidecar_name_keeps_extension():
    assert sidecar_path_for("a/photo.jpg").name == "photo.jpg.meta.json"
    assert sidecar_path_for("photo.png").name != sidecar_path_for("photo.jpg").name
    assert parent_path_for("x/photo.jpg.meta.json").name == "photo.jpg"


def test_naming_mismatch_is_error(pair, tmp_path):
    _, side, doc = pair
    wrong = tmp_path / "photo.meta.json"
    wrong.write_text(side.read_text())
    assert "naming" in codes(validate_file(wrong), "error")


# ---- schema ---------------------------------------------------------------------

def test_example_is_valid():
    assert codes(validate_file(EXAMPLE), "error") == []


def test_missing_identity_fails():
    doc = json.loads(EXAMPLE.read_text())
    del doc["identity"]
    assert "schema" in codes(validate(doc))


def test_wrong_major_version_fails():
    doc = json.loads(EXAMPLE.read_text())
    doc["spec_version"] = "1.0.0"
    assert "schema" in codes(validate(doc))


def test_embedding_needs_vector_or_file_not_both():
    doc = json.loads(EXAMPLE.read_text())
    emb = doc["inspections"][1]["freeform"]["embeddings"][0]
    emb["file"] = "x.f32"
    assert "schema" in codes(validate(doc))


def test_back_pointer_and_token_fields_are_gone():
    doc = json.loads(EXAMPLE.read_text())
    doc["identity"]["companion_name"] = "x"
    assert "schema" in codes(validate(doc))


# ---- staleness (fix #1, #5) ---------------------------------------------------

def test_fresh_pair_passes_all_modes(pair):
    _, side, _ = pair
    for mode in ("none", "quick", "full"):
        assert codes(validate_file(side, mode), "error") == [], mode


def test_quick_check_catches_size_change(pair):
    parent, side, _ = pair
    st = parent.stat()
    parent.write_bytes(b"changed and longer")
    os.utime(parent, (st.st_atime, st.st_mtime))
    assert "stale" in codes(validate_file(side, "quick"), "error")


def test_full_check_catches_same_size_edit(pair):
    parent, side, _ = pair
    st = parent.stat()
    parent.write_bytes(b"FAKE JPEG BYTES")  # same length
    os.utime(parent, (st.st_atime, st.st_mtime))  # and same mtime
    assert codes(validate_file(side, "quick"), "error") == []  # quick check is fooled
    assert "stale" in codes(validate_file(side, "full"), "error")


def test_full_check_downgrades_mtime_drift(pair):
    parent, side, _ = pair
    os.utime(parent, (0, 0))
    found = validate_file(side, "full")
    assert codes(found, "error") == []
    assert "metadata-drift" in codes(found, "warning")


def test_none_mode_never_touches_parent(pair):
    parent, side, _ = pair
    parent.unlink()
    assert codes(validate_file(side, "none"), "error") == []


def test_restamp_marks_old_inspections_stale_and_prunes(pair):
    parent, side, doc = pair
    add_inspection(side, doc)
    parent.write_bytes(b"new content")
    _, doc2 = stamp(parent)
    assert "stale-inspection" in codes(validate_file(side), "warning")
    _, doc3 = stamp(parent, prune_stale=True)
    assert doc3["inspections"] == []


@pytest.mark.parametrize("algo", ["sha256", "blake3"])
def test_hash_algorithms(pair, algo):
    parent, side, _ = pair
    stamp(parent, algorithm=algo)
    assert json.loads(side.read_text())["identity"]["hash"]["algorithm"] == algo
    assert codes(validate_file(side, "full"), "error") == []


def test_known_sha256(tmp_path):
    f = tmp_path / "abc"
    f.write_bytes(b"abc")
    assert hash_file(f) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


# ---- multiple passes (fix #4) ---------------------------------------------------

def test_duplicate_inspection_ids(pair):
    _, side, doc = pair
    add_inspection(side, doc)
    add_inspection(side, doc)
    assert "duplicate-id" in codes(validate_file(side), "error")


# ---- embeddings (fix #3) --------------------------------------------------------

def test_inline_vector_length_must_match(pair):
    _, side, doc = pair
    add_inspection(side, doc, freeform={"embeddings": [
        {"model": {"name": "m"}, "dimensions": 3, "dtype": "float32", "vector": [1, 2]}]})
    assert "embedding-dims" in codes(validate_file(side), "error")


def test_external_vector_file(pair):
    _, side, doc = pair
    vec = side.with_name("photo.jpg.meta.clip.f32")
    vec.write_bytes(struct.pack("<4f", 1, 2, 3, 4))
    add_inspection(side, doc, freeform={"embeddings": [
        {"model": {"name": "m"}, "dimensions": 4, "dtype": "float32", "file": vec.name}]})
    assert codes(validate_file(side), "error") == []
    vec.write_bytes(b"\0" * 3)
    assert "embedding-file" in codes(validate_file(side), "error")


def test_vector_file_cannot_escape_folder(pair):
    _, side, doc = pair
    add_inspection(side, doc, freeform={"embeddings": [
        {"model": {"name": "m"}, "dimensions": 1, "dtype": "int8", "file": "../x.bin"}]})
    assert "embedding-file" in codes(validate_file(side), "error")


# ---- privacy (fix #7) -----------------------------------------------------------

def test_excerpts_without_privacy_block_warn(pair):
    _, side, doc = pair
    add_inspection(side, doc, content={"excerpts": [{"anchor": "a", "text": "hi"}]})
    assert "privacy" in codes(validate_file(side), "warning")


def test_omit_excerpts_policy_forbids_text(pair):
    _, side, doc = pair
    doc["privacy"] = {"contains_pii": True, "redaction_policy": "omit-excerpts"}
    add_inspection(side, doc, content={"excerpts": [{"anchor": "a", "text": "Jane Doe"}]})
    assert "privacy" in codes(validate_file(side), "error")


def test_pii_unredacted_warns(pair):
    _, side, doc = pair
    doc["privacy"] = {"contains_pii": True, "redaction_policy": "none"}
    add_inspection(side, doc, content={"excerpts": [{"anchor": "a", "text": "Jane Doe"}]})
    assert "privacy" in codes(validate_file(side), "warning")


# ---- trust (fix #8) -------------------------------------------------------------

def test_model_self_scores_warn(pair):
    _, side, doc = pair
    add_inspection(side, doc, semantic={"entities": [
        {"type": "t", "value": "v", "source": "model", "metrics": {"confidence": 0.99}}]})
    assert "self-rated-metric" in codes(validate_file(side), "warning")


def test_ocr_scores_are_fine(pair):
    _, side, doc = pair
    doc["privacy"] = {"contains_pii": False, "redaction_policy": "none"}
    add_inspection(side, doc, content={"excerpts": [
        {"anchor": "a", "text": "x", "source": "ocr", "metrics": {"ocr_mean_word_confidence": 0.9}}]})
    assert validate_file(side) == []


# ---- CLI ------------------------------------------------------------------------

def test_cli_exit_codes(pair, capsys):
    parent, side, doc = pair
    assert main(["validate", str(side)]) == 0
    add_inspection(side, doc, content={"excerpts": [{"anchor": "a", "text": "hi"}]})
    assert main(["validate", str(side)]) == 0
    assert main(["validate", "--strict", str(side)]) == 1
    assert main(["validate", "--json", str(side)]) == 0
    out = capsys.readouterr().out
    assert '"ok": true' in out


def test_cli_stamp(tmp_path, capsys):
    f = tmp_path / "doc.pdf"
    f.write_bytes(b"%PDF-1.7")
    assert main(["stamp", str(f), "--mime-type", "application/pdf"]) == 0
    assert (tmp_path / "doc.pdf.meta.json").exists()


def test_stamp_keeps_mime_type(pair):
    parent, side, _ = pair
    stamp(parent, mime_type="image/jpeg")
    _, doc = stamp(parent)
    assert doc["identity"]["mime_type"] == "image/jpeg"
