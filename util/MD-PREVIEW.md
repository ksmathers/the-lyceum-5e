# Markdown PDF Previews

[md_preview.py](md_preview.py) converts a UTF-8 Markdown document to a PDF using
headless Chrome or Chromium. Use it to preview encounter notes, campaign
documents, and player handouts without opening a browser or printing manually.

**All document text is included, including GM-only passages.** This command
does not remove spoilers, transliterate secrets, or apply the spell-card
layout. For those features, use [spell_cards.py](SPELL-CARDS.md).

## Setup

Run the examples from the repository root using the conda base environment:

```sh
conda run -n base python -m pip install -r requirements.txt
```

The command uses an installed Google Chrome or Chromium when detected.
Otherwise, install Playwright's Chromium:

```sh
conda run -n base python -m playwright install chromium
```

If you use another Python environment, replace `conda run -n base python`
with that environment's Python command.

## Create a preview

Pass the Markdown file as the first argument:

```sh
conda run -n base python util/md_preview.py campaign/act1-encounter-sealed-study.md
```

This writes `campaign/act1-encounter-sealed-study.pdf`: the source's suffix
is replaced with `.pdf`, and the output stays in the source directory.
An existing output PDF is overwritten.

On success, the command prints the source and output paths:

```text
Wrote campaign/act1-encounter-sealed-study.md -> campaign/act1-encounter-sealed-study.pdf
```

## Choose the output

Use `--output` or `-o` to change the destination:

```sh
conda run -n base python util/md_preview.py handouts/disciples-of-anaxagoras.md \
  --output handouts/disciples.pdf
```

Relative command-line paths are resolved from your current working directory.
Missing output directories are created automatically. The output path must
not refer to the source Markdown file.

## Choose a browser

Use `--browser` to select a Chrome or Chromium executable explicitly:

```sh
conda run -n base python util/md_preview.py campaign/act1-encounter-sealed-study.md \
  --browser "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
```

Quote paths containing spaces. This option expects the executable, not an
application directory; Firefox and Safari are not supported.

## Command reference

```text
python util/md_preview.py SOURCE [--output OUTPUT] [--browser EXECUTABLE]
```

| Argument | Meaning |
| --- | --- |
| `SOURCE` | Required path to the UTF-8 Markdown file. |
| `--output OUTPUT`, `-o OUTPUT` | PDF destination; defaults to `SOURCE` with a `.pdf` suffix. |
| `--browser EXECUTABLE` | Path to a Chrome or Chromium executable; otherwise uses automatic detection or Playwright's Chromium. |
| `--help`, `-h` | Show command-line help. |

## Markdown and images

The converter supports standard Markdown plus tables, fenced code blocks,
heading anchors, and the `[TOC]` table-of-contents marker. It uses
Python-Markdown, not a complete GitHub-flavored Markdown renderer.

Local image paths are resolved relative to the **Markdown file's directory**,
not the command's working directory. For example, an encounter document in
`campaign/` can include its neighboring SVG map:

```markdown
![Sealed Study map](act1-map-sealed-study.svg)
```

Local images and embedded `data:` resources are allowed. Remote resource
requests, including web-hosted images, are blocked; document JavaScript is
disabled. Download required images locally and update their paths before
converting. A missing or unloadable image causes an error rather than silently
producing an incomplete preview.

## Page layout

PDFs use US Letter pages with 0.65-inch margins, serif body text, sans-serif
headings, and print backgrounds enabled. Tables have borders and repeating
header rows; code blocks wrap long lines, and images fit the available width.

There are no command-line options for page size, margins, fonts, or styles.
This is a document preview, not a miniature-scale battlemap export. Use
[map_gen.py](MAP-GEN.md) for scaled map PDFs.

## Troubleshooting

Errors are printed to standard error with an `Error:` prefix and a nonzero
exit status.

| Problem | What to check |
| --- | --- |
| Missing `markdown` or `playwright` module | Install `requirements.txt` in the same Python environment used to run the command. |
| Browser executable missing or browser launch fails | Install Playwright's Chromium, or supply a working executable with `--browser`. |
| Source cannot be read | Check the path, read permissions, and UTF-8 encoding. |
| `Images could not be loaded` | Check each reported image path relative to the source document; replace remote images with local files. |
| Output cannot be written | Check destination permissions and whether an output directory is blocked by an existing file. |
| `Output must not overwrite the source Markdown.` | Choose a different output path. |

Conversion uses a temporary HTML document, which is removed when the command
finishes; only the requested PDF is retained.
