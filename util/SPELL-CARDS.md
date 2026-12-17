# Spell cards

The converter reads [the compendium](../campaign/compendium-of-magic.md) and creates US Letter PDFs with two 4 × 6-inch cards per sheet. Spells that do not fit on the front continue on the back; other backs are blank. Marked GM-only text is printed as a cipher, including the titles of fully marked spells.

Use the conda base environment with the packages in [requirements.txt](../requirements.txt) and Google Chrome, Chromium, or a Playwright Chromium installation. Run commands from the project root:

```sh
conda run -n base python util/spell_cards.py --list
conda run -n base python util/spell_cards.py --spell "Observer's Eye" --spell "Backward Echo" -o handouts/cards.pdf
conda run -n base python util/spell_cards.py --all --cipher greek -o handouts/spell-cards-greek.pdf
```

Repeat `--spell` to select cards by their original names in the desired order. `--all` selects every spell, including spells the characters might not have discovered yet; choose individual spells when handing cards out. Use `--source path/to/file.md` for a different compendium, or `--browser /path/to/chrome` to select a browser executable.

To mark a passage as GM-only, surround it with `<!-- GM-ONLY:BEGIN -->` and `<!-- GM-ONLY:END -->`. These markers may appear within a sentence or around multiple paragraphs; they cannot be nested. To cipher a whole spell, including its title, put `<!-- GM-ONLY:SPELL -->` immediately after its heading, before its description. Malformed passage markers and unmarked references to the Master Void-Knot cause an error rather than producing a card. Review new or edited spells for other spoilers and mark them explicitly.

The default cipher (`--cipher rot13`) uses ROT13 for letters and ROT5 for digits. With `--cipher greek`, GM-only text is transliterated phonetically into Greek letters: clusters are converted before single letters (*th* → θ, *ph* → φ, *ch* → χ, *ps* → ψ, *x*/*ks* → ξ, *qu* → κου), a final *s* becomes ς, and numbers become Ionic (Milesian) numerals. Letters are added from largest to smallest (24 → κδʹ, 1,800 → ͵αωʹ), ͵ marks thousands, Μ marks myriads (10,000s), and 0 becomes ο̄. A number standing alone ends with a keraia (ʹ). A number touching letters, as in *9th* or *1d8*, is overbarred instead (θ̅θ, α̅δη̅), so it stands out from the word around it. For example, *The Master Void-Knot* becomes "Θε Μαστερ Βοιδ-Κνοτ". With either cipher, accented Latin letters lose their accents, and unsupported non-Latin letters and digits become `?`. The ciphers are puzzles, **not secure encryption**: anyone who recognizes them can decode the secrets.

If dependencies are missing, install them in conda base with `conda run -n base python -m pip install -r requirements.txt`. If no system browser is available, install Playwright's browser with `conda run -n base python -m playwright install chromium`.

The pages alternate fronts and backs, with the back positions reversed for **double-sided, long-edge binding** on portrait US Letter paper. Print at actual size, not "fit to page". Printer margins and duplex alignment vary, so test-print a sheet before cutting the whole set.

The converter checks for overflow beyond both sides and reports any spell that does not fit; it does not write a PDF in that case. Shorten a copy of the source or omit the affected spell.

Run the tests, including browser-backed PDF and overflow checks, with:

```sh
conda run -n base python -m unittest discover -v -s test
```
