#!/usr/bin/env python3
"""
Download one or more sample web pages (HTML + CSS + JS + images + fonts) into
a local folder so the snapshot can be shared as a reference for the
Architecture_Doc_Viewer brand kit work.

Usage
-----
    python tools/download_sample_pages.py <url1> [<url2> ...]
    python tools/download_sample_pages.py https://example.com/foo

Options
-------
    --out DIR        Output root directory (default: ./samples)
    --no-assets      Only save the HTML, skip CSS / JS / images / fonts
    --timeout SEC    Per-request timeout (default: 20)
    --user-agent UA  Override the User-Agent string

Output layout
-------------
    samples/
      page-001--example-com-foo/
        index.html           <-- rewritten to use local asset paths
        original.html        <-- exact bytes returned by the server
        assets/              <-- every CSS / JS / image / font that was reachable
        manifest.json        <-- url, fetched_at, asset list, failures

Notes
-----
- Stdlib only. No `pip install` required.
- If a page sits behind SSO (e.g., w.amazon.com Midway), urllib will not have
  your browser cookies; the script reports the auth failure clearly so you
  can fall back to "save complete page" from the browser instead.
- One CSS @import level is followed; deeper chains are skipped to keep the
  download bounded.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import html
import json
import mimetypes
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Attributes the parser treats as asset references.
ASSET_ATTRS: dict[str, tuple[str, ...]] = {
    "link": ("href",),
    "script": ("src",),
    "img": ("src", "data-src"),
    "source": ("src", "srcset"),
    "video": ("src", "poster"),
    "audio": ("src",),
    "iframe": ("src",),
    "use": ("href", "xlink:href"),
}

# Tags whose content we do not want to descend into for asset extraction.
SKIP_TAGS: frozenset[str] = frozenset({"noscript"})


# ---------------------------------------------------------------------------
# HTML parsing
# ---------------------------------------------------------------------------

@dataclass
class AssetRef:
    """A single discovered asset reference inside the HTML."""
    tag: str
    attr: str
    raw: str
    occurrence: int  # which textual occurrence of `raw` this is, 0-indexed


class _AssetCollector(HTMLParser):
    """Walk the HTML tree and gather every asset URL referenced from tags."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.assets: list[AssetRef] = []
        self.inline_css_blocks: list[str] = []
        self._inside_style = False
        self._style_buffer: list[str] = []
        self._raw_counts: dict[str, int] = {}

    def _add(self, tag: str, attr: str, value: str | None) -> None:
        if not value:
            return
        # Drop tracking pixels and JS noise that we cannot meaningfully follow.
        if value.startswith(("data:", "javascript:", "mailto:", "#")):
            return
        if attr == "srcset":
            # `srcset` may contain "url 1x, url 2x" pairs — emit each url separately.
            for chunk in value.split(","):
                ref = chunk.strip().split(" ", 1)[0].strip()
                if ref:
                    self._record(tag, attr, ref)
            return
        self._record(tag, attr, value)

    def _record(self, tag: str, attr: str, raw: str) -> None:
        occ = self._raw_counts.get(raw, 0)
        self._raw_counts[raw] = occ + 1
        self.assets.append(AssetRef(tag=tag, attr=attr, raw=raw, occurrence=occ))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            return
        if tag == "style":
            self._inside_style = True
            self._style_buffer = []
            return
        attrs_d = {k.lower(): v for k, v in attrs}
        for attr in ASSET_ATTRS.get(tag, ()):
            if attr in attrs_d:
                self._add(tag, attr, attrs_d[attr])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "style" and self._inside_style:
            self._inside_style = False
            block = "".join(self._style_buffer).strip()
            if block:
                self.inline_css_blocks.append(block)
            self._style_buffer = []

    def handle_data(self, data: str) -> None:
        if self._inside_style:
            self._style_buffer.append(data)


_CSS_URL_RE = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:url\(\s*)?(['"])([^'"]+)\1""", re.IGNORECASE)


def extract_css_urls(css_text: str) -> list[str]:
    found: list[str] = []
    for m in _CSS_URL_RE.finditer(css_text):
        ref = m.group(2).strip()
        if ref and not ref.startswith(("data:", "#")):
            found.append(ref)
    for m in _CSS_IMPORT_RE.finditer(css_text):
        ref = m.group(2).strip()
        if ref and not ref.startswith("data:"):
            found.append(ref)
    return found


# ---------------------------------------------------------------------------
# Network
# ---------------------------------------------------------------------------

@dataclass
class Fetched:
    url: str
    status: int
    content_type: str
    body: bytes
    final_url: str


def fetch(url: str, *, timeout: float, user_agent: str) -> Fetched:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        return Fetched(
            url=url,
            status=resp.status,
            content_type=resp.headers.get_content_type(),
            body=body,
            final_url=resp.geturl(),
        )


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, max_len: int = 80) -> str:
    s = _SLUG_RE.sub("-", text.lower()).strip("-")
    return s[:max_len] or "page"


def page_folder_name(index: int, url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    base = parsed.netloc + parsed.path
    return f"page-{index:03d}--{slugify(base)}"


def asset_local_path(asset_url: str, content_type: str | None) -> Path:
    """Map an absolute asset URL to a stable relative path under assets/."""
    parsed = urllib.parse.urlparse(asset_url)
    host = parsed.netloc or "local"
    path = parsed.path or "/"
    if path.endswith("/"):
        path = path + "index"
    # Replace any unsafe Windows path chars.
    safe_path = re.sub(r"[<>:\"|?*]", "_", path)
    candidate = Path("assets") / host / safe_path.lstrip("/")
    # Guarantee a sensible extension so browsers can preview the snapshot.
    if not candidate.suffix:
        ext = mimetypes.guess_extension(content_type or "") or ""
        if not ext and "css" in (content_type or ""):
            ext = ".css"
        elif not ext and "javascript" in (content_type or ""):
            ext = ".js"
        elif not ext and "html" in (content_type or ""):
            ext = ".html"
        candidate = candidate.with_suffix(ext)
    if parsed.query:
        # Disambiguate query-stringed assets without putting `?` in the filename.
        digest = hashlib.md5(parsed.query.encode("utf-8")).hexdigest()[:8]
        candidate = candidate.with_name(candidate.stem + "_" + digest + candidate.suffix)
    return candidate


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


# ---------------------------------------------------------------------------
# Per-page download
# ---------------------------------------------------------------------------

@dataclass
class PageResult:
    url: str
    folder: Path
    asset_count: int = 0
    failures: list[tuple[str, str]] = field(default_factory=list)


def _resolve(base: str, ref: str) -> str:
    return urllib.parse.urljoin(base, ref)


def _replace_in_html(html_text: str, raw: str, occurrence: int, replacement: str) -> str:
    """Replace the Nth occurrence of `raw` (attribute value) in the HTML."""
    # Find quoted occurrence first (most attributes), then bare.
    quote_variants = [f'"{raw}"', f"'{raw}'", raw]
    seen = 0
    for variant in quote_variants:
        idx = -1
        while True:
            idx = html_text.find(variant, idx + 1)
            if idx == -1:
                break
            if seen == occurrence:
                # Preserve quoting style by replacing only the inner ref.
                if variant.startswith(("'", '"')):
                    quote = variant[0]
                    return (
                        html_text[: idx + 1]
                        + replacement
                        + html_text[idx + 1 + len(raw) :]
                    )
                return html_text[:idx] + replacement + html_text[idx + len(raw) :]
            seen += 1
    return html_text  # not found — leave HTML unchanged


def download_page(
    url: str,
    out_dir: Path,
    *,
    fetch_assets: bool,
    timeout: float,
    user_agent: str,
) -> PageResult:
    print(f"\n=== {url} ===")
    result = PageResult(url=url, folder=out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        fetched = fetch(url, timeout=timeout, user_agent=user_agent)
    except urllib.error.HTTPError as exc:
        msg = f"HTTP {exc.code} {exc.reason}"
        if exc.code in (401, 403):
            msg += (
                " — page likely requires SSO. Save the page from your browser "
                "(Ctrl+S → 'Webpage, Complete') and zip the resulting folder instead."
            )
        result.failures.append((url, msg))
        print("  failed:", msg)
        return result
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        result.failures.append((url, f"network error: {exc}"))
        print("  failed:", exc)
        return result

    html_bytes = fetched.body
    (out_dir / "original.html").write_bytes(html_bytes)
    try:
        html_text = html_bytes.decode("utf-8")
    except UnicodeDecodeError:
        html_text = html_bytes.decode("latin-1", errors="replace")

    parser = _AssetCollector()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception as exc:  # broad — HTMLParser can choke on weird input
        result.failures.append((url, f"html parse warning: {exc}"))

    assets = list(parser.assets)
    # Pull `url(...)` refs out of inline <style> blocks too.
    for block in parser.inline_css_blocks:
        for ref in extract_css_urls(block):
            assets.append(AssetRef(tag="style", attr="url()", raw=ref, occurrence=0))

    rewritten = html_text
    downloaded: dict[str, Path] = {}
    if fetch_assets:
        for ref in assets:
            absolute = _resolve(fetched.final_url, ref.raw)
            if absolute in downloaded:
                local = downloaded[absolute]
            else:
                try:
                    sub = fetch(absolute, timeout=timeout, user_agent=user_agent)
                except urllib.error.HTTPError as exc:
                    result.failures.append((absolute, f"HTTP {exc.code} {exc.reason}"))
                    print(f"  skip  {absolute}  ({exc.code})")
                    continue
                except (urllib.error.URLError, OSError, TimeoutError) as exc:
                    result.failures.append((absolute, str(exc)))
                    print(f"  skip  {absolute}  ({exc})")
                    continue
                local = asset_local_path(absolute, sub.content_type)
                full_local = out_dir / local
                if "css" in sub.content_type:
                    # Follow one level of CSS dependencies (urls + @imports).
                    css_text = sub.body.decode("utf-8", errors="replace")
                    css_rewritten = css_text
                    for css_ref in extract_css_urls(css_text):
                        css_abs = _resolve(absolute, css_ref)
                        try:
                            css_sub = fetch(css_abs, timeout=timeout, user_agent=user_agent)
                        except Exception as exc:
                            result.failures.append((css_abs, str(exc)))
                            continue
                        css_local = asset_local_path(css_abs, css_sub.content_type)
                        write_bytes(out_dir / css_local, css_sub.body)
                        # Compute path relative to the CSS file's directory.
                        rel = os.path.relpath(out_dir / css_local, (out_dir / local).parent)
                        css_rewritten = css_rewritten.replace(css_ref, rel.replace("\\", "/"))
                        result.asset_count += 1
                    write_bytes(full_local, css_rewritten.encode("utf-8"))
                else:
                    write_bytes(full_local, sub.body)
                downloaded[absolute] = local
                result.asset_count += 1
                print(f"  saved {absolute}  ->  {local}")
            # Rewrite the HTML reference to the local relative path.
            rewritten = _replace_in_html(
                rewritten, ref.raw, ref.occurrence, str(local).replace("\\", "/")
            )
    else:
        print("  --no-assets: kept HTML only")

    (out_dir / "index.html").write_text(rewritten, encoding="utf-8")

    manifest = {
        "url": url,
        "final_url": fetched.final_url,
        "fetched_at": _dt.datetime.utcnow().isoformat() + "Z",
        "status": fetched.status,
        "content_type": fetched.content_type,
        "asset_count": result.asset_count,
        "failures": [{"url": u, "reason": r} for u, r in result.failures],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download sample web pages with assets for offline review.",
    )
    parser.add_argument("urls", nargs="+", help="One or more page URLs.")
    parser.add_argument(
        "--out",
        default="samples",
        help="Output root directory (default: ./samples).",
    )
    parser.add_argument("--no-assets", action="store_true",
                        help="Save only the HTML; skip CSS / JS / images / fonts.")
    parser.add_argument("--timeout", type=float, default=20.0,
                        help="Per-request timeout in seconds (default: 20).")
    parser.add_argument("--user-agent", default=DEFAULT_UA,
                        help="Override the User-Agent header.")
    args = parser.parse_args(argv)

    out_root = Path(args.out).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    results: list[PageResult] = []
    for i, url in enumerate(args.urls, start=1):
        if not url.startswith(("http://", "https://")):
            print(f"skipping {url!r}: not an http(s) URL", file=sys.stderr)
            continue
        folder = out_root / page_folder_name(i, url)
        results.append(
            download_page(
                url,
                folder,
                fetch_assets=not args.no_assets,
                timeout=args.timeout,
                user_agent=args.user_agent,
            )
        )

    print("\n--- summary ---")
    total_assets = 0
    total_failures = 0
    for r in results:
        total_assets += r.asset_count
        total_failures += len(r.failures)
        print(
            f"  {r.url}\n"
            f"    folder   : {r.folder}\n"
            f"    assets   : {r.asset_count}\n"
            f"    failures : {len(r.failures)}"
        )
    print(f"\nDone. {len(results)} page(s), {total_assets} asset(s), "
          f"{total_failures} failure(s). Output: {out_root}")
    print("\nZip the output folder and share it. The HTML reproductions are "
          "viewable offline by opening each `index.html`.")
    return 0 if total_failures == 0 else 0  # always exit 0; partial is success


if __name__ == "__main__":
    raise SystemExit(main())
