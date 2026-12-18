# Agentic Sidecar Specification

**Version:** 0.1  
**Date:** 2026-12-17  
**Status:** Draft for refinement  

## Purpose

A companion file that makes any parent file (image, document, webpage, etc.) immediately useful to an AI agent, even one without vision or full content-parsing capabilities. The sidecar captures the result of an inspection pass so later agents can use it without re-inspecting the raw bytes.

The sidecar is strictly for agents. It does not prioritize human readability.

## Naming and Placement

Follow the Sidematter convention:

- Parent: `photo.jpg`
- Sidecar: `photo.meta.json`

The sidecar lives next to its parent.  

**Back-pointer:** Where the parent format allows (EXIF/XMP for images, document properties for Office/PDF, etc.), embed the sidecar’s filename or its own hash so either file can locate the other. A mismatch is treated as a broken pair.

## Core Principles

1. **Pointers, not copies.** Never store the full content of the parent. Store hashes, offsets, anchors, short excerpts only when necessary for context, and references back into the source.
2. **Hash as the source of truth.** Store the SHA-256 of the parent in the identity layer. On every open, recompute the parent hash. If it does not match, the entire sidecar is considered stale.
3. **Layered information.** Different layers answer different questions. An agent can read only the layers it needs.
4. **Compact machine representation.** Freeform and descriptive content should prefer dense token streams or embeddings over natural-language prose.
5. **Source language preserved.** Extracted text stays in the original language. Add a language field. Do not force translation into English.

## Schema Layers

### 1. Identity

```json
{
  "identity": {
    "parent_filename": "invoice-scan.jpg",
    "parent_hash_sha256": "abc123...",
    "sidecar_version": "0.1",
    "inspected_at": "2026-12-17T16:00:00Z",
    "inspector": "vision-pass-v2",
    "mime_type": "image/jpeg",
    "companion_name": "invoice-scan.meta.json"
  }
}
```

### 2. Container

References existing native metadata rather than duplicating it.

```json
{
  "container": {
    "native_metadata_pointer": "exif",
    "dimensions": { "width": 4032, "height": 3024 },
    "page_count": null,
    "color_space": "sRGB",
    "capture_timestamp": "2026-12-15T14:22:00Z"
  }
}
```

### 3. Content

```json
{
  "content": {
    "language": "en",
    "document_type": "invoice",
    "extracted_text": [
      {
        "anchor": "page-1-region-1",
        "offset_hint": "0-120",
        "excerpt": "Invoice #48291\nDate: 2026-12-15",
        "confidence": 0.94
      }
    ],
    "visual_description_tokens": [/* dense token or embedding id */],
    "summary_tokens": [/* compact representation of what the document says */]
  }
}
```

For a non-document image (e.g. a cat photo) the content layer holds only the visual description tokens and any relevant tags; extracted_text is empty or omitted.

### 4. Semantic

Structured, filterable fields.

```json
{
  "semantic": {
    "tags": ["invoice", "finance", "receipt"],
    "domain": "accounting",
    "urgency": "normal",
    "contains_pii": true
  }
}
```

### 5. Freeform

Agent-only dense representation. No natural-language prose required.

```json
{
  "freeform": {
    "embedding_model": "clip-vit-large",
    "embedding": [0.012, -0.034, ...],
    "token_stream": "dense token sequence or quantized representation"
  }
}
```

## Staleness Protocol

1. Agent opens parent + sidecar.
2. Recompute SHA-256 of parent.
3. Compare to `identity.parent_hash_sha256`.
4. If mismatch → mark sidecar stale, ignore all content/semantic/freeform layers, trigger re-inspection if possible.
5. Optionally check back-pointer in parent metadata for the companion name.

## Open Questions

- Should one parent allow multiple sidecars (e.g. different inspection passes or different models)?
- Preferred compact format for freeform: raw embedding, quantized vector, or model-specific token stream?
- Standard field for writing the back-pointer into common parent formats (XMP, EXIF, PDF Info, DOCX custom properties)?
- How to handle very large parents (multi-GB video, etc.) where even computing the hash is expensive?
- Versioning scheme for the sidecar schema itself.

## Prior Art

- Sidematter Format (naming convention)
- Existing EXIF/XMP sidecars
- llms.txt / AGENTS.md (site- or repo-level analogues)
- Image-preparation MCP and similar tools that already emit JSON sidecars

---

*This is a minimal outline intended for further fleshing out. It prioritizes agent utility, avoids content duplication, and uses the parent hash as the integrity anchor.*
