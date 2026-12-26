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

## Encounter maps

Generate or update the DM overview SVGs (in `campaign/`) or player-safe, multi-page US Letter battlemap PDFs scaled for miniatures (default `24 mm` per 5-ft square, written to `handouts/`):

```sh
conda run -n base python util/map_gen.py --list
conda run -n base python util/map_gen.py --all
conda run -n base python util/map_gen.py --all --miniatures
conda run -n base python util/map_gen.py --map forbidden-string --scale-mm 25.4 -o handouts/cistern-1in.pdf
```

Print miniature PDFs at **Actual Size / 100%** (do not "fit to page"). Each sheet keeps a `1/4"` (`6.35 mm`) safe border with `1.2 mm` bleed and corner join marks inside any `1/8"` unprintable edge so adjacent sheets trim and align without losing map lines.

## Tests

```sh
PYTHONDONTWRITEBYTECODE=1 conda run -n base python -m unittest discover -v -s test
```

The tests include browser-rendered layout checks. They need Google Chrome or Playwright's Chromium (`conda run -n base python -m playwright install chromium`).
