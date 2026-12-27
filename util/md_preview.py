#!/usr/bin/env python3
"""Convert a Markdown document to a browser-rendered US Letter PDF."""

import argparse
import sys
import tempfile
from html import escape
from pathlib import Path

import markdown
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from spell_cards import browser_executable


def make_html(source: Path) -> str:
    body = markdown.markdown(
        source.read_text(encoding="utf-8"),
        extensions=["tables", "fenced_code", "sane_lists", "toc"],
    )
    base = escape(source.resolve().parent.as_uri() + "/", quote=True)
    title = escape(source.stem)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{title}</title><base href="{base}">
<style>
@page {{ size: Letter; margin: 0.65in; }}
body {{ font: 11pt/1.45 Georgia, serif; color: #202020; }}
h1, h2, h3, h4, h5, h6 {{ font-family: Arial, sans-serif; break-after: avoid; }}
h1 {{ font-size: 24pt; }}
h2 {{ font-size: 17pt; border-bottom: 1px solid #ccc; padding-bottom: 4pt; }}
h3 {{ font-size: 13pt; }}
p, li {{ orphans: 3; widows: 3; }}
a {{ color: #245b85; }}
blockquote {{ border-left: 3px solid #aaa; margin-left: 0; padding-left: 12pt; color: #444; }}
table {{ border-collapse: collapse; width: 100%; font-size: 9pt; }}
th, td {{ border: 1px solid #ccc; padding: 5pt; vertical-align: top; overflow-wrap: anywhere; }}
th {{ background: #eee; }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; }}
pre {{ background: #f3f3f3; padding: 8pt; white-space: pre-wrap; overflow-wrap: anywhere; }}
code {{ font: 9pt/1.4 monospace; }}
img {{ max-width: 100%; height: auto; }}
hr {{ border: 0; border-top: 1px solid #ccc; margin: 14pt 0; }}
</style></head><body>{body}</body></html>"""


def render_pdf(source: Path, output: Path, browser_path: str | None = None) -> None:
    if source.resolve() == output.resolve():
        raise ValueError("Output must not overwrite the source Markdown.")
    html = make_html(source)
    with tempfile.TemporaryDirectory(prefix="md-preview-") as tmp:
        document = Path(tmp) / "preview.html"
        document.write_text(html, encoding="utf-8")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True, executable_path=browser_path or browser_executable()
            )
            try:
                page = browser.new_page(java_script_enabled=False)
                page.route(
                    "**/*",
                    lambda route: route.continue_()
                    if route.request.url.startswith(("file:", "data:"))
                    else route.abort(),
                )
                page.emulate_media(media="print")
                page.goto(document.as_uri(), wait_until="load")
                page.evaluate("document.fonts.ready")
                missing = page.locator("img").evaluate_all(
                    "images => images.filter(img => !img.complete || img.naturalWidth === 0)"
                    ".map(img => img.getAttribute('src'))"
                )
                if missing:
                    raise ValueError("Images could not be loaded: " + ", ".join(missing))
                page.locator('a[href^="#"]').evaluate_all(
                    "links => links.forEach(link => "
                    "link.href = location.href + link.getAttribute('href'))"
                )
                output.parent.mkdir(parents=True, exist_ok=True)
                page.pdf(path=str(output), print_background=True, prefer_css_page_size=True)
            finally:
                browser.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Markdown file to convert.")
    parser.add_argument("--output", "-o", type=Path, help="Output PDF path; defaults to the source with a .pdf suffix.")
    parser.add_argument("--browser", help="Path to a Chromium or Chrome executable.")
    args = parser.parse_args(argv)
    output = args.output if args.output is not None else args.source.with_suffix(".pdf")
    try:
        render_pdf(args.source, output, args.browser)
    except (OSError, ValueError, PlaywrightError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {args.source} -> {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
