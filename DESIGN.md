<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Design System

OpenH2O is dark mode only, and its data colors use OKLCH ramps. The rules for the words on screen are in
[WRITING.md](WRITING.md).

## What a finished page is

A finished page is balanced, is filled out logically, and looks right at a viewport 1,730 pixels wide to a reader who knows nothing of the plan behind it. This is the acceptance test for every visual change, and it comes before every other rule in this file. Read it before you change anything on screen.

1. The page is the unit of acceptance. A component that sits well on its own can still leave its page wrong. For example, a card that sits well beside a table leaves a quadrant of dead space beside a short one. Judge every page your change touches as a whole page.
2. Judge every page at a viewport 1,730 pixels wide. A standard page at that width stops at `--page-measure`, 1,296 px on screen, and centres with even margins. `make table-check` measures the tables on a sample of pages at 1,024, 1,440 and 1,730 px.
3. First, as the author, take a screenshot of your change and compare it with the page around it. Then, before the change ships, someone other than you looks at every page the change touches. That reviewer did not build the page and knows nothing of the plan behind the change. They answer one question: "Would you put this in front of a client?" An answer of no makes the page a design task. Tests, probes and measurements stay as regression checks, but only a reader's look at the page can tell whether it looks right.

### A screen explains itself

A screen also has to say what its numbers mean. Two readers apply this test. A reader outside water can say what the screen is about and what its biggest number means. A water professional, such as an engineer, a grower or a ditch tender, finds the figure they came for without reading the page. Each kind of surface has one job, listed below.

- A data table lets the reader find one row, read one figure across it and compare it with its neighbours. The header row shows which columns belong together and which column they make. A derived column looks derived. A column from a different framework sits apart from the measured columns.
- A stat row or a budget panel lets the reader read the figure the page leads with and see the two or three figures that make it.
- A page head, with its breadcrumb, title, description and actions, lets the reader confirm which screen this is, what its numbers are and where to act.
- A filter bar lets the reader narrow a list to the rows they came for and see what the list is narrowed to.
- A map lets the reader find a record by where it is and open it.
- The sidebar lets the reader find the section they need and know which page they are on.
- Body prose covers the help pages, the About page and the explainers on data pages. It lets the reader learn in a paragraph what a screen or figure is and how OpenH2O arrived at it.

### Kinds of page

A list page takes one of two layouts. Code comments call them by number, so the numbers stay beside the names: the dense table is Bucket 2 and the finder is Bucket 3. Sample results, the drinking-water schedule, the Monitoring dashboard and Users have layouts of their own.

- Bucket 2 is the dense data table, for many records that are data with little to say about each. Its pages are the use ledger and allocations. The whole screen is one table, with filters across the top and a sticky header, as on every data table. There is no detail pane, but a row may link to a related record: a ledger row to its use area, an allocation to its zone. Totals cover the whole filtered set, every page of it. The use ledger has sortable columns, and its two subtotals sit in the table's footer: credits and water, never netted. Allocations show subtotals per water year inside the table, and a footer per water type when one water year is chosen.
- Finder (Bucket 3): an overview map card (a head line, then a map 380 px high), then a one-row toolbar of search and filters, then the table. A row opens its record's own full detail page, and the map follows the list through `OH2O.followResults`.
  - Eight finders have a map: Use Areas, Wells, Zones, Recharge sites, Surface diversions, Monitoring stations, Facilities and Sampling points.
  - Facilities is the one finder laid out differently. Its filters sit inside the map card, to the left of a map 400 px high. They sit above the map in a window narrower than 1,100 px. When no facility has a location they sit in one row.
  - Four finders have no map: Water Rights, Accounts, Reports and Water years. Water Rights has none because a water right is a legal entitlement with no geometry of its own. Its own page maps its points of diversion.

## Colors

### Surfaces
Authoritative values live
in `static/css/tokens.css`; this list mirrors them:
- Base: #090E14 (page ground)
- Nav: #0B121B (sidebar ground, one step below base)
- Tile: #111A24 (low-lift tiles, nav active)
- Card: #141E2A (panels and cards)
- Inset: #0E1620 (recessed: fields, wells for content)
- Elevated: #1A2633 (raised chips, hover-lit surfaces)
- Hover: #22303F (topmost interactive lift)

### Accent

There are three accents, each with a distinct job; authoritative values live in
`static/css/tokens.css`:

- **Water Teal: the primary accent.** `--color-accent: #46B3C4` (hover
  `#5FC2D2`, muted `rgba(70,179,196,0.10)`, soft `rgba(70,179,196,0.18)`). This
  is OpenH2O's identity: logo,
  page title, links, active states, and the everyday emphasis accent. When in
  doubt, the accent is teal.
- **Gold: primary calls to action and a page's single figure, used sparingly.** `--color-gold: #E0A446`
  (hover `#EAB25E`, muted `rgba(224,164,70,0.10)`). Reserved for primary
  call-to-action buttons and the single figure a page produces. Do **not** use gold as a general-purpose emphasis or callout
  color; that is the mistake that makes a page look off-brand. A raw gold hex in a diff
  is a regression. On the map, wells use their own token, `--color-entity-well`, set to the same value.
- **Pacific Blue: data affordances.** `--color-blue: #1B7FAF` (bright
  `#3DB4E0`). Parcels, map elements, and links that point out to water data.

**Emphasizing prose:** do not reach for a color at all. Body and intro text is
plain left-aligned prose; when a passage needs lifting, wrap it in the same
`.card-raised` panel the Help "short version" blocks use, with no
colored left-stripe.

### Text
- Primary: #E7EEF2 (body text, headings)
- Secondary: #8FA3AE (labels, descriptions, metadata)
- Tertiary: #7E93A4 (subtle text, placeholders: the dimmest ink that still clears WCAG AA on the worst surface)

### Borders
- Default: rgba(255, 255, 255, 0.07) (hairline)
- Hover: rgba(255, 255, 255, 0.13)
- Interactive controls: rgba(125, 165, 205, 0.6) (a ≥3:1 perceivable boundary)

### Data Visualization
Three OKLCH tonal ramps (8 stops each, 100-800):
- Furnace Orange (hue 50): heat, usage, extraction
- Reservoir Blue (hue 200): water levels, supply, precipitation
- Forest Teal (hue 145): recharge, conservation, positive change

## Typography

- One typeface: Inter sitewide, served from the site itself (system-like, government identity);
  numeric columns use `tabular-nums`, not a separate monospace face
- Body line length: 65-75ch max

## Elevation

- Pop shadow (small): 2px 2px 4px rgba(4,3,2,0.70), -2px -2px 4px rgba(42,32,24,0.50)
- Pop shadow (large): 6px 6px 12px rgba(4,3,2,0.80), -6px -6px 12px rgba(42,32,24,0.60)
- Inset shadow: inset 2px 2px 4px rgba(4,3,2,0.70), inset -2px -2px 4px rgba(42,32,24,0.50)

## Border Radius

The surface is square. Five tokens are the only place a corner is decided.
`static/css/tokens.css` is the authority; this section mirrors it.

| Token | Value | Used by |
|---|---|---|
| `--radius-sm` | 2px | buttons, inputs, chips, focus rings, swatches |
| `--radius-md` | 2px | cards, popups, map panels |
| `--radius-lg` | 2px | large containers, budget/result panels |
| `--radius-xl` | 2px | the largest surfaces |
| `--radius-pill` | 100px | status chips only |

**The four non-pill tokens are deliberately the same value.** The scale is flat,
not a ladder. They keep separate names so a later pass can differentiate an
input from a modal by editing one line in `tokens.css` rather than re-pointing
100+ call sites. Do not "simplify" them into one token.

**Two exemptions from the five tokens: circles and pills.**

1. **`border-radius: 50%` is a circle, not a radius.** Avatars, status dots,
   the data-freshness pips, the map legend's swatch dot. Leave every `50%`
   alone.
2. **A status chip takes `--radius-pill`, never a literal.** It reads as a
   different kind of thing from a panel, and a squared pill reads as a
   different control.

**Never write a literal radius.** Every corner reads one of the five tokens,
except the ones below.
Three corners are wholly square, written `0` (an input nested inside an
already-bordered wrapper, MapLibre's scale bar, and a layer checkbox inside a
map's toolbar), and each carries a comment saying so. A few corners mix `0`
with a token. `tests/test_radius_drift.py` reads the `border-radius` values in
`app.css`, `map-engine.css` and the templates. It fails the build on a value
that does not read a token, on a wholly square corner outside the two
stylesheets, and on one without that comment. Two literal radii sit in files it
does not read: `static/js/map-core.js` and `feedback/admin.py`.

## Spacing Scale

4px / 8px / 16px / 24px / 32px / 48px / 64px

## Components

- Cards: `.card-raised`: var(--color-card) background, 1px border, `--radius-lg`.
  Add `.card-inset` for a quieter, recessed variant (references, secondary aids).
- Form inputs: .form-input, .form-select, .form-textarea utility classes
- Tables: .table-scroll wrapper for horizontal overflow
- Toolbar: `.toolbar-row` for the filter bar above a table: it bottom-aligns its
  controls with a 16px gap. `.row-end` is the other one: it right-aligns a row of
  action buttons with an 8px gap. Filters pack to the start of the row; actions pack to the end.
- Layout, the standard width: every page stops at one content width, 1,296 px on
  screen, centred with even margins on a wider window. In CSS it is
  `--page-measure` (1,220px) inside `.app-content`, which is enlarged by
  `--content-zoom`; any rule that matches or undoes that enlargement reads the
  variable, never the number. The default needs no class: every direct child of
  `.app-content` takes it. `.page-wide` is the same width, for a block that sits
  deeper. The page head takes the same measure, and the demonstration notice and
  the as-of line follow the column below them.
- Layout, narrower: `.page-narrow` (640px, a form), `.page-medium` (800px, a
  short reading page), `.page-help` (1,100px, a help page of tables). Each
  centres with `margin-inline: auto`, and its head names the matching
  `page-head--narrow`, `--medium` or `--help` so the title starts at the body's
  edge.
- Layout, full width: only the map. Its template sets `page-full` on the pane
  (the `content_class` block) and `page-head--full` on the head. A page of wide
  tables does not opt out; its tables scroll inside their `.table-scroll`.
- Responsive: tablet 1023px, mobile 767px breakpoints
- Empty states: SVG inline icons with secondary text
- Toasts: HTMX-driven notifications
- Breadcrumbs: "/" separated links in secondary text; the page title names the
  current page, so the strip does not print it

### House "concept" components

These are the shared visual vocabulary the data/accounting/help pages reuse so
the same idea always looks the same. All live in `static/css/app.css`.

- `.budget-panel`: a supply-vs-use summary, one gradient panel that reads as
  the balance equation (supplies − use = balance) with a supply breakdown foot.
  Used on the dashboard, period detail and account detail.
- `.receipt-panel` is a modifier used with `.budget-panel` and `.budget-panel--centered`. It holds
  the equation on the page titled Groundwater extraction (estimated). The page is shown for a month
  whose calculation left its remainder to groundwater: a use area with a well and no meter reading,
  once the month's crop ET has arrived. Each row keeps the equation's left-to-right shape, so it
  reads as one step of the sum:
  - Crop ET minus Effective precipitation equals ETAW.
  - ETAW minus ETAW met by surface water equals ETAW met by groundwater.
  - ETAW met by groundwater divided by Irrigation efficiency equals Groundwater extraction
    (estimated). This row appears only when the run has a groundwater extraction figure.

  The second and third rows open by repeating the result of the row above as a carried figure,
  `.budget-seg--carried`. The figure stays in the row above as well. The carried figure is 1.1rem in
  secondary text colour, and its label is in tertiary colour.

  Each row in a panel at least 700 px wide lies on five tracks: its three figures and the two
  operators between them. The tracks are `minmax(15rem, 0.8fr) auto minmax(0, 1.2fr) auto minmax(0,
  1fr)`. A subgrid puts a row's labels on one line, its figures on one and its captions on one. Each
  cell's breakdown starts below them. Each cell's content inside the panel starts at the cell's left
  edge, with `--space-lg` padding to its right.

  Each row after the first has a rule above it, with `--space-lg` on each side of the rule.
  `.budget-seg--result` is the panel's one band, with an elevated background, `--radius-md` corners
  and `--space-md` by `--space-lg` padding. It closes the last row: the third row, or the second
  when the third is absent.

  In a panel narrower than 700 px the five tracks do not apply. Each row's cells stack down the
  page, and each operator sits beside the figure it applies to.
- `.crop-et-band`: the month's calculation page, when OpenET now reports a different crop ET
  figure: the newer figure (label, value, received day and a
  `.kind-pill--provisional` or `--final` pill) beside the sentences that say which figure the
  month is calculated from and a visible button. On the receipt it is the panel's first row,
  its sentences from the second column on; on the short page it sits under the Crop ET figure.
  The button opens `.record-correct-form--line` (Reason, Accept and Cancel on one line).
- `.page-grid-month` lays out the short month page, which is the calculation page for a metered
  month, a no-well month or a month waiting for OpenET. It is a grid of two columns, 3fr and 2fr,
  with `--space-lg` between them. Both cards hold content, so both stretch to one height.

  `.receipt-short`, on the left, gives a headline, a lead sentence, and the month's crop ET figure
  or supplies. `.month-ledger`, on the right, is headed `<Month YYYY> on the ledger` and lists the
  month's entries in a table of Date, Amount and Water. A month with no entries shows a line saying
  there are none, and the table is left out.

  The small label Other months and the water year's name lead a `.jump-nav` below the table, or
  below that line. It holds one chip for each month of the water year, in two rows of six, starting
  from the year's first month (Oct when the year starts in October). The month on screen is
  `.jump-nav-current`, boxed in the accent colour and not a link. A month with a calculation, or a
  month waiting for OpenET, links to that month's calculation page. Any other month is
  `.jump-nav-none`, in plain text. A month outside every water year on record has no chips.

  The grid becomes one column, with the short card first, when the browser window is 1,100 px wide
  or less.
- `.statement-*`: the use area page's Water use card: the water year's figures
  lead (`.statement-lead`), one line for each thing that is off and only when it
  applies (`.statement-notes`), then the months in a `.data-table` whose foot is the
  year. A month that rounds to 0.00 is an empty cell. The month cells are rounded by
  largest remainder (`accounting.services.round_to_total`) so each column adds to
  the year exactly; the year is the exact sum rounded half up. Under the months,
  one Water balance line (`.statement-balance`): Supplies minus Uses equals Balance,
  the account page's figures, the balance coloured by its sign and never named.
- `.step-card` / `.step-number` / `.step-eyebrow`: the ordered-sequence idiom
  (Help steps; the methodology editor uses `.methodology-step` + a numbered
  badge, with a muted dashed variant for disabled steps).
- `.card-grid` + `.card-link`: a responsive grid of linked cards (page footers);
  `.concept-panel-title` is the bold title line inside such a card.
- `.prose-link`: an underlined inline link inside prose (visibly a link).
- `.radio-option` / `.input-suffix`: on-brand radio tiles and an input with an
  attached unit (e.g. an efficiency percent + "%").

To lift a passage or a single figure, use a plain `.card-raised` (or a
`.budget-panel` row when the figure belongs beside the supplies, use and balance
equation).

### The layout rules

Most of these rules are in `static/css/app.css` under "The layout rules"; the map
rules are in `static/js/map-core.js` and `static/css/map-engine.css`.

- **A form is a grid, not a column of bars.** `.form-grid` lays field groups in two tracks; a field
  whose value is a sentence or a name spans both (`.form-span-2`); a one-line form (a step with no
  options) is `.form-grid--row`. Form pages sit at `.page-medium` with `page-head--medium`; the 640 px
  measure is for a page of one or two fields. One-control cards stay in a single column
  (the settings page, the wizard's two boundary cards). If they sit two or three across, each at its content's height, they come out unequal, so they stay in one column.
- **A record's fields across a wide card** sit on `.field-grid-auto` (as many 280 px tracks as
  fit), never two columns 700 px apart (the facility page).
- **A footer's figures wrap.** `.tfoot-figures` on a footer cell that holds several figures; a
  `nowrap` sentence in a `colspan` cell sets a floor under every column it spans.
- **The header of a table pins to the document, and a table wider than its card scrolls inside the
  card, never the page.** `.app-content` is not a scroll container (`overflow-x: clip; overflow-y:
  visible`); `static/js/table-scroll.js` marks each `.table-scroll` wrapper `data-overflow`: a
  fitting wrapper is `overflow-x: visible`, so `.data-table thead th { position: sticky }` pins to
  the document scroll; an overflowing one scrolls and its first column
  stays put. The dashboard's two grouped tables do this below 1,330 and 1,435 px; the canal tables fit at 1,440 and scroll below.
- **A reference line is secondary:** the receipt's meter reading line sits in the panel's note (`.budget-panel-note`), under the figures.
- **A block's title carries the head's weight** above its fields (the worksheet).
- **The primary action sits after the statement that qualifies it** (the report's Download beside the no-filing sentence, not above it).
- **A detail map's one mark is sized for its band**, not the overview's zoom ramp.
- **A source's own layer on a detail map is off until a person ticks its box**: OpenET's
  field outlines are a dashed `--color-entity-openet` line with no fill and no label per field, the
  checkbox ("OpenET fields") a second group beside Dark and Aerial, unticked on every page load, and a
  credit chip at the map's bottom-left names OpenET while the layer shows
  (`OH2O.mountOpenETFieldsToggle`).
- **Every map draws the same thing the same way**: the overview maps above a list, a record's own
  detail map and the form maps take the Map page's system, not their own. A point is its kind's
  mark through `OH2O.addMarkLayer` (no map paints its own circle or glow; the Monitoring page keeps its
  three freshness colours on the station triangle with `colorBy`); an area is its role colour
  through `OH2O.addAreaLayers` (`OH2O.areas`: use areas blue, recharge basins purple, a zone a line
  with a clear fill to click); every popup is `OH2O.popupHtml` (title, lines, links), styled by
  `map-engine.css` and never inline. The card head's key takes the mark's shape
  (`.swatch-mark-<kind>`, `partials/_map_card_key.html`). A form map draws what is being drawn in
  the frame colour, never gold, and a placed pin takes the colour of the kind being added.
- **A sidebar label wraps** rather than clipping at the rail (`.sidebar-link-text`); **a code string
  wraps** (`.text-mono { overflow-wrap: anywhere }`); **the health cards' badges are the pill size**
  and every badge colour is a token.
- **A class a template names is defined** (`.font-semibold`, `.text-primary`, `.row-clickable`), and a hygiene test keeps the list from growing back.
- The use area page uses `.page-grid-field`: two columns, 3fr and 2fr, each a stack of cards at
  their content's height. The left column holds the Water use card, then the ledger. The right
  column holds the map at its own 380 px height, the Use area card, zones and wells. No card waits
  for a taller neighbour, no gap opens and the map is never stretched, because each column is its
  own stack. The two columns stack into one when the use area's pane, `.pane-stack`, is 1,150 px
  wide or less.

The space between the content and the footer stays empty on a short page, and no layout fix fills
it. Keep the shell as it is. `.app-shell` has `min-height: 100vh`, `.app-main` is a flex column and
`.app-content` takes `flex: 1`. This keeps `.app-footer` at the window's bottom; a footer that rode
the content would float mid-page. Stretching a panel to meet a taller card would only make an empty
dark box. The layouts that already balance stay as they are: the home page's task tiles share one
row, the well page's Construction section balances its right column, and an empty card beside a
table ends at its content (`.page-grid-2col--align-start`).

#### Map symbols

Every map symbol says what it is by its hue and its shape, taken from the `--color-entity-*` tokens
in `static/css/tokens.css`; `OH2O.colors` in `static/js/map-core.js` repeats them,
`tests/test_map_palette_single_source.py` fails when the two differ, and `tests/test_map_symbols.py`
pins the rest.

- Boundary: a light line, `--color-entity-frame` #E7EEF2, over a dark casing,
  `--color-entity-frame-casing` #0B121B. Each boundary has one label, in capitals.
- Management areas: a sand dashed line, `--color-entity-management-area` #D8C7A6, with the area
  names on the map and no fill. Layer group Management areas.
- Other zones: a dotted teal line, `--color-entity-service-area` #46B3C4, under the panel label
  Subbasins and other areas. It is off when the Map page opens. No zone layer on the Map page is a
  fill, and on the overview and detail maps a zone's fill is clear.
- Rivers and canals: one blue hue in two shades. Rivers are `--color-entity-river` #4FA3E0, wider by
  stream order. Canals are `--color-entity-canal` #6F9FC4, thinner and greyer, and drawn from zoom
  11.
- Point marks: each kind is registered as the map image `mark-<kind>`. Every filled mark has a light
  `--color-entity-selection` ring over a dark casing. No two kinds share a shape, and a test checks
  this.
- Wells: gold circles, 13 px, `--color-entity-well` #E0A446, `OH2O.marks.well`. The token has the
  value of `--color-gold` but is its own token. Only the wells and a picked well's share lines are
  gold.
- Points of diversion: teal squares, 13 px, `--color-entity-pod` #46B3C4.
- Recharge sites: purple, `--color-entity-recharge` #9B87F5. A point is a 15 px diamond. A basin is
  a purple fill with a purple outline, at 0.3 opacity on the Map page and detail maps and 0.35 on
  the Recharge sites overview.
- Drinking-water facilities: a light-blue ring, 21 px, `--color-entity-drinking` #A9DCFF. The ring
  sits around the well's circle where a facility shares a place with a well. The layer is off when
  the Map page opens.
- Use areas: on overview and detail maps, a fill of `--color-entity-use-area` #1B7FAF at 0.35
  opacity, with an outline of `--color-entity-use-area-line` #3DB4E0, 2 px on the use area's own map
  and 1.5 px on the Use Areas overview and a zone's map. The Map page draws them differently. It
  fills them with the lighter outline blue, #3DB4E0, at an opacity that runs from 0.5 to 0.2 with
  zoom. Its outline runs from 0.8 to 1.6 px wide with zoom.
- Monitoring stations: grey triangles, 14 px, `--color-entity-station` #C3CDD6. The layer is off
  when the Map page opens. The station colour is never red, and a test checks that it is neutral.
- Crop ET: the only fill graded by value. It shades OpenET fields by crop ET in inches, per month or
  per water year. It uses five classes from pale straw to deep blue, `--color-entity-crop-et-1` to
  `-5`, and darker means more water used. The breaks in `OH2O.cropET.BREAKS` are fixed: 0 to 10 by 2
  for a month, and 0 to 50 by 10 for a water year. A field with no figure is the grey
  `--color-entity-no-figure` #8FA3AE (`OH2O.cropET.NO_FIGURE`). That grey has its own legend entry
  and is never one of the five classes. The layer, panel label Crop ET, exists only when OpenET
  figures exist, and it is off when the Map page opens.
- Source pick: no layer draws a source's links to its use areas when the Map page opens. A click on
  a well or a point of diversion adds them through `OH2O.mountSourceShares`. The click outlines the
  source's use areas in `--color-entity-selection` and draws a line to each, with its share as a
  percent. A well's lines take the well colour, and a point of diversion's lines take the pod
  colour. Other well, point and use area labels hide, while zone, boundary, station, recharge and
  river labels stay. The popup lists up to six use areas with their shares. With seven or more it
  lists the first five (`OH2O.SHARES_SHOWN` = 5) and a line counting the rest. `OH2O.placePopup`
  sets the popup beside the source and its use areas. The map jumps to frame the group only when no
  side fits. A click elsewhere clears the pick.

### Tables that explain their numbers

The worked example is the dashboard's tables, in `templates/accounting/partials/_dashboard_content.html` and `templates/accounting/partials/_active_accounts_table.html`, styled by the class `.data-table--grouped` in `app.css`. The test for a table is that a reader can say from the layout what the numbers mean. Judge every rule on the whole page, with the table in it, not on the table alone. Rules 1 to 9 apply to every other table too.

1. Columns run in the order of the equation the page states. That order on the dashboard is the Supplies group, the Uses group, Balance, then the Groundwater budget group. A reader can say why the columns are in that order.
2. A group header names the sum of the columns that sum, and its underline brackets exactly its own columns (`.th-group-label`). The structure says it, with no caption sentence.
3. A table has one vertical rule (`.col-sep`), placed where the kind of number changes, and only there. The groundwater budget on the dashboard is an allocation on paper, from a different framework, and the rule keeps a reader from reading across it as one row of like quantities. Balance has no rule before it.
4. A single-unit table states its unit once, in the card's subtitle, and on no column. The dashboard's subtitles say the figures are acre-feet (AF) for the water year. A table that mixes units keeps the unit on each column. Short leaf headers are what let the dashboard's ten-column tables fit a 1,440-pixel window.
5. A table has a footer only where its rows are addable, and the footer's label says what makes them addable. The accounts table's label, All N active accounts, says one quantity, one period, every active account. The Zones table has no footer, because a use area can lie in more than one zone, and its subtitle says so. The footer is a tinted band with an accent rule along its top and a label styled like a header (`.tfoot-total`).
6. Use one name per thing, and make each name match the panel above the table: Balance, never Net, and Total under the Supplies group. The word groundwater stays beside the budget columns, in their group header, Groundwater budget.
7. A table that holds two kinds of row says so once, with a divider row (`tr.row-group`) left-aligned over the names. One divider takes the place of a note repeated on each row. The divider names the condition (a groundwater budget exists for the water year), and the site's zone types stay out of it.
8. A lead panel takes the name of the thing it sums up (Water balance), and the operation that made it stays out of the name. It leads with its result at the only large size (`.budget-seg--result`). The title's pop-out says where the platform got the supplies (the Use ledger entries) and the effective precipitation and crop ET (the calculation runs). A total's breakdown "by source" sits under its figure (Supplies by source). A foot line names the population (Totals across the N active water accounts below) when the total covers less than the whole basin.
9. A two-word header that wraps stacks its second word centred under the first (`.th-stack`), and the same word has the same shape on every table. A header cell that spans both header rows is bottom-aligned, so every leaf-level word sits on one line. A spanning cell left centred sits half a line above its neighbours.
10. Retired.

Rule 10 keeps its number. Rules 11 to 21 hold on every page that copies these shapes.

11. A lead panel holds more than one figure. The row carries its peers when the page's figure is a sum with nothing to set against it: the figure; what it is made of, which is the same rows the table below prints; and the most recent earlier water year that holds events, labelled Earlier water year, which is a peer and is never added in. The recharge site page does this in `templates/recharge/partials/_water_recharged.html`, included in `templates/recharge/partials/_detail_pane.html`, and `tests/test_recharge_site_page.py` checks that the earlier year is never added in.
12. A breakdown whose labels are names goes under the equation row, full width and ruled off (`.budget-breakdown-group--under`), as the water right page does with Recorded, by point of diversion in `templates/surface/partials/_water_right_detail_pane.html`. Word labels (Allocation, Carried forward) stay in the segment, as on the zone page (Available by source).
13. Two grouped tables side by side keep step by structure. Each water year has the same rows on both: a group header, the rows, and a closing row. Their head lines sit in one subgrid row (`.history-grid`), and the closing label stays on one line. A levels table's closing row prints the year's net change, and because a sum of closes is meaningless, the Close cell stays empty. The well page does this in `templates/wells/partials/_measurement_history.html`, included in `templates/wells/partials/_detail_pane.html`, and `tests/test_wells_measurement_history.py::test_each_water_year_of_the_depth_digest_closes_on_its_net_change` guards it.
14. A column header names the thing, in a word a reader would use. The meter's column is Pumped, and its meaning is said once, in the meter's facts line above the table (pumped is the change from the previous read). The level column is Change. Greek letters, abbreviations and an engine's own words stay out of headers.
15. The map on a form page is a landscape band above the form, at the record pages' 380px, with the form's cards two across under it. A map beside a form, at the form's height, comes out portrait and mostly out of view. `templates/infrastructure/add.html` follows this, and `tests/test_views.py::TestAccountGridOnWellsAndAddPage::test_add_page_map_is_a_landscape_band_above_the_form` guards it.
16. Water-year group headers stand out on every page, with primary text at weight 700, a fuller band, and a rule above and below (`tr.row-group td`).
17. A card's subtitle is one short sentence saying what the card holds, without a story. The well page's history card says "Meter reads and depth to water are grouped by water year." This agrees with copy rule 15 in `WRITING.md`.
18. A grouped table's bracket header sits centred over its bracket, on every page (`.data-table--grouped th.th-group-label`). The bracket is the group's extent, and the word balances it from the middle. `tests/test_template_hygiene.py::TestGroupedTableBracketHeaderIsCentred` guards this.
19. Every overview map sits under a card head (`.map-card-head`, from `partials/_map_card_head.html` or the stations pages' own `datasync/partials/_stations_map_card_head.html`) that counts what the list counts, with the key on the same line, and `tests/test_overview_map_card.py` guards it. Each mark on the map carries an always-on label that yields when it collides. `text-allow-overlap` stays off for these labels, because overlapping labels cannot be read. The map follows the list: `OH2O.followResults` filters it to the list's pks on every swap and keeps each layer's own geometry filter, and a coordinate the reader types stays as typed under the cursor.
20. A line listed under a row is `tr.row-listed`. Its first cell is indented one `--space-xl`, its name is in secondary text, and it takes its month's stripe, because the stripe counts month rows only. The production year table lists a facility's record this way under a month whose source holds several.
21. A ruled table is one even grid with its rule in the middle of its gap. Every column hugs its content, and spare width becomes equal gaps between columns. The nearest figure on each side of the rule is the same distance from it, at least 12 px (`CLEAR = 12` in `static/js/table-rule.js`). A bracket's underline spans exactly the figures it brackets, and its label is centred on it through `--bracket-l` and `--bracket-r`. A `.th-stack` header stays stacked at every width. Leave column widths to the CSS and `static/js/table-rule.js`, which writes each cell's padding. Number columns take `width: 1px`, which is not a set size: it lets them shrink to hug their figures. Only three widths are set:
    - the dashboard tables' first column (Zone, Account) has a 146px minimum;
    - the shared supply check's first column is 50%;
    - canal headers are 9rem.

    `make table-check` measures this at 1,024, 1,440 and 1,730 px. Read Checking table balance in `scripts/README.md` for how to run it.
