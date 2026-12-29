"""<parent>.report.json: report data."""
import copy
import json
from pathlib import Path

import pytest

from agentic_sidecar import (
    SidecarError, canonical_json, hash_rows, set_report, split_legacy, stamp, validate, validate_file,
)
from agentic_sidecar.cli import main

EX = Path(__file__).parent.parent / "examples"
STORE = EX / "weekly-sales" / "store-0042-week-50.txt.report.json"
REGION = EX / "weekly-sales" / "region-west-week-50.txt.report.json"
LEGACY = Path(__file__).parent / "legacy-0.3-with-data.json"
INVOICE = EX / "invoice" / "invoice-scan.txt.meta.json"


def codes(findings, level=None):
    return [f.code for f in findings if level is None or f.level == level]


def rehash(doc):
    doc["data_hash"]["value"] = hash_rows(doc["rows"])
    return doc


@pytest.fixture
def store():
    return json.loads(STORE.read_text())


@pytest.fixture
def pair(tmp_path):
    parent = tmp_path / "report.pdf"
    parent.write_bytes(b"%PDF-1.7 fake")
    side, doc = set_report(parent, small_data())
    return parent, side, doc


def small_data(**extra):
    return {"report_name": "r", "generated_at": "2026-12-14T06:00:00Z", "origin": {"system": "dw"},
            "privacy": {"audience": "store-0042", "contains_pii": False, "removed_fields": []},
            "fields": [{"name": "store", "type": "string"}, {"name": "sales", "type": "currency", "currency": "USD"}],
            "rows": [{"store": "0042", "sales": 10.5}], **extra}


# ---- the examples ---------------------------------------------------------------

@pytest.mark.parametrize("path", [STORE, REGION])
def test_examples_valid_full(path):
    assert codes(validate_file(path, "full"), "error") == []


# ---- the split: two files, two contracts ---------------------------------------

def test_meta_format_is_unchanged():
    doc = json.loads(INVOICE.read_text())
    assert doc["spec_version"] == "0.2.2"  # written before the split
    assert codes(validate(doc), "error") == []


def test_report_works_without_meta(pair):
    parent, side, doc = pair
    assert side.name == "report.pdf.report.json" and doc["spec_version"] == "0.4.0"
    assert not (parent.parent / "report.pdf.meta.json").exists()
    assert validate_file(side, "full") == []


def test_report_and_meta_never_touch_each_other(pair):
    parent, side, _ = pair
    before = side.read_bytes()
    meta, _ = stamp(parent)
    assert side.read_bytes() == before
    before = meta.read_bytes()
    set_report(parent, small_data(rows=[]))
    assert meta.read_bytes() == before


def test_changed_parent_makes_rows_stale_and_stamp_does_not_hide_it(pair):
    parent, side, _ = pair
    parent.write_bytes(b"%PDF-1.7 a new version")
    stamp(parent)
    assert "stale" in codes(validate_file(side, "quick"), "error")
    assert "version-mismatch" in codes(validate_file(side), "warning")  # visible without the parent


def test_edited_report_file_is_refused_for_another_parent_version(pair):
    parent, side, doc = pair
    set_report(parent, doc)  # feeding a report file back in is fine
    set_report(side, doc)    # and so is naming the sidecar
    parent.write_bytes(b"new")
    with pytest.raises(SidecarError, match="another version"):
        set_report(parent, doc)


def test_kinds_are_not_interchangeable(pair, tmp_path):
    _, side, doc = pair
    wrong = tmp_path / "report.pdf.meta.json"
    wrong.write_text(side.read_text())
    assert "schema" in codes(validate_file(wrong), "error")
    assert "schema" in codes(validate(doc | {"inspections": []}), "error")


# ---- converting 0.3 sidecars ----------------------------------------------------

@pytest.fixture
def legacy(tmp_path):
    side = tmp_path / "store-0042-week-50.txt.meta.json"
    side.write_text(LEGACY.read_text())
    return side


def test_legacy_data_section_is_reported_and_never_dropped(legacy, tmp_path):
    assert codes(validate_file(legacy)) == ["legacy-data"]
    before = legacy.read_text()
    parent = tmp_path / "store-0042-week-50.txt"
    parent.write_text("x")
    with pytest.raises(SidecarError, match="sidecar split"):
        stamp(parent)
    assert legacy.read_text() == before


def test_split_moves_everything(legacy, capsys):
    old = json.loads(LEGACY.read_text())
    assert main(["split", str(legacy)]) == 0
    report = legacy.with_name("store-0042-week-50.txt.report.json")
    new = json.loads(report.read_text())
    assert new["identity"] == old["identity"]  # the parent version the rows came with, not a new stamp
    assert new["privacy"] == {"audience": "store-0042", "contains_pii": False,
                              "removed_fields": ["gross_margin", "labor_cost"]}
    for key in set(old["data"]) - {"audience", "removed_fields"}:
        assert new[key] == old["data"][key], key
    meta = json.loads(legacy.read_text())
    assert "data" not in meta and meta["spec_version"] == "0.2.2"
    assert validate_file(legacy) == [] and validate_file(report) == []
    assert main(["split", str(legacy)]) == 1  # nothing left to split


def test_split_finishes_after_a_crash_but_never_overwrites(legacy):
    before = legacy.read_text()
    _, report = split_legacy(legacy)
    legacy.write_text(before)  # crashed after writing the report, before cleaning the meta
    split_legacy(legacy)
    legacy.write_text(before)
    other = json.loads(report.read_text()) | {"report_name": "someone else's"}
    report.write_text(json.dumps(other))
    with pytest.raises(SidecarError, match="already exists"):
        split_legacy(legacy)
    assert legacy.read_text() == before


def test_split_asks_for_a_missing_audience(legacy):
    doc = json.loads(legacy.read_text())
    del doc["data"]["audience"]
    legacy.write_text(json.dumps(doc))
    with pytest.raises(SidecarError, match="audience"):
        split_legacy(legacy)
    _, report = split_legacy(legacy, audience="head-office")
    assert json.loads(report.read_text())["privacy"]["audience"] == "head-office"


# ---- valid / invalid sections (proposal tests) ------------------------------

def test_unknown_type_rejected(store):
    store["fields"][0]["type"] = "money"
    assert "schema" in codes(validate(store))


def test_cell_type_mismatch_rejected(store):
    store["rows"][0]["units"] = "6210"
    assert "data-type" in codes(validate(rehash(store)), "error")


@pytest.mark.parametrize("ftype,good,bad", [
    ("integer", 3, 3.5), ("integer", 3, True), ("date", "2026-12-07", "2026-12-07T00:00:00Z"),
    ("datetime", "2026-12-07T10:00:00Z", "2026-12-07"), ("boolean", False, 0), ("percent", 0.25, "25%"),
])
def test_type_rules(store, ftype, good, bad):
    store["fields"].append({"name": "x", "type": ftype})
    store["rows"][0]["x"] = good
    assert codes(validate(rehash(store)), "error") == []
    store["rows"][0]["x"] = bad
    assert "data-type" in codes(validate(rehash(store)), "error")


def test_null_means_missing(store):
    store["rows"][0]["units"] = None
    assert codes(validate(rehash(store)), "error") == []


def test_undeclared_column_rejected(store):
    store["rows"][0]["secret"] = 1
    assert "data-row" in codes(validate(rehash(store)), "error")


def test_currency_needs_code_and_unit_only_on_numbers(store):
    del store["fields"][1]["currency"]
    assert "schema" in codes(validate(store))
    store["fields"][1]["currency"] = "usd"
    assert "schema" in codes(validate(store))
    store["fields"][1]["currency"] = "USD"
    store["fields"][0]["unit"] = "kg"  # string field
    assert "schema" in codes(validate(store))


def test_currency_field_must_be_declared_string(store):
    f = store["fields"][1]
    del f["currency"]
    f["currency_field"] = "ccy"
    assert "data-field" in codes(validate(store), "error")
    store["fields"].append({"name": "ccy", "type": "string"})
    assert codes(validate(store), "error") == []


def test_rows_xor_file(store):
    store["file"] = {"path": "x.jsonl", "format": "jsonl", "size_bytes": 1}
    assert "schema" in codes(validate(store))
    del store["rows"], store["file"]
    assert "schema" in codes(validate(store))


def test_inline_rows_capped(store):
    row = store["rows"][0]
    store["rows"] = [row] * 1001
    assert "schema" in codes(validate(store))


# ---- privacy (review item 1) ---------------------------------------------------

def test_removed_field_must_not_ship(store):
    store["rows"][0]["gross_margin"] = 0.31
    assert "data-privacy" in codes(validate(rehash(store)), "error")
    store = json.loads(STORE.read_text())
    store["fields"].append({"name": "labor_cost", "type": "currency", "currency": "USD"})
    assert "data-privacy" in codes(validate(store), "error")


def test_pii_field_needs_privacy_flag(store):
    store["fields"].append({"name": "manager", "type": "string", "pii": "name"})
    assert "data-privacy" in codes(validate(store), "error")
    store["privacy"] |= {"contains_pii": True, "pii_categories": ["name"]}
    assert codes(validate(store), "error") == []


@pytest.mark.parametrize("key", ["audience", "contains_pii", "removed_fields"])
def test_privacy_record_is_required(store, key):
    del store["privacy"][key]
    assert "schema" in codes(validate(store))


def test_redact_list_is_gone(store):
    store["privacy"]["redact"] = ["net_sales"]
    assert "schema" in codes(validate(store))


# ---- integrity and freshness (review item 2) -----------------------------------

def test_edited_rows_break_data_hash(store):
    store["rows"][0]["net_sales"] = 99999.0
    assert "data-hash" in codes(validate(store), "error")


def test_freshness_fields_required(store):
    for key in ("generated_at", "origin", "data_hash"):
        doc = copy.deepcopy(store)
        del doc[key]
        assert "schema" in codes(validate(doc)), key


def test_expired_data_warns(store):
    store["expires_at"] = "2020-01-01T00:00:00Z"
    assert "data-expired" in codes(validate(store), "warning")


def test_canonical_json_is_rfc8785():
    assert canonical_json({"b": 1250.0, "a": [1e21, 1e-7, 0.000001, 1e16, -0.0, "é\n"]}) == \
        '{"a":[1e+21,1e-7,0.000001,10000000000000000,0,"é\\n"],"b":1250}'.encode()
    assert hash_rows([{"a": 1.0}]) == hash_rows([{"a": 1}])  # same number, same hash


# ---- data file (review item 3) -------------------------------------------------

def test_data_file_checks(tmp_path):
    parent = tmp_path / "r.pdf"
    parent.write_bytes(b"x")
    rows = tmp_path / "r.pdf.report.data.jsonl"
    rows.write_text('{"store":"1","sales":2.5}\n{"store":"2","sales":3}\n')
    data = small_data()
    del data["rows"]
    data["file"] = {"path": rows.name, "format": "jsonl"}
    side, doc = set_report(parent, data)
    assert doc["file"]["row_count"] == 2 and doc["file"]["size_bytes"] == rows.stat().st_size
    assert codes(validate_file(side, "full"), "error") == []
    rows.write_text('{"store":"1","sales":9.5}\n{"store":"2","sales":3}\n')  # same-size edit
    assert codes(validate_file(side, "none"), "error") == []  # agents don't hash
    assert "data-hash" in codes(validate_file(side, "full"), "error")
    rows.write_text("short\n")
    assert "data-file" in codes(validate_file(side), "error")
    rows.unlink()
    assert "data-file" in codes(validate_file(side), "error")


def test_data_file_rows_checked_in_full_mode(tmp_path):
    parent = tmp_path / "r.pdf"
    parent.write_bytes(b"x")
    (tmp_path / "d.csv").write_text("store,sales,margin\n1,2.5,0.3\n")
    data = small_data(privacy={"audience": "a", "contains_pii": False, "removed_fields": ["margin"]})
    del data["rows"]
    data["file"] = {"path": "d.csv", "format": "csv"}
    side, _ = set_report(parent, data)
    assert "data-privacy" in codes(validate_file(side, "full"), "error")


def test_data_file_cannot_escape_folder(pair):
    _, side, _ = pair
    data = small_data()
    del data["rows"]
    data["file"] = {"path": "../x.jsonl", "format": "jsonl"}
    with pytest.raises(SidecarError, match="relative"):
        set_report(side, data)


# ---- related reports (review item 6) -------------------------------------------

def test_related_report_hash_matches_sibling_identity():
    store, region = json.loads(STORE.read_text()), json.loads(REGION.read_text())
    rel = store["related_reports"][0]
    assert rel["name"] == region["identity"]["parent_name"]
    assert rel["hash"] == region["identity"]["hash"]


def test_related_report_needs_hash(store):
    del store["related_reports"][0]["hash"]
    assert "schema" in codes(validate(store))


# ---- writing -------------------------------------------------------------------

def test_set_report_refuses_wrong_given_hash(pair):
    _, side, _ = pair
    data = small_data(data_hash={"algorithm": "sha256", "value": "0" * 64})
    with pytest.raises(SidecarError, match="changed after"):
        set_report(side, data)


def test_set_report_refuses_invalid_and_keeps_file(pair):
    _, side, _ = pair
    before = side.read_text()
    with pytest.raises(SidecarError, match="invalid"):
        set_report(side, small_data(rows=[{"store": 42}]))
    assert side.read_text() == before


def test_cli_set_report(tmp_path, capsys):
    parent = tmp_path / "r.pdf"
    parent.write_bytes(b"x")
    f = tmp_path / "data.json"
    f.write_text(json.dumps(small_data()))
    assert main(["set-report", str(parent), str(f)]) == 0
    assert main(["validate", str(tmp_path / "r.pdf.report.json"), "--check-parent", "full"]) == 0
    f.write_text(json.dumps(small_data(rows=[{"nope": 1}])))
    assert main(["set-report", str(parent), str(f)]) == 1
    assert "not a declared field" in capsys.readouterr().err
    assert main(["set-report", str(tmp_path / "gone.pdf"), str(f)]) == 1


# ---- #10: untrusted rows must give findings, not crashes ----------------------

@pytest.mark.parametrize("bad", ["\ud800", float("nan")])
def test_uncanonicalizable_rows_are_a_finding(tmp_path, store, bad):
    store["rows"][0]["category"] = bad
    side = tmp_path / STORE.name
    side.write_text(json.dumps(store))  # writes \ud800 escaped, NaN as a bare literal
    assert "data-hash" in codes(validate_file(side), "error")


def test_csv_row_count_handles_quoted_newlines(tmp_path):
    parent = tmp_path / "r.pdf"
    parent.write_bytes(b"x")
    (tmp_path / "d.csv").write_text('store,sales\n"1\nnorth",2.5\n2,3\n')
    data = small_data()
    del data["rows"]
    data["file"] = {"path": "d.csv", "format": "csv"}
    side, doc = set_report(parent, data)
    assert doc["file"]["row_count"] == 2
    assert codes(validate_file(side, "full"), "error") == []
