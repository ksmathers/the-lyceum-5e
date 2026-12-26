import contextlib
import io
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "util"))

from map_gen import (  # noqa: E402
    CAMPAIGN_DIR,
    CELL_PX,
    MAP_REGISTRY,
    AnnotationBadge,
    CircularRoom,
    Container,
    Door,
    EncounterKeyPanel,
    Fill,
    HatchFill,
    HStack,
    KeyEntry,
    MarkerTag,
    MiniaturePrintLayout,
    Outline,
    Page,
    RectRoom,
    RectShape,
    RenderContext,
    SpiralStair,
    SquareGrid,
    StraightStair,
    SymbolEntry,
    Table,
    TextFlow,
    VStack,
    browser_executable,
    build_divided_glass_map,
    build_forbidden_string_map,
    build_sealed_study_map,
    main,
)


class LayoutAndPrimitiveTests(unittest.TestCase):
    def test_anchor_and_relative_placement_solving(self):
        canvas = Container(400.0, 300.0)
        west = canvas.place(RectRoom(100.0, 80.0), at=(40.0, 60.0), anchor="nw")
        east = canvas.place(RectRoom(120.0, 80.0), at=west.pt("e"), anchor="w")
        self.assertEqual((east.bbox.x, east.bbox.y), (140.0, 60.0))

        badge = east.element.place(AnnotationBadge(1, radius=10.0), at="center", anchor="center")
        self.assertEqual((badge.bbox.x, badge.bbox.y), (50.0, 30.0))

    def test_hstack_and_vstack_solve_dimensions_and_positions(self):
        a = RectShape(50.0, 30.0)
        b = RectShape(70.0, 40.0)
        row = HStack([a, b], gap=10.0, padding=5.0, align="center")
        self.assertEqual((row.width, row.height), (140.0, 50.0))
        self.assertEqual((row.children[0].bbox.x, row.children[0].bbox.y), (5.0, 10.0))
        self.assertEqual((row.children[1].bbox.x, row.children[1].bbox.y), (65.0, 5.0))

        col = VStack([a, b], gap=6.0, padding=(4.0, 8.0), align="right")
        self.assertEqual((col.width, col.height), (78.0, 92.0))
        self.assertEqual((col.children[0].bbox.x, col.children[0].bbox.y), (24.0, 8.0))
        self.assertEqual((col.children[1].bbox.x, col.children[1].bbox.y), (4.0, 44.0))

    def test_circular_room_wall_points_solve_cardinal_angles(self):
        panel = Container(300.0, 300.0)
        study = panel.place(CircularRoom(100.0), at=(150.0, 150.0), anchor="center")
        north = study.wall_pt(-90.0)
        east = study.wall_pt(0.0)
        self.assertAlmostEqual(north.x, 150.0)
        self.assertAlmostEqual(north.y, 50.0)
        self.assertAlmostEqual(east.x, 250.0)
        self.assertAlmostEqual(east.y, 150.0)

    def test_fill_density_and_pattern_deduplication(self):
        ctx = RenderContext()
        self.assertEqual(Fill.shaded(0.0).resolve(ctx), "#ffffff")
        self.assertEqual(Fill.shaded(1.0).resolve(ctx), "#000000")
        mid = Fill.shaded(0.5).resolve(ctx)
        self.assertEqual(mid, "#808080")

        sparse = HatchFill(density=0.25).resolve(ctx)
        sparse_dup = HatchFill(density=0.25).resolve(ctx)
        dense = HatchFill(density=0.50).resolve(ctx)
        self.assertEqual(sparse, sparse_dup)
        self.assertNotEqual(sparse, dense)
        defs = ctx.build_defs_element()
        self.assertIsNotNone(defs)
        self.assertEqual(len(list(defs)), 2)

    def test_spiral_stair_up_and_down_reverse_arc_sweep(self):
        ctx = RenderContext()
        up_svg = ET.tostring(SpiralStair(34.0, direction="up").to_svg(ctx), encoding="unicode")
        down_svg = ET.tostring(SpiralStair(34.0, direction="down").to_svg(ctx), encoding="unicode")
        self.assertIn(" 0 0 1 ", up_svg)
        self.assertIn(" 0 0 0 ", down_svg)

    def test_text_flow_wraps_and_key_panel_rejects_overflow(self):
        flow = TextFlow(
            [KeyEntry("1. Area", "A long encounter description that must wrap cleanly across multiple lines inside the sidebar.")],
            width=160.0,
        )
        ctx = RenderContext()
        lines = list(flow.to_svg(ctx))
        self.assertGreaterEqual(len(lines), 3)
        self.assertGreater(flow.height, 30.0)

        excessive = [KeyEntry(f"{i}. Room", "Long description line filling vertical space in the sidebar.") for i in range(1, 15)]
        with self.assertRaises(ValueError):
            EncounterKeyPanel(
                entries=excessive,
                symbols=[SymbolEntry(MarkerTag("S"), "Secret")],
                height=300.0,
            )

    def test_primitives_compose_inside_parent_containers(self):
        page = Page("TEST MAP", subtitle="UNIT TEST")
        panel = RectRoom(240.0, 180.0, grid=SquareGrid(), wall=Outline(width=3.0))
        panel.place(StraightStair(48.0, 48.0, direction="n", gate_bar=True), at="s", anchor="s")
        panel.place(Table(48.0, 24.0, chairs=("n", "s")), at="center", anchor="center")
        panel.place(Door(32.0, orientation="h", kind="swing"), at="n", anchor="center")
        sidebar = EncounterKeyPanel(
            entries=[KeyEntry("1. Hall", "Central table and locked stair.")],
            symbols=[SymbolEntry(MarkerTag("T"), "Ward")],
            height=page.body_height,
        )
        page.set_main_and_sidebar(panel, sidebar)
        root = ET.fromstring(page.to_svg_string())
        self.assertEqual(root.attrib["width"], "960")
        self.assertEqual(root.attrib["height"], "640")


class CampaignMapGenerationTests(unittest.TestCase):
    def test_all_registered_maps_generate_valid_xml_and_match_campaign_files(self):
        self.assertEqual(set(MAP_REGISTRY), {"sealed-study", "forbidden-string", "divided-glass"})
        for name, (path, builder) in MAP_REGISTRY.items():
            with self.subTest(map_name=name):
                svg = builder().to_svg_string()
                root = ET.fromstring(svg)
                self.assertTrue(root.tag.endswith("svg"))
                self.assertEqual(path.parent, CAMPAIGN_DIR)
                self.assertEqual(path.read_text(encoding="utf-8"), svg)

    def test_cli_list_and_custom_output_directory(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(main(["--list"]), 0)
        self.assertIn("sealed-study", buf.getvalue())
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "custom.svg"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--map", "sealed-study", "-o", str(out_file)]), 0)
            self.assertTrue(out_file.exists())
            ET.fromstring(out_file.read_text(encoding="utf-8"))


class MiniaturePrintTests(unittest.TestCase):
    def test_player_miniature_tiles_strip_dm_spoilers_and_keep_architectural_labels(self):
        for builder, forbidden, expected in (
            (
                build_sealed_study_map,
                ("ENCOUNTER KEY", "DM ONLY", "CORNER LEAK", ">S<", ">T<", ">1<", ">7<"),
                ("STAIR UP", "STAIR DOWN", "DESK", "HEARTH", "HOIST"),
            ),
            (
                build_forbidden_string_map,
                ("ENCOUNTER KEY", "10-FT GAP (RUNOFF)", "CRACKED WARD-STONE", ">S<", ">T<", ">4<"),
                ("TO BATHHOUSE", "CATACOMB DRAIN", "SUMP GRATE", "Pb", "Cu", "Sn", "Bz"),
            ),
            (
                build_divided_glass_map,
                ("ENCOUNTER KEY", "LEAKING MERLON", "Ivy Climb", "NE: HARBOR", "NW: HIGH FOLD", "S: BLACK FEN", "Orestes Below", "Ares Approach", ">S<", ">T<"),
                ("WINE TABLE", "OBSERVATORY WALK", "HUSH-GALLERY (30 FT)", "POSTERN STAIR", "LOCKED GATE"),
            ),
        ):
            html = MiniaturePrintLayout(builder(), scale_mm=24.0).to_html()
            for secret in forbidden:
                with self.subTest(secret=secret):
                    self.assertNotIn(secret, html)
            for label in expected:
                with self.subTest(label=label):
                    self.assertIn(label, html)

    def test_tile_geometry_preserves_exact_physical_scale_and_safe_printer_margin(self):
        for scale_mm in (24.0, 25.4):
            layout = MiniaturePrintLayout(build_forbidden_string_map(), scale_mm=scale_mm, margin_mm=6.35)
            # Safe margin minus bleed must remain clear of the outer 1/8" (3.175 mm) edge
            self.assertGreaterEqual(layout.margin_mm - layout.bleed_mm, 3.175)
            tile = layout.tiles[0]
            viewport_w_mm = layout.page_width_mm - 2.0 * (layout.margin_mm - layout.bleed_mm)
            rendered_cell_mm = CELL_PX * (viewport_w_mm / tile.view_box.width)
            self.assertAlmostEqual(rendered_cell_mm, scale_mm, places=5)

    def test_pdf_output_mediabox_sheet_count_and_browser_ctm_scale(self):
        layout = MiniaturePrintLayout(build_sealed_study_map(), scale_mm=24.0)
        self.assertEqual(len(layout.tiles), 8)
        self.assertEqual(layout.orientation, "portrait")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, executable_path=browser_executable())
            try:
                vp_w = round(layout.page_width_mm / 25.4 * 96)
                vp_h = round(layout.page_height_mm / 25.4 * 96)
                bpage = browser.new_page(viewport={"width": vp_w, "height": vp_h})
                bpage.set_content(layout.to_html(), wait_until="load")
                measured_mm = bpage.locator(".sheet svg svg").first.evaluate(
                    f"el => ({{ mx: el.getScreenCTM().a * {CELL_PX} * 25.4 / 96, my: el.getScreenCTM().d * {CELL_PX} * 25.4 / 96 }})"
                )
                self.assertAlmostEqual(measured_mm["mx"], 24.0, places=3)
                self.assertAlmostEqual(measured_mm["my"], 24.0, places=3)
            finally:
                browser.close()

        with tempfile.TemporaryDirectory() as tmp:
            out_pdf = Path(tmp) / "cistern-24mm.pdf"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["--map", "forbidden-string", "--scale-mm", "24", "-o", str(out_pdf)]), 0)
            raw = out_pdf.read_bytes()
            boxes = re.findall(rb"/MediaBox\s*\[\s*([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s*\]", raw)
            self.assertEqual(len(boxes), 9)
            # Landscape US Letter = 11 in x 8.5 in = 792 pt x 612 pt
            self.assertEqual(tuple(float(v) for v in boxes[0]), (0.0, 0.0, 792.0, 612.0))

