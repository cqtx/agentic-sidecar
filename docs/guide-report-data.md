# Guide: Report data in sidecars (v0.4)

**The idea:** ship the numbers behind a report in a sidecar next to the report, `<report>.report.json`, so an agent can answer "why did produce drop?" or "how do we compare with the region?" from the data, without the user getting database access. Spec: [`../spec/sidecar-spec-v0.4.md` §4.5](../spec/sidecar-spec-v0.4.md#45-report-sidecar-04). Example: [`../examples/weekly-sales/`](../examples/weekly-sales/).

## How it works, in one pass

1. A report job produces `store-0042-week-50.pdf`.
2. It cuts the rows **for that store only**, drops fields the store may not see, and writes them into `store-0042-week-50.pdf.report.json` with `sidecar set-report`.
3. The store's agent reads that file, answers from the rows, and says when something isn't included.

## Why it is shaped this way

### 1. Strip, don't redact
The first draft had a `redact` list: "agent, please don't show these fields". But the fields would still be in the file, readable by anyone with it, and an agent can be talked into showing them. The only safe rule is that data an audience may not see is never written. So each audience gets its own copy, and `removed_fields` only records what was taken out, so the agent can say "margin isn't in your copy" instead of guessing.

### 2. The data has its own hash
The parent hash says which version of the PDF the rows belong to. It says nothing about whether someone edited the rows. `data_hash` covers the rows. For inline rows it is computed over RFC 8785 canonical JSON, a standard form where key order, spacing and `1250.0` vs `1250` don't change the hash, so a C# or JS writer gets the same value as the Python one.

### 3. Freshness is explicit
`generated_at`, `period` and the optional `expires_at` let an agent say "these are week 50 numbers, extracted on the 14th". `origin` (system, query, run) lets a person trace a number back to its query.

### 4. Big data goes in a file
JSON with 100,000 rows is slow to load and wastes an agent's context. Inline rows stop at 1,000. Beyond that, rows go in `<parent>.report.data.jsonl` (or `.csv`, `.parquet`) next to the sidecar, with its size for the cheap check and its hash for the full one.

### 5. Types are a fixed list
Free-form types ("money", "pct", "amount") make agents guess. The list is short: string, integer, number, boolean, date, datetime, currency, percent. Two rules remove the usual ambiguities: `currency` carries an ISO code, and `percent` is a fraction (0.125 = 12.5 %).

### 6. Provenance means system and query
For OCR text the useful question is "human, tool or model?". For a sales figure it is "which system and which query?". Fields can also carry a `formula` when they are calculated.

### 7. Related reports carry a hash
A filename alone can point at last week's version. Storing the related report's identity hash lets the agent check, by reading the other sidecar, that it is the same version the numbers were cut with. No hashing on the agent's side.

### 8. Its own file
In 0.3 the rows were a `data` section inside `.meta.json`. That mixed two jobs: describing the file, and answering questions about its numbers. It also needed an awkward rule about which version to declare. With one file per purpose, each has a single contract, an agent opens only what it needs, and refreshing the numbers never rewrites the file context.

Because the report file can travel alone, it carries two things of its own:
- **The parent's hash, size and time.** Without them an agent holding only the PDF and the rows couldn't tell whether they belong together. If the PDF changes, publish the rows again.
- **A privacy record**: who the copy is for, whether it holds personal data, and what was stripped.

## Commands

```bash
sidecar set-report store-0042-week-50.pdf data.json     # writes store-0042-week-50.pdf.report.json
sidecar validate *.report.json --check-parent full       # also hashes the parent and data files
sidecar split store-0042-week-50.pdf.meta.json           # convert a 0.3 sidecar
```

`data.json` holds everything except `spec_version`, `identity` and `data_hash`, which the command fills in:

```json
{
  "privacy": { "audience": "store-0042", "contains_pii": false, "removed_fields": ["gross_margin"] },
  "report_name": "Weekly sales, store 0042",
  "generated_at": "2026-12-14T06:00:00Z",
  "origin": { "system": "sales-warehouse", "query": "weekly_category_sales_v2" },
  "fields": [ { "name": "category", "type": "string" }, { "name": "net_sales", "type": "currency", "currency": "USD" } ],
  "rows": [ { "category": "Produce", "net_sales": 14820.4 } ]
}
```
