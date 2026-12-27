# The Lyceum

A D&D 5e campaign set in Byzantion in 473 BCE. The Lyceum, a hierarchy of wizards, guards eight school secrets that give each school exclusive control of its area of magic. The players are students of Anaxagoras and followers of the Néas Scholís, the "New School", which teaches that all magic shares a common thread. Over the campaign, they learn from despised hedge wizards that the Lyceum's divisions hide a deeper truth.

The campaign is designed for a party starting at 1st level, built on the 5e SRD with house rules.

## Contents

| Path | Contents |
| --- | --- |
| [campaign/lyceum-guide.md](campaign/lyceum-guide.md) | Campaign guide: setting, the eight Lyceum schools, player introduction, and the act-by-act adventure outline. |
| [campaign/compendium-of-magic.md](campaign/compendium-of-magic.md) | Campaign spellcasting rules, apprentice cantrips and spells, teaching foci, and the full text of the school secrets, bridge spells, and grand workings. |
| [campaign/act1-encounter-sealed-study.md](campaign/act1-encounter-sealed-study.md) | Act 1 encounter option (1st to 2nd level): breaking into Anaxagoras's warded tower study before the Diviners' dawn audit. |
| [campaign/act1-encounter-forbidden-string.md](campaign/act1-encounter-forbidden-string.md) | Act 1 encounter option (1st to 2nd level): navigating underground Necromancer intrigue and leaking Void-Knot runoff beneath the bathhouse cisterns. |
| [campaign/act1-encounter-divided-glass.md](campaign/act1-encounter-divided-glass.md) | Act 1 encounter option (1st to 2nd level): solving Anaxagoras's Owl-Loft optical puzzle and stopping a clerk from selling a student roster to Ares agents. |
| [handouts/](handouts/) | Printable player handouts and spell-card PDFs generated from the compendium. |
| [util/map_gen.py](util/map_gen.py) | Modular SVG battle-map layout and primitive library that generates the Act 1 encounter maps in `campaign/`. |
| [util/spell_cards.py](util/spell_cards.py) | Converts compendium spells into duplex 4 × 6-inch cards; see [util/SPELL-CARDS.md](util/SPELL-CARDS.md). |
| [util/md_preview.py](util/md_preview.py) | Converts Markdown documents to browser-rendered PDFs; see [util/MD-PREVIEW.md](util/MD-PREVIEW.md). |
| [test/](test/) | Unit and layout tests for map generation and the spell-card converter. |
| [requirements.txt](requirements.txt) | Python dependencies for the converter. |

The guide and compendium contain GM-only material, including spoilers about the Master Void-Knot. Give players handouts rather than the source documents.

## House rules

The compendium is the source of truth for campaign rules. The main rules are:

- **Wizards only:** The campaign assumes that all players will choose wizard for their class.  Further
the wizard class has been nerfed significantly within the campaign region, restricting
wizards to only one school of magic.  Discovering how to unlock other magical schools is the overall path that players move through in the campaign.
- **School secrets:** each Lyceum school guards one signature spell. A wizard gains their school's secret automatically once they have spell slots of its level.
- **Apprentice cantrips and teaching foci:** each school has its own cantrip list. Students below the level needed for their school's secret use an instructor-charged teaching focus to practise it.
- **School colors and mana:** each school's mana has a distinct perceived color (silver, sky blue, crimson, hunter green, gold, fuchsia, aubergine, and outlawed pitch-black Necromancy), worn as a colored sash by students and dyed into the tunics of masters.
- **Bridge spells:** the Néas Scholís bridge spells, and the universal bridge *Unpick the Void-Knot*, allow casting across schools.
- **Psychic damage** can at most knock a character unconscious. HP lost to psychic damage recovers at 1 HP per turn.

## Spell-card handouts

Each spell in the compendium can be printed as a 4 × 6-inch reference card, two per US Letter sheet. Long spells continue on the back. Text marked GM-only is printed in cipher instead of being removed, so a card can serve as a clue without revealing the secret.

Use the conda base environment and run commands from the project root:

```sh
conda run -n base python -m pip install -r requirements.txt   # first time only
conda run -n base python util/spell_cards.py --list
conda run -n base python util/spell_cards.py --spell "Backward Echo" -o handouts/backward-echo.pdf
conda run -n base python util/spell_cards.py --all --cipher greek -o handouts/spell-cards-greek.pdf
```

`--cipher rot13` is the default. `--cipher greek` transliterates hidden text into phonetic Greek letters. Print the PDFs double-sided, flipping on the long edge, at actual size.

See [util/SPELL-CARDS.md](util/SPELL-CARDS.md) for GM-only markers, cipher details, and printing notes.

## Markdown PDF previews

```sh
conda run -n base python util/md_preview.py campaign/act1-encounter-sealed-study.md
conda run -n base python util/md_preview.py handouts/disciples-of-anaxagoras.md --output handouts/disciples.pdf
```

The default output has the source's name with a `.pdf` suffix in the same
directory. Tables, fenced code blocks, and relative local images are supported.
Conversion uses Chrome or Playwright's Chromium; `--browser` selects an
executable. Remote resources and document scripts are disabled; missing images
produce an error. All document text is printed, including GM-only passages;
this is a preview utility, not the spell-card cipher converter.

See [util/MD-PREVIEW.md](util/MD-PREVIEW.md) for setup, command options, image
handling, and troubleshooting.

## Encounter maps

Generate or update the DM overview SVGs (in `campaign/`) or player-safe, multi-page US Letter battlemap PDFs scaled for miniatures (default `24 mm` per 5-ft square, written to `handouts/`):

```sh
conda run -n base python util/map_gen.py --list
conda run -n base python util/map_gen.py --all
conda run -n base python util/map_gen.py --all --miniatures
conda run -n base python util/map_gen.py --map forbidden-string --scale-mm 25.4 -o handouts/cistern-1in.pdf
conda run -n base python util/map_gen.py --file maps/sealed-study.map -o handouts/study.svg
```

Print miniature PDFs at **Actual Size / 100%** (do not "fit to page"). Each sheet keeps a `1/4"` (`6.35 mm`) safe border with `1.2 mm` bleed and corner join marks inside any `1/8"` unprintable edge so adjacent sheets trim and align without losing map lines.

### Map description language

For a step-by-step guide and language reference, see [util/MAP-GEN.md](util/MAP-GEN.md).

Parentheses and square brackets are interchangeable form delimiters; each
pair must match. `[list 30 40]` and `(list 30 40)` have identical semantics.

The three campaign map descriptions live in `maps/*.map`; `util/map_gen.py` supplies the renderer and map primitives. A map file contains Lisp-style expressions, evaluated in order, and must end with its `Page`. Use `--file path.map` to render another description; without `-o`, it writes `path-map.svg` beside the input (or `path-map-24mm.pdf` for miniatures).

```lisp
; Coordinates are pixels; CELL_PX (24) represents five feet.
(define page (Page "EXAMPLE"))
(define hall (RectRoom 240 144))

; Macros are reusable, parameterized sequences of map expressions.
(macro column-row (room)
  (each x (list 24 72 120)
    (place room (Pillar 14) :at (list x 24) :anchor "center")))

(column-row hall)
(place hall (label-room "HALL") :at "center" :anchor "center")
(place hall (label-room "SECRET") :at "n" :anchor "n" :dm-only true)
(place page hall :at (list 24 80))
(printable-region page "Hall" hall)
page
```

Strings use JSON double-quote escaping; `;` starts a comment. Numbers, `true`, `false`, `none`, names, and `(list ...)` are values. `(define name value)` binds a value. `(macro name (parameters...) expressions...)` defines a reusable template; arguments are evaluated once, bindings are local, and the macro captures names available at its definition. `(each name values expressions...)` repeats a body with a local binding; `(each (a b) values ...)` unpacks pairs. `(apply operation arguments... final-list)` spreads a final list into positional arguments for a named operation or macro. Expressions also include `+`, `-`, `*`, `/`, `=`, `if`, `item`, and `range`.

Primitives use their Python class names, such as `RectRoom`, `CircularRoom`, `Door`, `Table`, `SpiralStair`, `MapPanel`, `EncounterKeyPanel`, and `Page`; constructor keywords use `:kebab-case`. Styles include `fill-solid`, `fill-shaded`, `fill-none`, `outline-none`, `label-room`, `label-note`, `label-region`, and `octagon`. Layout operations include `place`, `pt`, `wall-pt`, `local-pt`, `content-pt`, `bbox-pt`, `offset`, `polar`, `printable-region`, and `main-and-sidebar`; `element`, `bbox`, `origin`, `x`, `y`, `width`, `height`, `body-width`, and `body-height` access supported properties. See the existing map files for complete examples, including encounter keys and printable crops.

`place` returns a placement usable with `pt` or `wall-pt`; use `(element placement)` to place children within a placed container. Set `:dm-only true` on secret placements so they are excluded from player miniature output. At least one printable region is needed for miniature PDFs. Errors report the map file and, where applicable, the line; map files do not execute arbitrary Python.

## Tests

```sh
PYTHONDONTWRITEBYTECODE=1 conda run -n base python -m unittest discover -v -s test
```

The tests include browser-rendered layout checks. They need Google Chrome or Playwright's Chromium (`conda run -n base python -m playwright install chromium`).
