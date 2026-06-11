#!/usr/bin/env python3
"""
Extract AWS Architecture Icons from the official PPTX deck and emit a JSON
manifest grouping icons by category and labelling each by its official AWS
service/resource name.

Source: AWS-Architecture-Icons-Deck_For-Light-BG_04282026.pptx

Output:
  app/static/aws-icons/icons/<sha>.<svg|png>   - icon files (deduped by content)
  app/static/aws-icons/manifest.json           - {categories:[{name, icons:[{id,name,file}]}]}

Heuristic
---------
Each icon-grid slide in the deck is titled "<Category> N/M" (e.g. "Compute 1/5").
Each <p:pic> on these slides has:
  - p:cNvPr/@descr  -> human-readable name like "Amazon CloudSearch service icon."
  - inside the blip (possibly wrapped in <a:extLst>/<asvg:svgBlip>) an r:embed
    pointing to the image relationship.

Pure stdlib. Re-runnable.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

REPO = Path(__file__).resolve().parents[1]
PPTX = REPO / "AWS-Architecture-Icons-Deck_For-Light-BG_04282026.pptx"
OUT_DIR = REPO / "app" / "static" / "aws-icons"
ICONS_DIR = OUT_DIR / "icons"
MANIFEST_PATH = OUT_DIR / "manifest.json"

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

PAGINATION_RE = re.compile(r"^(.*?)\s+\d+\s*/\s*\d+\s*$")

SKIP_CATEGORIES = {
    "System Elements",
    "Icons in Diagrams",
    "Light vs. Dark Background Icons",
    "Light vs Dark Background Icons",
    "Resources for Architects",
    "AWS Glossary",
    "Trademarks",
    "Terms of Use",
}


def _slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return s or "icon"


_RESOURCE_FOR_RE = re.compile(
    r"^(?P<name>.+?)\s+resource icon for (?:the\s+)?(?P<svc>.+?)(?:\s+service)?\s*$",
    re.IGNORECASE,
)
_GROUP_FOR_RE = re.compile(
    r"^(?P<name>.+?)\s+group icon(?:\s+with\s+(?P<extra>.+))?\s*$",
    re.IGNORECASE,
)


def _clean_descr(descr: str | None) -> str:
    """Normalise descr text into a concise official name.

    Examples
      'Amazon CloudSearch service icon.'                       -> 'Amazon CloudSearch'
      'Search documents resource icon for the Amazon EMR service' -> 'Amazon EMR — Search documents'
      'AWS Cloud group icon with AWS logo'                     -> 'AWS Cloud (with AWS logo)'
      'Cluster resource icon for the Amazon EMR\nservice'      -> 'Amazon EMR — Cluster'
    """
    if not descr:
        return ""
    text = " ".join(descr.split()).strip().rstrip(".")
    if not text:
        return ""

    m = _RESOURCE_FOR_RE.match(text)
    if m:
        sub = m.group("name").strip()
        svc = m.group("svc").strip()
        # avoid duplication like 'Amazon EMR — Amazon EMR'
        if sub.lower() == svc.lower():
            return svc
        return f"{svc} \u2014 {sub}"

    m = _GROUP_FOR_RE.match(text)
    if m:
        name = m.group("name").strip()
        extra = (m.group("extra") or "").strip()
        return f"{name} (with {extra})" if extra else name

    # Generic suffix strip
    for suffix in (
        " service icon", " resource icon", " category icon",
        " group icon", " icon",
    ):
        if text.lower().endswith(suffix):
            text = text[: -len(suffix)].strip()
            break
    return text.strip()


def _parse_slide_rels(z: zipfile.ZipFile, slide_path: str) -> dict[str, str]:
    rels_path = slide_path.replace("ppt/slides/", "ppt/slides/_rels/") + ".rels"
    try:
        rels_xml = z.read(rels_path)
    except KeyError:
        return {}
    root = ET.fromstring(rels_xml)
    return {r.get("Id"): r.get("Target") for r in root.findall("{%s}Relationship" % NS_REL)}


def _slide_title(slide_xml: bytes) -> str:
    root = ET.fromstring(slide_xml)
    for sp in root.iter("{%s}sp" % NS_P):
        ph = sp.find(".//{%s}ph" % NS_P)
        if ph is None:
            continue
        if ph.get("type") in ("title", "ctrTitle"):
            runs = [t.text.strip() for t in sp.iter("{%s}t" % NS_A) if t.text and t.text.strip()]
            if runs:
                return " ".join(runs)
    return ""


def _slide_pictures(slide_xml: bytes) -> list[tuple[str, str]]:
    """Return list of (descr, rId) for every picture on the slide."""
    root = ET.fromstring(slide_xml)
    out: list[tuple[str, str]] = []
    for pic in root.iter("{%s}pic" % NS_P):
        cnvpr = pic.find(".//{%s}cNvPr" % NS_P)
        descr = cnvpr.get("descr") if cnvpr is not None else None
        # Find r:embed anywhere inside this pic node — works for both
        # raster (a:blip @r:embed) and SVG (asvg:svgBlip @r:embed inside extLst)
        embed = None
        for el in pic.iter():
            attr = el.get("{%s}embed" % NS_R)
            if attr:
                embed = attr
                break
        if not descr or not embed:
            continue
        out.append((descr, embed))
    return out


def main() -> int:
    if not PPTX.exists():
        print(f"[error] PPTX not found at {PPTX}", file=sys.stderr)
        return 2

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    ICONS_DIR.mkdir(parents=True, exist_ok=True)

    z = zipfile.ZipFile(PPTX)
    slide_paths = sorted(
        [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
        key=lambda s: int(re.search(r"slide(\d+)", s).group(1)),
    )

    media_seen: dict[str, str] = {}

    def store_media(media_abs: str) -> str | None:
        if media_abs in media_seen:
            return media_seen[media_abs]
        try:
            data = z.read(media_abs)
        except KeyError:
            return None
        ext = media_abs.rsplit(".", 1)[-1].lower()
        if ext not in ("svg", "png"):
            return None
        if ext == "png" and len(data) < 800:
            return None
        digest = hashlib.sha1(data).hexdigest()[:12]
        out_name = f"{digest}.{ext}"
        out_path = ICONS_DIR / out_name
        if not out_path.exists():
            out_path.write_bytes(data)
        rel = f"icons/{out_name}"
        media_seen[media_abs] = rel
        return rel

    cats_in_order: list[str] = []
    cats: dict[str, list[dict]] = {}
    seen_pairs: set[tuple[str, str]] = set()

    for slide_path in slide_paths:
        try:
            slide_xml = z.read(slide_path)
        except KeyError:
            continue
        title = _slide_title(slide_xml)
        m = PAGINATION_RE.match(title)
        if not m:
            continue
        category = m.group(1).strip()
        if not category or category in SKIP_CATEGORIES:
            continue

        pics = _slide_pictures(slide_xml)
        if not pics:
            continue
        rel_map = _parse_slide_rels(z, slide_path)

        if category not in cats:
            cats[category] = []
            cats_in_order.append(category)

        for descr, rid in pics:
            label = _clean_descr(descr)
            if not label or len(label) > 100:
                continue
            target = rel_map.get(rid)
            if not target:
                continue
            media_abs = ("ppt/" + target.replace("../", "")).replace("//", "/")
            stored = store_media(media_abs)
            if not stored:
                continue
            key = (category, label.lower())
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            cats[category].append(
                {"id": _slug(f"{category}-{label}"), "name": label, "file": stored}
            )

    categories = []
    for cat_name in cats_in_order:
        items = cats[cat_name]
        if items:
            categories.append({"name": cat_name, "icons": items})

    manifest = {
        "source": PPTX.name,
        "category_count": len(categories),
        "icon_count": sum(len(c["icons"]) for c in categories),
        "categories": categories,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[ok] {manifest['icon_count']} icons across {manifest['category_count']} categories")
    print(f"[ok] manifest -> {MANIFEST_PATH.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
