import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "util"))

from md_preview import main, make_html  # noqa: E402


class MarkdownPreviewTests(unittest.TestCase):
    def test_cli_renders_markdown_and_relative_images_to_default_and_custom_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            image = directory / "map.svg"
            image.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50">'
                '<rect width="100" height="50" fill="black"/></svg>',
                encoding="utf-8",
            )
            source = directory / "notes.md"
            source.write_text(
                "# Notes\n\n[Details](#details)\n\n## Details\n\n"
                "| Area | Name |\n| --- | --- |\n| 1 | Study |\n\n"
                "```lisp\n[Page \"Study\"]\n```\n\n![Map](map.svg)",
                encoding="utf-8",
            )
            html = make_html(source)
            self.assertIn("<table>", html)
            self.assertIn("<pre><code", html)
            self.assertIn('id="details"', html)
            for options, output in (
                ([], source.with_suffix(".pdf")),
                (["--output", str(directory / "output" / "custom.pdf")], directory / "output" / "custom.pdf"),
            ):
                with self.subTest(options=options), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(main([str(source), *options]), 0)
                    self.assertTrue(output.read_bytes().startswith(b"%PDF-"))
            self.assertIn("# Notes", source.read_text(encoding="utf-8"))

    def test_errors_do_not_overwrite_source_or_create_a_successful_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.md"
            for content, options, message in (
                ("# Notes", ["--output", str(source)], "must not overwrite"),
                ("![Missing](missing.svg)", [], "Images could not be loaded"),
            ):
                with self.subTest(content=content):
                    source.write_text(content, encoding="utf-8")
                    errors = io.StringIO()
                    with contextlib.redirect_stderr(errors):
                        self.assertEqual(main([str(source), *options]), 1)
                    self.assertIn(message, errors.getvalue())
                    self.assertEqual(source.read_text(encoding="utf-8"), content)
                    self.assertFalse(source.with_suffix(".pdf").exists())
            source.unlink()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main([str(source)]), 1)


if __name__ == "__main__":
    unittest.main()
