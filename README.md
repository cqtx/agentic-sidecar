# Agentic Sidecar

Small JSON files next to any file, so agents can understand it without re-reading the raw bytes.

| File | Holds |
|---|---|
| `photo.jpg.meta.json` | What the file is: hash, type, dimensions or pages, text samples, inspections |
| `weekly.pdf.report.json` | The rows behind a report, so agents can answer questions without database access |

- **Spec:** [spec/sidecar-spec-v0.4.md](spec/sidecar-spec-v0.4.md) (previous: [v0.3](spec/sidecar-spec-v0.3.md), [v0.2](spec/sidecar-spec-v0.2.md), [v0.1](spec/sidecar-spec-v0.1.md))
- **Schemas:** [meta](src/agentic_sidecar/schema/meta-0.2.schema.json), [report](src/agentic_sidecar/schema/report-0.4.schema.json)
- **Guides:** [design decisions](docs/guide-design-decisions.md), [report data](docs/guide-report-data.md)
- **For your agent:** [docs/agent-instructions.md](docs/agent-instructions.md)
- **Examples:** [examples/invoice/](examples/invoice/), [examples/weekly-sales/](examples/weekly-sales/) (report data, inline and in a file)

## Install

Python 3.10+.

```bash
python3 -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[inspect]"                        # images and PDFs; use ".[ai]" to add the AI summary
```

## Try it

Point it at a folder with a few of your own files. It only adds `.meta.json` files and never changes the originals.

```bash
sidecar inspect my-files                 # type, dimensions or pages, text samples (nothing leaves your machine)
sidecar inspect my-files --pii           # files with personal data: store no text
sidecar inspect photo.jpg --ai           # + summary, language, tags. Sends the file to the Claude API
```

`--ai` needs Claude credentials: `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`. It uses `claude-opus-5-6`; choose another with `--model` or `SIDECAR_AI_MODEL`. Opus 5.6 needs 30-day data retention on the API account.

## Other commands

```bash
sidecar stamp big.mp4 --algorithm blake3        # identity only
sidecar add-inspection photo.jpg pass.json      # add your own tool's findings (locked, atomic, validated)
sidecar set-report report.pdf data.json         # write report.pdf.report.json (fills in the hashes)
sidecar split report.pdf.meta.json              # convert a 0.3 sidecar that has a data section
sidecar validate photo.jpg.meta.json            # either kind; schema + rules, parent not touched
sidecar validate photo.jpg.meta.json --check-parent quick       # + size/mtime
sidecar validate *.meta.json *.report.json --check-parent full  # + re-hash
```

Exit code is 0 when valid, 1 on errors (or warnings with `--strict`).

From Python:

```python
from agentic_sidecar import inspect_file, validate_file
inspect_file("photo.jpg")
for f in validate_file("photo.jpg.meta.json", check_parent="quick"):
    print(f)
```

## Editor validation (VS Code)

The schema `$id` is an identifier, not a URL, so map sidecars to a local copy in `settings.json`:

```json
"json.schemas": [
  { "fileMatch": ["*.meta.json"], "url": "./src/agentic_sidecar/schema/meta-0.2.schema.json" },
  { "fileMatch": ["*.report.json"], "url": "./src/agentic_sidecar/schema/report-0.4.schema.json" }
]
```

## Test

```bash
pip install -e ".[dev]"
pytest
```
