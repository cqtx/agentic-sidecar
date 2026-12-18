# Guide: Report data in sidecars (v0.3)

**The idea:** ship the numbers behind a report in the report's sidecar, so an agent can answer "why did produce drop?" or "how do we compare with the region?" from the data, without the user getting database access. Spec: [`../spec/sidecar-spec-v0.3.md` §4.5](../spec/sidecar-spec-v0.3.md#45-report-data-03). Example: [`../examples/weekly-sales/`](../examples/weekly-sales/).

## How it works, in one pass

1. A report job produces `store-0042-week-50.pdf`.
2. It cuts the rows **for that store only**, drops fields the store may not see, and writes them into the PDF's sidecar with `sidecar set-data`.
3. The store's agent reads the sidecar, answers from the rows, and says when something isn't included.

## Why it is shaped this way

### 1. Strip, don't redact
The first draft had a `redact` list: "agent, please don't show these fields". But the fields would still be in the file, readable by anyone with it, and an agent can be talked into showing them. The only safe rule is that data an audience may not see is never written. So each audience gets its own copy, and `removed_fields` only records what was taken out, so the agent can say "margin isn't in your copy" instead of guessing.

### 2. The data has its own hash
The parent hash says the PDF hasn't changed. It says nothing about the rows, which can be refreshed without touching the PDF. `data_hash` covers the rows. For inline rows it is computed over RFC 8785 canonical JSON, a standard form where key order, spacing and `1250.0` vs `1250` don't change the hash, so a C# or JS writer gets the same value as the Python one.

### 3. Freshness is explicit
`generated_at`, `period` and the optional `expires_at` let an agent say "these are week 50 numbers, extracted on the 14th". `origin` (system, query, run) lets a person trace a number back to its query.

### 4. Big data goes in a file
JSON with 100,000 rows is slow to load and wastes an agent's context. Inline rows stop at 1,000. Beyond that, rows go in `<parent>.meta.data.jsonl` (or `.csv`, `.parquet`) next to the sidecar, with its size for the cheap check and its hash for the full one.

### 5. Types are a fixed list
Free-form types ("money", "pct", "amount") make agents guess. The list is short: string, integer, number, boolean, date, datetime, currency, percent. Two rules remove the usual ambiguities: `currency` carries an ISO code, and `percent` is a fraction (0.125 = 12.5 %).

### 6. Provenance means system and query
For OCR text the useful question is "human, tool or model?". For a sales figure it is "which system and which query?". Fields can also carry a `formula` when they are calculated.

### 7. Related reports carry a hash
A filename alone can point at last week's version. Storing the related report's identity hash lets the agent check, by reading the other sidecar, that it is the same version the numbers were cut with. No hashing on the agent's side.

### 8. Old readers keep working
The 0.2 schema rejects unknown top-level keys and any version but 0.2.x. So writers declare `0.3.0` only when `data` is present; every other sidecar stays `0.2.2`, and agents with 0.2 instructions keep reading them.

## Commands

```bash
sidecar set-data store-0042-week-50.pdf data.json      # fills data_hash, size, row_count
sidecar stamp store-0042-week-50.pdf --data-json data.json
sidecar validate *.meta.json --check-parent full        # also hashes data files
sidecar set-data store-0042-week-50.pdf --remove
```
