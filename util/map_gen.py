#!/usr/bin/env python3
"""Modular SVG battle-map layout and primitive library for The Lyceum campaign."""

from __future__ import annotations

import argparse
import math
import shutil
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Callable, Generic, Sequence, TypeVar

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN_DIR = ROOT / "campaign"
HANDOUTS_DIR = ROOT / "handouts"
CHROME_MACOS = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

# Default cartographic scale & typography constants
CELL_PX = 24.0  # 1 grid square = 5 ft = 24 px
PAGE_WIDTH = 960.0
PAGE_HEIGHT = 640.0
PAGE_MARGIN_X = 24.0
PAGE_MARGIN_Y = 16.0
PANEL_GAP = 14.0
SIDEBAR_WIDTH = 262.0

# Physical US Letter & miniature print constants (1 in = 25.4 mm)
LETTER_WIDTH_MM = 215.9
LETTER_HEIGHT_MM = 279.4
DEFAULT_MINIATURE_SCALE_MM = 24.0
DEFAULT_PRINT_MARGIN_MM = 6.35  # 1/4 in safe margin (> 1/8 in unprintable printer edge)
DEFAULT_PRINT_BLEED_MM = 1.2

SERIF_FAMILY = "Georgia, 'Times New Roman', serif"
SANS_FAMILY = "'Helvetica Neue', Arial, sans-serif"

ANCHOR_FRACTIONS: dict[str, tuple[float, float]] = {
    "nw": (0.0, 0.0),
    "n": (0.5, 0.0),
    "ne": (1.0, 0.0),
    "w": (0.0, 0.5),
    "c": (0.5, 0.5),
    "center": (0.5, 0.5),
    "e": (1.0, 0.5),
    "sw": (0.0, 1.0),
    "s": (0.5, 1.0),
    "se": (1.0, 1.0),
}

AnchorSpec = str | tuple[float, float]
TElement = TypeVar("TElement", bound="Element")


def _fmt(value: float) -> str:
    """Format an SVG coordinate/length cleanly without trailing '.0'."""
    rounded = round(float(value), 2)
    if rounded == 0:
        return "0"
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _parse_hex(color: str) -> tuple[int, int, int]:
    cleaned = color.lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        raise ValueError(f"Expected #RRGGBB or #RGB hex color, got {color!r}")
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _blend_hex(base: str, ink: str, density: float) -> str:
    """Interpolate from base color (density=0) to ink color (density=1)."""
    clamped = max(0.0, min(1.0, density))
    br, bg, bb = _parse_hex(base)
    ir, ig, ib = _parse_hex(ink)
    r = round(br + (ir - br) * clamped)
    g = round(bg + (ig - bg) * clamped)
    b = round(bb + (ib - bb) * clamped)
    return f"#{r:02x}{g:02x}{b:02x}"


def _resolve_anchor_fraction(anchor: AnchorSpec) -> tuple[float, float]:
    if isinstance(anchor, str):
        key = anchor.lower()
        if key not in ANCHOR_FRACTIONS:
            raise ValueError(f"Unknown anchor {anchor!r}; expected one of {sorted(ANCHOR_FRACTIONS)}")
        return ANCHOR_FRACTIONS[key]
    return float(anchor[0]), float(anchor[1])


# ============================================================================
# Geometry, Styling & SVG Render Context
# ============================================================================


@dataclass(frozen=True)
class Point:
    x: float
    y: float

    def offset(self, dx: float = 0.0, dy: float = 0.0) -> Point:
        return Point(self.x + dx, self.y + dy)

    def polar(self, distance: float, angle_deg: float) -> Point:
        rad = math.radians(angle_deg)
        return Point(self.x + distance * math.cos(rad), self.y + distance * math.sin(rad))


@dataclass(frozen=True)
class BBox:
    x: float
    y: float
    width: float
    height: float

    def point(self, anchor: AnchorSpec = "nw", dx: float = 0.0, dy: float = 0.0) -> Point:
        fx, fy = _resolve_anchor_fraction(anchor)
        return Point(self.x + self.width * fx + dx, self.y + self.height * fy + dy)

    def inset(self, pad_x: float, pad_y: float | None = None) -> BBox:
        py = pad_x if pad_y is None else pad_y
        return BBox(self.x + pad_x, self.y + py, max(0.0, self.width - 2 * pad_x), max(0.0, self.height - 2 * py))


@dataclass(frozen=True)
class Outline:
    """Reusable stroke specification for low- and high-level shapes."""

    color: str = "#000000"
    width: float = 1.5
    dash: tuple[float, ...] | None = None

    @classmethod
    def none(cls) -> Outline:
        return cls(color="none", width=0.0)

    def apply(self, attrs: dict[str, str]) -> None:
        if self.color == "none" or self.width <= 0:
            attrs["stroke"] = "none"
            return
        attrs["stroke"] = self.color
        attrs["stroke-width"] = _fmt(self.width)
        if self.dash:
            attrs["stroke-dasharray"] = ",".join(_fmt(d) for d in self.dash)


class FillSpec:
    """Base protocol for solid, shaded-density, and procedural SVG pattern fills."""

    def resolve(self, ctx: RenderContext) -> str:
        raise NotImplementedError


@dataclass(frozen=True)
class Fill(FillSpec):
    """Solid or density-shaded color fill."""

    color: str = "#ffffff"
    density: float | None = None
    base_color: str = "#ffffff"
    opacity: float | None = None

    @classmethod
    def none(cls) -> Fill:
        return cls(color="none")

    @classmethod
    def solid(cls, color: str = "#ffffff", *, opacity: float | None = None) -> Fill:
        return cls(color=color, opacity=opacity)

    @classmethod
    def shaded(cls, density: float = 0.12, *, ink: str = "#000000", base: str = "#ffffff") -> Fill:
        return cls(color=ink, density=density, base_color=base)

    def resolve(self, ctx: RenderContext) -> str:
        if self.color == "none":
            return "none"
        if self.density is not None:
            return _blend_hex(self.base_color, self.color, self.density)
        return self.color


@dataclass(frozen=True)
class HatchFill(FillSpec):
    """Diagonal or orthogonal line-hatch pattern with tunable line density and color."""

    density: float = 0.33
    color: str = "#cccccc"
    background: str | None = None
    angle: float = 45.0
    stroke_width: float = 1.2

    def resolve(self, ctx: RenderContext) -> str:
        spacing = max(4.0, round(4.0 / max(0.05, self.density), 1))
        key = f"hatch-{_fmt(spacing)}-{self.color.lstrip('#')}-{(self.background or 'none').lstrip('#')}-{_fmt(self.angle)}-{_fmt(self.stroke_width)}"

        def build() -> ET.Element:
            attrs = {
                "id": key,
                "width": _fmt(spacing),
                "height": _fmt(spacing),
                "patternUnits": "userSpaceOnUse",
            }
            if self.angle:
                attrs["patternTransform"] = f"rotate({_fmt(self.angle)})"
            pat = ET.Element("pattern", attrs)
            if self.background:
                ET.SubElement(pat, "rect", {"x": "0", "y": "0", "width": _fmt(spacing), "height": _fmt(spacing), "fill": self.background})
            ET.SubElement(
                pat,
                "line",
                {
                    "x1": "0",
                    "y1": "0",
                    "x2": "0",
                    "y2": _fmt(spacing),
                    "stroke": self.color,
                    "stroke-width": _fmt(self.stroke_width),
                },
            )
            return pat

        full_id = ctx.register_def(key, build)
        return f"url(#{full_id})"


@dataclass(frozen=True)
class StippleFill(FillSpec):
    """Dot-stipple hazard/terrain fill with tunable density and dot color."""

    density: float = 0.30
    color: str = "#444444"
    background: str | None = None
    dot_radius: float = 1.2

    def resolve(self, ctx: RenderContext) -> str:
        tile = max(5.0, round(3.0 / max(0.05, self.density), 1))
        key = f"stipple-{_fmt(tile)}-{self.color.lstrip('#')}-{(self.background or 'none').lstrip('#')}-{_fmt(self.dot_radius)}"

        def build() -> ET.Element:
            pat = ET.Element("pattern", {"id": key, "width": _fmt(tile), "height": _fmt(tile), "patternUnits": "userSpaceOnUse"})
            if self.background:
                ET.SubElement(pat, "rect", {"x": "0", "y": "0", "width": _fmt(tile), "height": _fmt(tile), "fill": self.background})
            ET.SubElement(pat, "circle", {"cx": _fmt(tile * 0.3), "cy": _fmt(tile * 0.3), "r": _fmt(self.dot_radius), "fill": self.color})
            ET.SubElement(pat, "circle", {"cx": _fmt(tile * 0.8), "cy": _fmt(tile * 0.8), "r": _fmt(self.dot_radius), "fill": self.color})
            return pat

        full_id = ctx.register_def(key, build)
        return f"url(#{full_id})"


@dataclass(frozen=True)
class WaveFill(FillSpec):
    """Water-ripple pattern fill with tunable wave density and colors."""

    density: float = 0.50
    color: str = "#b5b5b5"
    background: str = "#efefef"
    stroke_width: float = 1.0

    def resolve(self, ctx: RenderContext) -> str:
        tile_w = CELL_PX
        tile_h = max(8.0, round(8.0 / max(0.1, self.density), 1))
        mid = tile_h / 2.0
        amp = round(tile_h * 0.25, 1)
        key = f"wave-{_fmt(tile_w)}x{_fmt(tile_h)}-{self.color.lstrip('#')}-{self.background.lstrip('#')}"

        def build() -> ET.Element:
            pat = ET.Element("pattern", {"id": key, "width": _fmt(tile_w), "height": _fmt(tile_h), "patternUnits": "userSpaceOnUse"})
            if self.background != "none":
                ET.SubElement(pat, "rect", {"x": "0", "y": "0", "width": _fmt(tile_w), "height": _fmt(tile_h), "fill": self.background})
            d = f"M 0 {_fmt(mid)} Q {_fmt(tile_w * 0.25)} {_fmt(mid - amp)}, {_fmt(tile_w * 0.5)} {_fmt(mid)} T {_fmt(tile_w)} {_fmt(mid)}"
            ET.SubElement(pat, "path", {"d": d, "fill": "none", "stroke": self.color, "stroke-width": _fmt(self.stroke_width)})
            return pat

        full_id = ctx.register_def(key, build)
        return f"url(#{full_id})"


@dataclass(frozen=True)
class SquareGrid(FillSpec):
    """Tactical square grid pattern (usable as an overlay fill or standalone primitive)."""

    cell_size: float = CELL_PX
    density: int = 1
    color: str = "#e2e2e2"
    stroke_width: float = 0.8

    def resolve(self, ctx: RenderContext) -> str:
        step = self.cell_size / max(1, self.density)
        key = "grid" if (step == CELL_PX and self.color == "#e2e2e2" and self.stroke_width == 0.8) else (
            f"grid-{_fmt(step)}-{self.color.lstrip('#')}-{_fmt(self.stroke_width)}"
        )

        def build() -> ET.Element:
            pat = ET.Element("pattern", {"id": key, "width": _fmt(step), "height": _fmt(step), "patternUnits": "userSpaceOnUse"})
            ET.SubElement(
                pat,
                "path",
                {
                    "d": f"M {_fmt(step)} 0 L 0 0 0 {_fmt(step)}",
                    "fill": "none",
                    "stroke": self.color,
                    "stroke-width": _fmt(self.stroke_width),
                },
            )
            return pat

        full_id = ctx.register_def(key, build)
        return f"url(#{full_id})"


@dataclass(frozen=True)
class FontStyle:
    family: str = SANS_FAMILY
    size: float = 9.0
    weight: str = "normal"
    style: str = "normal"
    color: str = "#000000"
    letter_spacing: float | None = None

    def apply(self, attrs: dict[str, str]) -> None:
        attrs["font-family"] = self.family
        attrs["font-size"] = _fmt(self.size)
        if self.weight != "normal":
            attrs["font-weight"] = self.weight
        if self.style != "normal":
            attrs["font-style"] = self.style
        attrs["fill"] = self.color
        if self.letter_spacing is not None:
            attrs["letter-spacing"] = _fmt(self.letter_spacing)


class RenderContext:
    """Collects reusable SVG <defs> and controls DM-only visibility during rendering."""

    def __init__(self, *, include_dm: bool = True, id_prefix: str = "") -> None:
        self.include_dm = include_dm
        self.id_prefix = id_prefix
        self._defs: dict[str, ET.Element] = {}

    def register_def(self, def_id: str, factory: Callable[[], ET.Element]) -> str:
        full_id = f"{self.id_prefix}{def_id}"
        if full_id not in self._defs:
            el = factory()
            el.set("id", full_id)
            self._defs[full_id] = el
        return full_id

    def ensure_arrow_marker(self, color: str = "#000000") -> str:
        marker_id = "arrow" if color == "#000000" else f"arrow-{color.lstrip('#')}"

        def build() -> ET.Element:
            marker = ET.Element(
                "marker",
                {
                    "id": marker_id,
                    "viewBox": "0 0 10 10",
                    "refX": "8",
                    "refY": "5",
                    "markerWidth": "6",
                    "markerHeight": "6",
                    "orient": "auto-start-reverse",
                },
            )
            ET.SubElement(marker, "path", {"d": "M 0 1 L 10 5 L 0 9 z", "fill": color})
            return marker

        full_id = self.register_def(marker_id, build)
        return f"url(#{full_id})"

    def build_defs_element(self) -> ET.Element | None:
        if not self._defs:
            return None
        defs = ET.Element("defs")
        for item in self._defs.values():
            defs.append(item)
        return defs


# ============================================================================
# Base Element, Placed Handle & Layout Containers
# ============================================================================


class Element:
    """Abstract scene-graph node that produces its own SVG sub-elements."""

    width: float = 0.0
    height: float = 0.0
    dm_only: bool = False

    def local_bbox(self) -> BBox:
        return BBox(0.0, 0.0, self.width, self.height)

    def local_pt(self, anchor: AnchorSpec = "center", dx: float = 0.0, dy: float = 0.0) -> Point:
        return self.local_bbox().point(anchor, dx=dx, dy=dy)

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        raise NotImplementedError


@dataclass
class Placed(Generic[TElement]):
    """Handle to a child Element after its coordinates have been solved in a Container."""

    element: TElement
    bbox: BBox
    dm_only: bool = False

    def pt(self, anchor: AnchorSpec = "center", dx: float = 0.0, dy: float = 0.0) -> Point:
        """Return a solved coordinate on this element's bounding box in parent space."""
        return self.bbox.point(anchor, dx=dx, dy=dy)

    def wall_pt(self, angle_deg: float, radial_offset: float = 0.0) -> Point:
        """Return a perimeter point for radial elements (such as CircularRoom)."""
        if hasattr(self.element, "wall_local_pt"):
            local: Point = self.element.wall_local_pt(angle_deg, radial_offset)
            return Point(self.bbox.x + local.x, self.bbox.y + local.y)
        center = self.pt("center")
        radius = min(self.bbox.width, self.bbox.height) / 2.0 + radial_offset
        return center.polar(radius, angle_deg)


class Container(Element):
    """Layout container that solves child anchor placements and embeds child SVG nodes."""

    def __init__(self, width: float = 0.0, height: float = 0.0, *, dm_only: bool = False) -> None:
        self.width = width
        self.height = height
        self.dm_only = dm_only
        self._children: list[Placed[Element]] = []

    @property
    def children(self) -> Sequence[Placed[Element]]:
        return self._children

    def _resolve_target(self, at: Point | tuple[float, float] | AnchorSpec) -> Point:
        if isinstance(at, Point):
            return at
        if isinstance(at, str):
            return self.local_bbox().point(at)
        return Point(float(at[0]), float(at[1]))

    def place(
        self,
        element: TElement,
        *,
        at: Point | tuple[float, float] | AnchorSpec = "nw",
        anchor: AnchorSpec = "nw",
        dx: float = 0.0,
        dy: float = 0.0,
        dm_only: bool = False,
    ) -> Placed[TElement]:
        """Solve element's top-left origin from parent target point and element anchor."""
        target = self._resolve_target(at)
        elem_anchor = element.local_bbox().point(anchor)
        ox = target.x + dx - elem_anchor.x
        oy = target.y + dy - elem_anchor.y
        placed = Placed(element=element, bbox=BBox(ox, oy, element.width, element.height), dm_only=dm_only)
        self._children.append(placed)
        return placed

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        pass

    def _render_foreground(self, group: ET.Element, ctx: RenderContext) -> None:
        pass

    def _embed_child(self, group: ET.Element, placed: Placed[Element], ctx: RenderContext) -> None:
        if not ctx.include_dm and (placed.dm_only or placed.element.dm_only):
            return
        sub = placed.element.to_svg(ctx)
        ox, oy = placed.bbox.x, placed.bbox.y
        if round(ox, 2) == 0 and round(oy, 2) == 0:
            group.append(sub)
            return
        wrapper = ET.SubElement(group, "g", {"transform": f"translate({_fmt(ox)},{_fmt(oy)})"})
        wrapper.append(sub)

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        self._render_background(group, ctx)
        for placed in self._children:
            self._embed_child(group, placed, ctx)
        self._render_foreground(group, ctx)
        return group


class HStack(Container):
    """Horizontal flow solver that computes child positions from gap, padding, and alignment."""

    def __init__(
        self,
        items: Sequence[Element] = (),
        *,
        gap: float = 12.0,
        padding: float | tuple[float, float] = 0.0,
        align: str = "top",
    ) -> None:
        super().__init__(0.0, 0.0)
        self.gap = gap
        self.pad_x, self.pad_y = (padding, padding) if isinstance(padding, (int, float)) else padding
        self.align = align
        for item in items:
            self.add(item)

    def add(self, element: TElement) -> Placed[TElement]:
        items = [p.element for p in self._children] + [element]
        self._reflow(items)
        return self._children[-1]  # type: ignore[return-value]

    def _reflow(self, items: Sequence[Element]) -> None:
        self._children.clear()
        inner_h = max((it.height for it in items), default=0.0)
        total_w = self.pad_x * 2 + sum(it.width for it in items) + self.gap * max(0, len(items) - 1)
        self.width = total_w
        self.height = inner_h + self.pad_y * 2
        cursor_x = self.pad_x
        for it in items:
            if self.align == "center":
                y = self.pad_y + (inner_h - it.height) / 2.0
            elif self.align == "bottom":
                y = self.pad_y + (inner_h - it.height)
            else:
                y = self.pad_y
            self._children.append(Placed(it, BBox(cursor_x, y, it.width, it.height)))
            cursor_x += it.width + self.gap


class VStack(Container):
    """Vertical flow solver that stacks variable-height elements cleanly."""

    def __init__(
        self,
        items: Sequence[Element] = (),
        *,
        gap: float = 8.0,
        padding: float | tuple[float, float] = 0.0,
        align: str = "left",
        min_width: float = 0.0,
    ) -> None:
        super().__init__(min_width, 0.0)
        self.gap = gap
        self.pad_x, self.pad_y = (padding, padding) if isinstance(padding, (int, float)) else padding
        self.align = align
        self.min_width = min_width
        for item in items:
            self.add(item)

    def add(self, element: TElement) -> Placed[TElement]:
        items = [p.element for p in self._children] + [element]
        self._reflow(items)
        return self._children[-1]  # type: ignore[return-value]

    def _reflow(self, items: Sequence[Element]) -> None:
        self._children.clear()
        inner_w = max([self.min_width - 2 * self.pad_x] + [it.width for it in items])
        total_h = self.pad_y * 2 + sum(it.height for it in items) + self.gap * max(0, len(items) - 1)
        self.width = inner_w + 2 * self.pad_x
        self.height = total_h
        cursor_y = self.pad_y
        for it in items:
            if self.align == "center":
                x = self.pad_x + (inner_w - it.width) / 2.0
            elif self.align == "right":
                x = self.pad_x + (inner_w - it.width)
            else:
                x = self.pad_x
            self._children.append(Placed(it, BBox(x, cursor_y, it.width, it.height)))
            cursor_y += it.height + self.gap


# ============================================================================
# Low-Level Reusable Geometric Primitives
# ============================================================================


class RectShape(Element):
    """Low-level rectangle with flexible fill, pattern/grid overlay, and outline."""

    def __init__(
        self,
        width: float,
        height: float,
        *,
        fill: FillSpec = Fill.solid("#ffffff"),
        overlay_fill: FillSpec | None = None,
        outline: Outline = Outline(),
        rx: float = 0.0,
    ) -> None:
        self.width = width
        self.height = height
        self.fill = fill
        self.overlay_fill = overlay_fill
        self.outline = outline
        self.rx = rx

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        base_attrs: dict[str, str] = {
            "x": "0",
            "y": "0",
            "width": _fmt(self.width),
            "height": _fmt(self.height),
            "fill": self.fill.resolve(ctx),
        }
        if isinstance(self.fill, Fill) and self.fill.opacity is not None:
            base_attrs["fill-opacity"] = _fmt(self.fill.opacity)
        if self.rx > 0:
            base_attrs["rx"] = _fmt(self.rx)

        if self.overlay_fill is None:
            self.outline.apply(base_attrs)
            return ET.Element("rect", base_attrs)

        group = ET.Element("g")
        ET.SubElement(group, "rect", base_attrs)
        over_attrs: dict[str, str] = {
            "x": "0",
            "y": "0",
            "width": _fmt(self.width),
            "height": _fmt(self.height),
            "fill": self.overlay_fill.resolve(ctx),
        }
        if self.rx > 0:
            over_attrs["rx"] = _fmt(self.rx)
        self.outline.apply(over_attrs)
        ET.SubElement(group, "rect", over_attrs)
        return group


class CircleShape(Element):
    """Low-level circle centered in a (2r x 2r) local box with flexible fill and outline."""

    def __init__(
        self,
        radius: float,
        *,
        fill: FillSpec = Fill.solid("#ffffff"),
        overlay_fill: FillSpec | None = None,
        outline: Outline = Outline(),
    ) -> None:
        self.radius = radius
        self.width = radius * 2.0
        self.height = radius * 2.0
        self.fill = fill
        self.overlay_fill = overlay_fill
        self.outline = outline

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        r_str = _fmt(self.radius)
        base_attrs: dict[str, str] = {
            "cx": r_str,
            "cy": r_str,
            "r": r_str,
            "fill": self.fill.resolve(ctx),
        }
        if self.overlay_fill is None:
            self.outline.apply(base_attrs)
            return ET.Element("circle", base_attrs)

        group = ET.Element("g")
        self.outline.apply(base_attrs)
        ET.SubElement(group, "circle", base_attrs)
        inset_r = max(0.0, self.radius - self.outline.width / 2.0)
        ET.SubElement(
            group,
            "circle",
            {
                "cx": r_str,
                "cy": r_str,
                "r": _fmt(inset_r),
                "fill": self.overlay_fill.resolve(ctx),
            },
        )
        return group


class PolygonShape(Element):
    """Low-level polygon normalized to its bounding box with flexible fill and outline."""

    def __init__(
        self,
        points: Sequence[tuple[float, float] | Point],
        *,
        fill: FillSpec = Fill.solid("#ffffff"),
        overlay_fill: FillSpec | None = None,
        outline: Outline = Outline(),
    ) -> None:
        raw = [p if isinstance(p, Point) else Point(float(p[0]), float(p[1])) for p in points]
        if len(raw) < 3:
            raise ValueError("PolygonShape requires at least 3 vertices.")
        min_x = min(p.x for p in raw)
        min_y = min(p.y for p in raw)
        max_x = max(p.x for p in raw)
        max_y = max(p.y for p in raw)
        self.points = [Point(p.x - min_x, p.y - min_y) for p in raw]
        self.width = max_x - min_x
        self.height = max_y - min_y
        self.fill = fill
        self.overlay_fill = overlay_fill
        self.outline = outline

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        pts_str = " ".join(f"{_fmt(p.x)},{_fmt(p.y)}" for p in self.points)
        base_attrs: dict[str, str] = {"points": pts_str, "fill": self.fill.resolve(ctx)}
        if self.overlay_fill is None:
            self.outline.apply(base_attrs)
            return ET.Element("polygon", base_attrs)

        group = ET.Element("g")
        ET.SubElement(group, "polygon", base_attrs)
        over_attrs: dict[str, str] = {"points": pts_str, "fill": self.overlay_fill.resolve(ctx)}
        self.outline.apply(over_attrs)
        ET.SubElement(group, "polygon", over_attrs)
        return group


class LineShape(Element):
    """Directed or undirected line segment with optional arrowheads."""

    def __init__(
        self,
        start: tuple[float, float] | Point,
        end: tuple[float, float] | Point,
        *,
        outline: Outline = Outline(),
        arrow_start: bool = False,
        arrow_end: bool = False,
    ) -> None:
        p1 = start if isinstance(start, Point) else Point(float(start[0]), float(start[1]))
        p2 = end if isinstance(end, Point) else Point(float(end[0]), float(end[1]))
        min_x = min(p1.x, p2.x)
        min_y = min(p1.y, p2.y)
        self.p1 = Point(p1.x - min_x, p1.y - min_y)
        self.p2 = Point(p2.x - min_x, p2.y - min_y)
        self._origin = Point(min_x, min_y)
        self.width = abs(p2.x - p1.x)
        self.height = abs(p2.y - p1.y)
        self.outline = outline
        self.arrow_start = arrow_start
        self.arrow_end = arrow_end

    @property
    def origin(self) -> Point:
        return self._origin

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        attrs: dict[str, str] = {
            "x1": _fmt(self.p1.x),
            "y1": _fmt(self.p1.y),
            "x2": _fmt(self.p2.x),
            "y2": _fmt(self.p2.y),
        }
        self.outline.apply(attrs)
        if self.arrow_start:
            attrs["marker-start"] = ctx.ensure_arrow_marker(self.outline.color)
        if self.arrow_end:
            attrs["marker-end"] = ctx.ensure_arrow_marker(self.outline.color)
        return ET.Element("line", attrs)


class PolylineShape(Element):
    """Multi-segment open path (rubble cracks, jagged breaks, sightlines)."""

    def __init__(
        self,
        points: Sequence[tuple[float, float] | Point],
        *,
        outline: Outline = Outline(),
        fill: FillSpec = Fill.none(),
    ) -> None:
        raw = [p if isinstance(p, Point) else Point(float(p[0]), float(p[1])) for p in points]
        min_x = min(p.x for p in raw)
        min_y = min(p.y for p in raw)
        self.points = [Point(p.x - min_x, p.y - min_y) for p in raw]
        self._origin = Point(min_x, min_y)
        self.width = max(p.x for p in raw) - min_x
        self.height = max(p.y for p in raw) - min_y
        self.outline = outline
        self.fill = fill

    @property
    def origin(self) -> Point:
        return self._origin

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        pts_str = " ".join(f"{_fmt(p.x)},{_fmt(p.y)}" for p in self.points)
        attrs: dict[str, str] = {"points": pts_str, "fill": self.fill.resolve(ctx)}
        self.outline.apply(attrs)
        return ET.Element("polyline", attrs)


class ArcShape(Element):
    """Circular arc segment solved from center, radius, and start/end angles."""

    def __init__(
        self,
        radius: float,
        start_deg: float,
        end_deg: float,
        *,
        clockwise: bool = True,
        outline: Outline = Outline(),
        arrow_end: bool = False,
    ) -> None:
        self.radius = radius
        self.start_deg = start_deg
        self.end_deg = end_deg
        self.clockwise = clockwise
        self.outline = outline
        self.arrow_end = arrow_end
        self.width = radius * 2.0
        self.height = radius * 2.0

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        center = Point(self.radius, self.radius)
        p1 = center.polar(self.radius, self.start_deg)
        p2 = center.polar(self.radius, self.end_deg)
        delta = (self.end_deg - self.start_deg) % 360.0 if self.clockwise else (self.start_deg - self.end_deg) % 360.0
        large_arc = 1 if delta > 180.0 else 0
        sweep = 1 if self.clockwise else 0
        d = f"M {_fmt(p1.x)} {_fmt(p1.y)} A {_fmt(self.radius)} {_fmt(self.radius)} 0 {large_arc} {sweep} {_fmt(p2.x)} {_fmt(p2.y)}"
        attrs: dict[str, str] = {"d": d, "fill": "none"}
        self.outline.apply(attrs)
        if self.arrow_end:
            attrs["marker-end"] = ctx.ensure_arrow_marker(self.outline.color)
        return ET.Element("path", attrs)


# ============================================================================
# High-Level Map Primitives & Architectural Components
# ============================================================================


class Label(Element):
    """Single- or multi-line map label with natural text-anchor positioning."""

    def __init__(
        self,
        text: str | Sequence[str],
        *,
        font: FontStyle | None = None,
        subtitle_font: FontStyle | None = None,
        align: str = "middle",
        line_gap: float = 12.0,
        rotation: float = 0.0,
    ) -> None:
        self.lines = [text] if isinstance(text, str) else list(text)
        self.font = font or FontStyle(family=SANS_FAMILY, size=8.5, weight="bold")
        self.subtitle_font = subtitle_font
        self.align = align
        self.line_gap = line_gap
        self.rotation = rotation
        self.width = 0.0
        self.height = 0.0

    @classmethod
    def room(cls, *lines: str, align: str = "middle", size: float = 8.5) -> Label:
        sub = FontStyle(family=SANS_FAMILY, size=max(7.5, size - 0.5), weight="normal") if len(lines) > 1 else None
        return cls(lines, font=FontStyle(family=SANS_FAMILY, size=size, weight="bold"), subtitle_font=sub, align=align)

    @classmethod
    def note(cls, *lines: str, align: str = "middle", size: float = 8.0) -> Label:
        return cls(lines, font=FontStyle(family=SANS_FAMILY, size=size, style="italic"), align=align)

    @classmethod
    def region(cls, title: str, subtitle: str | None = None, *, align: str = "middle") -> Label:
        lines = [title] + ([subtitle] if subtitle else [])
        return cls(
            lines,
            font=FontStyle(family=SERIF_FAMILY, size=10.5, style="italic"),
            subtitle_font=FontStyle(family=SANS_FAMILY, size=8.5, color="#333333"),
            align=align,
            line_gap=14.0,
        )

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        if len(self.lines) == 1 and not self.rotation:
            attrs: dict[str, str] = {"x": "0", "y": _fmt(self.font.size * 0.35)}
            if self.align != "start":
                attrs["text-anchor"] = self.align
            self.font.apply(attrs)
            el = ET.Element("text", attrs)
            el.text = self.lines[0]
            return el

        group_attrs: dict[str, str] = {}
        if self.rotation:
            group_attrs["transform"] = f"rotate({_fmt(self.rotation)})"
        group = ET.Element("g", group_attrs)
        for idx, line in enumerate(self.lines):
            fnt = self.font if (idx == 0 or self.subtitle_font is None) else self.subtitle_font
            attrs = {"x": "0", "y": _fmt(idx * self.line_gap + fnt.size * 0.35)}
            if self.align != "start":
                attrs["text-anchor"] = self.align
            fnt.apply(attrs)
            t = ET.SubElement(group, "text", attrs)
            t.text = line
        return group


class TitleBar(Element):
    """Page banner title bar or dark inverted section/panel header bar."""

    def __init__(
        self,
        title: str,
        *,
        width: float,
        height: float = 40.0,
        subtitle: str | None = None,
        variant: str = "banner",
        fill: FillSpec | None = None,
        outline: Outline | None = None,
    ) -> None:
        self.title = title
        self.subtitle = subtitle
        self.width = width
        self.height = height
        self.variant = variant
        if variant == "header":
            self.fill = fill or Fill.solid("#000000")
            self.outline = outline or Outline.none()
        else:
            self.fill = fill or Fill.solid("#ffffff")
            self.outline = outline or Outline(width=2.0)

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))

        if self.variant == "header":
            font = FontStyle(family=SANS_FAMILY, size=11.5 if self.height >= 28 else 11.0, weight="bold", color="#ffffff", letter_spacing=0.8)
            attrs: dict[str, str] = {
                "x": _fmt(self.width / 2.0),
                "y": _fmt(self.height * 0.67),
                "text-anchor": "middle",
            }
            font.apply(attrs)
            t = ET.SubElement(group, "text", attrs)
            t.text = self.title
            return group

        left_font = FontStyle(family=SERIF_FAMILY, size=18.0, weight="bold", color="#000000")
        left_attrs: dict[str, str] = {"x": "14", "y": _fmt(self.height * 0.65)}
        left_font.apply(left_attrs)
        left_el = ET.SubElement(group, "text", left_attrs)
        left_el.text = self.title

        if self.subtitle:
            right_font = FontStyle(family=SANS_FAMILY, size=11.0, weight="bold", color="#000000", letter_spacing=1.0)
            right_attrs: dict[str, str] = {
                "x": _fmt(self.width - 14.0),
                "y": _fmt(self.height * 0.625),
                "text-anchor": "end",
            }
            right_font.apply(right_attrs)
            right_el = ET.SubElement(group, "text", right_attrs)
            right_el.text = self.subtitle
        return group


class RectRoom(Container):
    """Rectangular room container with configurable walls, floor fill, and tactical grid."""

    def __init__(
        self,
        width: float,
        height: float,
        *,
        fill: FillSpec = Fill.solid("#ffffff"),
        grid: SquareGrid | None = SquareGrid(),
        wall: Outline = Outline(width=3.0),
    ) -> None:
        super().__init__(width, height)
        self.fill = fill
        self.grid = grid
        self.wall = wall

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        shape = RectShape(self.width, self.height, fill=self.fill, overlay_fill=self.grid, outline=self.wall)
        group.append(shape.to_svg(ctx))


class CircularRoom(Container):
    """Circular room container with perimeter angle anchoring and clipped tactical grid."""

    def __init__(
        self,
        radius: float,
        *,
        fill: FillSpec = Fill.solid("#ffffff"),
        grid: SquareGrid | None = SquareGrid(),
        wall: Outline = Outline(width=4.0),
    ) -> None:
        super().__init__(radius * 2.0, radius * 2.0)
        self.radius = radius
        self.fill = fill
        self.grid = grid
        self.wall = wall

    def wall_local_pt(self, angle_deg: float, radial_offset: float = 0.0) -> Point:
        center = Point(self.radius, self.radius)
        return center.polar(self.radius + radial_offset, angle_deg)

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        shape = CircleShape(self.radius, fill=self.fill, overlay_fill=self.grid, outline=self.wall)
        group.append(shape.to_svg(ctx))


class PolygonRoom(Container):
    """Polygonal room container (including octagonal towers/cupolas)."""

    def __init__(
        self,
        points: Sequence[tuple[float, float] | Point],
        *,
        fill: FillSpec = Fill.solid("#ffffff"),
        grid: SquareGrid | None = SquareGrid(),
        wall: Outline = Outline(width=3.5),
    ) -> None:
        self._poly = PolygonShape(points, fill=fill, overlay_fill=grid, outline=wall)
        super().__init__(self._poly.width, self._poly.height)

    @classmethod
    def octagon(
        cls,
        width: float,
        height: float | None = None,
        *,
        chamfer: float | None = None,
        fill: FillSpec = Fill.solid("#ffffff"),
        grid: SquareGrid | None = SquareGrid(),
        wall: Outline = Outline(width=4.0),
    ) -> PolygonRoom:
        h = width if height is None else height
        c = round(min(width, h) * 0.29, 1) if chamfer is None else chamfer
        pts = [
            (c, 0),
            (width - c, 0),
            (width, c),
            (width, h - c),
            (width - c, h),
            (c, h),
            (0, h - c),
            (0, c),
        ]
        return cls(pts, fill=fill, grid=grid, wall=wall)

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        group.append(self._poly.to_svg(ctx))


class Door(Element):
    """Door, archway, casement window, portcullis, or warded threshold primitive."""

    def __init__(
        self,
        span: float = 32.0,
        *,
        thickness: float = 6.0,
        orientation: str = "h",
        kind: str = "standard",
        swing: str = "ne",
        wall_mask_width: float = 5.0,
        fill: FillSpec = Fill.solid("#ffffff"),
        outline: Outline = Outline(width=1.6),
    ) -> None:
        if orientation not in ("h", "v"):
            raise ValueError(f"orientation must be 'h' or 'v', got {orientation!r}")
        self.span = span
        self.thickness = thickness
        self.orientation = orientation
        self.kind = kind
        self.swing = swing
        self.wall_mask_width = wall_mask_width
        self.fill = fill
        self.outline = outline
        self.width = span if orientation == "h" else thickness
        self.height = thickness if orientation == "h" else span

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        cx, cy = self.width / 2.0, self.height / 2.0

        # Clear the underlying room wall cleanly along the opening span
        if self.kind in ("standard", "swing", "open", "dashed_arch", "warded"):
            if self.orientation == "h":
                ET.SubElement(
                    group,
                    "line",
                    {"x1": "0", "y1": _fmt(cy), "x2": _fmt(self.span), "y2": _fmt(cy), "stroke": "#ffffff", "stroke-width": _fmt(self.wall_mask_width)},
                )
            else:
                ET.SubElement(
                    group,
                    "line",
                    {"x1": _fmt(cx), "y1": "0", "x2": _fmt(cx), "y2": _fmt(self.span), "stroke": "#ffffff", "stroke-width": _fmt(self.wall_mask_width)},
                )

        if self.kind == "open":
            return group

        if self.kind == "dashed_arch":
            dash_outline = Outline(color=self.outline.color, width=1.5, dash=(4, 3))
            p1, p2 = ((0.0, cy), (self.span, cy)) if self.orientation == "h" else ((cx, 0.0), (cx, self.span))
            group.append(LineShape(p1, p2, outline=dash_outline).to_svg(ctx))
            return group

        if self.kind == "portcullis":
            p1, p2 = ((0.0, cy), (self.span, cy)) if self.orientation == "h" else ((cx, 0.0), (cx, self.span))
            group.append(LineShape(p1, p2, outline=Outline(color=self.outline.color, width=2.0)).to_svg(ctx))
            bars = max(2, int(self.span // 8) - 1)
            step = self.span / (bars + 1)
            for i in range(1, bars + 1):
                pos = i * step
                bx, by = (pos, cy) if self.orientation == "h" else (cx, pos)
                ET.SubElement(group, "circle", {"cx": _fmt(bx), "cy": _fmt(by), "r": "2.5", "fill": self.outline.color})
            return group

        # Framed leaf / casement box
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))

        if self.kind == "casement":
            if self.orientation == "h":
                ET.SubElement(group, "line", {"x1": "0", "y1": _fmt(cy), "x2": _fmt(self.width), "y2": _fmt(cy), "stroke": self.outline.color, "stroke-width": "1"})
            else:
                ET.SubElement(group, "line", {"x1": _fmt(cx), "y1": "0", "x2": _fmt(cx), "y2": _fmt(self.height), "stroke": self.outline.color, "stroke-width": "1"})
            return group

        if self.kind == "swing" and self.orientation == "h":
            r = self.span * 0.75
            hinge_left = "w" in self.swing
            upward = "n" in self.swing
            hx = 0.0 if hinge_left else self.span
            hy = 0.0 if upward else self.height
            tip_y = hy - r if upward else hy + r
            arc_x = hx + r if hinge_left else hx - r
            sweep = 1 if (hinge_left == upward) else 0
            d = f"M {_fmt(hx)} {_fmt(hy)} L {_fmt(hx)} {_fmt(tip_y)} A {_fmt(r)} {_fmt(r)} 0 0 {sweep} {_fmt(arc_x)} {_fmt(hy)}"
            ET.SubElement(group, "path", {"d": d, "fill": "none", "stroke": "#555555", "stroke-width": "1", "stroke-dasharray": "3,2"})

        if self.kind == "warded" and self.orientation == "h":
            pad_x, pad_y = 4.0, 10.0
            chamfer = 10.0
            x0, x1 = -pad_x, self.width + pad_x
            y0, y1 = -pad_y, self.height + pad_y
            pts = [
                (x0 + chamfer, y0),
                (x1 - chamfer, y0),
                (x1, y0 + chamfer),
                (x1, y1 - chamfer),
                (x1 - chamfer, y1),
                (x0 + chamfer, y1),
                (x0, y1 - chamfer),
                (x0, y0 + chamfer),
            ]
            pts_str = " ".join(f"{_fmt(px)},{_fmt(py)}" for px, py in pts)
            ET.SubElement(
                group,
                "polygon",
                {"points": pts_str, "fill": "none", "stroke": "#000000", "stroke-width": "1.3", "stroke-dasharray": "3,2"},
            )

        return group


class StraightStair(Element):
    """Linear staircase with automatic step-tread layout and directional climb arrow."""

    def __init__(
        self,
        width: float,
        height: float,
        *,
        direction: str = "n",
        step_pitch: float = 12.0,
        fill: FillSpec = Fill.solid("#ffffff"),
        outline: Outline = Outline(width=2.0),
        gate_bar: bool = False,
    ) -> None:
        if direction not in ("n", "s", "e", "w"):
            raise ValueError(f"direction must be one of 'n', 's', 'e', 'w'; got {direction!r}")
        self.width = width
        self.height = height
        self.direction = direction
        self.step_pitch = step_pitch
        self.fill = fill
        self.outline = outline
        self.gate_bar = gate_bar

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))

        tread_stroke = Outline(color=self.outline.color, width=1.0)
        if self.direction in ("n", "s"):
            count = max(1, int(self.height // self.step_pitch) - 1)
            spacing = self.height / (count + 1)
            for i in range(1, count + 1):
                y = i * spacing
                ET.SubElement(
                    group,
                    "line",
                    {"x1": "0", "y1": _fmt(y), "x2": _fmt(self.width), "y2": _fmt(y), "stroke": self.outline.color, "stroke-width": "1"},
                )

            margin = min(10.0, self.height * 0.18)
            y_start, y_end = (self.height - margin, margin) if self.direction == "n" else (margin, self.height - margin)
            cx = self.width / 2.0
            ET.SubElement(
                group,
                "line",
                {
                    "x1": _fmt(cx),
                    "y1": _fmt(y_start),
                    "x2": _fmt(cx),
                    "y2": _fmt(y_end),
                    "stroke": self.outline.color,
                    "stroke-width": "1.6",
                    "marker-end": ctx.ensure_arrow_marker(self.outline.color),
                },
            )
            if self.gate_bar:
                bar_w = self.width * 0.67
                bar_y = self.height - 3.0 if self.direction == "n" else -3.0
                ET.SubElement(
                    group,
                    "rect",
                    {"x": _fmt((self.width - bar_w) / 2.0), "y": _fmt(bar_y), "width": _fmt(bar_w), "height": "6", "fill": self.outline.color},
                )
        else:
            count = max(1, int(self.width // self.step_pitch) - 1)
            spacing = self.width / (count + 1)
            for i in range(1, count + 1):
                x = i * spacing
                ET.SubElement(
                    group,
                    "line",
                    {"x1": _fmt(x), "y1": "0", "x2": _fmt(x), "y2": _fmt(self.height), "stroke": self.outline.color, "stroke-width": "1"},
                )
            margin = min(8.0, self.width * 0.16)
            x_start, x_end = (self.width - margin, margin) if self.direction == "w" else (margin, self.width - margin)
            cy = self.height / 2.0
            ET.SubElement(
                group,
                "line",
                {
                    "x1": _fmt(x_start),
                    "y1": _fmt(cy),
                    "x2": _fmt(x_end),
                    "y2": _fmt(cy),
                    "stroke": self.outline.color,
                    "stroke-width": "1.6",
                    "marker-end": ctx.ensure_arrow_marker(self.outline.color),
                },
            )
        return group


class SpiralStair(Element):
    """Circular spiral staircase with 3D-consistent clockwise-up / counter-clockwise-down arrow."""

    def __init__(
        self,
        radius: float = 34.0,
        *,
        direction: str = "up",
        spokes: int = 4,
        fill: FillSpec = Fill.solid("#ffffff"),
        outline: Outline = Outline(width=2.5),
    ) -> None:
        if direction not in ("up", "down"):
            raise ValueError(f"direction must be 'up' or 'down', got {direction!r}")
        self.radius = radius
        self.width = radius * 2.0
        self.height = radius * 2.0
        self.direction = direction
        self.spokes = spokes
        self.fill = fill
        self.outline = outline

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        r = self.radius
        group.append(CircleShape(r, fill=self.fill, outline=self.outline).to_svg(ctx))
        ET.SubElement(group, "circle", {"cx": _fmt(r), "cy": _fmt(r), "r": _fmt(max(4.0, r * 0.18)), "fill": self.outline.color})

        center = Point(r, r)
        for i in range(self.spokes):
            angle = i * (180.0 / self.spokes)
            a = center.polar(r, angle)
            b = center.polar(r, angle + 180.0)
            ET.SubElement(
                group,
                "line",
                {"x1": _fmt(a.x), "y1": _fmt(a.y), "x2": _fmt(b.x), "y2": _fmt(b.y), "stroke": self.outline.color, "stroke-width": "1"},
            )

        # Enter at SW (~130 deg) from landing; climb clockwise ('up') or descend counter-clockwise ('down') to NE (-50 deg)
        arc_r = r * 0.72
        arc = ArcShape(
            arc_r,
            start_deg=130.0,
            end_deg=-50.0,
            clockwise=(self.direction == "up"),
            outline=Outline(color=self.outline.color, width=1.8),
            arrow_end=True,
        )
        offset = r - arc_r
        wrapper = ET.SubElement(group, "g", {"transform": f"translate({_fmt(offset)},{_fmt(offset)})"})
        wrapper.append(arc.to_svg(ctx))
        return group


class Table(Container):
    """Reusable table, desk, bench, or plinth container with optional chairs and surface props."""

    def __init__(
        self,
        width: float,
        height: float,
        *,
        fill: FillSpec = Fill.shaded(0.09),
        outline: Outline = Outline(width=1.8),
        chairs: Sequence[str] = (),
        rotation: float = 0.0,
    ) -> None:
        super().__init__(width, height)
        self.fill = fill
        self.outline = outline
        self.chairs = tuple(chairs)
        self.rotation = rotation

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))
        chair_w, chair_d, gap = 18.0, 12.0, 4.0
        chair_style = Outline(color=self.outline.color, width=1.4)
        for side in self.chairs:
            if side == "s":
                cx = (self.width - chair_w) / 2.0
                cy = self.height + gap
                w, h = chair_w, chair_d
            elif side == "n":
                cx = (self.width - chair_w) / 2.0
                cy = -chair_d - gap
                w, h = chair_w, chair_d
            elif side == "w":
                cx = -chair_d - gap
                cy = (self.height - chair_w) / 2.0
                w, h = chair_d, chair_w
            elif side == "e":
                cx = self.width + gap
                cy = (self.height - chair_w) / 2.0
                w, h = chair_d, chair_w
            else:
                raise ValueError(f"Unknown chair side {side!r}")
            seat = RectShape(w, h, fill=Fill.solid("#ffffff"), outline=chair_style)
            ET.SubElement(group, "g", {"transform": f"translate({_fmt(cx)},{_fmt(cy)})"}).append(seat.to_svg(ctx))

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = super().to_svg(ctx)
        if self.rotation:
            cx, cy = self.width / 2.0, self.height / 2.0
            group.set("transform", f"rotate({_fmt(self.rotation)},{_fmt(cx)},{_fmt(cy)})")
        return group


class Pillar(Element):
    """Round colonnade column or square masonry vault pillar."""

    def __init__(
        self,
        size: float = 16.0,
        *,
        shape: str = "circle",
        fill: FillSpec | None = None,
        outline: Outline = Outline(width=2.0),
    ) -> None:
        if shape not in ("circle", "square"):
            raise ValueError(f"shape must be 'circle' or 'square', got {shape!r}")
        self.size = size
        self.shape = shape
        self.width = size
        self.height = size
        self.fill = fill or (Fill.solid("#ffffff") if shape == "circle" else Fill.shaded(0.14))
        self.outline = outline

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        if self.shape == "circle":
            return CircleShape(self.size / 2.0, fill=self.fill, outline=self.outline).to_svg(ctx)
        return RectShape(self.size, self.size, fill=self.fill, outline=self.outline).to_svg(ctx)


class HoistShaft(Element):
    """Square vertical hoist/dumbwaiter shaft with crossed structural diagonals."""

    def __init__(
        self,
        size: float = 32.0,
        *,
        fill: FillSpec = Fill.shaded(0.06),
        outline: Outline = Outline(width=2.0),
    ) -> None:
        self.width = size
        self.height = size
        self.fill = fill
        self.outline = outline

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))
        ET.SubElement(group, "line", {"x1": "0", "y1": "0", "x2": _fmt(self.width), "y2": _fmt(self.height), "stroke": self.outline.color, "stroke-width": "1"})
        ET.SubElement(group, "line", {"x1": _fmt(self.width), "y1": "0", "x2": "0", "y2": _fmt(self.height), "stroke": self.outline.color, "stroke-width": "1"})
        return group


class Grate(Element):
    """Cross-barred pit or sump grate with configurable bar counts and frame outline."""

    def __init__(
        self,
        width: float = 48.0,
        height: float = 48.0,
        *,
        cols: int = 4,
        rows: int = 3,
        fill: FillSpec = Fill.solid("#ffffff"),
        outline: Outline = Outline(width=1.8, dash=(4, 2)),
        bar_outline: Outline = Outline(color="#555555", width=1.2),
    ) -> None:
        self.width = width
        self.height = height
        self.cols = cols
        self.rows = rows
        self.fill = fill
        self.outline = outline
        self.bar_outline = bar_outline

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))
        for c in range(1, self.cols):
            x = self.width * c / self.cols
            line = LineShape((0.0, 0.0), (0.0, self.height), outline=self.bar_outline).to_svg(ctx)
            line.set("x1", _fmt(x))
            line.set("x2", _fmt(x))
            group.append(line)
        for r in range(1, self.rows):
            y = self.height * r / self.rows
            line = LineShape((0.0, 0.0), (self.width, 0.0), outline=self.bar_outline).to_svg(ctx)
            line.set("y1", _fmt(y))
            line.set("y2", _fmt(y))
            group.append(line)
        return group


class AnnotationBadge(Element):
    """Numbered circular encounter-area callout badge."""

    def __init__(
        self,
        number: int | str,
        *,
        radius: float = 11.0,
        fill: FillSpec = Fill.solid("#000000"),
        outline: Outline = Outline.none(),
        text_color: str = "#ffffff",
        dm_only: bool = True,
    ) -> None:
        self.label = str(number)
        self.radius = radius
        self.width = radius * 2.0
        self.height = radius * 2.0
        self.fill = fill
        self.outline = outline
        self.text_color = text_color
        self.dm_only = dm_only

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        group.append(CircleShape(self.radius, fill=self.fill, outline=self.outline).to_svg(ctx))
        font = FontStyle(family=SANS_FAMILY, size=round(self.radius * 1.09, 1), weight="bold", color=self.text_color)
        attrs: dict[str, str] = {
            "x": _fmt(self.radius),
            "y": _fmt(self.radius + 4.0),
            "text-anchor": "middle",
        }
        font.apply(attrs)
        t = ET.SubElement(group, "text", attrs)
        t.text = self.label
        return group


class MarkerTag(Element):
    """Square map symbol tag such as [S] secret cache or [T] magical trap/ward."""

    def __init__(
        self,
        code: str,
        *,
        size: float = 16.0,
        fill: FillSpec = Fill.solid("#ffffff"),
        outline: Outline = Outline(width=1.5),
        dm_only: bool = True,
    ) -> None:
        self.code = code
        self.width = size
        self.height = size
        self.fill = fill
        self.outline = outline
        self.dm_only = dm_only

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        group.append(RectShape(self.width, self.height, fill=self.fill, outline=self.outline).to_svg(ctx))
        font = FontStyle(family=SANS_FAMILY, size=round(self.width * 0.62, 1), weight="bold")
        attrs: dict[str, str] = {
            "x": _fmt(self.width / 2.0),
            "y": _fmt(self.height * 0.75),
            "text-anchor": "middle",
        }
        font.apply(attrs)
        t = ET.SubElement(group, "text", attrs)
        t.text = self.code
        return group


class CompassRose(Element):
    """North-pointing compass indicator with serif 'N' label."""

    def __init__(
        self,
        *,
        shaft_length: float = 24.0,
        outline: Outline = Outline(width=2.0),
        label: str = "N",
    ) -> None:
        self.shaft_length = shaft_length
        self.outline = outline
        self.label = label
        self.width = 20.0
        self.height = shaft_length + 14.0

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        cx = self.width / 2.0
        ET.SubElement(
            group,
            "line",
            {
                "x1": _fmt(cx),
                "y1": _fmt(self.shaft_length + 2.0),
                "x2": _fmt(cx),
                "y2": "2",
                "stroke": self.outline.color,
                "stroke-width": _fmt(self.outline.width),
                "marker-end": ctx.ensure_arrow_marker(self.outline.color),
            },
        )
        font = FontStyle(family=SERIF_FAMILY, size=10.0, weight="bold", color=self.outline.color)
        attrs: dict[str, str] = {"x": _fmt(cx), "y": _fmt(self.height - 1.0), "text-anchor": "middle"}
        font.apply(attrs)
        t = ET.SubElement(group, attrs and "text", attrs)
        t.text = self.label
        return group


class ScaleBar(Element):
    """Alternating black/white tactical scale bar solved from cell_size and feet_per_cell."""

    def __init__(
        self,
        *,
        segments: int = 4,
        cell_size: float = CELL_PX,
        feet_per_cell: int = 5,
        bar_height: float = 6.0,
    ) -> None:
        self.segments = segments
        self.cell_size = cell_size
        self.feet_per_cell = feet_per_cell
        self.bar_height = bar_height
        self.width = segments * cell_size + 52.0
        self.height = bar_height + 16.0

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        for i in range(self.segments):
            fill_color = "#000000" if i % 2 == 0 else "#ffffff"
            seg = RectShape(self.cell_size, self.bar_height, fill=Fill.solid(fill_color), outline=Outline(width=1.0))
            ET.SubElement(group, "g", {"transform": f"translate({_fmt(i * self.cell_size)},0)"}).append(seg.to_svg(ctx))

        font = FontStyle(family=SANS_FAMILY, size=9.0)
        mid_idx = self.segments // 2
        total_ft = self.segments * self.feet_per_cell
        mid_ft = mid_idx * self.feet_per_cell
        label_y = _fmt(self.bar_height + 13.0)

        for x_pos, anchor, txt in (
            (0.0, "start", "0"),
            (mid_idx * self.cell_size, "middle", f"{mid_ft} ft"),
            (self.segments * self.cell_size - 8.0, "start", f"{total_ft} ft (1 sq = {self.feet_per_cell} ft)"),
        ):
            attrs: dict[str, str] = {"x": _fmt(x_pos), "y": label_y}
            if anchor != "start":
                attrs["text-anchor"] = anchor
            font.apply(attrs)
            t = ET.SubElement(group, "text", attrs)
            t.text = txt
        return group


class CompassScaleBox(Container):
    """Composite CompassRose + ScaleBar legend plaque (framed or frameless)."""

    def __init__(
        self,
        *,
        framed: bool = True,
        width: float = 246.0,
        height: float = 52.0,
        cell_size: float = CELL_PX,
        dm_only: bool = True,
    ) -> None:
        super().__init__(width, height, dm_only=dm_only)
        self.framed = framed
        row = HStack(
            [CompassRose(shaft_length=22.0), ScaleBar(cell_size=cell_size)],
            gap=14.0,
            align="center",
        )
        self.place(row, at="w", anchor="w", dx=16.0 if framed else 0.0)

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        if self.framed:
            group.append(RectShape(self.width, self.height, fill=Fill.solid("#ffffff"), outline=Outline(width=1.5)).to_svg(ctx))


# ============================================================================
# Text Flow Solver, Symbols Legend Block & Sidebar Key Panel
# ============================================================================


@dataclass(frozen=True)
class KeyEntry:
    """Structured numbered encounter-key item for TextFlow."""

    heading: str
    body: str


def _estimate_text_width(text: str, font_size: float, *, bold: bool = False) -> float:
    """Estimate proportional serif/sans glyph width in pixels without rasterizing."""
    total = 0.0
    for ch in text:
        if ch in " ijl.,:;!'|()[]":
            w = 0.29
        elif ch in "MWm@—→":
            w = 0.80
        elif ch.isupper():
            w = 0.64
        else:
            w = 0.49
        total += w * font_size
    return total * (1.06 if bold else 1.0)


def _wrap_paragraph(text: str, max_width: float, font_size: float, *, bold: bool = False) -> list[str]:
    lines: list[str] = []
    for raw_line in text.splitlines():
        words = raw_line.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if _estimate_text_width(candidate, font_size, bold=bold) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines


class TextFlow(Element):
    """Word-wrapping vertical text flow solver that computes exact SVG line coordinates and height."""

    def __init__(
        self,
        entries: Sequence[KeyEntry | str],
        *,
        width: float = 234.0,
        heading_font: FontStyle | None = None,
        body_font: FontStyle | None = None,
        body_indent: float = 10.0,
        line_height: float = 13.0,
        heading_to_body_gap: float = 15.0,
        entry_gap: float = 16.0,
    ) -> None:
        self.width = width
        self.heading_font = heading_font or FontStyle(family=SERIF_FAMILY, size=11.0, weight="bold")
        self.body_font = body_font or FontStyle(family=SERIF_FAMILY, size=10.0)
        self.body_indent = body_indent
        self.line_height = line_height
        self.heading_to_body_gap = heading_to_body_gap
        self.entry_gap = entry_gap
        self._positioned_lines: list[tuple[float, float, str, FontStyle]] = []
        self._solve(entries)

    def _solve(self, entries: Sequence[KeyEntry | str]) -> None:
        cursor_y = self.heading_font.size
        for idx, item in enumerate(entries):
            if idx > 0:
                cursor_y += self.entry_gap
            if isinstance(item, str):
                wrapped = _wrap_paragraph(item, self.width, self.body_font.size)
                for line_idx, line in enumerate(wrapped):
                    if line_idx > 0:
                        cursor_y += self.line_height
                    self._positioned_lines.append((0.0, cursor_y, line, self.body_font))
                continue

            self._positioned_lines.append((0.0, cursor_y, item.heading, self.heading_font))
            wrapped = _wrap_paragraph(item.body, self.width - self.body_indent, self.body_font.size)
            for line_idx, line in enumerate(wrapped):
                cursor_y += self.heading_to_body_gap if line_idx == 0 else self.line_height
                self._positioned_lines.append((self.body_indent, cursor_y, line, self.body_font))

        self.height = (cursor_y + 4.0) if self._positioned_lines else 0.0

    def to_svg(self, ctx: RenderContext) -> ET.Element:
        group = ET.Element("g")
        for x, y, text, font in self._positioned_lines:
            attrs: dict[str, str] = {"x": _fmt(x), "y": _fmt(y)}
            font.apply(attrs)
            el = ET.SubElement(group, "text", attrs)
            el.text = text
        return group


@dataclass(frozen=True)
class SymbolEntry:
    """Single legend row pairing a reusable Element swatch with a description."""

    swatch: Element
    description: str


class SymbolsBlock(Container):
    """Self-sizing MAP SYMBOLS legend block that embeds live primitive swatches."""

    def __init__(
        self,
        symbols: Sequence[SymbolEntry],
        *,
        width: float = 238.0,
        title: str = "MAP SYMBOLS",
        row_height: float = 23.0,
        swatch_slot_width: float = 20.0,
    ) -> None:
        header_h = 30.0
        total_h = header_h + len(symbols) * row_height
        super().__init__(width, total_h)
        self.title = title
        self.row_height = row_height
        self.swatch_slot_width = swatch_slot_width
        self._header_h = header_h
        desc_font = FontStyle(family=SERIF_FAMILY, size=10.0)

        for idx, entry in enumerate(symbols):
            row_center_y = header_h + idx * row_height + row_height * 0.45
            self.place(entry.swatch, at=(swatch_slot_width / 2.0, row_center_y), anchor="center")
            self.place(
                Label(entry.description, font=desc_font, align="start"),
                at=(swatch_slot_width + 6.0, row_center_y),
                anchor="w",
            )

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        ET.SubElement(
            group,
            "line",
            {"x1": "0", "y1": "0", "x2": _fmt(self.width), "y2": "0", "stroke": "#000000", "stroke-width": "1.5"},
        )
        title_font = FontStyle(family=SANS_FAMILY, size=10.5, weight="bold", letter_spacing=0.6)
        attrs: dict[str, str] = {"x": "2", "y": "19"}
        title_font.apply(attrs)
        t = ET.SubElement(group, "text", attrs)
        t.text = self.title


class MapPanel(Container):
    """Framed map viewport or floor cutaway with optional header bar, background fill, and grid."""

    def __init__(
        self,
        width: float,
        height: float,
        *,
        title: str | None = None,
        header_height: float = 26.0,
        fill: FillSpec = Fill.solid("#ffffff"),
        grid: SquareGrid | None = None,
        outline: Outline = Outline(width=2.0),
    ) -> None:
        super().__init__(width, height)
        self.fill = fill
        self.grid = grid
        self.outline = outline
        self.header_height = header_height if title else 0.0
        self._header = TitleBar(title, width=width, height=header_height, variant="header") if title else None

    def content_bbox(self) -> BBox:
        return BBox(0.0, self.header_height, self.width, self.height - self.header_height)

    def content_pt(self, anchor: AnchorSpec = "center", dx: float = 0.0, dy: float = 0.0) -> Point:
        return self.content_bbox().point(anchor, dx=dx, dy=dy)

    def _render_background(self, group: ET.Element, ctx: RenderContext) -> None:
        group.append(RectShape(self.width, self.height, fill=self.fill, overlay_fill=self.grid, outline=self.outline).to_svg(ctx))
        if self._header is not None and ctx.include_dm:
            group.append(self._header.to_svg(ctx))


class EncounterKeyPanel(MapPanel):
    """Right-hand DM Encounter Key & Map Symbols panel with automatic vertical constraint checking."""

    def __init__(
        self,
        entries: Sequence[KeyEntry],
        symbols: Sequence[SymbolEntry],
        *,
        width: float = SIDEBAR_WIDTH,
        height: float = 548.0,
        title: str = "ENCOUNTER KEY",
    ) -> None:
        super().__init__(width, height, title=title, header_height=28.0, fill=Fill.solid("#ffffff"), outline=Outline(width=2.0))
        self.dm_only = True
        pad_x = 14.0
        flow = TextFlow(entries, width=width - 2 * pad_x)
        symbols_block = SymbolsBlock(symbols, width=width - 24.0)

        flow_placed = self.place(flow, at=(pad_x, self.header_height + 12.0), anchor="nw")
        sym_placed = self.place(symbols_block, at="s", anchor="s", dy=-14.0)
        if flow_placed.bbox.y + flow_placed.bbox.height > sym_placed.bbox.y - 6.0:
            raise ValueError(
                f"EncounterKeyPanel text overflow: key flow ends at y={flow_placed.bbox.y + flow_placed.bbox.height:.1f}, "
                f"colliding with symbols block at y={sym_placed.bbox.y:.1f}."
            )


@dataclass(frozen=True)
class PrintableRegion:
    """Playable battlemap region that can be tiled across US Letter sheets at physical scale."""

    title: str
    panel: Container
    crop: BBox | None = None

    def resolved_crop(self) -> BBox:
        return self.crop if self.crop is not None else self.panel.local_bbox()


class Page(Container):
    """Top-level SVG map document managing page layout, <defs>, and XML serialization."""

    def __init__(
        self,
        title: str,
        *,
        subtitle: str = "DM ONLY • ACT 1",
        width: float = PAGE_WIDTH,
        height: float = PAGE_HEIGHT,
        margin_x: float = PAGE_MARGIN_X,
        margin_y: float = PAGE_MARGIN_Y,
        background: FillSpec = Fill.solid("#ffffff"),
    ) -> None:
        super().__init__(width, height)
        self.title = title
        self.margin_x = margin_x
        self.margin_y = margin_y
        self.background = background
        self.printable_regions: list[PrintableRegion] = []
        content_w = width - 2 * margin_x
        self.title_bar = self.place(
            TitleBar(title, subtitle=subtitle, width=content_w, height=40.0, variant="banner"),
            at=(margin_x, margin_y),
            anchor="nw",
            dm_only=True,
        )
        self._body_top = self.title_bar.bbox.y + self.title_bar.bbox.height + 12.0
        self.body_width = content_w
        self.body_height = height - self._body_top - (margin_y + 8.0)

    def add_printable_region(self, title: str, panel: Container, crop: BBox | None = None) -> None:
        self.printable_regions.append(PrintableRegion(title=title, panel=panel, crop=crop))

    def set_main_and_sidebar(self, main_panel: Container, sidebar: Element, *, gap: float = PANEL_GAP) -> Placed[HStack]:
        if not self.printable_regions:
            self.add_printable_region(self.title, main_panel)
        row = HStack([main_panel, sidebar], gap=gap, align="top")
        return self.place(row, at=(self.margin_x, self._body_top), anchor="nw")

    def render_svg_element(self, *, include_dm: bool = True) -> ET.Element:
        ctx = RenderContext(include_dm=include_dm)
        root = ET.Element(
            "svg",
            {
                "xmlns": "http://www.w3.org/2000/svg",
                "viewBox": f"0 0 {_fmt(self.width)} {_fmt(self.height)}",
                "width": _fmt(self.width),
                "height": _fmt(self.height),
            },
        )
        bg = RectShape(self.width, self.height, fill=self.background, outline=Outline.none()).to_svg(ctx)
        rendered_children: list[ET.Element] = []
        for placed in self._children:
            holder = ET.Element("g")
            self._embed_child(holder, placed, ctx)
            rendered_children.extend(list(holder))

        defs = ctx.build_defs_element()
        if defs is not None:
            root.append(defs)
        root.append(bg)
        for child_el in rendered_children:
            root.append(child_el)
        ET.indent(root, space="  ")
        return root

    def to_svg_string(self, *, include_dm: bool = True) -> str:
        root = self.render_svg_element(include_dm=include_dm)
        return ET.tostring(root, encoding="unicode") + "\n"


def browser_executable() -> str | None:
    if CHROME_MACOS.is_file():
        return str(CHROME_MACOS)
    for name in ("google-chrome", "chromium", "chromium-browser"):
        if executable := shutil.which(name):
            return executable
    return None


@dataclass(frozen=True)
class SheetTile:
    """One US Letter physical sheet holding a fixed-scale slice of a player battlemap."""

    region: PrintableRegion
    row: int
    col: int
    rows: int
    cols: int
    view_box: BBox
    page_width_mm: float
    page_height_mm: float
    margin_mm: float
    bleed_mm: float
    scale_mm: float

    def to_svg(self, *, sheet_index: int) -> ET.Element:
        pw, ph = self.page_width_mm, self.page_height_mm
        m, b = self.margin_mm, self.bleed_mm
        step_w = pw - 2.0 * m
        step_h = ph - 2.0 * m

        sheet = ET.Element(
            "svg",
            {
                "xmlns": "http://www.w3.org/2000/svg",
                "width": f"{_fmt(pw)}mm",
                "height": f"{_fmt(ph)}mm",
                "viewBox": f"0 0 {_fmt(pw)} {_fmt(ph)}",
            },
        )
        ET.SubElement(sheet, "rect", {"x": "0", "y": "0", "width": _fmt(pw), "height": _fmt(ph), "fill": "#ffffff"})

        # Render player-safe map slice inside a physical-mm nested <svg> viewport
        ctx = RenderContext(include_dm=False, id_prefix=f"s{sheet_index}-")
        panel_group = self.region.panel.to_svg(ctx)
        viewport = ET.SubElement(
            sheet,
            "svg",
            {
                "x": _fmt(m - b),
                "y": _fmt(m - b),
                "width": _fmt(step_w + 2.0 * b),
                "height": _fmt(step_h + 2.0 * b),
                "viewBox": f"{_fmt(self.view_box.x)} {_fmt(self.view_box.y)} {_fmt(self.view_box.width)} {_fmt(self.view_box.height)}",
            },
        )
        defs = ctx.build_defs_element()
        if defs is not None:
            viewport.append(defs)
        viewport.append(panel_group)

        # Hairline alignment border along the logical join boundary + corner trim ticks
        # Ticks sit at 3.4..(m - b - 0.3) mm from paper edge: safely inside 1/8" (3.18 mm) unprintable border
        ET.SubElement(
            sheet,
            "rect",
            {
                "x": _fmt(m),
                "y": _fmt(m),
                "width": _fmt(step_w),
                "height": _fmt(step_h),
                "fill": "none",
                "stroke": "#bbbbbb",
                "stroke-width": "0.15",
                "stroke-dasharray": "1.5,1.5",
            },
        )
        tick_outer = min(3.4, max(0.5, m - b - 1.2))
        tick_inner = max(tick_outer + 0.6, m - b - 0.25)
        tick_attrs = {"stroke": "#666666", "stroke-width": "0.2"}
        for cx in (m, pw - m):
            ET.SubElement(sheet, "line", {"x1": _fmt(cx), "y1": _fmt(tick_outer), "x2": _fmt(cx), "y2": _fmt(tick_inner), **tick_attrs})
            ET.SubElement(sheet, "line", {"x1": _fmt(cx), "y1": _fmt(ph - tick_inner), "x2": _fmt(cx), "y2": _fmt(ph - tick_outer), **tick_attrs})
        for cy in (m, ph - m):
            ET.SubElement(sheet, "line", {"x1": _fmt(tick_outer), "y1": _fmt(cy), "x2": _fmt(tick_inner), "y2": _fmt(cy), **tick_attrs})
            ET.SubElement(sheet, "line", {"x1": _fmt(pw - tick_inner), "y1": _fmt(cy), "x2": _fmt(pw - tick_outer), "y2": _fmt(cy), **tick_attrs})

        # Unobtrusive assembly label in the printable top margin strip (inside 1/8" edge, outside map bleed)
        caption_y = max(3.8, min(m - b - 0.55, 4.6))
        caption = ET.SubElement(
            sheet,
            "text",
            {
                "x": _fmt(m + 1.5),
                "y": _fmt(caption_y),
                "font-family": SANS_FAMILY,
                "font-size": "2.1",
                "fill": "#777777",
            },
        )
        caption.text = (
            f"{self.region.title} — Tile R{self.row}C{self.col} "
            f"(Row {self.row}/{self.rows}, Col {self.col}/{self.cols}) • "
            f"1 sq (5 ft) = {_fmt(self.scale_mm)} mm • Print at 100% / Actual Size"
        )
        return sheet


class MiniaturePrintLayout:
    """Tiles player-safe map regions across US Letter sheets at an exact physical miniature scale."""

    def __init__(
        self,
        page: Page,
        *,
        scale_mm: float = DEFAULT_MINIATURE_SCALE_MM,
        margin_mm: float = DEFAULT_PRINT_MARGIN_MM,
        bleed_mm: float = DEFAULT_PRINT_BLEED_MM,
        orientation: str = "auto",
        cell_px: float = CELL_PX,
    ) -> None:
        if scale_mm <= 0:
            raise ValueError("scale_mm must be positive.")
        if margin_mm < 0 or margin_mm >= 40.0:
            raise ValueError("margin_mm must be between 0 and 40 mm.")
        if bleed_mm < 0:
            raise ValueError("bleed_mm must be non-negative.")
        if orientation not in ("auto", "portrait", "landscape"):
            raise ValueError(f"Unknown orientation {orientation!r}")
        if not page.printable_regions:
            raise ValueError("Page has no printable_regions configured.")

        self.page = page
        self.scale_mm = scale_mm
        self.margin_mm = margin_mm
        # Keep bleed comfortably inside any outer 1/8" (3.18 mm) unprintable border when margin allows
        max_safe_bleed = max(0.0, margin_mm - 3.4) if margin_mm >= 3.4 else margin_mm
        self.bleed_mm = min(bleed_mm, max_safe_bleed)
        self.cell_px = cell_px
        self.units_per_mm = cell_px / scale_mm
        self.mm_per_unit = scale_mm / cell_px

        self.orientation = self._choose_orientation(orientation)
        if self.orientation == "landscape":
            self.page_width_mm, self.page_height_mm = LETTER_HEIGHT_MM, LETTER_WIDTH_MM
        else:
            self.page_width_mm, self.page_height_mm = LETTER_WIDTH_MM, LETTER_HEIGHT_MM

        self.tiles: list[SheetTile] = self._solve_tiles()

    def _sheet_count_for(self, page_w: float, page_h: float) -> int:
        step_w = page_w - 2.0 * self.margin_mm
        step_h = page_h - 2.0 * self.margin_mm
        total = 0
        for reg in self.page.printable_regions:
            crop = reg.resolved_crop()
            phys_w = crop.width * self.mm_per_unit
            phys_h = crop.height * self.mm_per_unit
            cols = max(1, math.ceil((phys_w - 1e-6) / step_w))
            rows = max(1, math.ceil((phys_h - 1e-6) / step_h))
            total += rows * cols
        return total

    def _choose_orientation(self, requested: str) -> str:
        if requested != "auto":
            return requested
        p_sheets = self._sheet_count_for(LETTER_WIDTH_MM, LETTER_HEIGHT_MM)
        l_sheets = self._sheet_count_for(LETTER_HEIGHT_MM, LETTER_WIDTH_MM)
        return "landscape" if l_sheets < p_sheets else "portrait"

    def _solve_tiles(self) -> list[SheetTile]:
        step_w_mm = self.page_width_mm - 2.0 * self.margin_mm
        step_h_mm = self.page_height_mm - 2.0 * self.margin_mm
        step_u = step_w_mm * self.units_per_mm
        step_v = step_h_mm * self.units_per_mm
        bleed_u = self.bleed_mm * self.units_per_mm

        tiles: list[SheetTile] = []
        for reg in self.page.printable_regions:
            crop = reg.resolved_crop()
            cols = max(1, math.ceil((crop.width * self.mm_per_unit - 1e-6) / step_w_mm))
            rows = max(1, math.ceil((crop.height * self.mm_per_unit - 1e-6) / step_h_mm))
            for r in range(rows):
                for c in range(cols):
                    vx = crop.x + c * step_u - bleed_u
                    vy = crop.y + r * step_v - bleed_u
                    vw = step_u + 2.0 * bleed_u
                    vh = step_v + 2.0 * bleed_u
                    tiles.append(
                        SheetTile(
                            region=reg,
                            row=r + 1,
                            col=c + 1,
                            rows=rows,
                            cols=cols,
                            view_box=BBox(vx, vy, vw, vh),
                            page_width_mm=self.page_width_mm,
                            page_height_mm=self.page_height_mm,
                            margin_mm=self.margin_mm,
                            bleed_mm=self.bleed_mm,
                            scale_mm=self.scale_mm,
                        )
                    )
        return tiles

    def to_html(self) -> str:
        pw_s, ph_s = _fmt(self.page_width_mm), _fmt(self.page_height_mm)
        sections: list[str] = []
        for idx, tile in enumerate(self.tiles, start=1):
            svg_el = tile.to_svg(sheet_index=idx)
            ET.indent(svg_el, space="  ")
            svg_markup = ET.tostring(svg_el, encoding="unicode")
            sections.append(
                f'<section class="sheet" data-row="{tile.row}" data-col="{tile.col}" '
                f'data-region="{escape(tile.region.title, quote=True)}">{svg_markup}</section>'
            )
        return (
            "<!doctype html>\n"
            '<html lang="en"><head><meta charset="utf-8"><style>\n'
            f"@page {{ size: {pw_s}mm {ph_s}mm; margin: 0; }}\n"
            "* { box-sizing: border-box; }\n"
            "html, body { margin: 0; padding: 0; background: #ffffff; }\n"
            f".sheet {{ width: {pw_s}mm; height: {ph_s}mm; overflow: hidden; break-after: page; line-height: 0; }}\n"
            ".sheet:last-child { break-after: auto; }\n"
            ".sheet > svg { display: block; width: 100%; height: 100%; }\n"
            "</style></head><body>\n"
            + "\n".join(sections)
            + "\n</body></html>\n"
        )

    def render_pdf(self, output: Path, *, browser_path: str | None = None) -> int:
        from playwright.sync_api import sync_playwright

        html = self.to_html()
        vp_w = round(self.page_width_mm / 25.4 * 96)
        vp_h = round(self.page_height_mm / 25.4 * 96)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                headless=True,
                executable_path=browser_path or browser_executable(),
            )
            try:
                bpage = browser.new_page(viewport={"width": vp_w, "height": vp_h})
                bpage.route("**/*", lambda route: route.abort())
                bpage.emulate_media(media="print")
                bpage.set_content(html, wait_until="load")
                bpage.evaluate("document.fonts.ready")
                output.parent.mkdir(parents=True, exist_ok=True)
                bpage.pdf(path=str(output), print_background=True, prefer_css_page_size=True)
            finally:
                browser.close()
        return len(self.tiles)


# ============================================================================
# Specialized Compound Props Built on Low-Level Primitives
# ============================================================================


class CalibrationCircle(Container):
    """Chalk calibration ring containing two bronze measuring-rods and an alembic brazier."""

    def __init__(self, radius: float = 44.0) -> None:
        super().__init__(radius * 2.0, radius * 2.0)
        self.radius = radius
        self.place(CircleShape(radius, fill=Fill.none(), outline=Outline(width=1.8, dash=(5, 3))), at="center", anchor="center")
        self.place(CircleShape(radius - 5.0, fill=Fill.none(), outline=Outline(color="#555555", width=0.8, dash=(2, 3))), at="center", anchor="center")
        # Two inscribed bronze rods
        rod_outline = Outline(width=3.0)
        rod_left = LineShape((0, 0), (10, 30), outline=rod_outline)
        rod_right = LineShape((10, 0), (0, 30), outline=rod_outline)
        self.place(rod_left, at="center", anchor="center", dx=-21.0, dy=-5.0)
        self.place(rod_right, at="center", anchor="center", dx=21.0, dy=-5.0)
        # Alembic brazier stand
        self.place(CircleShape(10.0, fill=Fill.shaded(0.09), outline=Outline(width=1.8)), at="center", anchor="center", dy=24.0)
        self.place(CircleShape(4.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.2)), at="center", anchor="center", dy=24.0)


class Sundial(Container):
    """Circular stone sundial pedestal with bronze gnomon shadow-needle."""

    def __init__(self, radius: float = 10.0) -> None:
        super().__init__(radius * 2.0, radius * 2.0)
        self.place(CircleShape(radius, fill=Fill.shaded(0.09), outline=Outline(width=1.6)), at="center", anchor="center")
        needle = LineShape((0.0, radius * 0.7), (radius * 0.7, 0.0), outline=Outline(width=1.5))
        self.place(needle, at="center", anchor="sw")


class TreeCanopy(Container):
    """Architectural plan-view tree (dashed foliage canopy + trunk dot)."""

    def __init__(self, radius: float = 14.0) -> None:
        super().__init__(radius * 2.0, radius * 2.0)
        self.place(CircleShape(radius, fill=Fill.shaded(0.12), outline=Outline(width=1.5, dash=(3, 2))), at="center", anchor="center")
        self.place(CircleShape(3.0, fill=Fill.solid("#000000"), outline=Outline.none()), at="center", anchor="center")


# ============================================================================
# Top-Level Campaign Map Builders
# ============================================================================


def build_sealed_study_map() -> Page:
    """DM Map 1: The Sealed Study & Gnomon Tower (two-floor cutaway layout)."""
    panel_width = 432.0
    page_width = 2 * PAGE_MARGIN_X + 2 * panel_width + 12.0 + 24.0 + PANEL_GAP + SIDEBAR_WIDTH
    page = Page("DM MAP 1: THE SEALED STUDY & GNOMON TOWER", subtitle="DM ONLY • ACT 1", width=page_width)
    map_width = page.body_width - SIDEBAR_WIDTH - PANEL_GAP

    frame = MapPanel(
        map_width,
        page.body_height,
        fill=HatchFill(density=0.33, color="#d0d0d0", angle=45.0),
        outline=Outline(width=2.0),
    )

    cutaway_h = page.body_height - 24.0
    floor1 = MapPanel(panel_width, cutaway_h, title="GROUND: OPEN COLONNADE & STAIR", grid=SquareGrid(), outline=Outline(width=1.5))
    gallery3 = MapPanel(panel_width, cutaway_h, title="3RD GALLERY: ANAXAGORAS'S STUDY", grid=SquareGrid(), outline=Outline(width=1.5))
    frame.place(HStack([floor1, gallery3], gap=12.0, padding=12.0), at="nw", anchor="nw")

    center = Point(panel_width / 2.0, 252.0)
    study_radius = 134.0
    outer_radius = study_radius + 3 * CELL_PX  # 15 ft of gallery
    access_radius = study_radius + 1.5 * CELL_PX
    hoist_position = center.polar(access_radius, 125.0)
    stair_position = center.polar(access_radius, 55.0)

    # The dashed circle is the overhanging floor above, not a ground-level wall.
    floor1.place(CircleShape(outer_radius, fill=Fill.none(), outline=Outline(width=1.5, dash=(6, 4))), at=center, anchor="center")
    floor1.place(Label.room("DASHED: PORTICO ABOVE", size=8.0), at=(center.x, 35.0), anchor="center")
    ground_room = floor1.place(CircularRoom(study_radius, grid=None, wall=Outline(width=4.5)), at=center, anchor="center")
    ground_room.element.place(Label.room("INTERIOR NOT MAPPED"), at="center", anchor="center")
    floor1.place(Door(36.0, thickness=8.0, orientation="h", kind="standard"), at=ground_room.pt("s"), anchor="center")
    for angle in range(15, 360, 30):
        floor1.place(Pillar(12.0), at=center.polar(outer_radius - 8.0, angle), anchor="center")

    hoist_in = floor1.place(HoistShaft(32.0), at=hoist_position, anchor="center")
    floor1.place(Label.room("HOIST"), at=hoist_in.pt("s", dy=11.0), anchor="n")
    floor1.place(AnnotationBadge(3), at=hoist_in.pt("n", dy=-14.0), anchor="center")

    floor1.place(SpiralStair(30.0, direction="up"), at=stair_position, anchor="center")
    floor1.place(Label.room("STAIR UP"), at=(375.0, 437.0), anchor="center")

    desk = floor1.place(Table(48.0, 22.0, chairs=("s",)), at=(365.0, 315.0), anchor="center")
    desk.element.place(Label("DESK", font=FontStyle(size=8.5)), at="center", anchor="center")
    clepsydra = floor1.place(CircleShape(11.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.8)), at=desk.pt("n", dy=-8.0), anchor="s")
    floor1.place(CircleShape(6.0, fill=Fill.none(), outline=Outline(width=1.0, dash=(2, 2))), at=clepsydra.pt("center"), anchor="center")
    floor1.place(Label("CLOCK", font=FontStyle(size=8.0)), at=clepsydra.pt("n", dy=-5.0), anchor="s")
    floor1.place(AnnotationBadge(2), at=desk.pt("s", dy=35.0), anchor="center")

    bench = floor1.place(Table(52.0, 16.0, outline=Outline(width=1.5)), at=(96.0, 132.0), anchor="center")
    floor1.place(Label("BENCH", font=FontStyle(size=8.5)), at=bench.pt("s", dy=11.0), anchor="n")
    lantern = floor1.place(CircleShape(5.0, outline=Outline(width=1.5)), at=bench.pt("e", dx=14.0), anchor="center")
    floor1.place(CircleShape(1.5, fill=Fill.solid("#000000"), outline=Outline.none()), at=lantern.pt("center"), anchor="center")
    floor1.place(AnnotationBadge(1), at=bench.pt("n", dy=-16.0), anchor="center")
    floor1.place(Label.region("OPEN GROUND / COURTYARD"), at=(center.x, 470.0), anchor="center")

    # The thin outer circle marks an unguarded floor edge, not a wall.
    gallery3.place(CircularRoom(outer_radius, wall=Outline(width=1.2)), at=center, anchor="center")
    study = gallery3.place(CircularRoom(study_radius, wall=Outline(width=4.5)), at=center, anchor="center")
    for angle in range(15, 360, 30):
        gallery3.place(Pillar(12.0), at=center.polar(outer_radius - 8.0, angle), anchor="center")

    # Casement windows along N, W, E curved walls
    gallery3.place(Door(32.0, thickness=8.0, orientation="h", kind="casement"), at=study.wall_pt(-90.0), anchor="center")
    gallery3.place(Door(32.0, thickness=8.0, orientation="v", kind="casement"), at=study.wall_pt(180.0), anchor="center")
    gallery3.place(Door(32.0, thickness=8.0, orientation="v", kind="casement"), at=study.wall_pt(0.0), anchor="center")

    # Area 4: Warded Oak Door & Leaking Corner Seam
    ward_door = gallery3.place(Door(36.0, thickness=8.0, orientation="h", kind="warded"), at=study.pt("s"), anchor="center")
    leak_pt = ward_door.pt("sw", dx=-2.0, dy=0.0)
    gallery3.place(CircleShape(4.0, outline=Outline(width=1.5)), at=leak_pt, anchor="center", dm_only=True)
    callout = LineShape((0.0, 0.0), (0.0, 38.0), outline=Outline(width=1.2, dash=(2, 2)))
    gallery3.place(callout, at=leak_pt.offset(0.0, -42.0), anchor="nw", dm_only=True)
    gallery3.place(Label.room("CORNER LEAK [T]", size=8.0), at=(center.x - 10.0, center.y + 78.0), anchor="center", dm_only=True)
    gallery3.place(AnnotationBadge(4), at=ward_door.pt("s", dx=26.0, dy=20.0), anchor="center")

    hoist_out = gallery3.place(HoistShaft(32.0), at=hoist_position, anchor="center")
    gallery3.place(Label.room("HOIST EXIT"), at=hoist_out.pt("s", dy=11.0), anchor="n")
    gallery3.place(SpiralStair(30.0, direction="down"), at=stair_position, anchor="center")
    gallery3.place(Label.room("STAIR DOWN"), at=(375.0, 437.0), anchor="center")
    gallery3.place(Label.room("15 FT PORTICO - OPEN EDGE / NO RAIL", size=8.0), at=(center.x, 470.0), anchor="center")

    # Area 6: Brick Hearth & Disguised Lamp Brick [S]
    hearth = study.element.place(Table(56.0, 24.0, fill=Fill.shaded(0.14), outline=Outline(width=2.0), rotation=-38.0), at=(60.0, 52.0), anchor="center")
    hearth.element.place(RectShape(36.0, 14.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.2)), at="center", anchor="center", dm_only=True)
    study.element.place(MarkerTag("S"), at=hearth.pt("w", dx=4.0, dy=14.0), anchor="center")
    study.element.place(Label.room("HEARTH", align="start"), at=hearth.pt("e", dx=8.0), anchor="w")
    study.element.place(AnnotationBadge(6), at=hearth.pt("se", dx=-4.0, dy=16.0), anchor="center")

    # Scroll-Racks along SE curved wall
    scrolls = study.element.place(Table(56.0, 14.0, fill=Fill.shaded(0.09), outline=Outline(width=1.5), rotation=-42.0), at=(222.0, 200.0), anchor="center")
    for sx in (14.0, 28.0, 42.0):
        scrolls.element.place(LineShape((0.0, 0.0), (0.0, 14.0), outline=Outline(width=1.0)), at=(sx, 0.0), anchor="nw")
    study.element.place(Label("SCROLLS", font=FontStyle(size=8.0)), at=scrolls.pt("s", dx=-24.0, dy=20.0), anchor="n")

    # Area 5: Study Worktable & Decoy Psychic Box [T]
    worktable = study.element.place(Table(64.0, 30.0, chairs=("s",)), at=(34.0, 150.0), anchor="nw")
    worktable.element.place(RectShape(13.0, 11.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.4)), at="ne", anchor="ne", dx=-5.0, dy=5.0)
    worktable.element.place(Label("TABLE", font=FontStyle(size=8.0)), at="w", anchor="w", dx=24.0)
    study.element.place(MarkerTag("T"), at=worktable.pt("w", dx=-12.0), anchor="center")
    study.element.place(AnnotationBadge(5), at=worktable.pt("s", dy=30.0), anchor="center")

    # Area 7: Walking Staff Rack, Copper Tripwire & Calibration Circle
    rack = study.element.place(Table(42.0, 12.0, fill=Fill.shaded(0.14)), at=(156.0, 14.0), anchor="nw")
    study.element.place(Label.room("STAFF RACK", align="end", size=8.0), at=rack.pt("w", dx=-6.0), anchor="e")
    calib = study.element.place(CalibrationCircle(44.0), at=(190.0, 104.0), anchor="center")
    tripwire = LineShape(rack.pt("s"), calib.pt("n"), outline=Outline(width=1.2, dash=(2, 2)))
    study.element.place(tripwire, at=tripwire.origin, anchor="nw", dm_only=True)
    study.element.place(Label("CHALK RING", font=FontStyle(size=8.0)), at=calib.pt("s", dy=9.0), anchor="n")
    study.element.place(AnnotationBadge(7), at=calib.pt("center", dy=-12.0), anchor="center")

    # Compass & Scale along bottom of 3rd Gallery cutaway
    gallery3.place(CompassScaleBox(framed=False, width=220.0, height=40.0), at="sw", anchor="sw", dx=20.0, dy=-2.0)

    # Tile the two floors separately for miniature battlemaps so each floor lays down independently
    page.add_printable_region("Gnomon Tower — Ground", floor1, BBox(0.0, 36.0, panel_width, 456.0))
    page.add_printable_region("Gnomon Tower — 3rd Gallery", gallery3, BBox(0.0, 36.0, panel_width, 456.0))

    # ---- Right Sidebar: Encounter Key & Symbols ----
    sidebar = EncounterKeyPanel(
        entries=[
            KeyEntry("1. Portico of Measures", "Open colonnade; Lysandros offers scullery hoist password."),
            KeyEntry("2. Water-Clock", "Eudoros at desk on open ground beneath the portico, beside the spiral stair."),
            KeyEntry("3. Scullery Dumbwaiter", "Hoist across the door from stair, from ground to third gallery."),
            KeyEntry("4. Leaking Corner-Ward [T]", "Chalk Void-Knot & Alarm seal. Bleeds safely at acute lower-left jamb seam."),
            KeyEntry("5. Study Worktable & Decoy [T]", "Tithe ledger; cedar box trapped with Observer's Eye bead (1d6 psychic)."),
            KeyEntry("6. Cold Brick Hearth [S]", '"Lamp that forgot it was brick": holds Storm Knot & proscribed notebook.'),
            KeyEntry("7. Calibration Circle & Staff", "Ash walking staff (Act 2 clues in heel) wired to 2 Bronze Rods & Steam Mephit."),
        ],
        symbols=[
            SymbolEntry(MarkerTag("S", size=15.0), "Secret cache / hidden compartment"),
            SymbolEntry(MarkerTag("T", size=15.0), "Magical ward, glyph, or tripwire"),
            SymbolEntry(LineShape((0, 0), (16, 0), outline=Outline(width=1.8, dash=(4, 2))), "Chalk ward / calibration ring"),
            SymbolEntry(Pillar(13.0, shape="circle"), "Stone column / brazier / water-clock"),
        ],
        height=page.body_height,
    )

    page.set_main_and_sidebar(frame, sidebar)
    return page


def build_forbidden_string_map() -> Page:
    """DM Map 2: The Cistern of the Forbidden String (subterranean vault & flooded basin)."""
    page = Page("DM MAP 2: THE CISTERN OF THE FORBIDDEN STRING", subtitle="DM ONLY • ACT 1")
    map_width = page.body_width - SIDEBAR_WIDTH - PANEL_GAP

    canvas = MapPanel(
        map_width,
        page.body_height,
        fill=HatchFill(density=0.33, color="#cccccc", angle=45.0),
        outline=Outline(width=2.0),
    )

    # Area 1: Bathhouse Hypocaust Stair & Drain Tunnel
    tunnel = canvas.place(RectRoom(120.0, 72.0, wall=Outline(width=3.5)), at=(24.0, 224.0), anchor="nw")
    tunnel.element.place(StraightStair(48.0, 48.0, direction="w", step_pitch=8.0, outline=Outline(width=1.8)), at="w", anchor="w")
    tunnel.element.place(RectShape(72.0, 10.0, fill=Fill.shaded(0.14), outline=Outline(color="#555555", width=1.0)), at="e", anchor="e")
    tunnel.element.place(AnnotationBadge(1), at=(76.0, 36.0), anchor="center")
    canvas.place(Label.room("TO BATHHOUSE"), at=tunnel.pt("nw", dx=24.0, dy=-8.0), anchor="s")

    # Area 2: Whispering Arch, Dry Parley Alcove & Catacomb Drain
    alcove = canvas.place(RectRoom(96.0, 240.0, wall=Outline(width=3.5)), at=tunnel.pt("e", dy=-36.0), anchor="w")
    canvas.place(Door(56.0, orientation="v", kind="dashed_arch"), at=tunnel.pt("e"), anchor="center")
    canvas.place(Label.note("Harp Mark", align="end"), at=tunnel.pt("ne", dx=-8.0, dy=-8.0), anchor="e")

    drain = canvas.place(RectRoom(40.0, 72.0, wall=Outline(width=3.0)), at=alcove.pt("n"), anchor="s")
    canvas.place(Door(32.0, orientation="h", kind="open"), at=alcove.pt("n"), anchor="center")
    drain.element.place(Door(40.0, orientation="h", kind="portcullis"), at="center", anchor="center", dy=10.0)
    canvas.place(Label.room("CATACOMB DRAIN"), at=drain.pt("n", dy=-8.0), anchor="s")

    alcove.element.place(Table(18.0, 44.0, outline=Outline(width=1.5)), at="nw", anchor="nw", dx=8.0, dy=24.0)
    alcove.element.place(AnnotationBadge(2), at="n", anchor="center", dy=48.0)

    # Area 3: The Old Cistern Basin (Flooded 2 ft Deep)
    cistern = canvas.place(
        RectRoom(264.0, 408.0, fill=WaveFill(), grid=SquareGrid(), wall=Outline(width=4.0)),
        at=alcove.pt("e", dy=36.0),
        anchor="w",
    )
    # Area 4: Cracked Pentagonal Boundary-Stone & Runoff Plume (layered beneath stone pillars & causeway)
    gap_x = 120.0
    plume = PolygonShape(
        [(6, 0), (54, 0), (60, 236), (0, 236)],
        fill=StippleFill(density=0.30, color="#444444"),
        outline=Outline(width=1.4, dash=(5, 3)),
    )
    plume_placed = cistern.element.place(plume, at=(gap_x, 0.0), anchor="n")

    causeway_w = cistern.element.place(RectRoom(96.0, 48.0, wall=Outline(width=2.2)), at="w", anchor="w")
    causeway_e = cistern.element.place(RectRoom(120.0, 48.0, wall=Outline(width=2.2)), at="e", anchor="e")
    canvas.place(Door(48.0, orientation="v", kind="open"), at=cistern.pt("w"), anchor="center")

    # Broken rubble edges framing the 10-ft (48 px) submerged causeway gap
    rubble_w = PolylineShape([(0, 0), (5, 12), (-2, 24), (4, 36), (0, 48)], outline=Outline(width=2.0))
    rubble_e = PolylineShape([(5, 0), (0, 12), (7, 24), (1, 36), (5, 48)], outline=Outline(width=2.0))
    cistern.element.place(rubble_w, at=causeway_w.pt("ne", dx=-2.0), anchor="nw")
    cistern.element.place(rubble_e, at=causeway_e.pt("nw", dx=-5.0), anchor="nw")
    causeway_w.element.place(AnnotationBadge(3), at="center", anchor="center")

    # Six square limestone vault pillars (3 north, 3 south)
    for px in (48.0, 132.0, 216.0):
        cistern.element.place(Pillar(24.0, shape="square", outline=Outline(width=2.2)), at=(px, 72.0), anchor="center")
        cistern.element.place(Pillar(24.0, shape="square", outline=Outline(width=2.2)), at=(px, 336.0), anchor="center")

    ward_stone = PolygonShape([(6, 0), (34, 0), (40, 18), (20, 30), (0, 18)], fill=Fill.solid("#ffffff"), outline=Outline(width=2.5))
    stone_placed = canvas.place(ward_stone, at=cistern.pt("nw", dx=gap_x, dy=-10.0), anchor="n")
    crack = PolylineShape([(4, 0), (0, 12), (7, 19), (4, 30)], outline=Outline(width=1.5))
    canvas.place(crack, at=stone_placed.pt("n"), anchor="n")
    canvas.place(MarkerTag("T"), at=stone_placed.pt("e", dx=16.0, dy=6.0), anchor="center")
    canvas.place(Label.room("CRACKED WARD-STONE"), at=stone_placed.pt("n", dy=-8.0), anchor="s", dm_only=True)
    cistern.element.place(Label.room("10-FT GAP (RUNOFF)", size=8.0), at=plume_placed.pt("s", dy=12.0), anchor="n", dm_only=True)
    cistern.element.place(AnnotationBadge(4), at=(gap_x, 132.0), anchor="center")

    # Area 5: Rotten Timber Sump Grate
    sump = cistern.element.place(Grate(48.0, 48.0), at=causeway_e.pt("s", dx=-12.0, dy=24.0), anchor="n")
    cistern.element.place(AnnotationBadge(5), at=sump.pt("center"), anchor="center")
    cistern.element.place(Label.room("SUMP GRATE"), at=sump.pt("s", dy=11.0), anchor="n")
    cistern.element.place(Label.region("Cistern Basin (2 ft dark water)", align="start"), at="sw", anchor="sw", dx=40.0, dy=-14.0)

    # Area 6: Dry Sluice Platform & Four Organ-Pipes
    sluice = canvas.place(RectRoom(52.0, 192.0, wall=Outline(width=3.0)), at=cistern.pt("e"), anchor="w")
    canvas.place(Door(48.0, orientation="v", kind="open", wall_mask_width=4.0), at=cistern.pt("e"), anchor="center")
    # 10-ft steam trap radius arc facing west from vault door
    steam_arc = ArcShape(48.0, start_deg=-90.0, end_deg=90.0, clockwise=False, outline=Outline(width=1.2, dash=(3, 3)))
    sluice.element.place(steam_arc, at="e", anchor="center", dm_only=True)
    sluice.element.place(MarkerTag("T"), at="sw", anchor="sw", dx=6.0, dy=-10.0)
    for py, metal in ((24.0, "Pb"), (46.0, "Sn"), (146.0, "Cu"), (168.0, "Bz")):
        pipe = sluice.element.place(Pillar(14.0, shape="circle", fill=Fill.shaded(0.14), outline=Outline(width=1.8)), at=(44.0, py), anchor="center")
        sluice.element.place(Label.room(metal, align="end", size=8.0), at=pipe.pt("w", dx=-5.0), anchor="e")
    sluice.element.place(AnnotationBadge(6), at="center", anchor="center", dx=-4.0)

    # Area 7: Lead-Lined Dry Vault
    vault = canvas.place(RectRoom(68.0, 96.0, wall=Outline(width=4.0)), at=sluice.pt("e"), anchor="w")
    canvas.place(Door(32.0, orientation="v", kind="standard", outline=Outline(width=2.0)), at=sluice.pt("e"), anchor="center")
    plinth = vault.element.place(Table(26.0, 36.0), at="center", anchor="center", dx=7.0)
    plinth.element.place(RectShape(16.0, 22.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.4)), at="center", anchor="center")
    vault.element.place(MarkerTag("S"), at="nw", anchor="nw", dx=10.0, dy=6.0)
    vault.element.place(AnnotationBadge(7), at="se", anchor="center", dx=-18.0, dy=-16.0)

    # Compass & Scale plaque
    canvas.place(CompassScaleBox(framed=True), at="sw", anchor="sw", dx=20.0, dy=-16.0)
    page.add_printable_region("The Cistern of the Forbidden String", canvas)

    sidebar = EncounterKeyPanel(
        entries=[
            KeyEntry("1. Hypocaust Stair & Drain", "Slick steps from bathhouse boilers; snapped-harp chalk sign on arch."),
            KeyEntry("2. Whispering Arch Alcove", "Nikias of the Catacombs parleys; lookout holds north portcullis drain."),
            KeyEntry("3. Submerged Stone Causeway", "10-ft walkway above 2-ft dark water; six square pillars support brick vault."),
            KeyEntry("4. Cracked Boundary-Stone [T]", "Leaking Void-Knot fills 10-ft gap (1d8 necrotic); bleeding stops Fortitude."),
            KeyEntry("5. Rotten Sump Pit (Combat)", "1 Runoff Corpse & 1 Cadaver rise; 2 Stirges drop from overhead flues."),
            KeyEntry("6. Four-Pipe Sluice Lock [T]", "Order: Lead (Pb) → Copper (Cu) → Tin (Sn) → Bronze (Bz). Wrong: steam."),
            KeyEntry("7. Lead-Lined Dry Vault [S]", "Oak reliquary with bronze funerary pinax, Storm Knot, scrolls & 40 gp."),
        ],
        symbols=[
            SymbolEntry(RectShape(15.0, 15.0, fill=WaveFill(), outline=Outline(width=1.2)), "Knee-deep cistern water (difficult)"),
            SymbolEntry(RectShape(15.0, 15.0, fill=StippleFill(), outline=Outline(width=1.2, dash=(3, 2))), "Leaking Void-Knot runoff zone [T]"),
            SymbolEntry(Pillar(15.0, shape="square", outline=Outline(width=1.8)), "Square limestone vault pillar"),
            SymbolEntry(MarkerTag("S", size=15.0), "Proscribed reliquary cache"),
        ],
        height=page.body_height,
    )

    page.set_main_and_sidebar(canvas, sidebar)
    return page


def build_divided_glass_map() -> Page:
    """DM Map 3: Western Roof-Walk & The Owl-Loft (rooftop, bridge & octagonal cupola)."""
    page = Page("DM MAP 3: WESTERN ROOF-WALK & THE OWL-LOFT", subtitle="DM ONLY • ACT 1")
    map_width = page.body_width - SIDEBAR_WIDTH - PANEL_GAP

    canvas = MapPanel(
        map_width,
        page.body_height,
        fill=Fill.shaded(0.03),
        grid=SquareGrid(),
        outline=Outline(width=2.0),
    )

    # Western Perimeter Curtain Wall Spine separating Orchard (outside) vs Lyceum (inside)
    curtain_wall = canvas.place(
        RectShape(24.0, 532.0, fill=Fill.shaded(0.17), outline=Outline(width=2.5)),
        at=(168.0, 8.0),
        anchor="nw",
    )
    canvas.place(
        Label.region("Western Orchard", "(Outside Walls • 30 ft Below)"),
        at=(84.0, 32.0),
        anchor="n",
    )

    # Area 1: Colonnade of the Seven Sundials (SE, Ground) — aligned to 24px tactical grid
    colonnade = canvas.place(RectRoom(312.0, 168.0, wall=Outline(width=2.5)), at=(288.0, 360.0), anchor="nw")
    for cx in (24.0, 80.0, 136.0, 192.0):
        colonnade.element.place(Pillar(14.0, shape="circle"), at=(cx, 18.0), anchor="center")

    dial_1 = colonnade.element.place(Sundial(10.0), at=(52.0, 76.0), anchor="center")
    dial_2 = colonnade.element.place(Sundial(10.0), at=(52.0, 118.0), anchor="center")
    colonnade.element.place(Label("SUNDIALS", font=FontStyle(size=8.0)), at=dial_2.pt("s", dy=10.0), anchor="n")

    wine_table = colonnade.element.place(Table(76.0, 28.0), at=(128.0, 62.0), anchor="nw")
    wine_table.element.place(CircleShape(5.0, outline=Outline(width=1.4)), at="w", anchor="center", dx=16.0)
    wine_table.element.place(CircleShape(5.0, outline=Outline(width=1.4)), at="e", anchor="center", dx=-18.0)
    colonnade.element.place(Label.room("WINE TABLE"), at=wine_table.pt("s", dy=11.0), anchor="n")
    colonnade.element.place(AnnotationBadge(1), at=wine_table.pt("n", dy=-22.0), anchor="center")

    cypress = colonnade.element.place(TreeCanopy(14.0), at=(268.0, 102.0), anchor="center")
    colonnade.element.place(Label("CYPRESS", font=FontStyle(size=8.0)), at=cypress.pt("s", dy=10.0), anchor="n")
    colonnade.element.place(
        Label("COLONNADE OF THE SEVEN SUNDIALS (GROUND)", font=FontStyle(size=9.0, weight="bold", letter_spacing=0.5)),
        at="s",
        anchor="s",
        dy=-10.0,
    )

    # Area 2: Observatory Parapet Walk (NE, Upper) — 24px grid aligned
    parapet = canvas.place(RectRoom(144.0, 168.0, wall=Outline(width=3.0)), at=(456.0, 120.0), anchor="nw")
    for mx in (8.0, 46.0, 84.0, 120.0):
        canvas.place(RectShape(20.0, 8.0, fill=Fill.solid("#000000"), outline=Outline.none()), at=parapet.pt("nw", dx=mx, dy=-6.0), anchor="nw")
    parapet.element.place(Label.room("LEAKING MERLON"), at="n", anchor="n", dy=22.0, dm_only=True)
    parapet.element.place(Label.room("OBSERVATORY WALK"), at="s", anchor="s", dy=-12.0)
    parapet.element.place(AnnotationBadge(2), at="center", anchor="center", dy=-14.0)

    # Locked Roof-Latch Stair spanning exactly between Area 1 (y=360) and Area 2 (y=288)
    roof_stair = canvas.place(
        StraightStair(48.0, 72.0, direction="n", gate_bar=True, outline=Outline(width=2.2)),
        at=parapet.pt("se", dx=-12.0),
        anchor="ne",
    )
    canvas.place(Label.room("LOCKED GATE", size=8.0), at=roof_stair.pt("s", dy=14.0), anchor="n")
    canvas.place(Label.note("Ivy Climb (DC 11)"), at=roof_stair.pt("sw", dx=-44.0, dy=-8.0), anchor="center", dm_only=True)

    # Area 3: The Hush-Gallery Bridge (30 ft = 6 squares = 144 px)
    bridge = canvas.place(RectRoom(144.0, 48.0, wall=Outline(width=3.0)), at=parapet.pt("w", dy=0.0), anchor="e")
    canvas.place(Door(40.0, orientation="v", kind="open", wall_mask_width=4.0), at=parapet.pt("w"), anchor="center")
    for bx in range(18, 132, 22):
        bridge.element.place(CircleShape(3.0, fill=Fill.solid("#000000"), outline=Outline.none()), at=(float(bx), 7.0), anchor="center")
        bridge.element.place(CircleShape(3.0, fill=Fill.solid("#000000"), outline=Outline.none()), at=(float(bx), 41.0), anchor="center")
    canvas.place(MarkerTag("T"), at=bridge.pt("n", dy=-14.0), anchor="center")
    canvas.place(Label.room("HUSH-GALLERY (30 FT)"), at=bridge.pt("s", dy=13.0), anchor="n")
    bridge.element.place(AnnotationBadge(3), at="center", anchor="center")

    # Area 4: Octagonal Owl-Loft Cupola (6x6 squares = 144x144, crowning the Curtain Wall)
    cupola = canvas.place(PolygonRoom.octagon(144.0, chamfer=42.0, wall=Outline(width=4.0)), at=bridge.pt("w"), anchor="e")
    canvas.place(Door(38.0, orientation="v", kind="open"), at=bridge.pt("w"), anchor="center")
    canvas.place(Door(32.0, orientation="h", kind="standard"), at=cupola.pt("s"), anchor="center")
    casement_w = canvas.place(Door(32.0, thickness=6.0, orientation="v", kind="casement"), at=cupola.pt("w"), anchor="center")

    # Central Limestone Pedestal & Divided-Glass Astrolabe [S]
    pedestal = cupola.element.place(Table(36.0, 36.0, fill=Fill.shaded(0.14), outline=Outline(width=2.0)), at="center", anchor="center")
    pedestal.element.place(CircleShape(11.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.8)), at="center", anchor="center")
    pedestal.element.place(LineShape((0, 0), (16, 16), outline=Outline(width=1.5)), at="center", anchor="center")
    cupola.element.place(MarkerTag("S"), at=pedestal.pt("ne", dx=12.0, dy=-2.0), anchor="center")
    cupola.element.place(AnnotationBadge(4), at=(42.0, 30.0), anchor="center")

    # Three Mirror Sightlines radiating from the Astrolabe (DM puzzle solution)
    sight_outline = Outline(width=1.3, dash=(4, 3))
    astro_center = cupola.pt("center")
    for start_off, end_off, text, align, lbl_off in (
        ((8.0, -8.0), (62.0, -102.0), "NE: HARBOR (Bronze)", "start", (6.0, -6.0)),
        ((-10.0, -8.0), (-92.0, -98.0), "NW: HIGH FOLD (Silver)", "end", (-4.0, -6.0)),
        ((10.0, 12.0), (38.0, 108.0), "S: BLACK FEN (Inked)", "start", (4.0, 12.0)),
    ):
        p_start = astro_center.offset(*start_off)
        p_end = astro_center.offset(*end_off)
        ray = LineShape(p_start, p_end, outline=sight_outline, arrow_end=True)
        canvas.place(ray, at=ray.origin, anchor="nw", dm_only=True)
        lbl_anchor = "w" if align == "start" else ("e" if align == "end" else "center")
        canvas.place(Label.room(text, align=align, size=8.0), at=p_end.offset(*lbl_off), anchor=lbl_anchor, dm_only=True)

    # Area 5: Hay-Pulley Beam & Orchard Drop Zone (30 ft below in Western Orchard)
    pulley_beam = LineShape((48.0, 0.0), (0.0, 0.0), outline=Outline(width=3.5))
    beam_placed = canvas.place(pulley_beam, at=casement_w.pt("w"), anchor="e")
    canvas.place(CircleShape(5.0, outline=Outline(width=1.8)), at=beam_placed.pt("w"), anchor="center")
    drop_zone = canvas.place(
        RectShape(52.0, 48.0, fill=Fill.solid("#ffffff"), outline=Outline(width=1.8, dash=(4, 2))),
        at=beam_placed.pt("w", dx=-44.0),
        anchor="center",
        dm_only=True,
    )
    canvas.place(AnnotationBadge(5), at=drop_zone.pt("center"), anchor="center")
    canvas.place(Label.room("DROP ZONE", "(Orestes Below)"), at=drop_zone.pt("s", dy=11.0), anchor="n", dm_only=True)

    # Area 6: Exterior Postern Stair hugging the West Curtain Wall
    postern_landing = canvas.place(
        RectShape(96.0, 32.0, fill=Fill.solid("#ffffff"), outline=Outline(width=2.5)),
        at=cupola.pt("s", dx=-24.0),
        anchor="n",
    )
    postern_stair = canvas.place(
        StraightStair(32.0, 144.0, direction="n", step_pitch=16.0, outline=Outline(width=2.5)),
        at=(curtain_wall.bbox.x, postern_landing.bbox.y + postern_landing.bbox.height),
        anchor="ne",
    )
    canvas.place(AnnotationBadge(6), at=postern_landing.pt("w", dx=16.0), anchor="center")
    canvas.place(Label.room("POSTERN STAIR", align="end"), at=postern_stair.pt("w", dx=-8.0, dy=-4.0), anchor="e")
    canvas.place(Label("(Ares Approach)", font=FontStyle(size=8.0), align="end"), at=postern_stair.pt("w", dx=-8.0, dy=8.0), anchor="e", dm_only=True)

    # Compass & Scale plaque
    canvas.place(CompassScaleBox(framed=True), at="sw", anchor="sw", dx=14.0, dy=-16.0)
    page.add_printable_region("Western Roof-Walk & The Owl-Loft", canvas)

    sidebar = EncounterKeyPanel(
        entries=[
            KeyEntry("1. Colonnade of Seven Sundials", "Clerk Euphranor at wine-table holds brass roof-key & student wax tablet."),
            KeyEntry("2. Observatory Parapet Walk", "Durnas Ironcord inspects leaking north merlon; warns of 4th-beat step."),
            KeyEntry("3. The Hush-Gallery Bridge [T]", "Wind-harps & inked glass beads; step on 4th beat or take 1d6 psychic."),
            KeyEntry("4. Octagonal Owl-Loft [S]", "Align Bronze (NE), Inked (S), and Silver (NW) mirrors to open plinth."),
            KeyEntry("5. Hay-Pulley & Orchard Drop", "30-ft drop over western wall to cache Exile Chest with Orestes below."),
            KeyEntry("6. Exterior Postern Stair", "Ares Shrine-Agent (Chime javelin, 4-rd alarm) & 2 Red-Cloak Press-Men climb."),
        ],
        symbols=[
            SymbolEntry(RectShape(15.0, 15.0, fill=Fill.shaded(0.17), outline=Outline(width=1.8)), "Lyceum western perimeter wall"),
            SymbolEntry(LineShape((0, 0), (16, 0), outline=Outline(width=1.4, dash=(4, 2)), arrow_end=True), "Astrolabe mirror sightline"),
            SymbolEntry(MarkerTag("T", size=15.0), "Psychic chime-ward hazard"),
            SymbolEntry(MarkerTag("S", size=15.0), "Hidden plinth drawer & Exile Chest"),
        ],
        height=page.body_height,
    )

    page.set_main_and_sidebar(canvas, sidebar)
    return page


MAP_REGISTRY: dict[str, tuple[Path, Callable[[], Page]]] = {
    "sealed-study": (CAMPAIGN_DIR / "act1-map-sealed-study.svg", build_sealed_study_map),
    "forbidden-string": (CAMPAIGN_DIR / "act1-map-forbidden-string.svg", build_forbidden_string_map),
    "divided-glass": (CAMPAIGN_DIR / "act1-map-divided-glass.svg", build_divided_glass_map),
}


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for listing or generating campaign SVG maps and scaled miniature PDFs."""
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--list", action="store_true", help="List available map names and default paths.")
    group.add_argument("--map", action="append", choices=sorted(MAP_REGISTRY), help="Generate one or more named maps.")
    group.add_argument("--all", action="store_true", help="Generate all registered campaign maps (default when no flags given).")
    parser.add_argument(
        "--miniatures",
        action="store_true",
        help="Generate player-facing multi-page US Letter PDF(s) at physical miniature scale (default 24 mm / 5-ft square).",
    )
    parser.add_argument(
        "--scale-mm",
        type=float,
        default=None,
        metavar="MM",
        help="Physical size in mm of one 5-ft grid square (implies --miniatures; default: 24).",
    )
    parser.add_argument(
        "--margin-mm",
        type=float,
        default=DEFAULT_PRINT_MARGIN_MM,
        metavar="MM",
        help=f"Safe unprinted margin on each US Letter edge in mm (default: {DEFAULT_PRINT_MARGIN_MM}, i.e. 1/4 in).",
    )
    parser.add_argument(
        "--bleed-mm",
        type=float,
        default=DEFAULT_PRINT_BLEED_MM,
        metavar="MM",
        help=f"Map overlap bleed past join marks in mm (default: {DEFAULT_PRINT_BLEED_MM}).",
    )
    parser.add_argument(
        "--orientation",
        choices=("auto", "portrait", "landscape"),
        default="auto",
        help="US Letter orientation for miniature tiles (default: auto minimizes sheet count).",
    )
    parser.add_argument("--browser", help="Path to a Chromium or Chrome executable for PDF output.")
    parser.add_argument("--output", "-o", type=Path, help="Custom output file (with single --map) or output directory.")
    args = parser.parse_args(argv)

    if args.list:
        for name, (default_path, _) in MAP_REGISTRY.items():
            print(f"{name}\t{default_path.relative_to(ROOT)}")
        return 0

    miniature_mode = args.miniatures or (args.scale_mm is not None)
    scale_mm = args.scale_mm if args.scale_mm is not None else DEFAULT_MINIATURE_SCALE_MM
    expected_ext = ".pdf" if miniature_mode else ".svg"

    selected = args.map if args.map else list(MAP_REGISTRY)
    if args.output and len(selected) > 1 and args.output.suffix.lower() in (".svg", ".pdf"):
        parser.error("--output must be a directory when generating multiple maps.")

    try:
        for name in selected:
            default_path, builder = MAP_REGISTRY[name]
            page = builder()
            if miniature_mode:
                scale_tag = f"{_fmt(scale_mm)}mm"
                pdf_name = f"{default_path.stem}-{scale_tag}.pdf"
                if args.output is None:
                    target = HANDOUTS_DIR / pdf_name
                elif args.output.suffix.lower() == ".pdf" and len(selected) == 1:
                    target = args.output
                else:
                    target = args.output / pdf_name
                layout = MiniaturePrintLayout(
                    page,
                    scale_mm=scale_mm,
                    margin_mm=args.margin_mm,
                    bleed_mm=args.bleed_mm,
                    orientation=args.orientation,
                )
                sheets = layout.render_pdf(target, browser_path=args.browser)
                print(f"Wrote {name} ({sheets} Letter sheets @ {_fmt(scale_mm)} mm/sq, {layout.orientation}) -> {target}")
            else:
                if args.output is None:
                    target = default_path
                elif args.output.suffix.lower() == expected_ext and len(selected) == 1:
                    target = args.output
                else:
                    target = args.output / default_path.name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(page.to_svg_string(), encoding="utf-8")
                print(f"Wrote {name} -> {target}")
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
