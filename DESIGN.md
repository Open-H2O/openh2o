<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Design System

Dark mode only, OKLCH color ramps. The rules for the words on screen are in
[WRITING.md](WRITING.md).

## What a finished page is (read this before any visual change)

A finished page is balanced, is filled out logically, and looks right at a viewport 1,730 pixels wide to a reader who knows nothing of the plan behind it. This is the acceptance test for every visual change, and it comes before every other rule in this file. Read it before you change anything on screen.

1. The page is the unit of acceptance. A component that sits well on its own can still leave its page wrong. For example, a card that sits well beside a table leaves a quadrant of dead space beside a short one. Judge every page your change touches as a whole page.
2. Pages are reviewed at 1,730 CSS pixels.
3. The judge is someone other than the author: a reader who did not build the page and knows nothing of the plan. That reader looks at every page the change touches at 1,730 before it ships and answers one question: "would you put this in front of a client?" A "no" is a design task. Probes, measurements and tests stay as regression checks, but only a reader's look at the page can tell whether the page looks right.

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

Each list of records named below takes Bucket 2 or Bucket 3, and code comments call the layouts by these names. Other pages have shapes of their own, among them Sample results, the drinking-water schedule, the Monitoring dashboard and Users. Bucket 1 is retired, but its number stays, as table rule 10's does.

- Bucket 1, now retired, was the master-detail workspace: a list with the selected record's detail beside it. Use areas, wells and water accounts used it. Their lists now open each record's own page. An old link with `?selected=` redirects to the record's own page and keeps its other query parameters.
- Bucket 2 is the dense data table, for many records that are data with little to say about each. Its pages are the use ledger and allocations. The whole screen is one table, with filters across the top and a sticky header, as on every data table. There is no detail pane, but a row may link to a related record: a ledger row to its use area, an allocation to its zone. Totals cover the whole filtered set, every page of it. The use ledger has sortable columns, and its two subtotals sit in the table's footer: credits and water, never netted. Allocations show subtotals per water year inside the table, and a footer per water type when one water year is chosen.
- Bucket 3 is the finder: an overview map card above a one-row toolbar above the table. The controls on Facilities sit in the map card beside the map. The map follows the list (table rule 19), and a row opens the record's own full detail page. These pages have a map: use areas, wells, zones, recharge sites, points of diversion, monitoring stations, drinking-water facilities and sampling points. These pages have none: water rights, since a water right is a legal entitlement with no geometry of its own and its own page maps its points of diversion; water accounts, which show the dashboard's Active water accounts table, footer included, with a search and the water year control; report history; and water years.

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
- **Gold: CTAs only, used sparingly.** `--color-gold: #E0A446`
  (hover `#EAB25E`, muted `rgba(224,164,70,0.10)`). Reserved for primary
  call-to-action buttons and the single figure a page produces. Do **not** use gold as a general-purpose emphasis or callout
  color; that is the mistake that makes a page look off-brand. A raw gold hex in a diff
  is a regression.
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

- One typeface: Public Sans sitewide (system-like, government identity);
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
| `--radius-pill` | 100px | status chips and switches only |

**The four non-pill tokens are deliberately the same value.** The scale is flat,
not a ladder. They keep separate names so a later pass can differentiate an
input from a modal by editing one line in `tokens.css` rather than re-pointing
100+ call sites. Do not "simplify" them into one token.

**Two exemptions, and a sweep must not touch either.**

1. **`border-radius: 50%` is a circle, not a radius.** Avatars, status dots,
   the data-freshness pips, the map legend's swatch dot. Leave every `50%`
   alone.
2. **Pills stay pills.** A status chip and a switch read as a different kind of
   thing from a panel, and a squared pill reads as a different control. They
   read `--radius-pill`, not a literal.

**Never write a literal radius.** Every corner reads one of the five tokens.
Two deliberate `0` values remain (an input nested inside an already-bordered
wrapper, and MapLibre's scale bar); both are square by intent and carry a
comment saying so. `tests/test_radius_drift.py` fails the build on a new
hardcoded value.

## Spacing Scale

4px / 8px / 16px / 24px / 32px / 48px / 64px

## Components

- Cards: `.card-raised`: var(--color-card) background, 1px border, `--radius-lg`.
  Add `.card-inset` for a quieter, recessed variant (references, secondary aids).
- Form inputs: .form-input, .form-select, .form-textarea utility classes
- Tables: .table-scroll wrapper for horizontal overflow
- Toolbar: `.toolbar-row` for the filter bar above a table: it bottom-aligns its
  controls with a 16px gap. `.row-end` is the other one: it right-aligns a row of
  action buttons with an 8px gap. Same flex row, opposite jobs: filters pack to
  the start and line up on their baselines, actions pack to the end.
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
- `.receipt-panel`: the month's calculation page, three equation rows in one `.budget-panel`.
  The first track is narrower and holds the figure carried down from the row above
  (`.budget-seg--carried`, smaller and quieter); every cell's content starts at its cell's left
  edge; labels, figures and captions share one line each across a row, with every cell's parts
  starting on one line below them; the result (`.budget-seg--result`) is the panel's only band.
  The rows keep the equation's left-to-right shape, so each line reads as one step of the sum.
- `.crop-et-band`: the month's calculation page, when OpenET now reports a different crop ET
  figure: the newer figure (label, value, received day and a
  `.kind-pill--provisional` or `--final` pill) beside the sentences that say which figure the
  month is calculated from and a visible button. On the receipt it is the panel's first row,
  its sentences from the second column on; on the short page it sits under the Crop ET figure.
  The button opens `.record-correct-form--line` (Reason, Accept and Cancel on one line).
- `.page-grid-month`: a short month page (a metered month, a no-well month, a month waiting for
  OpenET): the short card (`.receipt-short`) on the left, three fifths, and `.month-ledger` beside it,
  two fifths, one height: "<Month YYYY> on the ledger" with the month's entries (Date, Amount,
  Water) and the water year's months as `.jump-nav` chips in two rows of six, the month on screen boxed in
  the accent and not a link.
  One column below 1,100px of window, the short card first.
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
equation). No page uses a left-accent card, a two-up comparison panel, a gold
figure card or a gold left-rule inset, so none of them is defined.

### The layout rules

Most of these rules are in `static/css/app.css` under "The layout rules"; the map
rules are in `static/js/map-core.js` and `static/css/map-engine.css`.

- **A form is a grid, not a column of bars.** `.form-grid` lays field groups in two tracks; a field
  whose value is a sentence or a name spans both (`.form-span-2`); a one-line form (a step with no
  options) is `.form-grid--row`. Form pages sit at `.page-medium` with `page-head--medium`; the 640 px
  measure is for a page of one or two fields. One-control cards stay in a single column
  (the settings page, the wizard's two boundary cards): set two or three across, each at its
  content's height, the cards come out unequal. That layout is not defined.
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
- **A reference row is secondary** (`tr.receipt-aside` on the receipt's meter row); **a block's title
  carries the head's weight** above its fields (the worksheet); **the primary action sits after the
  statement that qualifies it** (the report's Download beside the no-filing sentence, not above it);
  **a detail map's one mark is sized for its band**, not the overview's zoom ramp.
- **A source's own layer on a detail map is off until a person ticks its box**: OpenET's
  field outlines are a dashed `--color-entity-openet` line with no fill and no label per field, the
  checkbox ("OpenET fields") a second group beside Dark and Aerial, unticked on every page load, and a
  credit chip at the map's bottom-left names OpenET while the layer shows
  (`OH2O.mountOpenETFieldsToggle`).
- **Map symbols: every mark says what it is by its role, its hue and its shape** (the Map page;
  the palette is `--color-entity-*` in `tokens.css` and `OH2O.colors` in `map-core.js`, kept equal by
  `tests/test_map_palette_single_source.py`; the system is pinned by `tests/test_map_symbols.py`).
  The frame is lines, never fills: the boundary a light line over a dark casing with one label,
  management areas a sand dashed line with their names on the map, other zones a dotted teal line.
  Water is one blue: rivers by stream order, canals thinner and greyer, from zoom 11. The site's own
  records each take their own hue and their own shape (`OH2O.marks`, drawn by `OH2O.registerMarks`):
  wells gold circles (gold is a well and nothing else on the map), points of diversion teal squares,
  recharge sites purple (a diamond for a point), drinking-water facilities a light-blue ring around
  the well they share a place with, use areas a blue fill and line. Outside data is a neutral grey:
  monitoring stations are grey triangles, never alarm red. Crop ET is the only shaded fill: five
  classes from pale straw (least) to deep blue (most), darker is more, on fixed breaks (a month 0 to
  10 in by 2, a water year 0 to 50 by 10), a neutral grey for no figure (`OH2O.cropET`). The links
  from a well or point of diversion to its use areas are drawn only for a picked source
  (`OH2O.mountSourceShares`): its use areas outlined, a line to each with its share, and its popup
  placed beside the group, never over it (`OH2O.placePopup`). The map opens without other zones,
  drinking-water facilities and monitoring stations; each is one tick away.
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

**A short page's void has no layout fix:** the footer pinned to the frame and the footer riding the
content both failed review, so the shell and the matched row stay. Two readers contradicting each
other on one element is the stop rule. The field page is
two columns (`.page-grid-field`): the Water use card and the ledger; the map at its own 380px height,
the Use area card, zones and wells.

### Tables that explain their numbers

The worked example is the dashboard's tables, in `templates/accounting/partials/_dashboard_content.html` and `templates/accounting/partials/_active_accounts_table.html`, styled by the class `.data-table--grouped` in `app.css`. The test for a table is that a reader can say from the layout what the numbers mean. Judge every rule on the whole page, with the table in it, not on the table alone. Rules 1 to 9 apply to every other table too.

1. Columns run in the order of the equation the page states. That order on the dashboard is the Supplies group, the Uses group, Balance, then the Groundwater budget group. A reader can say why the columns are in that order.
2. A group header names the sum of the columns that sum, and its underline brackets exactly its own columns (`.th-group-label`). The structure says it, with no caption sentence at all.
3. A table has one vertical rule (`.col-sep`), placed where the kind of number changes, and only there. The groundwater budget on the dashboard is an allocation on paper, from a different framework, and the rule keeps a reader from reading across it as one row of like quantities. Balance has no rule before it, because the Supplies bracket already marks where the supplies end.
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
19. Every overview map sits under a card head (`.map-card-head`, from `partials/_map_card_head.html` or the stations pages' own `datasync/partials/_stations_map_card_head.html`) that counts what the list counts, with the key on the same line, and `tests/test_overview_map_card.py` guards it. Each mark on the map carries an always-on label that yields when it collides. `text-allow-overlap` stays off for these labels, because seven names painted over one another read as none. The map follows the list: `OH2O.followResults` filters it to the list's pks on every swap and keeps each layer's own geometry filter, and a coordinate the reader types stays as typed under the cursor.
20. A line listed under a row is `tr.row-listed`. Its first cell is indented one `--space-xl`, its name is in secondary text, and it takes its month's stripe, because the stripe counts month rows only. The production year table lists a facility's record this way under a month whose source holds several.
21. A ruled table is one even grid, with the rule in the middle of its gap. Every column hugs its content, and the width left over becomes equal gaps between neighbouring columns. The nearest figure on each side of the rule sits the same distance from it, at least 12 px. A bracket's underline spans exactly the figures it brackets, with its label centred on it, and a `.th-stack` header stays stacked at every width. Leave column widths to the CSS and `static/js/table-rule.js`, apart from the few already in the code: the first column's minimum of 146px on the dashboard tables, the shared supply check's first column at 50%, the canal headers' 9rem, and the CSS's `width: 1px` on number columns, so they hug their figures. `static/js/table-rule.js` measures what CSS cannot (the spare width, how far a header overhangs its figures, and where a bracket's figures start and end) and writes each cell's padding. A pinned header draws its lines inside its cells, as an inset shadow and with the rule as a `::before` straddling the column edge like the collapsed border below it, because a collapsed border stays put while a sticky cell moves. `scripts/table_balance.js` measures the balance. `make table-check` runs it at 1,024, 1,440 and 1,730 px on a running site, over the pages it reaches by GET: one page per URL shape, up to 15 for a shape with a column rule, and 400 pages at most. It needs `BASE`, `LOGIN` and `TABLE_CHECK_PASSWORD`, and playwright on the host, and `tests/test_table_balance_check.py` keeps it wired.
