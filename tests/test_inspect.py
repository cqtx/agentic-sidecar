"""`sidecar inspect`: the basic pass on real files, and the AI pass with a fake client."""
import io
import json
import os
from types import SimpleNamespace as NS

import pytest
from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from agentic_sidecar import SidecarError, append_inspection, inspect_ai, inspect_file, stamp, validate_file
from agentic_sidecar.cli import main


def basic(doc):
    return next(i for i in doc["inspections"] if i["id"] == "basic")


def excerpts(doc):
    return basic(doc).get("content", {}).get("excerpts", [])


def make_pdf(path, texts, password=None):
    w = PdfWriter()
    for text in texts:
        page = w.add_blank_page(612, 792)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font)})})
        s = DecodedStreamObject()
        s.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b"")
        page[NameObject("/Contents")] = w._add_object(s)
    if password:
        w.encrypt(password)
    w.write(path)
    return path


# ---- basic pass, per type --------------------------------------------------------

def test_text_file(tmp_path):
    f = tmp_path / "notes.md"
    f.write_text("# Title\n\nHello wörld\n", "utf-8")
    side, doc = inspect_file(f)
    assert doc["identity"]["mime_type"] == "text/markdown"
    assert excerpts(doc) == [{"anchor": "lines-1-3", "text": "# Title\n\nHello wörld", "source": "tool"}]
    assert [x.code for x in validate_file(side, "full")] == ["privacy"]  # only: nobody said if it has PII


def test_long_text_is_sampled_not_copied(tmp_path):
    f = tmp_path / "big.log"
    f.write_text("".join(f"line {i} {'x' * 90}\n" for i in range(5000)))
    _, doc = inspect_file(f, max_excerpts=2)
    assert len(excerpts(doc)) == 2 and all(len(e["text"]) <= 1000 for e in excerpts(doc))
    assert excerpts(doc)[1]["anchor"].startswith("lines-1")
    assert "of 5000 sampled" in basic(doc)["freeform"]["notes"]


@pytest.mark.parametrize("raw,expect", [
    ("héllo".encode("utf-16"), "héllo"), ("héllo".encode("cp1252"), "héllo"), (b"\xef\xbb\xbfhi", "hi"),
])
def test_text_encodings(tmp_path, raw, expect):
    f = tmp_path / "a.txt"
    f.write_bytes(raw)
    assert excerpts(inspect_file(f)[1])[0]["text"] == expect


@pytest.mark.parametrize("name,raw", [("a.txt", b"\x00\x01\x02binary"), ("b.txt", b""), ("c.unknown", b"\x00\xff")])
def test_binary_empty_and_unknown_files_still_get_a_sidecar(tmp_path, name, raw):
    f = tmp_path / name
    f.write_bytes(raw)
    side, doc = inspect_file(f)
    assert excerpts(doc) == [] and validate_file(side, "full") == []


def test_image(tmp_path):
    f = tmp_path / "wrong-extension.png"  # the content decides, not the name
    exif = Image.Exif()
    sub = exif.get_ifd(0x8769)
    sub[0x9003], sub[0x9011] = "2026:12:15 14:22:00", "-05:00"
    exif.get_ifd(0x8825)[1] = "N"  # GPS
    Image.new("RGB", (640, 480)).save(f, "JPEG", exif=exif)
    side, doc = inspect_file(f)
    assert doc["identity"]["mime_type"] == "image/jpeg"
    assert doc["container"] == {"dimensions": {"width": 640, "height": 480}, "native_metadata": ["exif"],
                                "source": "tool", "captured_at": "2026-12-15T14:22:00-05:00"}
    assert validate_file(side, "full") == []


def test_exif_time_without_zone_is_left_out(tmp_path):
    f = tmp_path / "p.jpg"
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0x9003] = "2026:12:15 14:22:00"
    Image.new("RGB", (4, 4)).save(f, exif=exif)
    assert "captured_at" not in inspect_file(f)[1]["container"]


def test_pdf(tmp_path):
    f = make_pdf(tmp_path / "r.pdf", ["First page", "", "Third page"])
    side, doc = inspect_file(f, contains_pii=False)
    assert doc["container"]["page_count"] == 3
    assert [(e["anchor"], e["text"]) for e in excerpts(doc)] == [("page-1", "First page"), ("page-3", "Third page")]
    assert validate_file(side, "full") == []


def test_scanned_pdf_says_so(tmp_path):
    _, doc = inspect_file(make_pdf(tmp_path / "scan.pdf", ["", ""]))
    assert "needs OCR" in basic(doc)["freeform"]["notes"]


@pytest.mark.parametrize("name,raw", [("x.pdf", b"%PDF-1.7 nonsense"), ("x.jpg", b"not an image")])
def test_unreadable_file_leaves_old_sidecar_stale(tmp_path, name, raw):
    """A failed inspection must not refresh the hash: that would hide that nothing looked at the new content."""
    f = tmp_path / name
    f.write_bytes(b"old")
    side, _ = stamp(f)
    before = side.read_text()
    f.write_bytes(raw)
    with pytest.raises(SidecarError, match="cannot read"):
        inspect_file(f)
    assert side.read_text() == before
    assert "stale" in [x.code for x in validate_file(side, "full")]


def test_password_pdf(tmp_path):
    with pytest.raises(SidecarError, match="password"):
        inspect_file(make_pdf(tmp_path / "s.pdf", ["secret"], password="pw"))


# ---- re-running --------------------------------------------------------------------

def test_rerun_replaces_own_pass_and_keeps_others(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("one")
    _, doc = inspect_file(f, algorithm="blake3")
    append_inspection(f, {"id": "ocr", "inspector": {"name": "tesseract"}, "created_at": "2026-12-17T00:00:00Z",
                          "parent_hash": doc["identity"]["hash"]["value"]})
    f.write_text("two!")
    side, doc = inspect_file(f)
    assert sorted(i["id"] for i in doc["inspections"]) == ["basic", "ocr"]
    assert excerpts(doc)[0]["text"] == "two!"
    assert doc["identity"]["hash"]["algorithm"] == "blake3"  # kept: switching would stale every pass
    assert "stale-inspection" in [x.code for x in validate_file(side)]  # the OCR pass saw the old file


def test_another_tools_pass_with_our_id_is_not_replaced(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("one")
    _, doc = stamp(f)
    append_inspection(f, {"id": "basic", "inspector": {"name": "other"}, "created_at": "2026-12-17T00:00:00Z",
                          "parent_hash": doc["identity"]["hash"]["value"]})
    with pytest.raises(SidecarError, match="already exists"):
        inspect_file(f)


def test_stamp_drops_container_facts_of_an_older_version(tmp_path):
    f = tmp_path / "p.png"
    Image.new("RGB", (4, 4)).save(f)
    inspect_file(f)
    assert "container" in stamp(f)[1]  # unchanged file keeps them
    Image.new("RGB", (8, 8)).save(f)
    assert "container" not in stamp(f)[1]


# ---- privacy ---------------------------------------------------------------------

def test_pii_stores_anchors_only_and_the_choice_sticks(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("Jane Example, 555-0100")
    inspect_file(f)  # text stored first ...
    side, doc = inspect_file(f, contains_pii=True)  # ... then removed
    assert "Jane" not in side.read_text()
    assert excerpts(doc) == [{"anchor": "line-1", "source": "tool"}]
    inspect_file(f)
    assert "Jane" not in side.read_text() and validate_file(side, "full") == []


def test_mask_policy_stores_no_text(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("Jane")
    side, doc = stamp(f)
    side.write_text(json.dumps(doc | {"privacy": {"contains_pii": True, "redaction_policy": "mask"}}))
    inspect_file(f)
    assert "Jane" not in side.read_text()


# ---- CLI -------------------------------------------------------------------------

def test_cli_folder_skips_companions_and_continues_after_errors(tmp_path, capsys):
    (tmp_path / "a.txt").write_text("hi")
    (tmp_path / "bad.pdf").write_bytes(b"%PDF-1.7 nonsense")
    (tmp_path / "a.txt.report.json").write_text("{}")
    (tmp_path / "a.txt.meta.clip.f32").write_bytes(b"1234")
    (tmp_path / "sales.report.json").write_text("{}")  # a user's own file: there is no parent "sales"
    (tmp_path / ".hidden").write_text("x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.txt").write_text("deep")
    assert main(["inspect", str(tmp_path)]) == 1  # because of bad.pdf
    out = capsys.readouterr()
    assert "bad.pdf: cannot read PDF" in out.err and "--no-pii" in out.out
    made = sorted(p.name for p in tmp_path.rglob("*.meta.json"))
    assert made == ["a.txt.meta.json", "sales.report.json.meta.json"]
    main(["inspect", str(tmp_path), "-r", "--no-pii"])
    assert (tmp_path / "sub" / "b.txt.meta.json").exists()
    assert len(list(tmp_path.rglob("*.meta.json"))) == 3  # no sidecars of sidecars
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["inspect", str(empty)]) == 1


# ---- AI pass (fake client: no network, no key) ----------------------------------

class FakeClient:
    def __init__(self, answer=None, stop="end_turn"):
        self.calls = []
        answer = answer or {"language": "en", "document_type": "note", "summary": "A note.", "tags": ["A", "a", "b"]}
        self.reply = NS(stop_reason=stop, model="claude-that-answered",
                        content=[NS(type="thinking"), NS(type="text", text=json.dumps(answer))])
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return self.reply


def test_ai_pass(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hello")
    inspect_file(f, contains_pii=False)
    client = FakeClient()
    inspect_ai(f, client=client)
    side, doc = inspect_ai(f, client=client)  # a re-run replaces
    ai = [i for i in doc["inspections"] if i["id"] == "ai-summary"]
    assert len(ai) == 1 and ai[0]["model"] == {"name": "claude-that-answered"}
    assert ai[0]["content"]["summary"] == "A note." and ai[0]["semantic"]["tags"] == ["a", "b"]
    assert "hello" in client.calls[0]["messages"][0]["content"][0]["text"]
    assert validate_file(side, "full") == []


def test_ai_is_told_about_personal_data(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("hello")
    inspect_file(f, contains_pii=True)
    client = FakeClient()
    inspect_ai(f, client=client)
    assert "personal data" in client.calls[0]["system"]


@pytest.mark.parametrize("client", [FakeClient(stop="refusal"), FakeClient(stop="max_tokens"), FakeClient({"x": 1})])
def test_unusable_ai_answer_writes_nothing(tmp_path, client):
    f = tmp_path / "a.txt"
    f.write_text("hello")
    side, _ = inspect_file(f)
    before = side.read_text()
    with pytest.raises(SidecarError):
        inspect_ai(f, client=client)
    assert side.read_text() == before


def test_ai_gets_a_bounded_pdf_and_an_image_without_exif(tmp_path):
    import base64
    from pypdf import PdfReader
    pdf = make_pdf(tmp_path / "long.pdf", [f"p{i}" for i in range(25)])
    inspect_file(pdf)
    client = FakeClient()
    _, doc = inspect_ai(pdf, client=client)
    sent = base64.b64decode(client.calls[0]["messages"][0]["content"][0]["source"]["data"])
    assert len(PdfReader(io.BytesIO(sent)).pages) == 20
    assert doc["inspections"][-1]["freeform"]["notes"] == "covers: pages 1-20 of 25"

    img = tmp_path / "p.jpg"
    exif = Image.Exif()
    exif.get_ifd(0x8825)[1] = "N"
    Image.new("RGB", (4000, 3000)).save(img, exif=exif)
    inspect_file(img)
    inspect_ai(img, client=client)
    with Image.open(io.BytesIO(base64.b64decode(client.calls[1]["messages"][0]["content"][0]["source"]["data"]))) as im:
        assert max(im.size) == 1568 and not im.getexif()


def test_cli_ai_without_credentials_is_one_clean_line(tmp_path, capsys, monkeypatch):
    for key in [k for k in os.environ if k.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    f = tmp_path / "a.txt"
    f.write_text("hello")
    assert main(["inspect", str(f), "--ai"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: ") and err.count("\n") == 1
    assert (tmp_path / "a.txt.meta.json").exists()  # the basic pass was kept
