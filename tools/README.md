# tools/

Console utilities for the RDR Dashboard.

## `collect_architecture_doc.py`

Walks the repo, extracts architecture facts via AST parsing, strips
everything related to the removed **SLA engine** and **Slack notification
engine**, and writes a Markdown document that seeds the
Architecture_Doc_Viewer page (`.kiro/specs/architecture-doc-viewer`).

### Quick start

```cmd
:: from project root
python tools\collect_architecture_doc.py
```

Default output: `app\data\architecture_doc.md` (matches the Document_Store
path the viewer reads from).

### Merge in the wiki export

When you have the System-Design wiki export (md or pdf), run:

```cmd
python tools\collect_architecture_doc.py --input docs\system-design.pdf
```

Lines and sections that mention SLA / Slack / scheduler / digest are
dropped before the body is folded into the Overview section.

### Other flags

| Flag | Purpose |
|---|---|
| `--output PATH` | Override output location |
| `--repo-root PATH` | Run against a different checkout |
| `--json-sidecar` | Also write structured JSON next to the markdown |
| `--dry-run` | Print to stdout, write nothing |

### Exit codes

- `0` success
- `1` unrecoverable (output unwritable, repo root invalid)
- `2` partial success (input file unreadable, output still written)

### What gets stripped

- Modules: `app/slack_notify.py`, `app/sla_scheduler.py`,
  `app/blueprints/sla.py`
- Routes prefixed `/sla`
- Model columns starting with `sla_` / `manager_sla_` / `auditor_sla_`,
  plus `cycle_stage`, action timestamps, notification flags, etc.
- Config keys whose name contains `slack`
- Any heading or line in the input file mentioning SLA / Slack /
  APScheduler / scheduler / digest


---

## `extract_aws_icons.py`

Extracts every AWS Architecture Icon from the official PowerPoint deck
(`AWS-Architecture-Icons-Deck_For-Light-BG_04282026.pptx`) and writes:

- `app/static/aws-icons/icons/<sha>.svg|png` — deduped icon files
- `app/static/aws-icons/manifest.json` — `{categories: [{name, icons:[{id,name,file}]}]}`

The manifest powers the diagram-canvas palette. Re-run whenever the deck is updated.

```cmd
python tools\extract_aws_icons.py
```

Pure stdlib. Latest run: 789 icons across 26 official categories.

## `seed_architecture_doc.py`

Writes a structured Markdown seed for the Architecture Document at
`app/data/architecture_doc.md`, mirroring the section structure used by
the two reference XWiki PDFs the team uses (System-Design and AuditBook
Data Depersonalisation). Run once after pulling fresh; subsequent edits
flow through the `/architecture/edit` route in the app.

```cmd
python tools\seed_architecture_doc.py
```


## `author_diagrams.py`

Generates the HLD and LLD architecture diagrams server-side using only the
official AWS Architecture Icons set extracted by `extract_aws_icons.py`. It
writes:

- `app/data/architecture_diagrams/hld.svg` and `lld.svg` — canonical, self-contained SVG (icons inlined as data URIs, includes `data-state` JSON so the in-browser canvas can re-load and continue editing)
- `app/data/architecture_diagrams/hld.png` and `lld.png` — high-resolution rasters used by the PDF/DOCX exporters

```cmd
python tools\extract_aws_icons.py
python tools\author_diagrams.py
```

The diagrams reflect the post-removal architecture (no SLA engine, no Slack
notifications). Edit the node/connector lists inside `build_hld()` /
`build_lld()` to update what's drawn, then re-run the script. The Diagram
Canvas page (`/architecture/diagram/<which>`) will pick up the new SVG on
the next load.
