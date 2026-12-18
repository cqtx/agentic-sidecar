# Agentic Sidecar

Small JSON files next to any file, so agents can understand it without re-reading the raw bytes.

`photo.jpg` → `photo.jpg.meta.json`

- **Spec:** [spec/sidecar-spec-v0.2.md](spec/sidecar-spec-v0.2.md) (previous: [v0.1](spec/sidecar-spec-v0.1.md))
- **Schema:** [src/agentic_sidecar/schema/sidecar-0.2.schema.json](src/agentic_sidecar/schema/sidecar-0.2.schema.json)
- **Design guide:** [docs/guide-design-decisions.md](docs/guide-design-decisions.md)
- **For your agent:** [docs/agent-instructions.md](docs/agent-instructions.md)
- **Example:** [examples/invoice/](examples/invoice/)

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
  { "fileMatch": ["*.meta.json"], "url": "./src/agentic_sidecar/schema/sidecar-0.2.schema.json" }
]
```

## Test

```bash
pytest
```
