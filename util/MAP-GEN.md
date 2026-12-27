# Map generator tutorial

This tutorial builds a small encounter map using the map description language.
The language describes **what** to draw; `map_gen.py` handles layout, SVG
rendering, and printable miniature tiles. No Python editing is needed.

Run the commands below from the repository root. They use the project's
`base` conda environment; a Python environment with the project's
[requirements](../requirements.txt) also works. PDF generation additionally
needs Google Chrome or Playwright's Chromium.

## 1. Start with a sheet

Create `my-study.map` with these two lines:

```lisp
(define page (Page "THE SMALL STUDY"))
page
```

Generate and open the SVG:

```sh
conda run -n base python util/map_gen.py --file my-study.map
```

The output is `my-study-map.svg`, beside the source. It has a title banner
and an otherwise blank sheet. `Page` defaults to 960 by 640 SVG units; the
banner is DM-only. The final expression must evaluate to a `Page`. Here,
`define` saves the page under the name `page`, and the last line returns it.

Forms are written as `(operation argument ...)`. Strings use double quotes
and JSON escapes, such as `\"` and `\n`. `;` starts a comment, which runs
to the end of the line. Whitespace and line breaks separate tokens but do
not otherwise affect layout. For example:

```lisp
; A keyword follows positional arguments.
(Page "THE SMALL STUDY" :subtitle "DM ONLY" :width 960 :height 640)
```

Square brackets are synonyms for parentheses, including in macro parameter
lists. You can mix the styles when nesting, but each opening delimiter must
have its matching closer: `( ... )` or `[ ... ]`.

```lisp
[define page (Page "THE SMALL STUDY")]
page
```

Brackets do not make literal lists: `[list 30 40]` is equivalent to
`(list 30 40)`, whereas `[30 40]` is not a valid operation call. Brackets
inside strings and comments remain ordinary text.

Keywords begin with `:` and use hyphens, as in `:dm-only`; positional
arguments must come before keywords. Bare names refer to values, so write
`"center"` for text or an anchor, not `center`. The special values are
`true`, `false`, and `none`.

## 2. Add a room

Before adding the room, introduce a **printable region**: a named container
that the generator can export as a player battlemap, independently of the
overview page. A normal `place` call puts the room on the SVG page but does
not by itself register it for miniature printing.

Replace the sheet with this complete description:

```lisp
(define page (Page "THE SMALL STUDY"))
(define room (RectRoom 240 192))
(place page room :at (list 120 160) :anchor "nw")
(place room (label-room "HALL") :at "center" :anchor "center")
(printable-region page "Hall" room)
page
```

Render it again using the same command. A `RectRoom` is both a drawing and a
container: it draws a white floor, walls, and a square grid, and can contain
other elements. `(list 120 160)` is the room's position on the page;
`"nw"` attaches its upper-left corner to that position.

Coordinates are in SVG units, with the origin at the upper left: **x grows
right and y grows down**. By default, `CELL_PX` is 24 units and one square
represents 5 feet, so this room is 50 by 40 feet. Dimensions are specified
in units, not feet. For miniature PDFs the physical size of one 24-unit
square is controlled separately by `--scale-mm`.

The label's position is local to `room`, not to `page`. A label has a
zero-sized layout box; its text is drawn around its placement point, so
leave room for the visible text. The printable region tells the PDF
generator to tile this room independently of the page.

## 3. Place elements relative to each other

The general placement form is:

```lisp
(place parent child :at target :anchor "nw" :dx 0 :dy 0 :dm-only false)
```

`parent` must be a container. `target` may be a two-number `(list x y)`, a
`Point`, or a named point on the parent. `:anchor` identifies the point on
the child to align with the target. Offsets are applied afterward. The
default `:at` and `:anchor` are both `"nw"`.

Anchors are `"nw"`, `"n"`, `"ne"`, `"w"`, `"c"` or `"center"`, `"e"`,
`"sw"`, `"s"`, and `"se"`. They refer to the **bounding box**, even for a
circular room. `(list 0.25 0.5)` is also an anchor: fractions of the
bounding-box width and height.

`place` returns a *placement*, which remembers both the element and its
solved position in the parent. A common pattern is:

```lisp
; Fragment: canvas is a container.
(define hall (place canvas (RectRoom 240 192) :at (list 48 150)))
(define desk
  (place (element hall) (Table 60 28 :chairs (list "s"))
         :at (list 120 120) :anchor "center"))
(place (element hall) (label-room "DESK")
       :at (pt desk "s" :dy 12) :anchor "n")
```

`(element hall)` retrieves the room from its placement so children can be
placed *inside* it. `(pt desk "s" :dy 12)` returns a point in the desk's
parent coordinate system. `pt` is useful only where that coordinate system
matches the parent receiving the new element; it is not a global-position
conversion.

Place a door **after** the room walls so that its drawing covers the wall.
For example, with a room placed directly on `canvas`:

```lisp
(place canvas (Door 32 :orientation "v" :kind "standard")
       :at (pt hall "e") :anchor "center")
```

Elements are rendered in placement order, later elements on top. Containers
draw their own background first, then their children. Children are not
generally clipped to a room's outline: keep furniture and labels within the
desired boundary yourself.

## 4. Style the floor and walls

Any expression can be named and reused:

```lisp
(define heavy-wall (Outline :width 4 :color "#202020"))
(define water (WaveFill :density 0.5 :color "#b5b5b5"))
(define flooded-room
  (RectRoom 240 192 :fill water :grid (SquareGrid) :wall heavy-wall))
```

`fill-solid` produces a color, `fill-shaded` blends an ink into a base
color, and `fill-none` is transparent. `HatchFill`, `StippleFill`, and
`WaveFill` make patterns; their `:density` controls spacing. A
`SquareGrid` may be used as a room's `:grid` or a shape's `:overlay-fill`.
Set `:grid none` to omit a room grid. `Outline` accepts `:color`, `:width`,
and `:dash (list on off ...)`; `(outline-none)` removes the stroke.

`SquareGrid` defaults to `CELL_PX`. Changing its `:cell-size` changes the
drawn grid, **not** the miniature exporter's definition of a scale square,
which remains 24 units. Keep the default grid for correctly scaled
standard 5-foot squares.

`CircularRoom` takes a radius. A placed circular room supplies points on its
wall through `wall-pt`, using degrees: 0 is east, 90 south, 180 west, and
-90 north. A radial offset can be the optional third positional argument:

```lisp
; Fragment: canvas is a container.
(define tower (place canvas (CircularRoom 72) :at (list 360 246) :anchor "center"))
(place canvas (Door 32 :orientation "v" :kind "casement")
       :at (wall-pt tower 0) :anchor "center")
```

`wall-pt` also works on other placements using half their smaller bounding
dimension as the radius. Door orientations are `"h"` and `"v"`. Supported
door kinds are `"standard"`, `"swing"`, `"open"`, `"dashed_arch"`,
`"portcullis"`, `"casement"`, and `"warded"`. The swing arc and ward
outline are drawn only for horizontal doors. Wall masking uses white, so
check doors against nonwhite backgrounds.

For other layouts, combine rooms and shapes. These are independent
fragments to try on a `canvas`:

```lisp
; An octagonal room and a water-filled polygon.
(place canvas (octagon 96 :chamfer 28) :at (list 24 24))
(place canvas
       (PolygonShape (list (list 0 0) (list 80 0) (list 60 48))
                     :fill (WaveFill) :outline (Outline :width 2))
       :at (list 150 24))

; A dashed line from the center toward the top of a clock face.
(define hub (Point 120 120))
(define guide
  (LineShape hub (polar hub 48 -90)
             :outline (Outline :dash (list 4 3)) :arrow-end true))
(place canvas guide :at (origin guide) :anchor "nw")

; A row of two rooms is itself a container.
(define row (HStack (list (RectRoom 96 72) (CircularRoom 36)) :gap 12))
(place canvas row :at (list 24 200))
```

`PolygonShape` and the polygonal room take a list of points; the former is
a low-level shape, while the latter is a container with room walls and a
grid. `polar` measures degrees in the same directions as `wall-pt`.
`HStack` and `VStack` position elements automatically, which is useful
for cutaways or several panels.

## 5. Repeat details with macros

Instead of placing several similar columns individually, define a macro:

```lisp
(macro pillar-row (target y)
  (each x (list 24 72 120 168)
    (place target (Pillar 14 :shape "circle")
           :at (list x y) :anchor "center")))
```

Call `(pillar-row (element hall) 30)` after defining a placed `hall`.
Macros are parameterized sequences of expressions, not arbitrary Python.
Arguments are evaluated once, bindings and definitions inside a call are
local, and the final body expression is the result. A macro captures the
names available **when it is defined**; define helpers before macros that
use them, or pass values as parameters. Captured container objects are
still the same objects, so placing into one changes that container.

`each` executes its body once per list or range value. The loop's bindings
and definitions are local to each iteration. For several values per item,
in a scope where `target` is already defined:

```lisp
(each (x label) (list (list 24 "A") (list 72 "B"))
  (place target (label-room label) :at (list x 30) :anchor "center"))
```

`(range 0 100 24)` generates 0, 24, 48, 72, and 96; the end is excluded.
Use `(item values 0)` to retrieve the first item from a list. Arithmetic
operators `+`, `-`, `*`, and `/` each take exactly two numeric operands.
`(= a b)` compares two values, and `(if condition then else)` evaluates
only the selected branch. `(float value)` converts a value to a number.
The built-in constants are `CELL_PX`, `PAGE_MARGIN_X`, `PANEL_GAP`, and
`SIDEBAR_WIDTH`.

### Spread a list into arguments with `apply`

`(apply operation leading-arguments ... final-list)` calls a named
constructor, macro, or other callable DSL operation. It passes any leading
arguments first, followed by the individual values in the final list. This
lets a macro return dimensions expressed in feet:

```lisp
; Fragment: canvas is a container.
; ft2 converts a rectangular space in feet width (x), and height (y) to SVG
(macro ft2 (x y)
  (list (* x (/ CELL_PX 5)) (* y (/ CELL_PX 5))))
(place canvas (apply RectRoom (ft2 30 40))
       :at (ft2 10 15))
```

The room is 30 by 40 feet, positioned at `(10, 15)` feet. At the default
scale, one foot is 4.8 SVG units. `apply` evaluates its arguments once;
the returned values are not interpreted as code. An empty final list is
valid for operations that accept no arguments.

Leading arguments are useful for methods:
`(apply offset (Point 0 0) (ft2 10 15))` produces the same position as
`(Point 48 72)`. The target must be a bare operation name, not a string or
arbitrary Python callable. `apply` spreads positional values only; keep
keywords on ordinary calls, or use a macro that supplies the desired
keywords. Special forms such as `define`, `macro`, `each`, and `if` cannot
be applied.

## 6. Add an encounter key

An `EncounterKeyPanel` is the DM-only sidebar that explains numbered map
locations and lists map symbols. It needs two lists: `:entries` for the
encounter descriptions and `:symbols` for the legend. First, try this
complete, smaller map:

```lisp
(define page (Page "HALL WITH A KEY"))
(define map-width (- (- (body-width page) SIDEBAR_WIDTH) PANEL_GAP))
(define canvas (MapPanel map-width (body-height page) :grid (SquareGrid)))
(define hall
  (place canvas (RectRoom 240 192) :at (list 48 150)))
(place (element hall) (AnnotationBadge 1)
       :at (list 40 95) :anchor "center")
(place (element hall) (MarkerTag "S")
       :at (list 200 95) :anchor "center")
(place (element hall) (Pillar 13)
       :at (list 120 40) :anchor "center")

(define sidebar
  (EncounterKeyPanel
    :entries (list
      (KeyEntry "1. Hall" "A hidden cache lies behind the eastern wall."))
    :symbols (list
      (SymbolEntry (MarkerTag "S" :size 15) "Hidden cache")
      (SymbolEntry (Pillar 13) "Stone column"))
    :height (body-height page)))
(main-and-sidebar page canvas sidebar)
page
```

Save this as `my-study.map` and generate the SVG as before. The room is on
the left, and the encounter key is on the right. The sidebar has two
sections:

- **Encounter key:** each `(KeyEntry heading body)` supplies two literal
  strings. The heading is bold; the body is indented beneath it and wraps
  to the available width. Use `\n` inside a body string for an explicit
  line break. Headings are not automatically wrapped, so keep them short.
  Entries appear in list order.
- **Map symbols:** each `(SymbolEntry swatch description)` draws the
  supplied element as a swatch, followed by its description. The example
  explicitly lists an `S` tag and a pillar. Rows appear in list order; the
  legend does not discover symbols from the map automatically.

Numbers, names, and symbol descriptions are yours to maintain: `KeyEntry`
does not add numbers or link a heading to an `AnnotationBadge`. In the
example, the `1` badge matches the `"1. Hall"` heading because both were
specified that way. Likewise, placing the `S` tag in the room does not
automatically create its `SymbolEntry`. Choose matching swatches and sizes
for the legend.

`EncounterKeyPanel` defaults to the title `"ENCOUNTER KEY"`, width
`SIDEBAR_WIDTH` (262 units), and height 548 units. Set `:title`, `:width`,
or `:height` to change them; `:height (body-height page)` fits the default
page body. If the key and legend cannot fit vertically, generation fails
with a text-overflow error. Shorten descriptions or enlarge the panel and
page. Text is plain text, not Markdown.

`main-and-sidebar` places the `canvas` container and `sidebar` next to each
other in the page body, using `PANEL_GAP` (14 units) by default. It does not
resize them; the example calculates the canvas width from the available
page width, sidebar width, and gap. You may set a different `:gap`, but
also adjust the width calculation. The sidebar, badges, and `S` tag are
DM-only by default.

## 7. Choose printable regions

The preceding example has no explicit `printable-region` call. As a
convenience, **when the page has no regions yet**, `main-and-sidebar`
registers the entire main container (`canvas`) as one printable region.
It uses the page title as the region title and the container's full
bounding box as the crop. The sidebar is not part of that region.

An explicit region gives you a different title, container, or crop. In the
preceding example, replace the `main-and-sidebar` line with these two lines:

```lisp
; Fragment: page, canvas, and sidebar are defined above.
(printable-region page "Hall" canvas (BBox 24 120 300 264))
(main-and-sidebar page canvas sidebar)
```

`BBox` is `(BBox x y width height)` in **canvas-local coordinates**. This
crop starts at `(24, 120)` and ends at `(324, 384)`, leaving a margin around
the room. Without the `BBox`, the region uses the whole container. The
title labels the assembled PDF tiles; it does not rename the overview page.

Register explicit regions **before** `main-and-sidebar`: if at least one
already exists, it adds no automatic main-container region. A later
`printable-region` call adds another region; it does not replace one that
was automatically registered. Directly placing elements on `page` does not
register a region at all, as seen in section 2.

For separate floors, register each floor container explicitly:

```lisp
; Fragment: page, ground, upper, overview, and sidebar are defined elsewhere.
(printable-region page "Ground floor" ground)
(printable-region page "Upper floor" upper (BBox 0 26 432 456))
(main-and-sidebar page overview sidebar)
```

The SVG overview displays `overview` and `sidebar`; the PDF tiles `ground`
and `upper` separately. `main-and-sidebar` does not merge the registered
regions or automatically add `overview` when either explicit region
exists. Each region is rendered from its own container, regardless of
where that container was placed in the overview.

## 8. Make a complete encounter map

Replace `my-study.map` with this complete example. It joins a rectangular
hall to a circular study, adds furniture, a door, a stair, repeatable
columns, and an encounter key. It uses a `MapPanel` for the map and an
`EncounterKeyPanel` for the sidebar.

Map dimensions and positions below are expressed in feet: `ft` converts
one length, and `ft2` converts a pair for coordinates or for use by `apply`. The hall
is 50 by 40 feet; the study has a 15-foot radius. Page layout, stroke
widths, and legend symbols remain in SVG units because they describe
presentation rather than distances in the encounter.

```lisp
(define page (Page "THE SMALL STUDY" :subtitle "DM ONLY"))
(define map-width (- (- (body-width page) SIDEBAR_WIDTH) PANEL_GAP))
(define canvas
  (MapPanel map-width (body-height page)
            :fill (fill-shaded 0.03)
            :grid (SquareGrid)
            :outline (Outline :width 2)))

(macro ft (value) (* value (/ CELL_PX 5)))
; ft2 converts a rectangular space in feet width (x), and height (y) to SVG
(macro ft2 (x y) (list (ft x) (ft y)))

(macro pillar-row (target y)
  (each x (list 5 15 25 35)
    (place target (Pillar (ft 3)) :at (ft2 x y) :anchor "center")))

; Lay down rooms before doors and other overlapping details.
(define hall
  (place canvas (apply RectRoom (ft2 50 40))
         :at (ft2 10 30) :anchor "nw"))
(define study
  (place canvas (CircularRoom (ft 15) :wall (Outline :width 4))
         :at (ft2 75 50) :anchor "center"))
(place canvas (Door (ft 5) :orientation "v" :kind "standard")
       :at (pt hall "e") :anchor "center")
(place canvas (Door (ft 5) :orientation "h" :kind "swing" :swing "sw")
       :at (pt hall "s") :anchor "center")

(pillar-row (element hall) 6)
(define table
  (place (element hall) (Table (ft 12) (ft 6) :chairs (list "s"))
         :at (ft2 25 25) :anchor "center"))
(place (element hall) (label-room "TABLE")
       :at (pt table "s" :dy (ft 5)) :anchor "n")
(place (element hall) (AnnotationBadge 1)
       :at (ft2 8 20) :anchor "center")

(place (element study) (SpiralStair (ft 5) :direction "up")
       :at "center" :anchor "center")
(place (element study) (label-room "STAIR UP")
       :at (ft2 15 23) :anchor "center")
(place (element study) (AnnotationBadge 2)
       :at (ft2 7 15) :anchor "center")
(place (element study) (MarkerTag "S")
       :at (ft2 23 15) :anchor "center")
(place (element study) (label-note "Hidden cache")
       :at (ft2 15 6) :anchor "center" :dm-only true)
(place canvas (CompassScaleBox) :at "sw" :anchor "sw" :dx 16 :dy -16)

; Crop from (5, 25) feet, covering 90 by 55 feet.
(printable-region page "Hall and study" canvas
                  (BBox (ft 5) (ft 25) (ft 90) (ft 55)))
(define sidebar
  (EncounterKeyPanel
    :entries (list
      (KeyEntry "1. Hall" "A quiet table stands between the columns.")
      (KeyEntry "2. Study" "A hidden cache sits beside the spiral stair."))
    :symbols (list
      (SymbolEntry (MarkerTag "S" :size 15) "Hidden cache")
      (SymbolEntry (Pillar 13) "Stone column"))
    :height (body-height page)))
(main-and-sidebar page canvas sidebar)
page
```

Regenerate `my-study-map.svg`. The sidebar is DM-only and lays out its
text automatically; an error is raised if the key and symbols cannot fit
vertically. `main-and-sidebar` positions the map and sidebar in the page
body. If no printable region has already been registered, it automatically
registers the main panel as one. Here the explicit crop keeps the rooms and
door swing while leaving out unused panel space.

`AnnotationBadge`, `MarkerTag`, `EncounterKeyPanel`, and `CompassScaleBox`
are DM-only by default. Ordinary labels, shapes, rooms, and furniture are
not. Mark each secret ordinary placement with `:dm-only true`; hiding a
badge does not hide a nearby label or object. To show a normally DM-only
badge to players, construct it with `:dm-only false`.

## 9. Export player tiles

```sh
conda run -n base python util/map_gen.py --file my-study.map --miniatures
conda run -n base python util/map_gen.py --file my-study.map --scale-mm 25.4 -o handouts/my-study.pdf
```

The first command writes `my-study-map-24mm.pdf` beside the source. The
second uses one inch per 5-foot square and a custom output file. The
generator tiles each printable region onto US Letter sheets and selects
the orientation requiring fewer sheets; use `--orientation portrait` or
`--orientation landscape` to override it. `--margin-mm` and `--bleed-mm`
adjust the safe margin and overlap. Print at **Actual Size / 100%**, not
fit-to-page, then use the join marks to assemble the tiles.

A printable region is rendered from its named container, in that
container's coordinates, with DM-only children omitted. It does **not**
render the page, its title, surrounding layout, or the container's
placement in its parent. Neither a DM-only flag on the registered
container itself nor one on its *placement* protects a separately
registered region: review the generated PDF for spoilers.

To print several floors separately, register a region for each container.
An optional `BBox` crops in the container's local units:

```lisp
; Fragment: level is a container; the crop starts at (0, 26).
(printable-region page "Upper level" level (BBox 0 26 432 456))
```

If omitted, the crop is the container's whole bounding box. Keep the crop
large enough for everything that must print; objects outside it are not
included. A directly placed page without `main-and-sidebar` needs at least
one explicit region to export miniatures.

## Language and element reference

This section lists the exposed operations. Square brackets around argument
names in the reference tables indicate optional arguments; this notation
is separate from the DSL's interchangeable bracket delimiters. Examples
use `(list ...)` or `[list ...]` to construct lists. The descriptions in [map_gen.py](./map_gen.py)
and the existing [maps](../maps/) provide additional styling examples.

### Values, forms, and scope

| Form | Meaning |
| --- | --- |
| `(define name value)` | Bind or rebind a name in the current scope; returns the value. |
| `(list value ...)` | Construct a sequence; use it for coordinates, points, chairs, entries, and patterns. |
| `(item sequence index)` | Retrieve a zero-based list item; negative indices count from the end. |
| `(apply operation arguments ... final-list)` | Call a named operation or macro with leading arguments and a spread final list. |
| `(range stop)`, `(range start stop [step])` | Integer sequence with an exclusive stop, mainly for `each`. |
| `(float value)` | Convert a number or numeric string to a floating-point number. |
| `(+ a b)`, `(- a b)`, `(* a b)`, `(/ a b)` | Binary numeric arithmetic. Negative literals such as `-12` are allowed. |
| `(= a b)` | Equality comparison. |
| `(if condition then else)` | Select one expression using the condition's truth value. |
| `(each name values body ...)` | Repeat with an isolated iteration scope; also accepts `(name ...)` for unpacking. |
| `(macro name (parameters ...) body ...)` | Define a lexically scoped template; call it as `(name arguments ...)`. |

`each` returns the last body's result, or `none` for an empty sequence.
Macro parameters must be distinct and are positional. Names must exist when
used; there is no general Python evaluation, import, assignment to
arbitrary attributes, or user-defined operator dispatch. Constructor
keywords may be used only with operations that accept them. For `if`,
`false`, `none`, zero, an empty string, and an empty list are false; other
ordinary values are true.

### Layout, points, and properties

| Form | Meaning |
| --- | --- |
| `(Point x y)`, `(BBox x y width height)` | A point or rectangular bounding box. |
| `(place container element [:at target] [:anchor anchor] [:dx x] [:dy y] [:dm-only true])` | Place and return a placement. |
| `(element placement)`, `(bbox placement)` | Retrieve its underlying element or bounding box. |
| `(pt placement [anchor] [:dx x] [:dy y])` | Point on a placed element, in its parent's coordinates. |
| `(wall-pt placement angle [radial-offset])` | Point on the placed element's radial perimeter. |
| `(local-pt element [anchor] [:dx x] [:dy y])` | Point within an element's own bounding box. |
| `(content-pt map-panel [anchor] [:dx x] [:dy y])` | Point in a panel's content area, excluding its header. |
| `(bbox-pt box [anchor] [:dx x] [:dy y])` | Point on a bounding box. |
| `(offset point [dx] [dy])` | Translate a point. |
| `(polar point distance angle)` | Move a point by a distance at an angle in degrees. |
| `(x point-or-box)`, `(y point-or-box)`, `(width box)`, `(height box)` | Read supported coordinates and dimensions. |
| `(origin line-shape)` | Read the original minimum point of a `LineShape`; useful when placing the normalized line. |
| `(body-width page)`, `(body-height page)` | Read the page's usable body dimensions. |
| `(printable-region page title container [crop])` | Register a player-printable container and optional `BBox`. |
| `(main-and-sidebar page main sidebar [:gap gap])` | Place a main container and sidebar in the page body. |

`Container [width] [height] [:dm-only true]` provides a blank grouping surface. `HStack` and
`VStack` arrange a `(list element ...)`: both accept `:gap` and `:padding`
(a number or `(list horizontal vertical)`). `HStack` accepts `:align`
`"top"`, `"center"`, or `"bottom"`; `VStack` accepts `"left"`, `"center"`,
or `"right"` and `:min-width`. These stacks contain elements, not the
placements returned by `place`.

### Architectural and drawing elements

Dimensions below are SVG units. Elements that are containers may themselves
receive children using `place`.

| Form | Purpose and useful options |
| --- | --- |
| `(Page title ...)` | Sheet; `:subtitle`, `:width`, `:height`, `:margin-x`, `:margin-y`, `:background`. Container. |
| `(MapPanel width height ...)` | Framed container; `:title`, `:header-height`, `:fill`, `:grid`, `:outline`. |
| `(RectRoom width height ...)`, `(CircularRoom radius ...)` | Gridded room containers; `:fill`, `:grid`, `:wall`. |
| `(PolygonRoom points ...)`, `(octagon width [height] ...)` | Polygonal room containers. Points are `(list (list x y) ...)`; `octagon` also accepts `:chamfer`. Both accept `:fill`, `:grid`, `:wall`. |
| `(Door [span] ...)` | Opening, window, or ward; `:orientation`, `:kind`, `:thickness`, `:swing`, `:wall-mask-width`, `:fill`, `:outline`. |
| `(StraightStair width height ...)` | `:direction` is `"n"`, `"s"`, `"e"`, or `"w"`; also `:step-pitch`, `:gate-bar`, `:fill`, `:outline`. |
| `(SpiralStair [radius] ...)` | `:direction` is `"up"` or `"down"`; also `:spokes`, `:fill`, `:outline`. |
| `(Table width height ...)` | Table/desk container; `:chairs (list "n" "s" "e" "w")`, `:rotation`, `:fill`, `:outline`. |
| `(Pillar [size] ...)` | Column; `:shape "circle"` or `"square"`, `:fill`, `:outline`. |
| `(HoistShaft [size] ...)`, `(Grate [width] [height] ...)` | Shaft or grate. Grate also accepts `:cols`, `:rows`, and `:bar-outline`; both accept `:fill`, `:outline`. |
| `(RectShape width height ...)`, `(CircleShape radius ...)`, `(PolygonShape points ...)` | Shapes; `:fill`, `:overlay-fill`, `:outline`; rectangle also accepts `:rx`. |
| `(LineShape start end ...)` | Line between two points or coordinate lists; `:outline`, `:arrow-start`, `:arrow-end`. |
| `(PolylineShape points ...)` | Open multi-segment path; `:fill`, `:outline`. |
| `(ArcShape radius start-deg end-deg ...)` | Arc; `:clockwise`, `:outline`, `:arrow-end`. |
| `(CalibrationCircle [radius])`, `(Sundial [radius])`, `(TreeCanopy [radius])` | Ready-made map features. |
| `(CompassRose ...)` | North arrow; `:shaft-length`, `:outline`, `:label`. |
| `(ScaleBar ...)` | Scale bar; `:segments`, `:cell-size`, `:feet-per-cell`, `:bar-height`. |
| `(CompassScaleBox ...)` | Compass and scale plaque; `:framed`, `:width`, `:height`, `:cell-size`, `:dm-only`. DM-only by default. |

`PolygonShape`, `PolygonRoom`, `PolylineShape`, and `LineShape` normalize
their geometry to a local bounding box. For a line whose endpoints are
already in its parent's coordinates, place it at `(origin line)` with
`:anchor "nw"`, as in [divided-glass.map](../maps/divided-glass.map).

### Labels, keys, and symbols

| Form | Purpose |
| --- | --- |
| `(Label text ...)` | Text or `(list "line 1" "line 2")`; options include `:font`, `:subtitle-font`, `:align`, `:line-gap`, and `:rotation`. |
| `(label-room "line" ...)`, `(label-note "line" ...)` | Styled labels; `:align` and `:size`. |
| `(label-region title [subtitle] ...)` | Region label; `:align`. |
| `(FontStyle ...)` | `:family`, `:size`, `:weight`, `:style`, `:color`, `:letter-spacing`. |
| `(AnnotationBadge number ...)` | Numbered marker; `:radius`, `:fill`, `:outline`, `:text-color`, `:dm-only`. |
| `(MarkerTag code ...)` | Square tag; `:size`, `:fill`, `:outline`, `:dm-only`. |
| `(KeyEntry heading body)` | Encounter-key heading and description. |
| `(SymbolEntry swatch description)` | Element swatch and legend description. |
| `(EncounterKeyPanel :entries (list ...) :symbols (list ...) ...)` | DM-only key; optional `:width`, `:height`, `:title`. Container. |
| `(TextFlow entries ...)` | Wrapped `KeyEntry` objects or strings; `:width`, `:heading-font`, `:body-font`, `:body-indent`, `:line-height`, `:heading-to-body-gap`, `:entry-gap`. |
| `(SymbolsBlock symbols ...)` | Lower-level legend container; `:width`, `:title`, `:row-height`, `:swatch-slot-width`. |
| `(TitleBar title :width width ...)` | Standalone banner or header; `:subtitle`, `:height`, `:variant "banner"` or `"header"`, `:fill`, `:outline`. |

Label `:align` uses `"start"`, `"middle"`, or `"end"`; this controls text
alignment, not the `place` anchor.

### Fill and outline reference

| Form | Purpose |
| --- | --- |
| `(fill-solid [color] [:opacity value])`, `(fill-shaded [density] [:ink color] [:base color])`, `(fill-none)` | Solid, blended, or transparent fill. Density runs from 0 to 1. |
| `(HatchFill ...)` | Line pattern: `:density`, `:color`, `:background`, `:angle`, `:stroke-width`. |
| `(StippleFill ...)` | Dots: `:density`, `:color`, `:background`, `:dot-radius`. |
| `(WaveFill ...)` | Water: `:density`, `:color`, `:background`, `:stroke-width`. |
| `(SquareGrid ...)` | Grid: `:cell-size`, `:density`, `:color`, `:stroke-width`. |
| `(Outline ...)`, `(outline-none)` | Stroke: `:color`, `:width`, `:dash`. |

## Troubleshooting and next steps

- **Unknown name or operation:** quote literal strings; check spelling and
  definition order. Macros capture names when defined, not when called.
- **Unexpected, unclosed, or mismatched delimiter:** check each form's
  opening and closing parentheses or brackets. Each pair must match.
  Error messages include the file and usually a line.
- **A door is hidden:** place it after the room whose wall it covers.
- **A feature is in the wrong location:** check whether its point is in the
  page, panel, or room coordinate system; do not use a `pt` from one parent
  directly in another.
- **Missing miniature output or content:** register a printable container,
  check its crop, and remember that page-level elements outside that
  container are not printed.
- **Secret content on player sheets:** mark each sensitive element or
  placement DM-only and inspect the exported PDF. Do not rely solely on
  hidden numbered badges.
- **PDF browser unavailable:** install Playwright's Chromium with
  `conda run -n base python -m playwright install chromium`, or supply
  `--browser` with a Chrome/Chromium executable path.

Explore [sealed-study.map](../maps/sealed-study.map) for two floor regions
and a reusable colonnade, [forbidden-string.map](../maps/forbidden-string.map)
for patterns and a flooded vault, and
[divided-glass.map](../maps/divided-glass.map) for polygons and sightlines.
Use `python util/map_gen.py --help` for all command-line options.
