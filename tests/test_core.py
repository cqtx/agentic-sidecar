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


# ---- v0.2.1: issue #1 (schema id) ---------------------------------------------

def test_stamp_writes_no_unfetchable_schema_url(pair):
    _, _, doc = pair
    assert "$schema" not in doc
    from agentic_sidecar.core import load_schema
    assert load_schema()["$id"].startswith("urn:")


def test_restamp_drops_legacy_url_keeps_user_hint(pair):
    from agentic_sidecar.core import LEGACY_SCHEMA_URLS
    parent, side, doc = pair
    doc["$schema"] = next(iter(LEGACY_SCHEMA_URLS))
    side.write_text(json.dumps(doc))
    assert "$schema" not in stamp(parent)[1]
    doc = json.loads(side.read_text())
    doc["$schema"] = "./sidecar-0.2.schema.json"
    side.write_text(json.dumps(doc))
    assert stamp(parent)[1]["$schema"] == "./sidecar-0.2.schema.json"


def test_v020_sidecars_still_valid():
    doc = json.loads(EXAMPLE.read_text())
    doc["spec_version"] = "0.2.0"
    assert codes(validate(doc), "error") == []


# ---- v0.2.1: issue #2 (concurrent writers) -----------------------------------

from agentic_sidecar import SidecarError, LockTimeout, append_inspection, sidecar_lock  # noqa: E402


def _insp(doc, i):
    return {"id": f"p{i}", "inspector": {"name": "t"}, "created_at": "2026-12-17T00:00:00Z",
            "parent_hash": doc["identity"]["hash"]["value"]}


def test_concurrent_appends_lose_nothing(pair):
    from concurrent.futures import ThreadPoolExecutor
    _, side, doc = pair
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda i: append_inspection(side, _insp(doc, i)), range(40)))
    ids = {i["id"] for i in json.loads(side.read_text())["inspections"]}
    assert ids == {f"p{i}" for i in range(40)}
    assert not list(side.parent.glob("*.lock")) and not list(side.parent.glob("*.tmp"))


def test_restamp_during_appends_keeps_passes(pair):
    from concurrent.futures import ThreadPoolExecutor
    parent, side, doc = pair
    def work(i):
        if i % 5 == 0:
            stamp(parent)
        else:
            append_inspection(parent, _insp(doc, i))
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(work, range(30)))
    ids = {i["id"] for i in json.loads(side.read_text())["inspections"]}
    assert ids == {f"p{i}" for i in range(30) if i % 5}


def test_append_refuses_stale_hash(pair):
    parent, side, doc = pair
    old = _insp(doc, 1)
    parent.write_bytes(b"edited")
    stamp(parent)
    with pytest.raises(SidecarError, match="parent changed"):
        append_inspection(side, old)
    append_inspection(side, old, allow_stale=True)
    assert "stale-inspection" in codes(validate_file(side), "warning")


def test_append_refuses_duplicate_invalid_and_missing(pair, tmp_path):
    _, side, doc = pair
    append_inspection(side, _insp(doc, 1))
    with pytest.raises(SidecarError, match="already exists"):
        append_inspection(side, _insp(doc, 1))
    bad = _insp(doc, 2) | {"surprise": True}
    with pytest.raises(SidecarError, match="invalid"):
        append_inspection(side, bad)
    with pytest.raises(SidecarError, match="stamp"):
        append_inspection(tmp_path / "nothing.bin", _insp(doc, 3))


def test_lock_times_out_and_breaks_stale_lock(pair):
    import os, time
    from agentic_sidecar import core
    _, side, _ = pair
    with sidecar_lock(side):
        with pytest.raises(LockTimeout):
            with sidecar_lock(side, timeout=0.2):
                pass
    lock = side.with_name(side.name + ".lock")
    lock.write_text("123")
    old = time.time() - core.LOCK_STALE_S - 5
    os.utime(lock, (old, old))
    with sidecar_lock(side, timeout=0.2):
        pass
    assert not lock.exists()


def test_cli_add_inspection(pair, tmp_path, capsys):
    _, side, doc = pair
    f = tmp_path / "insp.json"
    f.write_text(json.dumps(_insp(doc, 9)))
    assert main(["add-inspection", str(side), str(f)]) == 0
    assert main(["add-inspection", str(side), str(f)]) == 1
    assert "already exists" in capsys.readouterr().err


# ---- v0.2.1: issue #4 (nits) ---------------------------------------------------

@pytest.mark.parametrize("dtype,size", [("float64", 8), ("bfloat16", 2)])
def test_more_dtypes(pair, dtype, size):
    _, side, doc = pair
    vec = side.with_name("photo.jpg.meta.e.bin")
    vec.write_bytes(b"\0" * 3 * size)
    add_inspection(side, doc, freeform={"embeddings": [
        {"model": {"name": "m"}, "dimensions": 3, "dtype": dtype, "file": vec.name}]})
    assert codes(validate_file(side), "error") == []


def test_unknown_dtype_is_clean_finding(pair):
    _, side, doc = pair
    add_inspection(side, doc, freeform={"embeddings": [
        {"model": {"name": "m"}, "dimensions": 1, "dtype": "uint4", "vector": [1]}]})
    assert "schema" in codes(validate_file(side), "error")


def test_cli_stamp_directory_and_missing_continue_batch(tmp_path, capsys):
    good = tmp_path / "ok.txt"
    good.write_text("x")
    rc = main(["stamp", str(tmp_path), str(tmp_path / "missing.txt"), str(good)])
    captured = capsys.readouterr()
    assert rc == 1
    assert "is a directory" in captured.err and "No such file" in captured.err
    assert "Traceback" not in captured.err
    assert (tmp_path / "ok.txt.meta.json").exists()


def test_schema_dtypes_match_validator():
    from agentic_sidecar.core import DTYPE_SIZES, load_schema
    assert set(load_schema()["$defs"]["embedding"]["properties"]["dtype"]["enum"]) == set(DTYPE_SIZES)


# ---- v0.2.2: issue #7 (no hashing inside the lock) ----------------------------

def test_stamp_hashes_before_taking_lock(pair, monkeypatch):
    from agentic_sidecar import core
    parent, side, _ = pair
    lock = side.with_name(side.name + core.LOCK_SUFFIX)
    real = core.hash_file
    seen = []
    def spy(path, algorithm="sha256"):
        seen.append(lock.exists())
        return real(path, algorithm)
    monkeypatch.setattr(core, "hash_file", spy)
    stamp(parent)
    assert seen == [False]


def test_slow_hash_does_not_block_other_writers(pair, monkeypatch):
    import threading, time
    from agentic_sidecar import core
    parent, side, doc = pair
    real = core.hash_file
    started = threading.Event()
    def slow(path, algorithm="sha256"):
        started.set()
        time.sleep(1.0)
        return real(path, algorithm)
    monkeypatch.setattr(core, "hash_file", slow)
    t = threading.Thread(target=stamp, args=(parent,))
    t.start()
    started.wait()
    t0 = time.monotonic()
    append_inspection(side, _insp(doc, 77))  # must not wait for the hash
    assert time.monotonic() - t0 < 0.5
    t.join()
    assert "p77" in {i["id"] for i in json.loads(side.read_text())["inspections"]}


def test_stamp_refuses_parent_changing_mid_hash(pair, monkeypatch):
    from agentic_sidecar import core
    parent, side, _ = pair
    before = side.read_text()
    real = core.hash_file
    def edit_during(path, algorithm="sha256"):
        digest = real(path, algorithm)
        Path(path).write_bytes(b"edited while hashing, longer")
        return digest
    monkeypatch.setattr(core, "hash_file", edit_during)
    with pytest.raises(SidecarError, match="changed while"):
        stamp(parent)
    assert side.read_text() == before
