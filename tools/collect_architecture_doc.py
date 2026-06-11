#!/usr/bin/env python3
"""
Collect Architecture Document content for the Architecture_Doc_Viewer page.

This script walks the rdr-dashboard codebase and produces a single Markdown file
that seeds the Architecture_Doc_Viewer (see .kiro/specs/architecture-doc-viewer).

Design constraints baked into this script
-----------------------------------------
- The SLA Engine (and all SLA fields) and the Slack Notification engine are
  treated as REMOVED. The script filters them out of the produced document
  regardless of whether they still exist in the codebase, so the output
  reflects the intended post-removal architecture.
- The script does NOT import the Flask app. It uses Python's `ast` module to
  parse source files so it can run on any machine without installing app deps.
- Optional input merge: pass --input <file.md|file.pdf> to fold an existing
  draft (e.g., the wiki export you'll drop in the next step) into the output.

Usage
-----
    python tools/collect_architecture_doc.py
    python tools/collect_architecture_doc.py --input docs/system-design.pdf
    python tools/collect_architecture_doc.py --output app/data/architecture_doc.md
    python tools/collect_architecture_doc.py --dry-run

Exit codes
----------
    0  success
    1  unrecoverable error (input missing, output unwritable)
    2  partial success (input file unreadable; output still written from code)
"""
from __future__ import annotations

import argparse
import ast
import datetime as _dt
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

# ---------------------------------------------------------------------------
# Removal filters — keep these in sync with the project decision to drop
# the SLA Engine, the Slack Notification engine, the auto file-detect /
# OneDrive watcher, the bot ingestion API, and the CSV/XLSX export job.
# ---------------------------------------------------------------------------

REMOVED_MODULES: frozenset[str] = frozenset({
    "app/slack_notify.py",
    "app/sla_scheduler.py",
    "app/blueprints/sla.py",
    "app/blueprints/bot_api.py",
    "app/export_job.py",
})

REMOVED_BLUEPRINT_PREFIXES: frozenset[str] = frozenset({"/sla", "/api/bot"})

# Field names on RevertCase / CaseLifecycle that belonged to the SLA engine.
# The script filters any model column whose name starts with one of these
# prefixes or matches one of these exact names.
REMOVED_FIELD_PREFIXES: tuple[str, ...] = (
    "sla_",
    "manager_sla_",
    "auditor_sla_",
)

REMOVED_FIELD_EXACT: frozenset[str] = frozenset({
    "cycle_stage",
    "auditor_action_at",
    "auditor_action_type",
    "auditor_submitted_remarks",
    "auditor_appeal_submitted_remarks",
    "auditor_reappeal_submitted_remarks",
    "auditor_appeal_date",
    "auditor_appeal_remarks",
    "manager_action_at",
    "manager_action_type",
    "manager_review_remarks",
    "manager_rejection_remarks",
    "manager_appeal_review_remarks",
    "manager_reappeal_review_remarks",
    "auditor_6h_notified",
    "auditor_3h_notified",
    "manager_6h_notified",
    "manager_3h_notified",
    "manager_digest_notified_at",
    "phase1_sla_deadline",
    "phase2_sla_deadline",
})

# Tokens that mark a line as Slack/SLA/bot/export-related when scanning input documents.
REMOVED_TOKENS: tuple[str, ...] = (
    "slack",
    "sla",
    "apscheduler",
    "scheduler",
    "dm_with_retry",
    "users_lookupbyemail",
    "send_upload_notifications",
    "bot_api",
    "bot-token",
    "x-bot-token",
    "commit-bot",
    "auto-detect",
    "auto_detect",
    "onedrive watcher",
    "onedrive_watcher",
    "watch_folder",
    "run_export_job",
    "export_job",
    "csv export",
    "xlsx export",
    "remarks_excel_poster",
)

# Files / directories ignored when walking the project tree.
IGNORE_DIRS: frozenset[str] = frozenset({
    ".git", ".venv", "venv", "__pycache__", ".kiro", ".hypothesis",
    ".pytest_cache", ".vscode", "uploads", "exports", "logs", "node_modules",
    "bot-reference",
})

IGNORE_FILE_SUFFIXES: tuple[str, ...] = (
    ".pyc", ".pyo", ".db", ".db.backup", ".xlsx", ".xls", ".ico", ".log",
)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ModelInfo:
    name: str
    columns: list[str] = field(default_factory=list)
    relationships: list[str] = field(default_factory=list)
    source_path: str = ""


@dataclass
class RouteInfo:
    blueprint: str
    rule: str
    methods: list[str]
    view_function: str
    source_path: str


@dataclass
class CollectedFacts:
    project_root: Path
    tech_stack: list[tuple[str, str]] = field(default_factory=list)
    folder_tree: list[str] = field(default_factory=list)
    models: list[ModelInfo] = field(default_factory=list)
    blueprints: list[str] = field(default_factory=list)
    routes: list[RouteInfo] = field(default_factory=list)
    migrations: list[str] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)
    config_keys: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Filesystem helpers
# ---------------------------------------------------------------------------

def _is_removed_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm in REMOVED_MODULES


def _is_ignored(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    parts = norm.split("/")
    if any(p in IGNORE_DIRS for p in parts):
        return True
    if norm.endswith(IGNORE_FILE_SUFFIXES):
        return True
    return False


def _walk_repo(root: Path) -> Iterable[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        # prune in place
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        for name in filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            if _is_ignored(rel):
                continue
            yield full


# ---------------------------------------------------------------------------
# Extractors
# ---------------------------------------------------------------------------

def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1", errors="replace")
    except OSError:
        return ""


def collect_tech_stack(root: Path) -> list[tuple[str, str]]:
    req = root / "requirements.txt"
    pairs: list[tuple[str, str]] = []
    if not req.exists():
        return pairs
    for line in _read_text(req).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)\s*([<>=!~]=?.*)?$", line)
        if not m:
            continue
        pkg = m.group(1)
        ver = (m.group(2) or "").strip() or "(unpinned)"
        if any(tok in pkg.lower() for tok in ("slack", "apscheduler")):
            # SLA engine + Slack engine are removed; their dependencies
            # (slack-sdk, APScheduler) are dropped from the stack section
            # so the document stays internally consistent with section 8.
            continue
        pairs.append((pkg, ver))
    return pairs


def collect_folder_tree(root: Path, max_depth: int = 3) -> list[str]:
    lines: list[str] = []
    root_str = root.resolve()

    def _walk(d: Path, depth: int):
        if depth > max_depth:
            return
        try:
            entries = sorted(d.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except OSError:
            return
        for entry in entries:
            rel = entry.relative_to(root_str).as_posix()
            if _is_ignored(rel):
                continue
            if _is_removed_path(rel):
                # Hide removed modules from the tree entirely.
                continue
            indent = "  " * depth
            suffix = "/" if entry.is_dir() else ""
            lines.append(f"{indent}{entry.name}{suffix}")
            if entry.is_dir():
                _walk(entry, depth + 1)

    _walk(root_str, 0)
    return lines


def _column_name_from_assign(node: ast.Assign) -> str | None:
    if not isinstance(node.value, ast.Call):
        return None
    fn = node.value.func
    fn_name = ""
    if isinstance(fn, ast.Attribute):
        fn_name = fn.attr
    elif isinstance(fn, ast.Name):
        fn_name = fn.id
    if fn_name not in {"Column", "relationship"}:
        return None
    targets = [t for t in node.targets if isinstance(t, ast.Name)]
    if not targets:
        return None
    name = targets[0].id
    return f"{name}::{fn_name}"


def collect_models(root: Path) -> list[ModelInfo]:
    models: list[ModelInfo] = []
    models_path = root / "app" / "models.py"
    if not models_path.exists():
        return models
    src = _read_text(models_path)
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        print(f"warning: failed to parse {models_path}: {exc}", file=sys.stderr)
        return models

    rel_path = models_path.relative_to(root).as_posix()
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        # Only treat classes that look like SQLAlchemy models (inherit db.Model).
        bases = [
            (b.attr if isinstance(b, ast.Attribute) else (b.id if isinstance(b, ast.Name) else ""))
            for b in node.bases
        ]
        if "Model" not in bases:
            continue
        info = ModelInfo(name=node.name, source_path=rel_path)
        for sub in node.body:
            if isinstance(sub, ast.Assign):
                tagged = _column_name_from_assign(sub)
                if not tagged:
                    continue
                col_name, kind = tagged.split("::", 1)
                if kind == "Column":
                    if col_name in REMOVED_FIELD_EXACT:
                        continue
                    if any(col_name.startswith(p) for p in REMOVED_FIELD_PREFIXES):
                        continue
                    info.columns.append(col_name)
                elif kind == "relationship":
                    info.relationships.append(col_name)
        models.append(info)
    return models


_ROUTE_DECORATORS = {"route", "get", "post", "put", "delete", "patch"}


def collect_blueprints_and_routes(root: Path) -> tuple[list[str], list[RouteInfo]]:
    blueprints: list[str] = []
    routes: list[RouteInfo] = []
    bp_dir = root / "app" / "blueprints"
    if not bp_dir.exists():
        return blueprints, routes

    for path in sorted(bp_dir.glob("*.py")):
        rel = path.relative_to(root).as_posix()
        if _is_removed_path(rel):
            continue
        if path.name == "__init__.py":
            continue
        bp_name = path.stem
        blueprints.append(bp_name)
        src = _read_text(path)
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if not isinstance(deco, ast.Call):
                    continue
                fn = deco.func
                attr = fn.attr if isinstance(fn, ast.Attribute) else ""
                if attr not in _ROUTE_DECORATORS:
                    continue
                rule = ""
                if deco.args and isinstance(deco.args[0], ast.Constant):
                    rule = str(deco.args[0].value)
                methods: list[str] = []
                for kw in deco.keywords:
                    if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                        for elt in kw.value.elts:
                            if isinstance(elt, ast.Constant):
                                methods.append(str(elt.value))
                if attr in {"get", "post", "put", "delete", "patch"} and not methods:
                    methods = [attr.upper()]
                if not methods:
                    methods = ["GET"]
                # Skip routes that target the removed SLA blueprint prefix.
                if any(rule.startswith(p) for p in REMOVED_BLUEPRINT_PREFIXES):
                    continue
                routes.append(RouteInfo(
                    blueprint=bp_name,
                    rule=rule,
                    methods=methods,
                    view_function=node.name,
                    source_path=rel,
                ))
    return blueprints, routes


def collect_migrations(root: Path) -> list[str]:
    versions = root / "migrations" / "versions"
    if not versions.exists():
        return []
    return sorted(p.name for p in versions.glob("*.py"))


def collect_templates(root: Path) -> list[str]:
    tdir = root / "app" / "templates"
    if not tdir.exists():
        return []
    out: list[str] = []
    for p in sorted(tdir.rglob("*.html")):
        rel = p.relative_to(root).as_posix()
        out.append(rel)
    return out


def collect_config_keys(root: Path) -> list[tuple[str, str]]:
    cfg = root / "config.py"
    if not cfg.exists():
        return []
    src = _read_text(cfg)
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    keys: list[tuple[str, str]] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != "Config":
            continue
        for sub in node.body:
            if isinstance(sub, ast.Assign):
                for t in sub.targets:
                    if isinstance(t, ast.Name) and t.id.isupper():
                        name = t.id
                        if any(tok in name.lower() for tok in ("slack",)):
                            # Slack config keys are dropped from the doc.
                            continue
                        # Render a very short description of the value.
                        desc = "(env-driven)" if isinstance(sub.value, ast.Call) else "(static)"
                        keys.append((name, desc))
            elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
                if sub.target.id.isupper():
                    keys.append((sub.target.id, "(annotated)"))
    return keys


# ---------------------------------------------------------------------------
# Input merge (markdown or pdf)
# ---------------------------------------------------------------------------

def _read_input_markdown(path: Path) -> str:
    return _read_text(path)


def _read_input_pdf(path: Path) -> str:
    """Best-effort PDF text extraction. Falls back gracefully if no lib installed."""
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except Exception:
            print(
                "warning: no pypdf/PyPDF2 installed; cannot read PDF input. "
                "Run `pip install pypdf` and retry, or supply a .md file.",
                file=sys.stderr,
            )
            return ""
    try:
        reader = PdfReader(str(path))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as exc:
        print(f"warning: PDF extraction failed: {exc}", file=sys.stderr)
        return ""


def _strip_removed_sections(text: str) -> str:
    """Remove paragraphs/lines that mention SLA or Slack."""
    if not text:
        return text
    out_lines: list[str] = []
    skip_section = False
    section_header_re = re.compile(r"^(#+)\s+(.*)$")
    for line in text.splitlines():
        m = section_header_re.match(line)
        if m:
            heading = m.group(2).lower()
            if any(tok in heading for tok in REMOVED_TOKENS):
                skip_section = True
                continue
            else:
                skip_section = False
        if skip_section:
            continue
        low = line.lower()
        if any(tok in low for tok in REMOVED_TOKENS):
            # Replace tainted line with a brief note rather than dropping silently
            # so downstream readers still see the structure.
            continue
        out_lines.append(line)
    # Collapse runs of >2 blank lines.
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(out_lines))
    return cleaned.strip() + "\n"


def load_input(input_path: Path | None) -> str:
    if input_path is None:
        return ""
    if not input_path.exists():
        print(f"warning: input file not found: {input_path}", file=sys.stderr)
        return ""
    suffix = input_path.suffix.lower()
    if suffix in {".md", ".markdown", ".txt"}:
        raw = _read_input_markdown(input_path)
    elif suffix == ".pdf":
        raw = _read_input_pdf(input_path)
    else:
        print(f"warning: unsupported input type {suffix!r}; treating as text", file=sys.stderr)
        raw = _read_input_markdown(input_path)
    return _strip_removed_sections(raw)


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------

REMOVAL_NOTICE = (
    "> **Removed components.** The previous SLA Engine (timers, deadlines, "
    "auditor/manager action fields, breach checks) and the Slack Notification "
    "engine (DMs, scheduled reminders, manager digest) have been removed. "
    "This document describes the system as if those components never existed. "
    "Any residual references in the live codebase are slated for deletion."
)


def render_markdown(facts: CollectedFacts, merged_input: str) -> str:
    today = _dt.date.today().isoformat()
    lines: list[str] = []
    lines.append("# RDR Dashboard — Architecture Document")
    lines.append("")
    lines.append(f"_Generated: {today} by `tools/collect_architecture_doc.py`_")
    lines.append("")
    lines.append(REMOVAL_NOTICE)
    lines.append("")

    # 1. Overview — seed from merged input if present, otherwise placeholder.
    lines.append("## 1. Overview")
    lines.append("")
    if merged_input.strip():
        lines.append("<!-- merged from --input file, SLA/Slack content stripped -->")
        lines.append(merged_input.strip())
        lines.append("")
    else:
        lines.append(
            "The RDR Dashboard is an internal Flask web application for the "
            "Last Mile Delivery quality assurance team. It ingests revert-case "
            "Excel uploads, tracks the appeal / re-appeal lifecycle of each "
            "case, and presents role-based dashboards to auditors, managers, "
            "and skip managers."
        )
        lines.append("")
        lines.append(
            "_Replace this paragraph by re-running this script with `--input "
            "<your-doc.md|.pdf>`._"
        )
        lines.append("")

    # 2. Tech stack
    lines.append("## 2. Tech Stack")
    lines.append("")
    if facts.tech_stack:
        lines.append("| Package | Version |")
        lines.append("|---|---|")
        for pkg, ver in facts.tech_stack:
            lines.append(f"| `{pkg}` | {ver} |")
    else:
        lines.append("_No `requirements.txt` found._")
    lines.append("")

    # 3. Folder tree
    lines.append("## 3. Folder Structure")
    lines.append("")
    lines.append("```")
    lines.extend(facts.folder_tree or ["(empty)"])
    lines.append("```")
    lines.append("")

    # 4. Blueprints + routes
    lines.append("## 4. HTTP Surface (Flask Blueprints)")
    lines.append("")
    if facts.blueprints:
        lines.append("Active blueprints: " + ", ".join(f"`{b}`" for b in facts.blueprints) + ".")
        lines.append("")
        lines.append("| Blueprint | Rule | Methods | View Function |")
        lines.append("|---|---|---|---|")
        for r in facts.routes:
            methods = ", ".join(sorted(set(r.methods)))
            lines.append(f"| `{r.blueprint}` | `{r.rule}` | {methods} | `{r.view_function}` |")
    else:
        lines.append("_No blueprints discovered under `app/blueprints/`._")
    lines.append("")

    # 5. Models
    lines.append("## 5. Database Models")
    lines.append("")
    lines.append(
        "Columns belonging to the removed SLA engine are excluded from this "
        "list. Source: `app/models.py`."
    )
    lines.append("")
    if facts.models:
        for m in facts.models:
            lines.append(f"### `{m.name}`")
            lines.append("")
            if m.columns:
                lines.append("Columns: " + ", ".join(f"`{c}`" for c in m.columns))
            else:
                lines.append("_No non-SLA columns found on this model._")
            if m.relationships:
                lines.append("")
                lines.append("Relationships: " + ", ".join(f"`{c}`" for c in m.relationships))
            lines.append("")
    else:
        lines.append("_No SQLAlchemy models discovered._")
    lines.append("")

    # 6. Migrations
    lines.append("## 6. Alembic Migrations")
    lines.append("")
    if facts.migrations:
        for mig in facts.migrations:
            lines.append(f"- `{mig}`")
    else:
        lines.append("_No migrations directory found._")
    lines.append("")

    # 7. Templates
    lines.append("## 7. Templates")
    lines.append("")
    if facts.templates:
        for t in facts.templates:
            lines.append(f"- `{t}`")
    else:
        lines.append("_No Jinja templates found._")
    lines.append("")

    # 8. Background jobs
    lines.append("## 8. Background Jobs")
    lines.append("")
    lines.append(
        "All previously scheduled APScheduler jobs (auditor/manager SLA "
        "reminders, manager digest, SLA breach checks) belonged to the "
        "removed SLA engine. The current architecture has **no background "
        "schedulers**; all work happens inside HTTP request handlers."
    )
    lines.append("")

    # 9. Configuration
    lines.append("## 9. Configuration")
    lines.append("")
    if facts.config_keys:
        lines.append("| Key | Source |")
        lines.append("|---|---|")
        for name, desc in facts.config_keys:
            lines.append(f"| `{name}` | {desc} |")
    else:
        lines.append("_No `config.py` found._")
    lines.append("")

    # 10. Notes from collector
    if facts.notes:
        lines.append("## 10. Collector Notes")
        lines.append("")
        for n in facts.notes:
            lines.append(f"- {n}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def _resolve_repo_root(arg: str | None) -> Path:
    if arg:
        p = Path(arg).resolve()
        if not p.exists():
            raise SystemExit(f"error: --repo-root does not exist: {p}")
        return p
    # Default: parent of this script's `tools/` folder.
    return Path(__file__).resolve().parent.parent


def collect(repo_root: Path) -> CollectedFacts:
    facts = CollectedFacts(project_root=repo_root)
    facts.tech_stack = collect_tech_stack(repo_root)
    facts.folder_tree = collect_folder_tree(repo_root, max_depth=3)
    facts.models = collect_models(repo_root)
    facts.blueprints, facts.routes = collect_blueprints_and_routes(repo_root)
    facts.migrations = collect_migrations(repo_root)
    facts.templates = collect_templates(repo_root)
    facts.config_keys = collect_config_keys(repo_root)
    return facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Collect architecture details for the Architecture_Doc_Viewer.",
    )
    parser.add_argument(
        "--repo-root",
        help="Path to the rdr-dashboard repo root. Defaults to the parent of this script.",
    )
    parser.add_argument(
        "--input",
        help="Optional Markdown (.md/.txt) or PDF (.pdf) file whose body is "
             "merged into the Overview section after SLA/Slack content is stripped.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output Markdown path. Default: <repo-root>/app/data/architecture_doc.md",
    )
    parser.add_argument(
        "--json-sidecar",
        action="store_true",
        help="Also write <output>.json with the structured collected facts.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print a summary and the would-be output to stdout without writing.",
    )
    args = parser.parse_args(argv)

    try:
        repo_root = _resolve_repo_root(args.repo_root)
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 1

    output_path = (
        Path(args.output).resolve()
        if args.output
        else repo_root / "app" / "data" / "architecture_doc.md"
    )

    facts = collect(repo_root)
    merged_input = ""
    input_problem = False
    if args.input:
        merged_input = load_input(Path(args.input).resolve())
        if not merged_input:
            input_problem = True
            facts.notes.append(
                f"Input file '{args.input}' produced no usable content; "
                "Overview section uses the placeholder text."
            )

    rendered = render_markdown(facts, merged_input)

    print(
        f"Repo root      : {repo_root}\n"
        f"Models found   : {len(facts.models)}\n"
        f"Blueprints     : {len(facts.blueprints)} ({', '.join(facts.blueprints) or '-'})\n"
        f"Routes (active): {len(facts.routes)}\n"
        f"Migrations     : {len(facts.migrations)}\n"
        f"Templates      : {len(facts.templates)}\n"
        f"Config keys    : {len(facts.config_keys)}\n"
        f"Tech entries   : {len(facts.tech_stack)}\n"
        f"Output target  : {output_path}",
        file=sys.stderr,
    )

    if args.dry_run:
        sys.stdout.write(rendered)
        return 2 if input_problem else 0

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        # Atomic write: write to .tmp and rename into place.
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_text(rendered, encoding="utf-8")
        os.replace(tmp, output_path)
    except OSError as exc:
        print(f"error: failed to write {output_path}: {exc}", file=sys.stderr)
        return 1

    if args.json_sidecar:
        sidecar = output_path.with_suffix(output_path.suffix + ".json")
        try:
            sidecar.write_text(
                json.dumps(
                    {
                        "tech_stack": facts.tech_stack,
                        "blueprints": facts.blueprints,
                        "routes": [r.__dict__ for r in facts.routes],
                        "models": [
                            {"name": m.name, "columns": m.columns,
                             "relationships": m.relationships,
                             "source_path": m.source_path}
                            for m in facts.models
                        ],
                        "migrations": facts.migrations,
                        "templates": facts.templates,
                        "config_keys": facts.config_keys,
                        "notes": facts.notes,
                    },
                    indent=2,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"warning: failed to write json sidecar: {exc}", file=sys.stderr)

    print(f"Wrote {output_path} ({len(rendered)} chars).", file=sys.stderr)
    return 2 if input_problem else 0


if __name__ == "__main__":
    raise SystemExit(main())
