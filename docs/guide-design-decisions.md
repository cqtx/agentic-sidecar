# Guide: Why the v0.2 sidecar is shaped this way

Short notes on each design choice, for later reference. Spec: [`../spec/sidecar-spec-v0.2.md`](../spec/sidecar-spec-v0.2.md).

## 1. Never write into the parent
Any byte you change in the parent changes its hash. A back-pointer in EXIF/XMP/PDF properties would make every sidecar stale the moment it was linked. Pairing is done by file name only.

## 2. Keep the full parent name
`photo.jpg` → `photo.jpg.meta.json`. Stripping the extension (`photo.meta.json`) collides as soon as two files share a stem, which is common (`photo.jpg` + `photo.png`, `report.md` + `report.pdf`).

## 3. Plain text beats "dense tokens"
- Token IDs are specific to one tokenizer and one model. Another model can't read them.
- Embeddings are only comparable inside the same model and dimension, so they must be labelled.
- LLM agents read short, structured text (bullets, `key: value`) well and cheaply. So: plain text for meaning, embeddings only for similarity search.

## 4. Inspections are an append-only list
Different tools see different things (OCR text vs. a vision model's description). Keeping each pass separate keeps provenance clear and lets a reader pick or combine. Each pass records the hash it saw, so a re-stamp invalidates old passes without deleting them.

## 5. Hashing belongs to the maintainer
Hashing a multi-GB file on every read would make agents slow. Split the work:
- **Maintainer** (watcher, CI, ingest) hashes on change.
- **Agent** does a size + mtime compare, which costs one `stat()` call.
- The case the cheap check misses (same size, mtime restored) is rare and caught by the maintainer's full check.

SHA-256 is the default because every platform has it. BLAKE3 is offered for big files: it is several times faster and uses all cores.

## 6. Semver plus a JSON Schema
`spec_version` lets a reader refuse versions it doesn't understand. The schema is the contract: any language can validate with an off-the-shelf JSON Schema library. The Python package adds the rules a schema can't express (naming, hash links, file sizes, privacy consistency).

## 7. Redact at write time
Sidecars get copied into indexes, caches and prompts, so they travel further than the parent. If an excerpt carries PII, it leaks with them. The `privacy` block declares a policy, and the validator checks the excerpts against it.

## 8. Provenance instead of self-rated confidence
A model asked "how sure are you?" tends to say "very", and the number isn't calibrated. So:
- Keep numbers that a tool **measured** (OCR word confidence, classifier probability) in `metrics`.
- Record **where** each value came from in `source` (`native-metadata`, `tool`, `ocr`, `model`, `human`).
- Let readers decide trust by source, or by agreement between passes. The validator warns when a `model`-sourced value carries metrics.
