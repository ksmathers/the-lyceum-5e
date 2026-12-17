import re
import sys
import tempfile
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "util"))

from spell_cards import (  # noqa: E402
    DEFAULT_SOURCE,
    Spell,
    browser_executable,
    cipher_text,
    extract_spells,
    main,
    milesian,
    make_html,
    prepare_duplex,
    render_pdf,
    select_spells,
)


def compendium(*entries: tuple[str, str]) -> str:
    descriptions = "\n\n---\n\n".join(f"### {name}\n{body}" for name, body in entries)
    return (
        "## Spell Index\n### Not a spell\n"
        "## Part I: Secrets\n" + descriptions + "\n"
        "## Part II: Bridges\n"
        "## Part III: Workings\n"
    )


class ExtractionTests(unittest.TestCase):
    def test_extracts_only_descriptions_and_removes_separator(self):
        source = compendium(("First", "*1st-level*\n\nText."), ("Last", "Last text."))
        self.assertEqual(
            extract_spells(source),
            [Spell("First", "*1st-level*\n\nText."), Spell("Last", "Last text.")],
        )

    def test_real_compendium_ciphers_gm_spell_and_marked_secrets(self):
        spells = extract_spells(DEFAULT_SOURCE.read_text(encoding="utf-8"))
        self.assertEqual(len(spells), 17)
        self.assertEqual(spells[0].name, "Backward Echo")
        self.assertEqual(spells[-1].name, "The Master Void-Knot")
        self.assertEqual(spells[-1].display_name, "Gur Znfgre Ibvq-Xabg")
        html = make_html(spells)
        for secret in (
            "Master Void-Knot", "Theano of the High Fold", "Pyrrhos the One-Handed",
            "Korinna the Bee-Speaker", "Damis the Ewe-Leech",
            "Every Lyceum Diviner within that radius",
        ):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, html)
        unpick = next(spell for spell in spells if spell.name == "Unpick the Void-Knot")
        self.assertIn("must collectively know all four", unpick.content)
        self.assertIn("DC = 10 + the target working's spell level", unpick.content)
        self.assertNotIn("*The Breath and the Bottle*", unpick.content)
        self.assertIn("*Gur Oerngu naq gur Obggyr*", unpick.content)

    def test_gm_passages_are_ciphered_without_losing_surrounding_text(self):
        source = compendium(
            ("First", "Before<!-- GM-ONLY:BEGIN --> secret\n\nmore<!-- GM-ONLY:END --> after."),
            ("Hidden", "<!-- GM-ONLY:SPELL -->\nSecret spell."),
            ("Last", "Public."),
        )
        self.assertEqual(
            extract_spells(source),
            [
                Spell("First", "Before frperg\n\nzber after."),
                Spell("Hidden", "Frperg fcryy.", "Uvqqra"),
                Spell("Last", "Public."),
            ],
        )

    def test_cipher_obscures_letters_numbers_and_accents(self):
        self.assertEqual(cipher_text("Néas 123 — Ελλάδα"), "Arnf 678 — ??????")
        self.assertEqual(cipher_text(cipher_text("Secret 123.")), "Secret 123.")

    def test_greek_cipher_is_phonetic_with_digraphs_case_and_final_sigma(self):
        self.assertEqual(cipher_text("The Master Void-Knot", "greek"), "Θε Μαστερ Βοιδ-Κνοτ")
        self.assertEqual(cipher_text("Philosophy", "greek"), "Φιλοσοφυ")
        self.assertEqual(cipher_text("quick psyche, chaos", "greek"), "κουικ ψυχε, χαος")
        self.assertEqual(cipher_text("Néas 10 — Ελλάδα", "greek"), "Νεας ιʹ — ??????")
        self.assertNotRegex(cipher_text("Secret 42 words", "greek"), r"[A-Za-z0-9]")
        with self.assertRaises(ValueError):
            cipher_text("x", "klingon")

    def test_milesian_numerals_cover_place_boundaries(self):
        cases = {
            1: "α", 9: "θ", 10: "ι", 11: "ια", 24: "κδ", 90: "ϟ", 99: "ϟθ",
            100: "ρ", 101: "ρα", 200: "σ", 900: "ϡ", 999: "ϡϟθ", 1000: "͵α",
            1800: "͵αω", 9999: "͵θϡϟθ", 10_000: "αΜ", 12_345: "αΜ͵βτμε",
        }
        for value, letters in cases.items():
            with self.subTest(value=value):
                self.assertEqual(milesian(value), letters)
        with self.assertRaises(ValueError):
            milesian(0)

    def test_greek_numbers_use_keraia_alone_and_overbar_beside_letters(self):
        self.assertEqual(cipher_text("24 hours, 0 HP", "greek"), "κδʹ ʽουρς, ο̄ ʽΠ")
        self.assertEqual(cipher_text("1,800-acre", "greek"), "͵αωʹ-ακρε")
        self.assertEqual(cipher_text("200 words", "greek"), "σʹ ουορδς")
        self.assertEqual(cipher_text("9th 1d8 24th", "greek"), "θ̅θ α̅δη̅ κ̅δ̅θ")
        self.assertEqual(cipher_text("1,800th", "greek"), "͵α̅ω̅θ")
        self.assertEqual(cipher_text("1,23", "greek"), "αʹ,κγʹ")

    def test_greek_cipher_applies_to_gm_spell_names_and_passages(self):
        source = compendium(
            ("First", "Before<!-- GM-ONLY:BEGIN --> this<!-- GM-ONLY:END --> after."),
            ("Hidden", "<!-- GM-ONLY:SPELL -->\nSecret."),
            ("Last", "Public."),
        )
        spells = extract_spells(source, "greek")
        self.assertEqual(spells[0].content, "Before θις after.")
        self.assertEqual(spells[1], Spell("Hidden", "Σεκρετ.", "ʽιδδεν"))

    def test_bad_gm_markers_and_unmarked_master_reference_fail(self):
        for content in (
            "Public <!-- GM-ONLY:BEGIN -->secret",
            "Public <!-- GM-ONLY:END -->",
            "<!-- GM-ONLY:BEGIN -->one <!-- GM-ONLY:BEGIN -->two<!-- GM-ONLY:END -->",
            "Public <!-- GM-ONLY:BEGIN -->secret<!-- GM-ONLY:END",
            "Public <!-- GM-ONLY:START -->secret",
            "An unmarked Master Void-Knot reference.",
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                extract_spells(compendium(("Spell", content)))

    def test_missing_sections_duplicate_and_empty_description_fail(self):
        for source in (
            "## Spell Index\n",
            compendium(("Name", "Text"), ("name", "Other")),
            compendium(("Empty", "")),
        ):
            with self.subTest(source=source), self.assertRaises(ValueError):
                extract_spells(source)

    def test_selection_rejects_unknown_and_duplicate_names(self):
        spells = [Spell("First", "text"), Spell("Second", "text")]
        self.assertEqual(select_spells(spells, [" second ", "FIRST"]), spells[::-1])
        for names in (["missing"], ["First", "first"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                select_spells(spells, names)


class LayoutTests(unittest.TestCase):
    def test_fronts_and_reversed_backs_and_escape_names(self):
        html = make_html([Spell('A "quote" & <tag>', "Text"), Spell("B", "B"), Spell("C", "C")])
        self.assertEqual(html.count('<section class="page">'), 4)
        self.assertEqual(html.count('<article class="card '), 6)
        self.assertIn("A &quot;quote&quot; &amp; &lt;tag&gt;", html)

    def test_duplex_alignment_and_blank_back(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=browser_executable())
            try:
                page = browser.new_page()
                page.set_content(make_html([
                    Spell("Short", "Short text."),
                    Spell("Long", "Flowing text " * 230),
                    Spell("Odd", "Short text."),
                ]))
                self.assertEqual(prepare_duplex(page), [])
                slots = page.locator(".page").evaluate_all(
                    """pages => pages.map(page => [...page.children].map(card => ({
                        index: card.dataset.index ?? null,
                        blank: card.classList.contains('blank'),
                        x: card.getBoundingClientRect().x,
                        width: card.getBoundingClientRect().width,
                        height: card.getBoundingClientRect().height
                    })))"""
                )
                self.assertEqual([[slot["index"] for slot in row] for row in slots],
                                 [["0", "1"], ["1", "0"], ["2", None], [None, "2"]])
                self.assertEqual([[slot["blank"] for slot in row] for row in slots],
                                 [[False, False], [False, True], [False, True], [True, True]])
                for row in slots:
                    self.assertEqual([(slot["x"], slot["width"], slot["height"]) for slot in row],
                                     [(12, 384, 576), (420, 384, 576)])
            finally:
                browser.close()

    def test_exact_two_side_boundary_and_one_pixel_overflow(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, executable_path=browser_executable())
            try:
                page = browser.new_page()
                page.set_content(make_html([Spell("Boundary", "Text")]))
                page.locator(".front .flow").evaluate(
                    """element => {
                        element.innerHTML = '';
                        for (let i = 0; i < 2; i++) {
                            const child = document.createElement('div');
                            child.style.height = element.clientHeight + 'px';
                            child.textContent = 'Text';
                            element.appendChild(child);
                        }
                    }"""
                )
                self.assertEqual(prepare_duplex(page), [])
                page.locator(".front .flow > div").last.evaluate(
                    "element => element.style.height = (element.offsetHeight + 1) + 'px'"
                )
                self.assertEqual(prepare_duplex(page), ["Boundary"])
            finally:
                browser.close()

    def test_actual_pdf_and_overflow_do_not_overwrite_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cards.pdf"
            render_pdf([Spell("Fits", "A short spell.")], output, None)
            self.assertTrue(output.read_bytes().startswith(b"%PDF-"))
            output.write_bytes(b"existing file")
            with self.assertRaisesRegex(ValueError, "Too long.*No PDF was written"):
                render_pdf([Spell("Too long", "Long text. " * 4000)], output, None)
            self.assertEqual(output.read_bytes(), b"existing file")

    def test_three_cards_make_four_pdf_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cards.pdf"
            render_pdf([Spell(name, "Text") for name in ("One", "Two", "Three")], output, None)
            self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", output.read_bytes())), 4)

    def test_all_current_spells_fit_on_two_sides(self):
        for cipher in ("rot13", "greek"):
            with self.subTest(cipher=cipher), tempfile.TemporaryDirectory() as directory:
                spells = extract_spells(DEFAULT_SOURCE.read_text(encoding="utf-8"), cipher)
                output = Path(directory) / "cards.pdf"
                render_pdf(spells, output, None)
                self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", output.read_bytes())), 18)

    def test_no_spells_never_creates_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "cards.pdf"
            with self.assertRaisesRegex(ValueError, "at least one"):
                render_pdf([], output, None)
            self.assertFalse(output.exists())

    def test_source_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.md"
            source.write_text(compendium(("Spell", "Description")), encoding="utf-8")
            self.assertEqual(main(["--source", str(source), "--spell", "Spell", "-o", str(source)]), 1)
            self.assertIn("Description", source.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
