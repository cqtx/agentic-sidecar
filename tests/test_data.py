"""v0.3: report data section."""
import copy
import json
from pathlib import Path

import pytest

from agentic_sidecar import (
    SidecarError, append_inspection, canonical_json, hash_rows, set_data, stamp, validate, validate_file,
)
from agentic_sidecar.cli import main

EX = Path(__file__).parent.parent / "examples"
STORE = EX / "weekly-sales" / "store-0042-week-50.txt.meta.json"
REGION = EX / "weekly-sales" / "region-west-week-50.txt.meta.json"
INVOICE = EX / "invoice" / "invoice-scan.txt.meta.json"


def codes(findings, level=None):
    return [f.code for f in findings if level is None or f.level == level]


def rehash(doc):
    doc["data"]["data_hash"]["value"] = hash_rows(doc["data"]["rows"])
    return doc


@pytest.fixture
def store():
    return json.loads(STORE.read_text())


@pytest.fixture
def pair(tmp_path):
    parent = tmp_path / "report.pdf"
    parent.write_bytes(b"%PDF-1.7 fake")
    side, doc = stamp(parent)
    return parent, side, doc


def small_data(**extra):
    return {"report_name": "r", "generated_at": "2026-12-14T06:00:00Z", "origin": {"system": "dw"},
            "fields": [{"name": "store", "type": "string"}, {"name": "sales", "type": "currency", "currency": "USD"}],
            "rows": [{"store": "0042", "sales": 10.5}], **extra}


# ---- the examples ---------------------------------------------------------------

@pytest.mark.parametrize("path", [STORE, REGION])
def test_examples_valid_full(path):
    assert codes(validate_file(path, "full"), "error") == []


# ---- backward compatibility (review item 7) ---------------------------------

def test_02_file_without_data_still_valid():
    doc = json.loads(INVOICE.read_text())
    assert doc["spec_version"] == "0.2.2"
    assert codes(validate(doc), "error") == []


def test_data_requires_03_version(store):
    store["spec_version"] = "0.2.2"
    assert "schema" in codes(validate(store))


def test_stamp_without_data_stays_readable_by_02(pair):
    _, _, doc = pair
    assert doc["spec_version"] == "0.2.2"  # 0.2 readers still accept it


def test_version_follows_data(pair):
    parent, side, _ = pair
    assert set_data(side, small_data())[1]["spec_version"] == "0.3.0"
    assert stamp(parent)[1]["spec_version"] == "0.3.0"  # re-stamp keeps data
    assert "data" in json.loads(side.read_text())
    assert set_data(side, None)[1]["spec_version"] == "0.2.2"
    assert "data" not in json.loads(side.read_text())


# ---- valid / invalid sections (proposal tests) ------------------------------

def test_unknown_type_rejected(store):
    store["data"]["fields"][0]["type"] = "money"
    assert "schema" in codes(validate(store))


def test_cell_type_mismatch_rejected(store):
    store["data"]["rows"][0]["units"] = "6210"
    assert "data-type" in codes(validate(rehash(store)), "error")


@pytest.mark.parametrize("ftype,good,bad", [
    ("integer", 3, 3.5), ("integer", 3, True), ("date", "2026-12-07", "2026-12-07T00:00:00Z"),
    ("datetime", "2026-12-07T10:00:00Z", "2026-12-07"), ("boolean", False, 0), ("percent", 0.25, "25%"),
])
def test_type_rules(store, ftype, good, bad):
    store["data"]["fields"].append({"name": "x", "type": ftype})
    store["data"]["rows"][0]["x"] = good
    assert codes(validate(rehash(store)), "error") == []
    store["data"]["rows"][0]["x"] = bad
    assert "data-type" in codes(validate(rehash(store)), "error")


def test_null_means_missing(store):
    store["data"]["rows"][0]["units"] = None
    assert codes(validate(rehash(store)), "error") == []


def test_undeclared_column_rejected(store):
    store["data"]["rows"][0]["secret"] = 1
    assert "data-row" in codes(validate(rehash(store)), "error")


def test_currency_needs_code_and_unit_only_on_numbers(store):
    del store["data"]["fields"][1]["currency"]
    assert "schema" in codes(validate(store))
    store["data"]["fields"][1]["currency"] = "usd"
    assert "schema" in codes(validate(store))
    store["data"]["fields"][1]["currency"] = "USD"
    store["data"]["fields"][0]["unit"] = "kg"  # string field
    assert "schema" in codes(validate(store))


def test_currency_field_must_be_declared_string(store):
    f = store["data"]["fields"][1]
    del f["currency"]
    f["currency_field"] = "ccy"
    assert "data-field" in codes(validate(store), "error")
    store["data"]["fields"].append({"name": "ccy", "type": "string"})
    assert codes(validate(store), "error") == []


def test_rows_xor_file(store):
    store["data"]["file"] = {"path": "x.jsonl", "format": "jsonl", "size_bytes": 1}
    assert "schema" in codes(validate(store))
    del store["data"]["rows"], store["data"]["file"]
    assert "schema" in codes(validate(store))


def test_inline_rows_capped(store):
    row = store["data"]["rows"][0]
    store["data"]["rows"] = [row] * 1001
    assert "schema" in codes(validate(store))


# ---- privacy (review item 1) ---------------------------------------------------

def test_removed_field_must_not_ship(store):
    store["data"]["rows"][0]["gross_margin"] = 0.31
    assert "data-privacy" in codes(validate(rehash(store)), "error")
    store = json.loads(STORE.read_text())
    store["data"]["fields"].append({"name": "labor_cost", "type": "currency", "currency": "USD"})
    assert "data-privacy" in codes(validate(store), "error")


def test_pii_field_needs_privacy_block(store):
    store["data"]["fields"].append({"name": "manager", "type": "string", "pii": "name"})
    assert "data-privacy" in codes(validate(store), "error")
    store["privacy"] = {"contains_pii": True, "redaction_policy": "mask", "pii_categories": ["name"]}
    assert codes(validate(store), "error") == []


def test_redact_list_is_gone(store):
    store["data"]["privacy"] = {"redact": ["net_sales"]}
    assert "schema" in codes(validate(store))


# ---- integrity and freshness (review item 2) -----------------------------------

def test_edited_rows_break_data_hash(store):
    store["data"]["rows"][0]["net_sales"] = 99999.0
    assert "data-hash" in codes(validate(store), "error")


def test_freshness_fields_required(store):
    for key in ("generated_at", "origin", "data_hash"):
        doc = copy.deepcopy(store)
        del doc["data"][key]
        assert "schema" in codes(validate(doc)), key


def test_expired_data_warns(store):
    store["data"]["expires_at"] = "2020-01-01T00:00:00Z"
    assert "data-expired" in codes(validate(store), "warning")


def test_canonical_json_is_rfc8785():
    assert canonical_json({"b": 1250.0, "a": [1e21, 1e-7, 0.000001, 1e16, -0.0, "é\n"]}) == \
        '{"a":[1e+21,1e-7,0.000001,10000000000000000,0,"é\\n"],"b":1250}'.encode()
    assert hash_rows([{"a": 1.0}]) == hash_rows([{"a": 1}])  # same number, same hash


# ---- data file (review item 3) -------------------------------------------------

def test_data_file_checks(tmp_path):
    parent = tmp_path / "r.pdf"
    parent.write_bytes(b"x")
    rows = tmp_path / "r.pdf.meta.data.jsonl"
    rows.write_text('{"store":"1","sales":2.5}\n{"store":"2","sales":3}\n')
    data = small_data()
    del data["rows"]
    data["file"] = {"path": rows.name, "format": "jsonl"}
    side, doc = stamp(parent, data=data)
    assert doc["data"]["file"]["row_count"] == 2 and doc["data"]["file"]["size_bytes"] == rows.stat().st_size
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
    data = small_data(removed_fields=["margin"])
    del data["rows"]
    data["file"] = {"path": "d.csv", "format": "csv"}
    side, _ = stamp(parent, data=data)
    assert "data-privacy" in codes(validate_file(side, "full"), "error")


def test_data_file_cannot_escape_folder(pair):
    _, side, _ = pair
    data = small_data()
    del data["rows"]
    data["file"] = {"path": "../x.jsonl", "format": "jsonl"}
    with pytest.raises(SidecarError, match="relative"):
        set_data(side, data)


# ---- related reports (review item 6) -------------------------------------------

def test_related_report_hash_matches_sibling_identity():
    store, region = json.loads(STORE.read_text()), json.loads(REGION.read_text())
    rel = store["data"]["related_reports"][0]
    assert rel["name"] == region["identity"]["parent_name"]
    assert rel["hash"] == region["identity"]["hash"]


def test_related_report_needs_hash(store):
    del store["data"]["related_reports"][0]["hash"]
    assert "schema" in codes(validate(store))


# ---- writing -------------------------------------------------------------------

def test_set_data_refuses_wrong_given_hash(pair):
    _, side, _ = pair
    data = small_data(data_hash={"algorithm": "sha256", "value": "0" * 64})
    with pytest.raises(SidecarError, match="changed after"):
        set_data(side, data)


def test_set_data_refuses_invalid_and_keeps_file(pair):
    _, side, _ = pair
    before = side.read_text()
    with pytest.raises(SidecarError, match="invalid"):
        set_data(side, small_data(rows=[{"store": 42}]))
    assert side.read_text() == before


def test_set_data_does_not_touch_identity_or_inspections(pair):
    _, side, doc = pair
    append_inspection(side, {"id": "p1", "inspector": {"name": "t"}, "created_at": "2026-12-17T00:00:00Z",
                             "parent_hash": doc["identity"]["hash"]["value"]})
    _, new = set_data(side, small_data())
    assert new["identity"] == doc["identity"] and [i["id"] for i in new["inspections"]] == ["p1"]


def test_cli_set_data_and_stamp_flag(pair, tmp_path, capsys):
    parent, side, _ = pair
    f = tmp_path / "data.json"
    f.write_text(json.dumps(small_data()))
    assert main(["set-data", str(parent), str(f)]) == 0
    assert main(["validate", str(side)]) == 0
    assert main(["set-data", str(parent), "--remove"]) == 0
    assert "data" not in json.loads(side.read_text())
    assert main(["stamp", str(parent), "--data-json", str(f)]) == 0
    assert json.loads(side.read_text())["data"]["report_name"] == "r"
    assert main(["stamp", str(parent), str(parent), "--data-json", str(f)]) == 1
    f.write_text(json.dumps(small_data(rows=[{"nope": 1}])))
    assert main(["set-data", str(parent), str(f)]) == 1
    assert "not a declared field" in capsys.readouterr().err


# ---- #10: untrusted rows must give findings, not crashes ----------------------

@pytest.mark.parametrize("bad", ["\ud800", float("nan")])
def test_uncanonicalizable_rows_are_a_finding(tmp_path, store, bad):
    store["data"]["rows"][0]["category"] = bad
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
    side, doc = stamp(parent, data=data)
    assert doc["data"]["file"]["row_count"] == 2
    assert codes(validate_file(side, "full"), "error") == []
