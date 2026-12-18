# Agentic Sidecar Specification

**Version:** 0.2.0
**Date:** 2026-12-17
**Status:** Draft
**Schema:** [`src/agentic_sidecar/schema/sidecar-0.2.0.schema.json`](../src/agentic_sidecar/schema/sidecar-0.2.0.schema.json) (JSON Schema 2020-12)
**Changes from 0.1:** see [Changelog](#changelog)

## 1. Purpose

A sidecar is a small JSON file next to any parent file (image, PDF, web page, video). It holds the results of earlier inspections so an agent can understand the parent without opening or re-processing it.

The sidecar is written for agents, not humans. Text inside it is still plain text, because that is what language models read best.

## 2. Naming and placement

| Parent | Sidecar |
|---|---|
| `photo.jpg` | `photo.jpg.meta.json` |
| `photo.png` | `photo.png.meta.json` |
| `report` (no extension) | `report.meta.json` |

- The sidecar name is the **full parent name** plus `.meta.json`. Keeping the extension means two parents never share a sidecar. (Sidematter-style, but without stripping the extension.)
- The sidecar lives in the same folder as the parent.
- Optional external embedding files sit in the same folder, named `<parent>.meta.<label>.<dtype>`, e.g. `photo.jpg.meta.clip.f32`.
- **The parent is never modified.** There is no back-pointer inside the parent: writing one would change the parent's bytes and its hash, and make the sidecar stale.

## 3. Roles

| Role | Job | Hashes the parent? |
|---|---|---|
| **Maintainer** (watcher, CLI, CI job, ingest pipeline) | Creates the sidecar, writes `identity`, re-stamps when the parent changes. | Yes |
| **Inspector** (OCR tool, vision model, LLM pass) | Appends an entry to `inspections`. | No. It copies `identity.hash.value` into `parent_hash`. |
| **Reader** (any agent) | Reads the layers it needs. | No. Optionally does the cheap size + mtime check. |

Hashing is the maintainer's job, so reading stays fast.

## 4. Document structure

```text
{
  "$schema":      schema URL (optional, for editors)
  "spec_version": "0.2.0"                         required, semver
  "identity":     { ... }                         required, written by maintainer
  "container":    { ... }                         optional, file-format facts
  "privacy":      { ... }                         required when excerpts hold text
  "inspections":  [ { ... }, ... ]                required, may be empty
  "extensions":   { ... }                         optional, vendor data
}
```

Unknown top-level keys are not allowed. Put vendor data under `extensions`, keyed with a reverse-DNS name or an `x-` prefix.

### 4.1 Identity

```json
"identity": {
  "parent_name": "invoice-scan.jpg",
  "mime_type": "image/jpeg",
  "size_bytes": 2481133,
  "modified_at": "2026-12-15T14:22:00Z",
  "hash": { "algorithm": "sha256", "value": "4f75…ce7c" },
  "stamped_at": "2026-12-17T16:00:00Z",
  "stamped_by": { "name": "agentic-sidecar", "version": "0.2.0" }
}
```

- `hash.algorithm` is `sha256` (default, universal) or `blake3` (much faster on large files, multi-threaded). Values are 64 lowercase hex characters.
- `size_bytes` and `modified_at` power the cheap check in §5.

### 4.2 Container

File-format facts, plus pointers to native metadata instead of copies of it.

```json
"container": {
  "native_metadata": ["exif", "xmp"],
  "dimensions": { "width": 4032, "height": 3024 },
  "color_space": "sRGB",
  "captured_at": "2026-12-15T14:22:00Z",
  "source": "native-metadata"
}
```

### 4.3 Privacy

```json
"privacy": {
  "contains_pii": true,
  "redaction_policy": "mask",
  "pii_categories": ["name", "financial"]
}
```

| `redaction_policy` | Meaning |
|---|---|
| `none` | Excerpts are verbatim. Only for parents without PII. |
| `mask` | PII in excerpts is replaced with `[REDACTED:<category>]`, and the excerpt gets `"redacted": true`. |
| `omit-excerpts` | No excerpt text is stored. Anchors only, so agents go back to the parent when they need the words. |

A sidecar often travels further than its parent (indexes, caches, prompts), so redact at write time.

### 4.4 Inspections

Each pass (a tool, a model, a date) is one entry. Passes are added, not merged.

```json
{
  "id": "ocr-2026-12-17",
  "inspector": { "name": "tesseract", "version": "5.4.1" },
  "created_at": "2026-12-17T16:00:00Z",
  "parent_hash": "4f75…ce7c",
  "content":  { ... },
  "semantic": { ... },
  "freeform": { ... },
  "metrics":  { "ocr_mean_page_confidence": 0.94 }
}
```

- `id` is unique within the sidecar.
- `inspector` is the program. `model` is the ML model it used, if any.
- `parent_hash` is the identity hash at the time of the pass. If it differs from the current `identity.hash.value`, the pass is **stale**: ignore its layers.

#### Content layer

```json
"content": {
  "language": "en",
  "document_type": "invoice",
  "summary": "Invoice 48291 dated 2026-12-15. Total 1,250.00 USD.",
  "excerpts": [
    { "anchor": "page-1/line-1", "byte_range": [0, 14], "bbox": [40, 32, 410, 28],
      "text": "INVOICE #48291", "source": "ocr",
      "metrics": { "ocr_mean_word_confidence": 0.96 } }
  ]
}
```

- `summary` and `description` are short plain text in the **source language**. `language` is a BCP 47 tag. Do not translate.
- Excerpts are pointers first. `anchor` is required; `text` is optional and capped at 1,000 characters. Never store the whole parent.

#### Semantic layer

Structured, filterable fields.

```json
"semantic": {
  "tags": ["invoice", "finance"],
  "domain": "accounting",
  "urgency": "normal",
  "entities": [ { "type": "total", "value": "1250.00 USD", "anchor": "page-1/line-4", "source": "model" } ]
}
```

#### Freeform layer

```json
"freeform": {
  "notes": "type: invoice\nstatus: unknown (no paid stamp seen)",
  "embeddings": [
    { "model": { "name": "clip-vit-large", "version": "1" }, "dimensions": 768, "dtype": "float32",
      "of": "parent", "file": "invoice-scan.jpg.meta.clip.f32" }
  ]
}
```

- `notes` is short, structured plain text (bullets, `key: value`). No opaque token streams: they only work with the model that made them.
- Embeddings are optional. Each one names its `model`, `dimensions` and `dtype`, and holds either an inline `vector` or a `file`: a raw little-endian array of exactly `dimensions × sizeof(dtype)` bytes next to the sidecar. Use a file for anything over a few hundred dimensions.

### 4.5 Provenance and scores

Every value should say where it came from with `source`:

| `source` | Example |
|---|---|
| `native-metadata` | EXIF capture date |
| `tool` | Image dimensions from a decoder |
| `ocr` | Text from an OCR engine |
| `model` | LLM summary, extracted entity |
| `human` | A person's correction |

`metrics` holds **machine-measured** numbers only, such as an OCR engine's word confidence or a classifier's softmax score. A language model rating its own confidence is not allowed, because those ratings are not calibrated. Trust comes from provenance instead: a reader can prefer `human` over `ocr` over `model`, or require two passes to agree.

## 5. Read protocol (agents)

1. Find `<parent>.meta.json`. If it is missing, there is no sidecar.
2. Check that `spec_version` is a version you understand (same major version, `0.2.x`).
3. **Optional cheap check:** compare the parent's size and mtime with `identity.size_bytes` and `identity.modified_at` (±2 s). If either differs, treat the whole sidecar as stale.
4. Skip any inspection whose `parent_hash` ≠ `identity.hash.value`.
5. Read only the layers you need.

Agents do **not** hash the parent. The cheap check catches nearly every real edit. A same-size edit that keeps the mtime is the case it misses, and that is the maintainer's job (§6).

## 6. Maintain protocol (tools)

1. When a parent is created or changed (watcher event, scheduled scan, CI), re-stamp: write a new `identity` with the size, mtime and hash.
2. Keep existing inspections. Those made against the old hash are now stale; a maintainer may prune them.
3. Write atomically: write `<sidecar>.tmp`, then rename over the sidecar.
4. A full check (`sidecar validate --check-parent full`) re-hashes the parent. When the hash matches but the mtime differs (a copy or git checkout reset it), that is drift, not staleness: re-stamp.

## 7. Versioning

- `spec_version` follows semver. Readers accept any `0.2.x`; patch versions only add optional fields or fix text.
- Each version publishes its JSON Schema with an `$id` URL pinned to the release tag, e.g. `https://raw.githubusercontent.com/cqtx/agentic-sidecar/v0.2.0/src/agentic_sidecar/schema/sidecar-0.2.0.schema.json`. The URL resolves only while the repository is public.
- Before 1.0, a minor bump (0.3) may break things.

## 8. Reference implementation

For agents, see the paste-ready [agent instructions](../docs/agent-instructions.md).

Python package in this repo: `pip install -e .` gives the `sidecar` command.

```bash
sidecar stamp photo.jpg --algorithm blake3          # maintainer
sidecar validate photo.jpg.meta.json                # schema + rules, no parent access
sidecar validate photo.jpg.meta.json --check-parent quick
sidecar validate *.meta.json --check-parent full --json
```

## 9. Open questions

- Folder-level sidecars (one file describing a directory), like `llms.txt` for a site.
- Very large parents: chunked hashes (BLAKE3 Bao tree) so a change in one chunk only invalidates the excerpts in it.
- A standard anchor syntax across formats (PDF page/region, HTML selector, media time range).

## Changelog

### 0.2.0 (2026-12-17)

- **Removed** the back-pointer in parent metadata. It changed the parent's hash.
- **Changed** naming to `<full parent name>.meta.json`, so `photo.jpg` and `photo.png` no longer collide.
- **Replaced** dense token streams with plain-text `summary`, `description` and `notes`. Embeddings are optional, labelled with model, dimensions and dtype, inline or in a separate file.
- **Added** `inspections[]`: multiple passes, each with its own inspector, model, time and `parent_hash`.
- **Moved** hashing to the maintainer. Agents use an optional size + mtime check. Added `blake3` next to `sha256`.
- **Added** `spec_version` (semver) and a published JSON Schema.
- **Added** a `privacy` block with a redaction policy.
- **Replaced** self-rated `confidence` with `source` provenance and machine-measured `metrics`.

### 0.1 (2026-12-17)

Initial outline.
