# Agentic Sidecar

Small JSON files next to any file, so agents can understand it without re-reading the raw bytes.

`photo.jpg` → `photo.jpg.meta.json`

Since v0.3 a sidecar can also carry a report's data, so agents can answer questions about the report without database access.

- **Spec:** [spec/sidecar-spec-v0.3.md](spec/sidecar-spec-v0.3.md) (previous: [v0.2](spec/sidecar-spec-v0.2.md), [v0.1](spec/sidecar-spec-v0.1.md))
- **Schema:** [src/agentic_sidecar/schema/sidecar-0.3.schema.json](src/agentic_sidecar/schema/sidecar-0.3.schema.json) (accepts 0.2 files)
- **Guides:** [design decisions](docs/guide-design-decisions.md), [report data](docs/guide-report-data.md)
- **For your agent:** [docs/agent-instructions.md](docs/agent-instructions.md)
- **Examples:** [examples/invoice/](examples/invoice/), [examples/weekly-sales/](examples/weekly-sales/) (report data, inline and in a file)

## Install

Python 3.10+.

```bash
python3 -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                            # includes blake3 + pytest
```

## Use

```bash
sidecar stamp photo.jpg                         # create/refresh identity (maintainer job)
sidecar stamp big.mp4 --algorithm blake3
sidecar add-inspection photo.jpg pass.json     # append one pass (locked, atomic, validated)
sidecar set-data report.pdf data.json           # attach report data (fills data_hash)
sidecar stamp report.pdf --data-json data.json  # stamp + data in one write
sidecar validate photo.jpg.meta.json            # schema + rules, parent not touched
sidecar validate photo.jpg.meta.json --check-parent quick   # + size/mtime
sidecar validate *.meta.json --check-parent full --json     # + re-hash
```

Exit code is 0 when valid, 1 on errors (or warnings with `--strict`).

From Python:

```python
from agentic_sidecar import validate_file, stamp
for f in validate_file("photo.jpg.meta.json", check_parent="quick"):
    print(f)
```

## Editor validation (VS Code)

The schema `$id` is an identifier, not a URL, so map sidecars to a local copy in `settings.json`:

```json
"json.schemas": [
  { "fileMatch": ["*.meta.json"], "url": "./src/agentic_sidecar/schema/sidecar-0.3.schema.json" }
]
```

## Test

```bash
pytest
```
