#!/usr/bin/env python3
"""
Author the HLD and LLD architecture diagrams for the RDR Dashboard.

Builds two canonical SVG files in the same format produced by the in-browser
Diagram Canvas:
  - app/data/architecture_diagrams/hld.svg
  - app/data/architecture_diagrams/lld.svg

Plus their PNG raster siblings (hld.png, lld.png) for PDF/DOCX embedding.

The SVGs include a `data-state` attribute on the root <svg> carrying the
{nodes, conns, nextId} JSON the canvas reads on load, so a user can open
each diagram on the canvas page and continue editing.

Run after `tools/extract_aws_icons.py` has populated the manifest.
"""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parents[1]
ICONS_DIR = REPO / "app" / "static" / "aws-icons"
MANIFEST = ICONS_DIR / "manifest.json"
DIAGRAMS_DIR = REPO / "app" / "data" / "architecture_diagrams"

CANVAS_W = 2000
CANVAS_H = 1400
GRID_BG = (
    "<defs>"
    '<marker id="aws-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
    'markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
    '<path d="M 0 0 L 10 5 L 0 10 z" fill="#0D2C54"/>'
    "</marker>"
    "</defs>"
)

# AWS-standard group styling (matches the official AWS Architecture Icons
# "Groups" deck section: AWS Cloud, Region, VPC, Subnets).
GROUP_STYLES: dict[str, dict] = {
    "cloud": {
        "stroke": "#242F3D",          # AWS squid-ink
        "dash": "0",                  # solid border for AWS Cloud
        "label_color": "#242F3D",
        "icon_label": "AWS Cloud (with AWS logo)",
    },
    "region": {
        "stroke": "#00A4A6",          # AWS teal for region
        "dash": "10 4",
        "label_color": "#00A4A6",
        "icon_label": "Region",
    },
    "vpc": {
        "stroke": "#8C4FFF",          # AWS purple for networking
        "dash": "10 4",
        "label_color": "#8C4FFF",
        "icon_label": "VPC",
    },
    "public-subnet": {
        "stroke": "#7AA116",          # AWS green for public subnets
        "dash": "4 4",
        "label_color": "#7AA116",
        "icon_label": None,
    },
    "private-subnet": {
        "stroke": "#1E6FCE",          # blue for private subnets
        "dash": "4 4",
        "label_color": "#1E6FCE",
        "icon_label": None,
    },
}


def load_icon_index() -> dict[str, str]:
    """Return {name: file_relpath} for every icon in the manifest."""
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for cat in data["categories"]:
        for icon in cat["icons"]:
            out[icon["name"]] = icon["file"]
    return out


def icon_data_uri(rel: str, *, prefer_png: bool = False) -> str:
    """Read an icon file from disk and return a data: URI (so SVGs are self-contained).

    When prefer_png is True and the source is an SVG, render it to a PNG via
    svglib + reportlab so the resulting outer SVG can be rasterised by tools
    that don't follow data:image/svg+xml references (e.g. svglib itself).
    """
    path = ICONS_DIR / rel
    raw = path.read_bytes()
    ext = rel.rsplit(".", 1)[-1].lower()
    if ext == "png":
        return f"data:image/png;base64,{base64.b64encode(raw).decode('ascii')}"
    if ext != "svg":
        raise ValueError(f"unsupported icon ext: {rel}")

    if not prefer_png:
        return f"data:image/svg+xml;base64,{base64.b64encode(raw).decode('ascii')}"

    # Inline-rasterise the SVG icon to a PNG data URI for embedding in the
    # PNG-bound diagram SVG.
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPM
        drawing = svg2rlg(io.BytesIO(raw))
        if drawing is not None:
            png = renderPM.drawToString(drawing, fmt="PNG", dpi=200)
            return f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}"
    except Exception:
        pass
    return f"data:image/svg+xml;base64,{base64.b64encode(raw).decode('ascii')}"


# ---------------------------------------------------------------------------
# Diagram model
# ---------------------------------------------------------------------------

def make_node(nid: int, x: int, y: int, name: str, file_uri: str, label: str | None = None,
              w: int = 64, h: int = 64) -> dict:
    return {
        "id": f"n-{nid}",
        "x": x, "y": y, "w": w, "h": h,
        "name": name,
        "file": file_uri,
        "label": label or name,
    }


def make_conn(cid: int, src: dict, dst: dict, label: str = "") -> dict:
    return {"id": f"c-{cid}", "from": src["id"], "to": dst["id"], "label": label}


def make_group(gid: int, kind: str, x: int, y: int, w: int, h: int, label: str,
               idx: dict[str, str], *, prefer_png: bool = False) -> dict:
    """A labeled bounding box (AWS Cloud / Region / VPC / Subnet)."""
    style = GROUP_STYLES[kind]
    icon_uri = ""
    icon_label = style.get("icon_label")
    if icon_label and icon_label in idx:
        icon_uri = icon_data_uri(idx[icon_label], prefer_png=prefer_png)
    return {
        "id": f"g-{gid}",
        "kind": kind,
        "x": x, "y": y, "w": w, "h": h,
        "label": label,
        "icon_uri": icon_uri,
    }


# ---------------------------------------------------------------------------
# Build HLD
# ---------------------------------------------------------------------------

def build_hld(idx: dict[str, str], *, prefer_png: bool = False) -> tuple[list, list, list, int]:
    """High-Level Design — AWS-standard grouping, generic labels.

    Symmetric layout, AWS Cloud → Region containers. No region name
    leaked. No project-specific identifiers. IAM is annotated on the
    application node per AWS standard (not drawn as a separate node).
    """

    def U(name: str) -> str:
        f = idx.get(name)
        if not f:
            raise KeyError(f"icon not in manifest: {name!r}")
        return icon_data_uri(f, prefer_png=prefer_png)

    nodes: list[dict] = []
    conns: list[dict] = []
    groups: list[dict] = []
    nid, cid, gid = [0], [0], [0]

    def add(name, x, y, label=None, w=72, h=72):
        nid[0] += 1
        n = make_node(nid[0], x, y, name, U(name), label, w=w, h=h)
        nodes.append(n)
        return n

    def link(a, b, label=""):
        cid[0] += 1
        conns.append(make_conn(cid[0], a, b, label))

    def group(kind, x, y, w, h, label):
        gid[0] += 1
        groups.append(make_group(gid[0], kind, x, y, w, h, label, idx,
                                 prefer_png=prefer_png))

    # Containers (back layer)
    group("cloud",  240, 120, 1520, 1080, "AWS Cloud")
    group("region", 300, 200,  1400,  900, "Region")

    # Outside AWS
    operator = add("General Icons category — Authenticated user",
                   80, 580, label="Operator")

    # Single horizontal flow inside Region
    alb = add("Elastic Load Balancing — Application Load Balancer",
              380, 580, label="Application Load\nBalancer · :443")
    app = add("AWS Lambda service icon — Lambda function",
              720, 580, label="Web Application")

    # Data tier (symmetric pair around y=580)
    rds = add("Amazon Relational Database Service (Amazon RDS)",
              1100, 380, label="Amazon RDS\n(PostgreSQL)")
    s3  = add("Amazon Simple Storage Service (Amazon S3)",
              1100, 780, label="Amazon S3\n(Uploads)")

    # Observability
    cw  = add("Amazon CloudWatch", 1500, 580, label="Amazon CloudWatch\n(Logs · Metrics)")

    # Connectors
    link(operator, alb, "HTTPS :443")
    link(alb,      app, "HTTP :8001")
    link(app,      rds, "TCP :5432")
    link(app,      s3,  "HTTPS :443")
    link(app,      cw,  "Logs · Metrics")

    return nodes, conns, groups, max(nid[0], cid[0], gid[0]) + 1


# ---------------------------------------------------------------------------
# Build LLD
# ---------------------------------------------------------------------------

def build_lld(idx: dict[str, str], *, prefer_png: bool = False) -> tuple[list, list, list, int]:
    """Low-Level Design — AWS-standard, generic, symmetric, no overlap.

    Container nesting:
      AWS Cloud
        └── Region
              ├── Amazon CloudWatch (regional service, top-right)
              ├── Amazon S3         (regional service, bottom-right)
              └── VPC
                    ├── Public Subnet  → Application Load Balancer
                    └── Private Subnet → 2× EC2  +  Amazon RDS (Multi-AZ)

    Multiplicity is shown by stacked EC2 icons inside the Private Subnet.
    Per AWS reference style, a single representative connector goes from
    the compute group to each external service — we do not draw N×M
    fan-out arrows. This avoids overlap and matches the AWS Architecture
    Center sample diagrams.

    Operator sits outside AWS Cloud. IAM is annotated on the EC2 label.
    No region name, no project-specific identifiers anywhere.
    """

    def U(name): return icon_data_uri(idx[name], prefer_png=prefer_png)

    nodes: list[dict] = []
    conns: list[dict] = []
    groups: list[dict] = []
    nid, cid, gid = [0], [0], [0]

    def add(name, x, y, label=None, w=72, h=72):
        nid[0] += 1
        n = make_node(nid[0], x, y, name, U(name), label, w=w, h=h)
        nodes.append(n)
        return n

    def link(a, b, label=""):
        cid[0] += 1
        conns.append(make_conn(cid[0], a, b, label))

    def group(kind, x, y, w, h, label):
        gid[0] += 1
        groups.append(make_group(gid[0], kind, x, y, w, h, label, idx,
                                 prefer_png=prefer_png))

    # ---------------- canvas geometry ----------------
    # Vertically centred at y_mid = 700.  Symmetric around it.
    y_mid = 700
    icon_w = 72

    # Containers (back layer, drawn first)
    group("cloud",   220,  80, 1700, 1240, "AWS Cloud")
    group("region",  280, 180, 1580, 1080, "Region")
    group("vpc",     340, 320, 1140,  760, "VPC")
    group("public-subnet",  400, 420, 280, 480, "Public Subnet")
    group("private-subnet", 760, 420, 660, 560, "Private Subnet")

    # ---------------- nodes ----------------
    # Operator (outside AWS Cloud)
    operator = add("General Icons category — Authenticated user",
                   80, y_mid - icon_w // 2, label="Operator")

    # Public subnet — ALB centred inside it
    alb = add("Elastic Load Balancing — Application Load Balancer",
              504, y_mid - icon_w // 2,
              label="Application Load\nBalancer\n:443")

    # Private subnet — single EC2 instance (vertically centred)
    ec2 = add("Amazon EC2 — AMI", 880, y_mid - icon_w // 2,
              label="EC2 Instance\nWeb Application\nIAM Role attached")

    # RDS sits to the right of the EC2, vertically centred on the same row
    rds = add("Amazon RDS — Multi-AZ", 1248, y_mid - icon_w // 2,
              label="Amazon RDS\n(PostgreSQL)\nMulti-AZ\n:5432")

    # Regional services (inside Region, outside VPC)
    s3 = add("Amazon S3 — General purpose bucket",
             1620, y_mid - 220,
             label="Amazon S3\n(Uploads)\nServer-side encryption")
    cw = add("Amazon CloudWatch — Logs",
             1620, y_mid + 148,
             label="Amazon CloudWatch\n(Logs · Metrics)")

    # ---------------- connectors (no overlap) ----------------
    link(operator, alb, "HTTPS :443")
    link(alb, ec2, "HTTP :8001")
    link(ec2, rds, "TCP :5432")
    link(ec2, s3,  "HTTPS :443")
    link(ec2, cw,  "PutLogEvents")

    return nodes, conns, groups, max(nid[0], cid[0], gid[0]) + 1


# ---------------------------------------------------------------------------
# SVG renderer (matches the in-browser canvas output exactly)
# ---------------------------------------------------------------------------

def _clip_line_to_box(cx1, cy1, cx2, cy2, x, y, w, h, *, pad=6):
    """Clip the line from (cx1,cy1)→(cx2,cy2) at the rectangle (x..x+w, y..y+h)
    inflated by pad pixels. Returns the new endpoint on the rectangle's border
    closest to (cx1,cy1). Falls back to (cx2,cy2) if the line is degenerate."""
    rx1, ry1 = x - pad, y - pad
    rx2, ry2 = x + w + pad, y + h + pad
    dx, dy = cx1 - cx2, cy1 - cy2
    if dx == 0 and dy == 0:
        return cx2, cy2
    # parametric: P = (cx2,cy2) + t * (dx,dy) for t in [0,1] reaches (cx1,cy1)
    ts = []
    if dx != 0:
        for bx in (rx1, rx2):
            t = (bx - cx2) / dx
            yy = cy2 + t * dy
            if 0 < t <= 1 and ry1 <= yy <= ry2:
                ts.append(t)
    if dy != 0:
        for by in (ry1, ry2):
            t = (by - cy2) / dy
            xx = cx2 + t * dx
            if 0 < t <= 1 and rx1 <= xx <= rx2:
                ts.append(t)
    if not ts:
        return cx2, cy2
    t = min(ts)
    return cx2 + t * dx, cy2 + t * dy


def _connector_endpoints(a, b):
    """Compute the visible (line) endpoints between node a and b so that the
    arrowhead lands at the receiving icon's edge, not behind its center."""
    ax = a["x"] + a["w"] / 2; ay = a["y"] + a["h"] / 2
    bx = b["x"] + b["w"] / 2; by = b["y"] + b["h"] / 2
    # source endpoint: clip line going out of A toward B
    sx, sy = _clip_line_to_box(bx, by, ax, ay, a["x"], a["y"], a["w"], a["h"])
    # target endpoint: clip line going out of B toward A
    tx, ty = _clip_line_to_box(ax, ay, bx, by, b["x"], b["y"], b["w"], b["h"])
    return sx, sy, tx, ty


def _arrowhead_polygon(sx, sy, tx, ty, *, size=9, color="#0D2C54"):
    """Return an SVG <polygon> string drawing a filled arrowhead at (tx,ty),
    pointing in the direction from (sx,sy) → (tx,ty). Drawn explicitly so
    the rendered output does not depend on SVG marker resolution (which
    some downstream tools — Word, ImageMagick — handle inconsistently)."""
    import math
    dx, dy = tx - sx, ty - sy
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length        # unit vector toward target
    # left/right normals
    lx, ly = -uy, ux
    # arrowhead base sits `size` behind the tip
    bx, by = tx - ux * size, ty - uy * size
    p1 = (tx, ty)
    p2 = (bx + lx * size * 0.5, by + ly * size * 0.5)
    p3 = (bx - lx * size * 0.5, by - ly * size * 0.5)
    pts = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in (p1, p2, p3))
    return f'<polygon points="{pts}" fill="{color}" stroke="none"/>'


def render_svg(nodes: list[dict], conns: list[dict], groups: list[dict],
               next_id: int) -> str:
    state = json.dumps({
        "nodes": nodes, "conns": conns,
        "groups": groups, "nextId": next_id,
    })
    parts: list[str] = []
    parts.append('<?xml version="1.0" encoding="UTF-8"?>\n')
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'class="dgm-canvas" id="canvas" '
        f'width="{CANVAS_W}" height="{CANVAS_H}" '
        f'viewBox="0 0 {CANVAS_W} {CANVAS_H}" '
        f'data-state="{escape(state, {chr(34): "&quot;"})}">'
    )
    parts.append(GRID_BG)
    # background
    parts.append('<rect width="100%" height="100%" fill="#ffffff"/>')

    # ---- groups (back layer): containers + their AWS-icon badges ----
    for g in groups:
        s = GROUP_STYLES[g["kind"]]
        dash_attr = "" if s["dash"] == "0" else f'stroke-dasharray="{s["dash"]}"'
        parts.append(
            f'<g class="group group-{g["kind"]}" data-id="{g["id"]}">'
            f'<rect x="{g["x"]}" y="{g["y"]}" '
            f'width="{g["w"]}" height="{g["h"]}" rx="10" '
            f'fill="none" stroke="{s["stroke"]}" stroke-width="1.5" {dash_attr}/>'
        )
        # group label sits at the top-left, on a white pill
        label = g["label"]
        char_w = 6.6
        pill_w = max(60, int(len(label) * char_w + 40))
        # icon badge, if any
        if g["icon_uri"]:
            parts.append(
                f'<image href="{g["icon_uri"]}" xlink:href="{g["icon_uri"]}" '
                f'x="{g["x"] + 10}" y="{g["y"] - 14}" width="28" height="28"/>'
            )
            text_x = g["x"] + 46
        else:
            text_x = g["x"] + 14
        parts.append(
            f'<rect x="{text_x - 6}" y="{g["y"] - 8}" '
            f'width="{pill_w}" height="18" rx="3" '
            f'fill="#ffffff" stroke="{s["stroke"]}" stroke-width="0.5"/>'
            f'<text x="{text_x}" y="{g["y"] + 4}" '
            f'font-family="Plus Jakarta Sans, Helvetica, sans-serif" '
            f'font-size="11" font-weight="700" '
            f'fill="{s["label_color"]}">{escape(label)}</text>'
            f'</g>'
        )

    parts.append('<g id="root">')

    # ---- connectors first (so nodes render on top) ----
    nidx = {n["id"]: n for n in nodes}
    for c in conns:
        a = nidx.get(c["from"]); b = nidx.get(c["to"])
        if not a or not b:
            continue
        ax, ay, bx, by = _connector_endpoints(a, b)
        # Note: explicit polygon arrowhead instead of SVG markers.
        # Markers are unreliable across renderers (Word's SVG engine and
        # several converters drop them silently). A polygon is universal.
        # Shorten the line so its tip sits at the arrowhead base, not behind it.
        import math as _m
        dx, dy = bx - ax, by - ay
        length = _m.hypot(dx, dy) or 1.0
        ux, uy = dx / length, dy / length
        line_tx, line_ty = bx - ux * 9, by - uy * 9
        parts.append(
            f'<g class="conn-group" data-id="{c["id"]}">'
            f'<line class="conn" x1="{ax}" y1="{ay}" x2="{line_tx}" y2="{line_ty}" '
            f'stroke="#0D2C54" stroke-width="2" fill="none"/>'
            + _arrowhead_polygon(ax, ay, bx, by, size=9, color="#0D2C54")
        )
        if c["label"]:
            mx = (ax + bx) / 2; my = (ay + by) / 2 - 4
            label_lines = c["label"].split("\n")
            # widest line for the white backplate
            char_w = 5.6  # rough average per glyph at 10px
            max_chars = max(len(L) for L in label_lines) if label_lines else 0
            pill_w = max(28, int(max_chars * char_w + 12))
            pill_h = 14 * len(label_lines) + 4
            parts.append(
                f'<rect x="{mx - pill_w / 2}" y="{my - 11}" '
                f'width="{pill_w}" height="{pill_h}" rx="3" '
                f'fill="#ffffff" fill-opacity="0.92" stroke="#d8e2ec" stroke-width="0.5"/>'
            )
            for line_idx, line_text in enumerate(label_lines):
                dy = line_idx * 12
                parts.append(
                    f'<text class="conn-label" x="{mx}" y="{my + dy}" '
                    f'text-anchor="middle" '
                    f'font-family="Plus Jakarta Sans, Helvetica, sans-serif" '
                    f'font-size="10" fill="#5a7898">{escape(line_text)}</text>'
                )
        parts.append('</g>')

    # ---- nodes ----
    for n in nodes:
        # Note: no <rect class="bbox"> in the saved SVG. The bbox exists
        # only on the live canvas to show the selected-node halo. Several
        # downstream rasterisers ignore stroke="transparent" and would
        # render it as a black square around every icon.
        parts.append(
            f'<g class="node" data-id="{n["id"]}" '
            f'transform="translate({n["x"]}, {n["y"]})">'
            f'<image href="{n["file"]}" xlink:href="{n["file"]}" '
            f'width="{n["w"]}" height="{n["h"]}" x="0" y="0"/>'
        )
        for line_idx, line_text in enumerate(n["label"].split("\n")):
            dy = line_idx * 13
            parts.append(
                f'<text class="label-text" x="{n["w"] / 2}" '
                f'y="{n["h"] + 14 + dy}" text-anchor="middle" '
                f'font-family="Plus Jakarta Sans, Helvetica, sans-serif" '
                f'font-size="11" fill="#0F2744">{escape(line_text)}</text>'
            )
        parts.append('</g>')

    parts.append('</g></svg>\n')
    return "".join(parts)


# ---------------------------------------------------------------------------
# SVG -> PNG (pure Python via svglib + reportlab)
# ---------------------------------------------------------------------------

def svg_to_png(svg_text: str, out_path: Path, *, dpi: int = 200) -> bool:
    try:
        from svglib.svglib import svg2rlg
        from reportlab.graphics import renderPM
    except Exception as exc:
        print(f"[warn] svglib/reportlab not available — skipping PNG ({exc})")
        return False
    try:
        drawing = svg2rlg(io.BytesIO(svg_text.encode("utf-8")))
        if drawing is None:
            print(f"[warn] svglib could not parse {out_path.name}")
            return False
        png = renderPM.drawToString(drawing, fmt="PNG", dpi=dpi)
        out_path.write_bytes(png)
        return True
    except Exception as exc:
        print(f"[warn] PNG render failed for {out_path.name}: {exc}")
        return False


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> int:
    if not MANIFEST.exists():
        print(f"[error] icon manifest missing: {MANIFEST}\n"
              f"        Run `python tools/extract_aws_icons.py` first.", file=sys.stderr)
        return 2

    DIAGRAMS_DIR.mkdir(parents=True, exist_ok=True)
    idx = load_icon_index()

    for which, builder in (("hld", build_hld), ("lld", build_lld)):
        # 1) canonical SVG: keeps icons as SVG data URIs (vector, browser-rendered)
        try:
            nodes, conns, groups, next_id = builder(idx, prefer_png=False)
        except KeyError as exc:
            print(f"[error] {which.upper()}: {exc}", file=sys.stderr)
            return 3
        svg_text = render_svg(nodes, conns, groups, next_id)
        svg_path = DIAGRAMS_DIR / f"{which}.svg"
        svg_path.write_bytes(svg_text.encode("utf-8"))

        # 2) PNG-friendly variant
        try:
            nodes_p, conns_p, groups_p, next_id_p = builder(idx, prefer_png=True)
            svg_for_png = render_svg(nodes_p, conns_p, groups_p, next_id_p)
            png_path = DIAGRAMS_DIR / f"{which}.png"
            ok = svg_to_png(svg_for_png, png_path)
        except Exception as exc:
            ok = False
            print(f"[warn] {which.upper()} png pass failed: {exc}")

        print(f"[ok] {which.upper()}: {len(nodes)} nodes, {len(conns)} connectors, "
              f"{len(groups)} groups -> {svg_path.relative_to(REPO)} "
              f"({len(svg_text):,} bytes)"
              + (f", {png_path.relative_to(REPO)}" if ok else " (no PNG)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
