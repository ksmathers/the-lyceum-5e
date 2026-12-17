#!/usr/bin/env python3
"""Generate printable spell cards from the campaign compendium."""

import argparse
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass
from html import escape
from pathlib import Path

import markdown
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "campaign" / "compendium-of-magic.md"
CHROME_MACOS = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
GM_BEGIN = "<!-- GM-ONLY:BEGIN -->"
GM_END = "<!-- GM-ONLY:END -->"
GM_SPELL = "<!-- GM-ONLY:SPELL -->"
GM_MARKERS = re.compile(r"<!-- GM-ONLY:(?:BEGIN|END|SPELL) -->")
MASTER_KNOT = re.compile(r"\bmaster[\s-]+void[\s-]+knot\b", re.IGNORECASE)
ROT13_5 = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789",
    "NOPQRSTUVWXYZABCDEFGHIJKLMnopqrstuvwxyzabcdefghijklm5678901234",
)
CIPHERS = ("rot13", "greek")
# Phonetic Latin-to-Greek transliteration; longer clusters are matched first.
GREEK_SOUNDS = {
    "th": "θ", "ph": "φ", "ch": "χ", "ps": "ψ", "ks": "ξ", "ck": "κ",
    "qu": "κου", "sh": "σ", "wh": "ου", "ng": "γγ", "oo": "ου", "ou": "ου",
    "ee": "ι",
    "a": "α", "b": "β", "c": "κ", "d": "δ", "e": "ε", "f": "φ", "g": "γ",
    "h": "ʽ", "i": "ι", "j": "τζ", "k": "κ", "l": "λ", "m": "μ", "n": "ν",
    "o": "ο", "p": "π", "q": "κ", "r": "ρ", "s": "σ", "t": "τ", "u": "υ",
    "v": "β", "w": "ου", "x": "ξ", "y": "υ", "z": "ζ",
}
# Ionic (Milesian) numerals: ones, tens, and hundreds, indexed by digit.
MILESIAN = ("_αβγδεϛζηθ", "_ικλμνξοπϟ", "_ρστυφχψωϡ")
KERAIA = "ʹ"
LOWER_KERAIA = "͵"
OVERBAR = "\u0305"
MYRIAD = "Μ"
GREEK_ZERO = "ο̄"
NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?!\d)|\d+")
GREEK_PATTERN = re.compile(
    "|".join(sorted(GREEK_SOUNDS, key=len, reverse=True)), re.IGNORECASE
)
FINAL_SIGMA = re.compile(r"σ(?![^\W\d_])")


@dataclass(frozen=True)
class Spell:
    name: str
    content: str
    display_name: str | None = None


def _greek_sound(match: re.Match[str]) -> str:
    greek = GREEK_SOUNDS[match.group().lower()]
    return greek[0].upper() + greek[1:] if match.group()[0].isupper() else greek


def cipher_text(text: str, style: str = "rot13") -> str:
    if style not in CIPHERS:
        raise ValueError(f"Unknown cipher: {style!r}")
    normalized = "".join(
        char if char.isascii() or not char.isalnum() else "?"
        for char in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(char)
    )
    if style == "rot13":
        return normalized.translate(ROT13_5)
    parts = []
    start = 0
    for number in NUMBER.finditer(normalized):
        before = normalized[number.start() - 1:number.start()]
        after = normalized[number.end():number.end() + 1]
        attached = before.isalpha() or after.isalpha()
        parts.append(_greek_words(normalized[start:number.start()]))
        parts.append(greek_numeral(int(number.group().replace(",", "")), attached=attached))
        start = number.end()
    parts.append(_greek_words(normalized[start:]))
    return "".join(parts)


def _greek_words(text: str) -> str:
    return FINAL_SIGMA.sub("ς", GREEK_PATTERN.sub(_greek_sound, text))


def milesian(value: int) -> str:
    """Return the Milesian letters for a positive integer, without marks."""
    if value <= 0:
        raise ValueError("Milesian numerals represent positive integers only.")
    if value >= 10_000:
        myriads, rest = divmod(value, 10_000)
        return milesian(myriads) + MYRIAD + (milesian(rest) if rest else "")
    thousands, rest = divmod(value, 1000)
    letters = LOWER_KERAIA + MILESIAN[0][thousands] if thousands else ""
    for place, digit in zip((2, 1, 0), f"{rest:03d}"):
        if digit != "0":
            letters += MILESIAN[place][int(digit)]
    return letters


def greek_numeral(value: int, *, attached: bool = False) -> str:
    """Mark a numeral with a keraia, or overbar it when it touches letters."""
    if value == 0:
        return GREEK_ZERO
    letters = milesian(value)
    if attached:
        return "".join(char + OVERBAR if char.isalpha() else char for char in letters)
    return letters + KERAIA


def player_text(content: str, *, fully_hidden: bool = False, cipher: str = "rot13") -> str:
    def hide(text: str) -> str:
        return cipher_text(text, cipher)


    if re.search(r"<!--\s*GM-ONLY\b", GM_MARKERS.sub("", content), re.IGNORECASE):
        raise ValueError("Unrecognized GM-only marker in spell description.")
    parts = []
    start = 0
    hidden = False
    for marker in GM_MARKERS.finditer(content):
        if marker.group() == GM_BEGIN and not hidden:
            public = content[start:marker.start()]
            parts.append(hide(public) if fully_hidden else public)
            hidden = True
            start = marker.end()
        elif marker.group() == GM_END and hidden:
            parts.append(hide(content[start:marker.start()]))
            hidden = False
            start = marker.end()
        else:
            raise ValueError("Invalid or nested GM-only markers in spell description.")
    if hidden:
        raise ValueError("Unclosed GM-only passage in spell description.")
    remaining = content[start:]
    parts.append(hide(remaining) if fully_hidden else remaining)
    return "".join(parts).strip()


def extract_spells(text: str, cipher: str = "rot13") -> list[Spell]:
    """Extract spell descriptions, excluding the index and campaign rules."""
    sections = re.split(r"(?m)^## Part (?:I|II|III): .+$", text)
    if len(sections) != 4:
        raise ValueError("Expected the three spell description sections in the compendium.")

    spells: list[Spell] = []
    seen: set[str] = set()
    for section in sections[1:]:
        for match in re.finditer(
            r"(?ms)^### ([^\n]+)\n(.*?)(?=^### |\Z)", section
        ):
            name, content = match.group(1).strip(), match.group(2).strip()
            content = re.sub(r"\n\n---\s*$", "", content).strip()
            if not name or not content:
                raise ValueError(f"Empty spell name or description: {name!r}")
            if name.casefold() in seen:
                raise ValueError(f"Duplicate spell name: {name}")
            seen.add(name.casefold())
            fully_hidden = content.startswith(GM_SPELL)
            if fully_hidden:
                content = content[len(GM_SPELL):].strip()
            content = player_text(content, fully_hidden=fully_hidden, cipher=cipher)
            if not content:
                raise ValueError(f"Spell has no player-facing description: {name}")
            display_name = cipher_text(name, cipher) if fully_hidden else None
            if MASTER_KNOT.search(display_name or name) or MASTER_KNOT.search(content):
                raise ValueError(
                    f"Spell {name!r} contains an unmarked Master Void-Knot reference."
                )
            spells.append(Spell(name, content, display_name))
    if not spells:
        raise ValueError("No spell descriptions found.")
    return spells


def select_spells(spells: list[Spell], names: list[str]) -> list[Spell]:
    by_name = {spell.name.casefold(): spell for spell in spells}
    selected: list[Spell] = []
    seen: set[str] = set()
    for name in names:
        key = name.strip().casefold()
        if key not in by_name:
            raise ValueError(f"Unknown spell: {name!r}. Use --list to see available names.")
        if key in seen:
            raise ValueError(f"Spell selected more than once: {name!r}")
        seen.add(key)
        selected.append(by_name[key])
    return selected


def make_html(spells: list[Spell]) -> str:
    fronts = []
    backs = []
    for index, spell in enumerate(spells):
        body = markdown.markdown(spell.content)
        title = spell.display_name or spell.name
        flow = f'<div class="flow"><h1>{escape(title)}</h1>{body}</div>'
        name = escape(title, quote=True)
        fronts.append(
            f'<article class="card front" data-name="{name}" data-index="{index}">'
            f'<div class="content">{flow}</div></article>'
        )
        backs.append(
            f'<article class="card back" data-index="{index}">'
            f'<div class="content">{flow}</div></article>'
        )
    blank = '<div class="card blank"></div>'
    pages = []
    for i in range(0, len(fronts), 2):
        front = fronts[i : i + 2]
        back = backs[i : i + 2]
        if len(front) == 1:
            front.append(blank)
            back.append(blank)
        pages.append('<section class="page">' + "".join(front) + "</section>")
        pages.append('<section class="page">' + "".join(reversed(back)) + "</section>")
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>
@page { size: letter; margin: 0; }
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
.page {
  width: 8.5in; height: 11in; padding: 0.25in 0.125in;
  display: flex; align-items: flex-start; gap: 0.25in;
  break-after: page;
}
.page:last-child { break-after: auto; }
.card {
  flex: none; width: 4in; height: 6in; border: 1px solid black;
  padding: 0.13in; font: 9pt/1.16 Georgia, serif;
}
.blank { border: 0; }
.content { width: 100%; height: 100%; overflow: hidden; position: relative; }
.flow {
 position: absolute; top: 0; left: 0; width: calc(200% + 12px); height: 100%;
 columns: 2; column-gap: 12px; column-fill: auto; overflow-wrap: anywhere;
}
.back .flow { left: calc(-100% - 12px); }
h1 { font-size: 13pt; line-height: 1.1; margin: 0 0 5pt; }
p { margin: 0 0 5pt; }
ul, ol { margin: 0 0 5pt; padding-left: 13pt; }
li { margin-bottom: 2pt; }
a { color: inherit; text-decoration: none; }
</style></head><body>""" + "".join(pages) + "</body></html>"


def browser_executable() -> str | None:
    if CHROME_MACOS.is_file():
        return str(CHROME_MACOS)
    for name in ("google-chrome", "chromium", "chromium-browser"):
        if executable := shutil.which(name):
            return executable
    return None


def prepare_duplex(page: Page) -> list[str]:
    return page.locator(".front").evaluate_all(
        """cards => {
            const overflowing = [];
            for (const card of cards) {
                const content = card.querySelector('.content');
                const flow = card.querySelector('.flow');
                if (flow.scrollWidth > flow.clientWidth ||
                    flow.scrollHeight > flow.clientHeight) {
                    overflowing.push(card.dataset.name);
                    continue;
                }
                const secondColumn = content.getBoundingClientRect().right + 12;
                const walker = document.createTreeWalker(flow, NodeFilter.SHOW_TEXT);
                let continues = false;
                while (walker.nextNode() && !continues) {
                    const range = document.createRange();
                    range.selectNodeContents(walker.currentNode);
                    continues = [...range.getClientRects()].some(
                        rect => rect.width > 0 && rect.right > secondColumn + 0.5
                    );
                }
                if (!continues) {
                    const back = document.querySelector(`.back[data-index="${card.dataset.index}"]`);
                    back.classList.add('blank');
                    back.replaceChildren();
                }
            }
            return overflowing;
        }"""
    )


def render_pdf(spells: list[Spell], output: Path, browser_path: str | None) -> None:
    if not spells:
        raise ValueError("Select at least one spell.")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, executable_path=browser_path or browser_executable()
        )
        try:
            page = browser.new_page(viewport={"width": 816, "height": 1056})
            page.route("**/*", lambda route: route.abort())
            page.emulate_media(media="print")
            page.set_content(make_html(spells), wait_until="load")
            page.evaluate("document.fonts.ready")
            overflowing = prepare_duplex(page)
            if overflowing:
                raise ValueError(
                    "These spells do not fit on both sides of a 4 x 6 inch card: "
                    + ", ".join(overflowing)
                    + ". No PDF was written."
                )
            page.pdf(path=str(output), format="Letter", print_background=True)
        finally:
            browser.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="List available spells.")
    group.add_argument("--spell", action="append", metavar="NAME", help="Select a spell; repeat for more.")
    group.add_argument("--all", action="store_true", help="Include all spells, ciphering GM-only text.")
    parser.add_argument("--output", "-o", type=Path, help="Output PDF path.")
    parser.add_argument(
        "--cipher", choices=CIPHERS, default="rot13",
        help="How GM-only text is obscured: ROT13 or phonetic Greek letters.",
    )
    parser.add_argument("--browser", help="Path to a Chromium or Chrome executable.")
    args = parser.parse_args(argv)
    if args.list and args.output:
        parser.error("--output cannot be used with --list")
    if not args.list and not args.output:
        parser.error("--output is required when generating cards")
    try:
        spells = extract_spells(args.source.read_text(encoding="utf-8"), args.cipher)
        if args.list:
            for spell in spells:
                print(spell.name)
            return 0
        selected = spells if args.all else select_spells(spells, args.spell)
        if args.output.resolve() == args.source.resolve():
            raise ValueError("Output must not overwrite the source compendium.")
        render_pdf(selected, args.output, args.browser)
    except (OSError, ValueError, PlaywrightError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {len(selected)} spell card(s) to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
