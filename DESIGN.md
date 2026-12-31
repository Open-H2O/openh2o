<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Design System

OpenH2O has a dark theme and a light theme. Its design tokens (colors, spacing, corners and the sizes of the frame around each page) are in `static/css/tokens.css`, the authority this file mirrors; the page measure and the zoom are in `static/css/app.css`. The rules for the words on screen are in [WRITING.md](WRITING.md).

## What a finished page is

A finished page is balanced, is filled out logically, and looks right at a viewport 1,730 pixels wide to a reader who knows nothing of the plan behind it. This is the acceptance test for every visual change, and it comes before every other rule in this file. Read it before you change anything on screen.

1. The page is the unit of acceptance. A component that sits well on its own can still leave its page wrong. For example, a card that sits well beside a table leaves a quadrant of dead space beside a short one. Judge every page your change touches as a whole page.
2. Judge every page in a window 1,280 pixels wide and in one 1,730 pixels wide, in both themes, and at 200% zoom. At 1,730 px the sidebar (228 px) and the two side margins (30 px each) leave the content 1,442 px wide. The standard width, `--page-measure`, is 1,600 px, so a page reaches it only in a window wider than about 1,888 px, where the column stops and centers with even margins. `make table-check` measures the tables on a sample of pages at 1,024, 1,440 and 1,730 px.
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

Read every color through its token, so that it changes with the theme by itself.

### The two themes

The theme is the `data-theme` attribute on `<html>`. `:root` in `static/css/tokens.css` holds every token with its dark value, and `html[data-theme="light"]` in the same file sets the light value of every `--color-*` token except the map palette (`--color-entity-*`). The data ramps keep one value in both themes, and the map palette follows the map's background (Map palette, below).

The Light | Dark switch (`templates/partials/_theme_switch.html`) sits in the top bar, and in the footer of the signed-out pages. A pick is kept in this browser under the localStorage key `oh2o-theme`. A page follows the computer's own light or dark setting (`prefers-color-scheme`) when there is no pick, and keeps following it if that changes. Without JavaScript the page is dark.

The first script in `templates/partials/_head.html` sets the theme before the page paints, so a page never flashes the other theme. Two pages do not load a theme script and stay dark whatever the reader picks: the server-error page `templates/500.html` and the outage page `error-pages/503.html`.

### Grounds

The ground is the one background color a page sits on. In the light theme a plain panel's fill at rest is the ground too. In the dark theme a section is a filled panel one step above the ground, and the sidebar and top bar are one step below it.

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-base` | #0F1D2A | #F6F4EF | The ground |
| `--color-nav` | #0A151F | #F6F4EF | The sidebar; the top bar in the dark theme |
| `--color-panel`, `--color-tile`, `--color-card` | #142636 | #F6F4EF | A section's fill |
| `--color-panel-line` | #284456 | #D9D4C9 | The outline around a section in the dark theme |
| `--color-field`, `--color-inset` | #0A151F | #FFFFFF | A field to type in; a `.card-inset` panel |
| `--color-float`, `--color-elevated` | #1D3447 | #FFFFFF | Most opaque things that float over the page, such as a menu or a pop-out |
| `--color-hover` | pale blue at 10% | the text color at 6% | Hover |

### Text

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-text-primary` | #EAF2F7 | #161C21 | Body text, headings, the page title |
| `--color-text-secondary` | #B7CAD8 | #39424A | Form labels, sidebar links, the demonstration strip's sentences |
| `--color-text-tertiary` | #8FA9BC | #576169 | Field and card labels, notes, the page head's description, sidebar section titles, the footer of a page in the frame |

Body text is plain, left-aligned prose. Do not reach for a color to emphasize a passage.

### Rules and outlines

| Token | Dark | Light | Named for |
|---|---|---|---|
| `--color-border` | pale blue at 24% | #D9D4C9 | A section's rule and a panel's frame |
| `--color-row-rule` | pale blue at 12% | #E5E1D7 | The rule above a table row |
| `--color-rule-strong` | pale blue at 52% | #6F767B | The rule above a total |
| `--color-border-interactive` | pale blue at 50% | #8F897D | A control's outline; keeps a 3:1 boundary against the ground (WCAG 1.4.11) |

Use `.data-table` for a new table; it draws its own rules. A `--color-row-rule` hairline sits above each ordinary body row. A `--color-border-hover` line runs under the header. A 1 px `--color-rule-strong` line sits above a totals row, which is set in weight 600 with no band.

### Accent and focus

| Token | Dark | Light | Used for |
| --- | --- | --- | --- |
| `--color-accent` | #3FC3D8 | #0B6F66 | The logo, the bar beside the current page's link in the sidebar, a link inside running prose (`p a`, `li a` and `td a` with no class, and `.text-link`), a ticked box in a map's Layers panel, the underline of a group header that starts a different kind of number, and the box around the month on screen in a month list, among other uses. Column headers and section labels do not use it. A few older focus marks read it and are not to be copied: the focus ring of a box in a map's Layers panel (the box's tick is a proper use), the feedback panel's fields, and the search result picked by keyboard (`.search-result.is-active`). |
| `--color-link` | #5FD0E4 | #0B6F66 | Record links in a data table (`.data-table-link`), and the title of a panel that is itself a link while the pointer is on it, among a few other uses. |
| `--color-focus` | #7FD6E3 | #0B6F66 | The keyboard focus ring. One rule, `:focus-visible`, draws a 2 px ring in it 2 px outside the element. Many controls set their own outline in this color, and a few, such as sidebar links, sortable headers and the segmented filter, draw it inside their edge. |

### The primary button

The primary button reads its own tokens and neither the accent nor gold. It is a light button in the dark theme and a dark button in the light theme.

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-primary-bg` | #EDF1F3 | #161C21 | The fill |
| `--color-primary-ink` | #10161D | #F6F4EF | The text |
| `--color-primary-hover` | #FFFFFF | #39424A | The fill on hover |

### Gold

`--color-gold` (#E8B453 dark, #8A610F light) marks the Demo chip in the demonstration strip. An estimated reading's pill, a warning and a stale station read `--color-warning`, which holds the same two values. Gold marks nothing else. The small DEMO marker beside a record is gray.

One older piece breaks this rule. Do not copy it:

- `.text-gold`, defined in `app.css`. One template uses it: the Monitoring page's empty message, whose link to Monitoring stations is gold.

`.badge-gold` keeps the rule, because it draws in the neutral secondary text color.

### Lead figures and status

Print a page's lead figure in the text color or in its status color, never gold. Meaning comes from the status colors: supplies are green, uses stay in the neutral text color, a deficit or negative balance is burnt orange, and red is only for a hard error.

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-supply` | #5BD08D | #2F7A2B | Supplies |
| `--color-deficit` | #F59A52 | #AE4A0A | A deficit or a negative balance |
| `--color-error` | #EE8C8C | #B3261E | A hard error |

### Blue

| Token | Dark | Light | Used for |
| --- | --- | --- | --- |
| `--color-blue-bright` | #3DB4E0 | #165F8C | The blue status mark (`.badge-blue`) and the blue count chip, among a few other uses. |
| `--color-blue` | #1B7FAF | #124E74 | The outline of a month chip under the pointer in a month list, among a few other uses. |

Use `--color-blue-bright` for small text: it is the one of the two that is readable at that size in both themes.

### Hover and keyboard focus

Hover and keyboard focus change color, and a link's underline may appear or thicken. Keyboard focus brings the skip link into view (`static/css/app.css` lines 6034 to 6045). A disclosure's mark is a chevron that points right when closed and down when open.

Movement is allowed. A map glides to a new view, the loading bar grows along the top edge of the window during a request (`templates/base.html` lines 247 to 262), and the feedback panel slides in.

### Map palette

The map has two palettes of its own, the `--color-entity-*` tokens. `:root` holds the values drawn over the aerial photo and the dark map in either theme. `[data-map-base="light"]` holds the darker values drawn over the light map. `OH2O.colors` and `OH2O.colorsOnLight` in `static/js/map-core.js` hold the same names and values for the JavaScript, and `tests/test_map_palette_single_source.py` fails when the CSS and the JavaScript disagree. The palette follows the map's background, whatever the page's theme. `--color-entity-well` is a value of its own, so a change to `--color-gold` does not repaint a well. Map symbols lists each mark.

### Data visualization

`static/css/tokens.css` defines three OKLCH tonal ramps of 8 stops each (100 to 800), 24 stops in all:

- Furnace Orange (hue 50)
- Reservoir Blue (hue 200)
- Forest Teal (hue 145)

The ramps are a published range: a chart takes a stop when it needs one, so keep a stop that nothing reads.

### Color checks

`tests/test_theme_tokens.py` fails when:

- a `--color-*` token outside the map palette has no value in the light block
- one of the ten text colors it names reads under 4.5:1 on the ground, the field or the opaque surface, in either theme
- a shadow token is not `none`

`make contrast-check THEME=both` signs in to a running site, visits up to 15 pages of each URL shape in both themes, and fails on text too faint to read. It lists text over an image or a gradient as unmeasured, not as a pass.

## Typography

The interface uses one typeface, Inter, served from the site itself out of `static/fonts/` (SIL Open Font License 1.1, listed in `THIRD-PARTY-NOTICES.md`). No interface font is fetched from another host. Three places do not use Inter:

- The Django admin under `/admin/` keeps Django's own styles.
- MapLibre draws the map's labels in Noto Sans, whose glyphs come from the map tile host.
- The outage page `error-pages/503.html` does not request a stylesheet or font and shows the computer's own font.

The full stack is `"Inter", system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`. Numbers and identifiers use the same face with tabular figures (`tabular-nums`), never a separate monospace; `--font-mono` is the same stack.

### Font files

`Inter-latin-variable.woff2` (73 KB) holds the Latin characters, and `InterVariable.woff2` (352 KB) is declared for every other code point. Their declared unicode ranges do not overlap, so a page holding only Latin characters fetches only the small file. The full file loads when a page holds a character outside that range, such as a check mark or a triangle.

`scripts/font_coverage.py --range` and `--range-rest` print the two ranges from the Latin file. Regenerate both if that file changes.

### Sizes

The frame's type sizes are three tokens:

| Token | Value | Used for |
|---|---|---|
| `--fs-xs` | 13px | A section title in the sidebar, the footer |
| `--fs-sm` | 15px | A sidebar link, the top bar, the page head's breadcrumbs and description |
| `--fs-h1` | 23px | The page title, weight 600 |

`--content-zoom` in `static/css/app.css` scales the content pane (`.app-content`). It is 1, so the sizes in the stylesheets are the sizes on screen. It is the one setting to change if the text should grow.

Body prose runs at 65 to 75 characters a line.

## Elevation

No element draws a shadow or a glow. Hierarchy comes from rules, type and space, and in the dark theme from the filled panels too. Every shadow token (`--shadow-raised`, `--shadow-pop-sm`, `--shadow-pop-lg`, `--shadow-inset` and the rest) is `none`. A one-color ring drawn with `box-shadow`, such as a header cell's rule, is a line and not a shadow.

The map's panels, keys, pop-ups and buttons have no blur, shadow or glow; the legend's dot and the scale bar have none either. One CSS filter on the map's keys draws a 1 px outline. It applies in the light theme, over the aerial or dark map, to a line, dot, square, dashed, mark, triangle, diamond or custom key, which gets a 1 px dark casing on every side. The casing is made with four `drop-shadow` steps of no blur, so it is an outline and not a shadow.

## Border Radius

| Token | Value | Used by |
| --- | --- | --- |
| `--radius-sm` | 4px | Small parts: a count chip (`.badge-count`), a swatch, a pop-out from a help mark, a month chip, the map's credit chip and layer rows |
| `--radius-md` | 4px | Among others, the buttons, the form fields, the messages and toasts, the explainer pop-out, a whole-card link, the station sync switch, and the map's toolbar groups, coordinates and zoom buttons |
| `--radius-lg` | 0 | A panel, and the map's Layers panel, legend and pop-ups, which are square |
| `--radius-xl` | 0 | No rule reads it |
| `--radius-pill` | 100px | The Demo chip (`.notice-badge`) |

The names stay separate where the values match, so that one line in `static/css/tokens.css` can move one kind of corner.

A status mark (`.badge`) has no corners to round, because it is a dot and a word. `.badge-pill` keeps a mark on one line and at its own width. `border-radius: 50%` is a circle and does not need a token. The circles include the dot of a status mark, the data-freshness pips, the help and explainer marks, the step number, the radio mark, the spinner, a map key's well dot and the sync switch's knob.

`tests/test_radius_drift.py` reads every `border-radius` in `static/css/app.css`, `static/css/map-engine.css` and the templates. It fails on:

- a value that does not read a token and is not `50%` or `0`
- a value that is wholly `0` or `0px` outside those two stylesheets (a value that mixes `0` with token reads passes)
- a `0` without the comment the test names in `SQUARE_NOTE` on its line or in the six lines above
- a token read with a fallback value, such as `var(--radius-md, 10px)`
- fewer than 15 circles remaining
- a token whose row is missing from the table above or states a value other than the token's

Four literal radii sit in files the test does not read: `static/js/map-core.js` (2px), `feedback/admin.py` (6px), `scripts/table_balance.js` (2px, the table check's overlay) and `error-pages/503.html` (10px).

## Spacing Scale

| Token | Value |
|---|---|
| `--space-xs` | 4px |
| `--space-sm` | 8px |
| `--space-md` | 16px |
| `--space-lg` | 24px |
| `--space-xl` | 32px |
| `--space-2xl` | 48px |
| `--space-3xl` | 64px |

The frame adds `--gutter`, the page's side margin: 30px, or 26px in a window narrower than 1,600 px. The page uses `--space-md`, 16px, in place of `--gutter` at 767 px and below.

## The frame

The frame is what every page built on `templates/base.html` sits in: the sidebar, the top bar, the page head, the demonstration strip and the footer. Nearly every signed-in page has it, and so do Home, About and the demonstration sources page for a visitor who has not signed in. The sign-in, sign-up and password-reset pages, the choose-a-password and sign-out pages, and the error pages 500 and 503 do not.

### Sidebar

The sidebar is 228 px wide (`--side-w`), on the ground, with a hairline on its right.

The brand row is 54 px high, the same as the top bar. The mark is the half-full drop, an inline SVG drawn in `currentColor`, which is the accent here, at 28 px. The wordmark follows 8 px after it in Inter 700 at 22 px, letter-spacing -0.01em, with "Open" in the text color and "H2O" in the accent.

- Section title: 13 px in the tertiary text color.
- Link: 15 px in the secondary text color, at least 28 px high (a long label wraps), with a 16 px icon at stroke width 1.6 in the tertiary color.
- Current page's link: the primary text color at weight 500, with a short accent bar (2 by 14 px) at its left edge, no filled background and no shadow.

The module entries and their order come from `core/modules.py`. Home, the Help pages, the grayed Reports entry and Send feedback are written in `templates/partials/_sidebar.html`. `lit_entry` in `core/modules.py` decides which link is the current page's. `tests/test_sidebar_lighting.py` and the sidebar goldens (`tests/test_nav_golden.py`) hold the entries and the lit link in place.

The toggle in the top bar (`#sidebar-toggle`) narrows the sidebar to a 56 px rail of icons and back. The sidebar starts off screen in a window of 767 px or less, where the toggle opens the full 228 px sidebar over the page.

### Top bar

The top bar is 54 px high (`--top-h`), on the ground, with a hairline underneath. The sidebar toggle and the search field are at the left; the search field is 410 by 30 px, on the field color with a control outline. These are at the right, 16 px apart:

- the Light | Dark switch
- Settings, for an administrator, or for everyone when roles are off
- the signed-in email, in the tertiary text color
- Sign out, or Sign in for a visitor who has not signed in

### Page head

The breadcrumbs come first. They do not print the current page, because the title names it. The title follows at 23 px, weight 600, with a status pill beside it when the page has one. The page's description, at 15 px, sits on the title's line when at least 40 characters of it fit there, and below the title when they do not. The page's actions sit at the end of the row.

The head has 12 px above and 10 px below, with no rule and no fill. It has 8 px above and below in a window of 767 px or less, where the description always sits below the title.

### Demonstration strip

Every page in the frame shows the strip (`.demo-notice`) under the page head on a site holding the demonstration data. It is one line on a wide window and is not a card: a Demo chip and three short sentences. The chip is a pill, gold text on the gold tint at 13 px. The sentences are 15 px in the secondary text color, with their bold words in the primary color. The strip has 5 px above and below, stands 16 px clear of the page head and 16 px clear of the content, so it sits evenly between the head's buttons and the first row of fields; a filter bar at the top of the page does not close up on it.

### Footer

The footer has a hairline above and centered text at 13 px in the tertiary text color: "OpenH2O", the About link, the source code link and, on a build that carries one, the version.

### Signed-out pages

The sign-in and account pages show the brand row centered above a flat card, which is a hairline frame. The mark is 36 px and the name 28 px, larger than the sidebar's. The Light | Dark switch is in their footer.

### Widths

Every direct child of `.app-content` stops at `--page-measure`, 1,600 px, and centers, so a page that does not name a width class still stops there. `.page-wide` gives the same width to a block that sits deeper. The page head pads its sides to the same measure (its `--head-measure`), so the title and the body share one left edge.

A narrower page names a width class on its body and the matching class on its head:

| Body class | Head class | Width | Used for |
|---|---|---|---|
| `.page-narrow` | `page-head--narrow` | 640 px | A very short form; only the Generate report page uses it |
| `.page-medium` | `page-head--medium` | 800 px | Most forms, and a short reading page |
| `.page-help` | `page-head--help` | 1,100 px | A help page of tables |

Each centers with `margin-inline: auto`. The demonstration strip and the as-of line take the same narrower width.

Only the map runs full width: its template sets `page-full` on the pane and `page-head--full` on the head. A page of wide tables does not opt out of the measure; its tables scroll inside `.table-scroll`.

The phone layout starts at 767 px and below. Other parts of a page switch at widths of their own, most often 1,100 px.

### Ids the scripts read

Keep these ids when changing the frame's markup:

- `sidebar-toggle`
- `sidebar`
- `global-search`
- `global-search-input`
- `global-search-results`
- `loading-bar`
- `toast-container`
- `oh2o-fb-open`, the Send feedback button

Keep `main-content` too: it is the target of the skip link.

## Components

### Panels and sections

- `.card-raised` is the house section. In the light theme it is open: a `--color-border` hairline above it, no frame and no fill. In the dark theme it is a filled panel (`--color-panel`) with a 1 px `--color-panel-line` outline and 4 px corners, and its fill reaches 8 px past its sides so its text keeps the page's left edge. Panels side by side stand 32 px apart in the grid. A `.budget-panel` outside a section is drawn the same way. It leaves 10 px above its title and no padding at the sides, so a table inside lines up with the title. Hover changes nothing on a plain panel. A panel that is itself a link turns its title `--color-link`, and a whole-card link (`.card-link`) takes the hover fill. The sign-in pages' panel keeps a full 1 px frame with 24 px padding.
- `.section-head` holds a section's title and, at the row's end, a note or an action, on one baseline, 10 px above the content. The title, `.section-header`, is 17 px (`--fs-h2`), weight 600, in primary text.
- `.card-inset`, alone or with `.card-raised`, is a block on the field color, `--color-field`, with no frame and 12 px padding. It holds references and secondary aids.
- `.content-section-label` is a section label in sentence case, 13 px, weight 600, in tertiary text.

Use a plain `.card-raised` to set a passage or a single figure apart. Use a `.budget-panel` row instead when the figure belongs beside the supplies, uses and balance equation. Do not draw a colored stripe down a left edge, and do not build an accent box for one page.

### Buttons

- `.btn-primary` is filled with `--color-primary-bg` and lettered in `--color-primary-ink`, weight 600.
- `.btn-secondary` is an outline in `--color-border-interactive` with no fill, in primary text, weight 500.
- `.btn-danger` has its outline and text in `--color-deficit`. Use it for buttons that void, remove or delete.

All three are 32 px high (`--ctl-h`), with 15 px text, 12 px side padding and 4 px corners (`--radius-md`). `.btn-sm` is 26 px (`--ctl-h-sm`) with 13 px text. Hover changes the fill, and the secondary button's outline turns tertiary. A disabled button of any kind is grayed by color, never by opacity: it takes the hover fill, no outline and tertiary text. The map's draw buttons (`.draw-btn`) and the feedback panel's send button (`.oh2o-fb-send`) are older and gray by opacity; do not copy them. `.row-end` right-aligns a row of action buttons with an 8 px gap.

### Fields

- `.form-input`, `.form-select` and `.form-textarea` sit on the field color (`--color-field`). Each has a 1 px `--color-border-interactive` outline and 4 px corners. Inputs and selects are 32 px high, and text is 15 px. Under the pointer the outline goes to the tertiary text color. A field Django marks `aria-invalid` has an error-colored outline. Focus is a 2 px `--color-focus` outline 2 px out.
- A label (`.form-label`) is 13 px, weight 600, in secondary text, 4 px above its field. Help under a field (`.form-help`) is 13 px tertiary text, at most 75ch wide.
- A select's arrow is `--select-chevron`, drawn in each theme's tertiary color. `.form-select--compact` sizes a select to its longest option, for a card's head.
- A file input is `.file-picker`: a secondary button that opens the dialog, with the chosen file's name beside it.
- `.radio-option` is a plain row with no tile. It holds the mark, the choice, and what the choice does on a quieter line under it. The chosen mark is filled in `--color-primary-bg`.
- `.input-suffix` is an input with its unit attached, such as an efficiency percent and "%".

### Filters

- `.toolbar-row` is the filter bar above a list's table. It has no panel of its own, no hairline and no padding. It bottom-aligns its controls with a 16 px gap, and filters pack to the start of the row. In a page stack it sits 14 px under what is above it (a map) and 12 px above the table. Its fields and buttons are 34 px high (`--ctl-h-bar`), and its labels are tertiary.
- A short filter is a row of radio buttons: `templates/partials/_segmented_filter.html` (`.segmented-filter`). A filter is short when it has five choices or fewer, counting All; a longer one stays a select.
  - The row is one outlined group 34 px high with 1 px dividers. Each choice is 32 px high in secondary text, and the choice in use is filled as the primary button is.
  - The radio stays in the tab order, and the arrow keys move the choice. Each choice sends the list's own request, so the results and the map follow.
  - Seven lists use it: wells, use areas, monitoring stations, points of diversion, water rights, sampling points and zones. `tests/test_segmented_filters.py` covers it.

### Status marks, counts and labels

- `.badge` is a 6 px dot and the word in the status color, 13 px, weight 600, with no fill and no outline. The badge draws the dot itself. `.badge-dot` is a class that restates that dot and keeps it with its word, so a mark never breaks between dot and word. `.badge-pill` keeps a mark on one line and at its own width (`flex: none`). The colors are:
  - `.badge-green`: `--color-supply`
  - `.badge-orange`: `--color-deficit`
  - `.badge-red`: `--color-error`
  - `.badge-blue`: `--color-blue-bright`
  - `.badge-teal`: `--color-accent`
  - `.badge-grey` and `.badge-gold`: `--color-text-secondary`
  - `.badge-amber`: `--color-warning`, for an estimate
- A count from an import preview or result ("12 to import", "Errors 3") is `.badge-count` with a color class. It is a chip 22 px high with 4 px corners and no dot. Its ink shows as a faint fill (`--chip-tint`) and outline (`--chip-line`).
- A label that is neither a status nor a count is `.badge-label`, such as a month, a report's kind or a source's name. It is 13 px tertiary text with no dot.
- A balance figure says how it was measured with `.kind-pill`, the word alone in its color, 13 px. Metered and Final are in `--color-supply`. Estimated and Provisional are in `--color-warning`. An unknown way is in tertiary text. A breakdown whose figure holds more than one way is `.budget-breakdown-group--kinds`. Each way in it is its own line on three tracks (name, word, figure), with the heading How measured over the word column.

### Messages

- A notice above a page or in a form is `.alert-info`, `.alert-success`, `.alert-warning` or `.alert-error`; a form's error box is `.form-error-box`.
  - It has a 1 px outline in the kind's line color and the kind's 16 px mark at the left.
  - The words are in primary text at 15 px. Corners are 4 px, with no fill and no stripe.
  - Info is neutral, success is the supply green, warning is the warning amber, and error is the error red.
  - `templates/partials/_messages.html` gives each Django message level its class, and `tests/test_message_kinds.py` checks it.
- `.toast` is a floating message at the bottom right. It sits on the float ground (`--color-float`) with a `--color-border-hover` hairline and shows the kind's mark (`.toast-success`, `.toast-error`). It appears by visibility, with no fade and no slide.

### Pop-outs and disclosures

- Two marks open a short explanation. Each is a 16 px circle with a hairline outline.
  - `.help-tooltip` opens `.help-text` above the mark on hover or keyboard focus. The text is at most 280 px wide. It is shown and hidden by visibility, so nothing fades. `.help-tooltip--end` opens from the mark's right edge, for a mark near the page's right side.
  - `.explainer-popout` opens `.explainer-panel`, at most 340 px wide, with a title, text and a link. `static/js/explainer-popout.js` places it, flipping it above or below the mark and keeping it inside the window.
- Both panels sit on `--color-float` with a `--color-border-hover` hairline and no shadow.
- A `<details>` summary draws its own mark, a 16 px chevron in tertiary text. It points right when closed and down when open; the two shapes swap, and nothing turns. Under the pointer the mark goes to primary text. The SVG mark `.disclosure-mark` is hidden.

### Empty lists and paging

- `.empty-state` sits at the left, on the ground where the first row would be. It holds a 20 px mark in tertiary text and one line of primary text at 15 px (`.empty-state-text`, at most 75ch wide). The action sits 12 px below.
- A list's paging sits under its table at the left, over a `--color-row-rule` hairline, in 15 px tertiary text. It is `.pagination-row` on the lists and `.ledger-paging` on the Use ledger, which adds a Rows per page control.

### Balance figures

- `.budget-panel` is the balance equation: Supplies minus Uses equals Balance. It is used on these pages:
  - the dashboard
  - the account, period, zone, point of diversion, water right and recharge site pages
  - the month's calculation page
  - a lab result
  - the site health page
  - the shared supply check

  The use area pane uses the `.statement-*` card instead.
- The panel is an open section with a hairline above. Inside a panel it has no hairline and sits under the panel's title. It holds one row of figure cells with the signs between them. `.budget-panel-row--four` is its fourth-cell form.
- Every figure, the result and the receipt's carried figure included, is one size, `--fs-fig`: 32 px, or 28 px in a window narrower than 1,600 px, weight 600, with tabular figures.
  - The figures shrink with the panel, to no less than 20 px, in a panel 700 to 950 px wide (`clamp(1.25rem, 3cqi, var(--fs-fig))`).
  - The label above a figure is 15 px secondary text.
  - The lead Uses figure is in the primary text color.
- Each figure's parts are short ruled rows beneath it (`.budget-breakdown-group`), at 13 px. The label is in secondary text and the figure in primary at 600, with a `--color-row-rule` hairline under each row. A breakdown whose labels are names goes under the row, full width, ruled off (`.budget-breakdown-group--under`).
- `.budget-panel-note` is a quiet line naming what the totals cover.

### The use area's Water use card

The card's classes are `.statement-*`.

- The water year's figures lead (`.statement-lead`), three or four across, with figures at 28 px.
- One line for each thing that is off sits under them, only when it applies (`.statement-notes`).
- The months follow in a `.data-table` whose foot is the year.
  - A month that rounds to 0.00 is an empty cell.
  - Month cells are rounded by largest remainder (`accounting.services.round_to_total`), so each column adds to the year exactly. The year is the exact sum rounded half up.
- Under the months is one Water balance line (`.statement-balance`): Supplies minus Uses equals Balance.
  - The figures are 19 px, and Supplies is in the supply green.
  - The balance is colored by its sign and never named.

### The calculation receipt

`.receipt-panel`, used with `.budget-panel` and `.budget-panel--centered`, holds the equation on the page titled Groundwater extraction (estimated). The page is shown for a month whose calculation left its remainder to groundwater: a use area with a well and no meter reading, once the month's crop ET has arrived.

- The panel has three rows, each read left to right as one step of the sum:
  1. Crop ET minus Effective precipitation equals ETAW.
  2. ETAW minus ETAW met by surface water equals ETAW met by groundwater.
  3. ETAW met by groundwater divided by Irrigation efficiency equals Groundwater extraction (estimated). This row appears only when the run has a groundwater extraction figure.
- The second and third rows open with the result of the row above as a carried figure (`.budget-seg--carried`). It is the same size as the other figures in its row, in secondary text, with its label in tertiary, and the figure stays in the row above as well. The receipt is set at most 1,150 px wide, left-aligned with the page head.
- Each row after the first has a `--color-border` rule above it, with 24 px of space above and below the rule.
- Each row lies on five tracks, `minmax(15rem, 0.8fr) auto minmax(0, 1.2fr) auto minmax(0, 1fr)`, in a panel at least 700 px wide. A subgrid puts a row's labels on one line, its figures on one and its captions on one, and each cell's parts start below the labels, figures and captions. Narrower than 700 px, each row's cells stack.
- The result cell (`.budget-seg--result`) has no fill and no band.

### The newer crop ET figure

`.crop-et-band` appears on the month's calculation page when OpenET now reports a different crop ET figure.

- It sets the newer figure beside sentences that say which figure the month is calculated from. The figure shows its label, value, received day and a `.kind-pill--provisional` or `--final` word.
- A visible button follows for a person who may act on it (`band.can_act`). The button opens `.record-correct-form--line`, with Reason, Accept and Cancel on one line.
- The band is the panel's first row on the receipt, with its sentences from the second column on. On the short month page (below) it sits under the Crop ET figure.

### The short month page

`.page-grid-month` lays out the short month page: the calculation page for a metered month, a no-well month or a month waiting for OpenET. It has two columns, 3fr and 2fr, 24 px apart and both one height. It becomes one column at a window 1,100 px wide or less, with `.receipt-short` first.

- `.receipt-short`, at the left, gives a headline, a lead sentence and the month's crop ET figure or supplies.
- `.month-ledger`, at the right, is headed `<Month YYYY> on the ledger`. It lists the month's entries in a table of Date, Amount and Water, or a line saying there are none.
- The small label Other months and the water year's name lead a `.jump-nav` below the ledger. It has one chip per month of the water year, in two rows of six from the year's first month.
  - The month on screen is `.jump-nav-current`, boxed in the accent and not a link.
  - A month with a calculation, or waiting for OpenET, links to its calculation page.
  - Any other month is `.jump-nav-none`, plain tertiary text.
  - A month outside every water year on record has no chips.

### Steps

- `.step-card`, `.step-number` and `.step-eyebrow` show an ordered sequence. Each step is a section with a 28 px hairline circle in secondary text, a tertiary step line, the title, the sentence and the link.
- The Water systems page (`templates/drinking/overview.html`) uses them, with an icon in the circle and the step's number in the step line.
- The methodology editor uses `.methodology-step` with a numbered mark. A step that is off is muted.

### Linked cards

- `.card-grid` with `.card-link` is a grid of linked cards, used in the footers of pages.
- A whole-card link is a control. It has a `--color-border-interactive` outline and no fill. Under the pointer it takes the hover fill and a tertiary outline.
- `.concept-panel-title` is the bold title line inside such a card.
- `.prose-link` is an underlined link inside prose.

### The layout rules

- `.form-grid` lays field groups on two tracks, 14 px between rows.
  - A field whose value is a sentence or a name spans both tracks (`.form-span-2`).
  - A one-line form, such as a step with no options, is `.form-grid--row`.
  - A form the width of the page uses four tracks, `.form-grid--four`, which become two at 1,100 px or less.
  - The `.form-grid` family is one column below 640 px.
  - Form pages usually sit at `.page-medium` with `page-head--medium`.
- One-control cards stay in a single column, as on the settings page and the wizard's two boundary cards. Two or three across at their content's height come out unequal.
- A record's fields across a wide card sit on `.field-grid-auto`, as many 280 px tracks as fit, never in two columns 700 px apart. The facility page uses it.
- `.tfoot-figures` on a footer cell that holds several figures lets them wrap. A `nowrap` sentence in a `colspan` cell sets a floor under every column it spans.
- A table whose rows hold fields to type in takes `.data-table--stack`: below 768 px each row is its own block, with no sideways scroll, and each cell's `data-label` names it. Meter readings uses it.
- A table wider than its card scrolls inside the card, never the page.
  - `static/js/table-scroll.js` marks each `.table-scroll` wrapper `data-overflow` on load, on resize and after every HTMX swap.
  - A wrapper that fits is `overflow-x: visible`, so `.data-table thead th { position: sticky }` pins to the document scroll.
  - A wrapper that overflows scrolls, and its first column stays put.
- On the demonstration data the dashboard's accounts table starts to scroll in a window of 1,400 px, and its Zones table at 1,320 px; both fit at every wider width, and at 1,280 px both scroll inside their sections, as a data table may. The canal tables on the demonstration's point of diversion 38 fit from 1,920 px down to 1,000 px; at 900 px the first of them scrolls. A site with longer names or more columns scrolls at other widths.
- A reference line is secondary. The receipt's meter reading line sits in the panel's note, `.budget-panel-note`, under the figures.
- A block's title carries the head's weight above its fields, as on the worksheet.
- The primary action sits after the statement that qualifies it. Download sits beside the no-filing sentence on the report, not above it.
- A detail map's one mark is sized for its band, not by the overview's zoom ramp.
- A sidebar label too long for the rail wraps to a second line (`.sidebar-link-text`).
- A code string wraps (`.text-mono { overflow-wrap: anywhere }`).
- A class a template names is defined (`.font-semibold`, `.text-primary`, `.row-clickable`).
  - `tests/test_template_hygiene.py` fails on a template class that no rule defines, unless its allowlist names it. Classes that start `js-`, `maplibregl-` or `htmx-`, and classes built in `{{ }}`, also pass.
  - Five names on that list have no rule: `help-letter-row`, `receipt`, `search-results-inner`, `mb-lg` and `mb-xs`.
  - A stale entry fails the test, and a new entry needs a stated reason.
- A status mark on a health card is one step larger than a mark elsewhere, 16 px, so the card's state can be scanned (`.health-grid .badge`).
- A source's own layer on a detail map is off until a person ticks its box.
  - OpenET's field outlines are a dashed `--color-entity-openet` line, with no fill and no label per field.
  - The box, "OpenET fields", is a second group in the map's toolbar beside Map and Aerial, unticked on every page load.
  - A credit chip at the map's bottom left names OpenET while the layer shows (`OH2O.mountOpenETFieldsToggle`).
- Every map draws the same thing the same way. The overview maps above a list, a record's detail map and the form maps take the Map page's system.
- A record's point is its kind's mark (`OH2O.addMarkLayer`, or `OH2O.markLayout` in the Map page's layer list), and no map paints a record as its own circle. The Monitoring page draws the station's triangle in its three freshness colors through `OH2O.addMarkLayer`'s `colorBy` option, so it too does not paint a circle of its own.
- A record's area is its role's fill and line, through `OH2O.addAreaLayers` and `OH2O.areaDefs`. Their paint comes from `OH2O.areaPaint`, so no map states a record area's width or opacity.
- A popup is built by `OH2O.popupHtml` (title, lines, links) and styled by `map-engine.css`.
- The card head's key takes the mark's shape (`.swatch-mark-<kind>`, `partials/_map_card_key.html`).
- A form map draws what is being drawn in the frame color at 0.15 fill, never gold. A placed pin takes the color of the kind being added.
- Older map code breaks these rules and is not to be copied:
  - the Map page builds its popups by hand
  - the add-a-well form's popup carries an inline style
  - the form maps draw the corners of a shape being drawn as their own circles
  - the add form's picked use area has its own width and opacity
  - the point of diversion and water right maps draw rivers and canals with their own width and opacity
  - the Monitoring page's data freshness map reads the CSS tokens and recolors itself
- The use area page is `.page-grid-field`: two columns, 3fr and 2fr, each a stack of cards at their content's height.
  - The Water use card, then the ledger, sit at the left.
  - The map at its own 380 px height, the Use area card, zones and wells sit at the right.
  - No card waits for a taller neighbor, and the map is never stretched.
  - The columns stack into one when the pane, `.pane-stack`, is 1,150 px wide or less.

The space between the content and the footer stays empty on a short page, and no layout fix fills it. `.app-shell` has `min-height: 100vh`, `.app-main` is a flex column and `.app-content` takes `flex: 1`. Together they keep `.app-footer` at the window's bottom. A footer that rode the content would float mid-page, and stretching a panel to meet a taller card would make an empty box.

Layouts whose columns already end level stay as they are. The home page's task tiles share one row. The well page's Construction section ends level with its right column. An empty card beside a table ends at its content (`.page-grid-2col--align-start`).

#### Map symbols

Every map has two buttons, Map and Aerial, and opens on Aerial: Esri's World Imagery photo with reference labels. Map shows a vector map that follows the page's theme. The dark theme shows the dark map (ground #0A0F14). The light theme shows the light map, OpenFreeMap's Positron in the light theme's paper colors (ground #EFECE4). A change of theme or of button while a map is open swaps the base without reloading the map or moving it.

The palette follows the background, whatever the theme. The aerial photo and the dark map take `OH2O.colors`, pale lines and labels, in either theme. Only the light map takes `OH2O.colorsOnLight`. Its darker shades are chosen so each line and mark reads at least 3:1 and each label 4.5:1 on its ground.

Every template writes its layers in `OH2O.colors`. `map-core.js` alone turns them into the palette on screen, repainting each layer from the paint as written. The map sets `data-map-base` ("light" or "dark") on its container, its parent and its card, so every key that reads a `--color-entity-*` token follows.

The table gives the colors as built. `tests/test_map_palette_single_source.py` keeps the CSS and JavaScript copies equal; the values themselves may change.

| Role | Token | Aerial and dark map | Light map |
| --- | --- | --- | --- |
| River | `--color-entity-river` | #4FA3E0 | #2F7FB8 |
| Canal | `--color-entity-canal` | #4FA3E0 | #2F7FB8 |
| Water name | `--color-entity-water-label` | #6AB4E8 | #205F8F |
| OpenET field outline | `--color-entity-openet` | #E7EEF2 | #161C21 |
| Boundary | `--color-entity-frame` | #E7EEF2 | #161C21 |
| Boundary casing | `--color-entity-frame-casing` | #0B121B | #F6F4EF |
| Management area | `--color-entity-management-area` | #F2CF5B | #8A6100 |
| Surface water service area | `--color-entity-service-area` | #5FD3A0 | #0E7A55 |
| Subbasin or other area | `--color-entity-other-zone` | #AEBBC4 | #5B6770 |
| Point of diversion | `--color-entity-pod` | #46B3C4 | #0B6F66 |
| Use area fill | `--color-entity-use-area` | #1B7FAF | #1B7FAF |
| Use area line | `--color-entity-use-area-line` | #3DB4E0 | #165F8C |
| Well | `--color-entity-well` | #E0A446 | #9A6A0C |
| Drinking-water facility | `--color-entity-drinking` | #A9DCFF | #2F86C4 |
| Recharge | `--color-entity-recharge` | #9B87F5 | #6E57D6 |
| Station, surface water | `--color-entity-station` | #C3CDD6 | #5F6B75 |
| Station, groundwater | `--color-entity-station-groundwater` | #D08A5E | #8F4F27 |
| Station, weather | `--color-entity-station-weather` | #9BD27E | #3D7A2A |
| Selection | `--color-entity-selection` | #F4F7F9 | #161C21 |
| Ring inside a filled mark | `--color-entity-mark-ring` | #F4F7F9 | #FFFFFF |
| No figure | `--color-entity-no-figure` | #8FA3AE | #6F828C |
| Crop ET class 1 | `--color-entity-crop-et-1` | #F3E6B3 | #F3E6B3 |
| Crop ET class 2 | `--color-entity-crop-et-2` | #B9DCA0 | #B9DCA0 |
| Crop ET class 3 | `--color-entity-crop-et-3` | #6FC3B1 | #6FC3B1 |
| Crop ET class 4 | `--color-entity-crop-et-4` | #2F97C1 | #2F97C1 |
| Crop ET class 5 | `--color-entity-crop-et-5` | #1B5AA6 | #1B5AA6 |

Each kind of point record has its own hue and its own shape, registered as the map image `mark-<kind>` (`OH2O.marks`):

- well: a 13 px circle
- point of diversion: a 13 px square
- monitoring station: a 14 px shape for what it measures (`datasync/measures.py`, from the station's own parameter codes): a grey triangle for surface water (stream gages, river stage, reservoirs), the downward triangle hydrogeologists draw for a water level, in earth brown, for groundwater, and a green cross for weather. A station whose codes the table does not know keeps the grey triangle. A map that colours its stations by how recent their data is (the Monitoring Stations list and the Monitoring page) keeps each station's shape in its freshness colour, and a station's own page draws its own mark.
- recharge site: a 15 px diamond
- drinking-water facility: a 21 px ring, which sits around the well's circle where the two share a place

Every filled mark has a ring in the mark-ring color over a casing in the frame casing color. No two kinds share a shape, and `tests/test_map_symbols.py` checks this. Only wells and a picked well's share lines are the well color.

Every map uses one set of area values (`OH2O.areas`):

- A use area is a use-area fill at 0.5 opacity at zoom 9, easing to 0.35 from zoom 12. Its use-area-line outline is 0.8 px at zoom 9, growing to 2 px at zoom 14.
- A recharge basin is a recharge fill at 0.3 with a 2 px recharge outline.
- A zone is a line with a clear fill, so it can still be clicked. A management area is a 1.25 px solid butter line over a dark casing 1.25 px wide on each side, a surface water service area the same in mint, and a subbasin or other area a 1.25 px solid grey line, and every zone line has round joins. A service area has no fill: its outline joins the use areas it serves, so a fill would only recolor them. A zone line is never dashed, because a dash breaks up over an outline traced from parcel corners, and never a ground color such as sand; the casing keeps the butter line clear of pale ground. Zone lines are at 0.9 opacity.

The Map page draws these other layers:

- The boundary is a 2 px frame-color line with one label inside it, in capitals, haloed in the casing color.
- Each zone type has its own row in the Layers panel: Management areas, Surface water service areas, Subbasins and Other areas. A row whose type has no zone is left out (`hideWhenEmpty`). Management areas are on when the Map page opens and carry their names; the other three are off. A service area's name shows at every zoom, in mint; a subbasin's from zoom 8; an other area's from zoom 11.
- Water is one blue, as the USGS US Topo specification draws it. Rivers are wider by stream order. A canal or ditch is the same blue at a small stream's width (1.2 px at zoom 9 to 2.6 px at zoom 16) dashed (`OH2O.CANAL_DASH`: 6 line widths of line, 3 of gap; the specification's three dots after each dash are left off), and its key in the Layers panel draws the same dash. Named canals show from the opening view; unnamed ditches from zoom 11. Every river and canal sits on a thin dark edge in the frame casing color, so it holds over the aerial. On the aerial and dark map rivers are partly see-through on low orders; on the light map they are drawn solid (`OH2O.solidOnLight`).
- Water names follow the line, keep to stretches that turn less than 25 degrees, and are set in blue italic (`OH2O.FONT_WATER`, the water-name color), the USGS convention for every water label.
- The aerial photo is toned back on every map (`OH2O.AERIAL_TONE`: saturation -0.3, top brightness 0.85), so the water and the records read over it. Crop ET tones it further while that layer shows.
- Drinking-water facilities and monitoring stations are off when the Map page opens. Monitoring stations have three rows in the Layers panel, one for each mark: Streams and reservoirs, Groundwater levels and Weather.

Crop ET is the only fill graded by value. It shades OpenET fields by crop ET in inches, per month or per water year. The five classes run from pale straw to deep blue (`--color-entity-crop-et-1` to `-5`), darker meaning more water used. The breaks in `OH2O.cropET.BREAKS` are fixed: 0 to 10 by 2 for a month, and 0 to 50 by 10 for a water year. A field with no figure is the no-figure gray (`OH2O.cropET.NO_FIGURE`), with its own legend entry, never one of the five classes. The layer sits under the panel section Crop ET, with the row Crop ET, OpenET fields. It exists only when OpenET figures exist, and it is off when the Map page opens.

No layer draws a source's links to its use areas when the Map page opens. A click on a well or a point of diversion adds them (`OH2O.mountSourceShares`):

- Its use areas are outlined in the selection color.
- A line in the source's color runs to each use area, labeled with its share as a percent.
- Other well, point and use area labels hide.
- The popup lists up to six use areas with their shares. It lists the first five (`OH2O.SHARES_SHOWN` = 5) and a line counting the rest when there are seven or more.
- `OH2O.placePopup` sets the popup beside the source and its use areas. The map moves to frame the group only when no side fits.
- A click elsewhere clears the pick.

#### Map controls

Every control on a map is opaque and sits on `--color-card` (the ground), with no blur, shadow or glow. Each has a 1 px `--color-border-interactive` outline, except the scale bar, which has a bracket instead. The button groups and the coordinates have 4 px corners; the Layers panel, the legend and a popup are square. Every control is 10 px in from the map's edge.

- Toolbar: top left, the Map and Aerial buttons (and tools) in a group 41 px high.
  - A button is 33 px high, with 13 px text at 600 in secondary text, and takes the hover fill under the pointer.
  - The button in use is filled as the primary button is.
  - Below 768 px, Reset, North and Measure show their icons only.
  - The coordinates readout sits under the toolbar, then the zoom and compass buttons, 35 px each.
- Layers panel: top right, 248 to 336 px wide.
  - Its title is 15 px at 600 in primary text, over a hairline.
  - Its sections have a heading in sentence case, 13 px at 600.
  - Each layer row is 28 px: a box, the layer's key, its name, and its count as a plain tertiary figure. A ticked box is the accent.
  - The panel scrolls inside when it is taller than the map allows, with a fade at its foot while more is below.
  - Below 768 px it starts closed, as one Layers button on the coordinates' line. The button opens and closes it. The map then opens on the whole area, and Reset returns there.
- Legend and keys: the legend sits at the bottom left, its height bounded by the map box.
  - A key (`.swatch-*`, `.swatch-mark-*`) takes the shape and the `--color-entity-*` token of its mark, so it follows the palette.
  - A key on the pale panel gets a 1 px dark casing on every side in the light theme, over the aerial or dark map, as the map draws those pale colors over a dark casing.
- Popup: a square hairline frame on the ground, with no colored edge and no tinted title.
  - The title is in primary text at 15 px, over a hairline. One line per fact in secondary text comes next, then its links in the accent above a hairline.
  - It sits above the map's own controls (z-index 20 against their 10), so a record picked near the toolbar keeps its title in view.
- Scale: a ruler in the bottom right corner, above the map data credit there (not the OpenET credit chip at the bottom left), drawn as a bracket in the primary text color. It is square, because its ends mark the measured distance.

### Tables that explain their numbers

The worked example is the dashboard's tables, in `templates/accounting/partials/_dashboard_content.html` and `templates/accounting/partials/_active_accounts_table.html`, styled by `.data-table--grouped` in `app.css`. The test for a table is that a reader can say from the layout what the numbers mean. Judge every rule on the whole page with the table in it. In every table:

- A column header is 13 px at weight 600 in tertiary text, in the case the markup has. It sits on the page's own ground, so rows passing under a pinned header never show through.
- A body row is 32 px with a hairline above it, and its text is 15 px in secondary text.
- The first cell sits flush with the panel's title, and the last with its right edge.

Rules 1 to 9 apply to every other table too.

1. Columns run in the order of the equation the page states. That order on the dashboard is the Supplies group, the Uses group, Balance, then the Groundwater budget group. A reader can say why the columns are in that order.
2. A group header names the sum, and its underline (`.th-group-label`) brackets exactly its own columns. The underline is 2 px and spans the group's figures. It is green (supply) for Supplies and gray (tertiary text) for Uses and any other two-column group. It is the accent for a group that starts a different kind of number (Groundwater budget, Canal losses).
3. The table has one wider gap and no line between the columns where the kind of number changes.
   - `.col-sep` sits on the first cell after the change, in both header rows, every body row but a divider row, and the footer.
   - The gap is at least 30 px (`--grp-gap`), or at least 17 px in a window narrower than 1,600 px.
   - The groundwater budget on the dashboard is an allocation on paper from a different framework. The gap keeps a reader from reading across it as one row of like quantities.
   - Balance has no gap before it.
4. A single-unit table states its unit once, in the card's subtitle, and on no column. The dashboard's subtitles say the figures are acre-feet (AF) for the water year. A table that mixes units keeps the unit on each column. Short leaf headers are what let the dashboard's ten-column tables fit a 1,440-pixel window.
5. A table has a footer only where its rows are addable, and the footer's label says what makes them addable (the accounts table's All N active accounts). The Zones table has no footer, because a use area can lie in more than one zone, and its subtitle says so. A totals row has a 1 px `--color-rule-strong` line above it and is set in weight 600, in primary text, with no band; `.tfoot-total` is its label.
6. Use one name per thing, and make each name match the panel above the table: Balance, never Net, and Total under the Supplies group. The word groundwater stays beside the budget columns, in their group header, Groundwater budget.
7. A table that holds two kinds of row, or a year's rows, says so once with a divider row (`tr.row-group`) left-aligned over the names. The divider is one line, 32 px, at 13 px and weight 600 in secondary text, with a hairline above and no band. It names the condition (a groundwater budget exists for the water year); the site's zone types stay out of it.
8. A lead panel takes the name of the thing it sums up (Water balance), and the operation stays out of the name.
   - Its result is the same size as the figures it follows from (`.budget-seg--result`).
   - The title's pop-out says where the supplies came from (the Use ledger entries) and where the effective precipitation and crop ET came from (the calculation runs).
   - A total's breakdown "by source" sits under its figure (Supplies by source).
   - A foot line names the population (Totals across the N active water accounts below) when the total covers less than the whole basin.
9. A two-word header that wraps stacks its second word centred under the first (`.th-stack`), and the same word has the same shape on every table. A header cell that spans both header rows is bottom-aligned, so every leaf-level word sits on one line. A spanning cell left centred sits half a line above its neighbours. The use area page sets Effective precipitation on one line, an older exception not to copy.
10. Retired.

Rules 10 and 16 keep their numbers. Rules 11 to 21 hold on every page that copies these shapes.

11. A lead panel holds more than one figure. The row carries its peers when the page's figure is a sum with nothing to set against it: the figure; what it is made of, which is the same rows the table below prints; and the most recent earlier water year that holds events, labelled Earlier water year, which is a peer and is never added in. The recharge site page does this in `templates/recharge/partials/_water_recharged.html`, included in `templates/recharge/partials/_detail_pane.html`, and `tests/test_recharge_site_page.py` checks that the earlier year is never added in.
12. A breakdown whose labels are names goes under the equation row, full width and ruled off (`.budget-breakdown-group--under`), as the water right page does with Recorded, by point of diversion in `templates/surface/partials/_water_right_detail_pane.html`. Word labels (Allocation, Carried forward) stay in the segment, as on the zone page (Available by source).
13. Two grouped tables side by side keep step by structure. Each water year has the same rows on both: a group header, the rows, and a closing row. Their head lines sit in one subgrid row (`.history-grid`), and the closing label stays on one line. A levels table's closing row prints the year's net change, and because a sum of closes is meaningless, the Close cell stays empty. The well page does this in `templates/wells/partials/_measurement_history.html`, included in `templates/wells/partials/_detail_pane.html`, and `tests/test_wells_measurement_history.py::test_each_water_year_of_the_depth_digest_closes_on_its_net_change` guards it.
14. A column header names the thing, in a word a reader would use. The meter's column is Pumped, and its meaning is said once, in the meter's facts line above the table (pumped is the change from the previous read). The level column is Change. Greek letters, abbreviations and an engine's own words stay out of headers. Three older headers do not follow this yet: Crop ET on the dashboard, ETAW on a point of diversion's page, and Amount (AF) in the import results.
15. The map on a form page is a landscape band above the form, at the record pages' 380px, with the form's cards two across under it. A map beside a form, at the form's height, comes out portrait and mostly out of view. `templates/infrastructure/add.html` follows this, and `tests/test_views.py::TestAccountGridOnWellsAndAddPage::test_add_page_map_is_a_landscape_band_above_the_form` guards it.
16. Retired.
17. A card's subtitle is one short sentence saying what the card holds, without a story. The well page's history card says "Meter reads and depth to water are grouped by water year." This agrees with copy rule 15 in `WRITING.md`.
18. A grouped table's bracket header sits centred over its bracket, on every page (`.data-table--grouped th.th-group-label`). The bracket is the group's extent, and the word balances it from the middle. `tests/test_template_hygiene.py::TestGroupedTableBracketHeaderIsCentred` guards this.
19. Every overview map sits under a card head (`.map-card-head`, from `partials/_map_card_head.html` or the stations pages' own `datasync/partials/_stations_map_card_head.html`) that counts what the list counts, with the key on the same line, and `tests/test_overview_map_card.py` guards it. Each mark on the map carries an always-on label that yields when it collides. `text-allow-overlap` stays off for these labels, because overlapping labels cannot be read. The map follows the list: `OH2O.followResults` filters it to the list's pks on every swap and keeps each layer's own geometry filter, and a coordinate the reader types stays as typed under the cursor.
20. A line listed under a row is `tr.row-listed`, its first cell indented one `--space-xl` (32 px). The production year table lists a facility's record this way under a month whose source holds several. Tables have no stripes.
21. A table with a `.col-sep` gap is one even grid.
    - Every column hugs its content. Number columns take `width: 1px`, which lets them shrink to their figures; it is not a set size. Spare width becomes equal gaps between columns.
    - The nearest figure on each side is at least half of it from the gap's middle: 15 px, or 8.5 px in a window narrower than 1,600 px (`CLEAR` in `static/js/table-rule.js`, read from `--grp-gap`).
    - A bracket's underline spans exactly the figures it brackets, and its label is centered on it through `--bracket-l` and `--bracket-r`.
    - A `.th-stack` header stays stacked at every width.
    - Leave column widths to the CSS and `static/js/table-rule.js`, which writes each cell's padding. Only four widths are set:
      - the dashboard tables' first column (Zone, Account) has a 146 px minimum
      - an account's or zone's number link has a 118 px minimum, so the names beside it line up
      - the shared supply check's first column is 50%
      - canal headers are 9rem
    - `make table-check` measures this at 1,024, 1,440 and 1,730 px. Checking table balance in `scripts/README.md` says how to run it.
