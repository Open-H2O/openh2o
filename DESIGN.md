<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Design System

OpenH2O has a dark theme and a light theme. Its design tokens (colors, spacing, corners and the sizes of the frame around each page) are in `static/css/tokens.css`, the authority this file mirrors; the page measure and the zoom are in `static/css/app.css`. The rules for the words on screen are in [WRITING.md](WRITING.md).

## What a finished page is

A finished page is balanced, is filled out logically, and looks right at a viewport 1,730 pixels wide to a reader who knows nothing of the plan behind it. This is the acceptance test for every visual change, and it comes before every other rule in this file. Read it before you change anything on screen.

1. The page is the unit of acceptance. A component that sits well on its own can still leave its page wrong. For example, a card that sits well beside a table leaves a quadrant of dead space beside a short one. Judge every page your change touches as a whole page.
2. Judge every page at a viewport 1,730 pixels wide, in both themes. At that width the sidebar (212 px) and the two side margins (28 px each) leave the content 1,462 px wide. The standard width, `--page-measure`, is 1,600 px, so a page reaches it only in a window wider than about 1,870 px, where the column stops and centers with even margins. `make table-check` measures the tables on a sample of pages at 1,024, 1,440 and 1,730 px.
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

The theme is the `data-theme` attribute on `<html>`. `:root` in `static/css/tokens.css` holds every token with its dark value, and `html[data-theme="light"]` in the same file sets the light value of every `--color-*` token except the map palette (`--color-entity-*`). The map palette and the data ramps keep one value in both themes.

The Light | Dark switch (`templates/partials/_theme_switch.html`) sits in the top bar, and in the footer of the signed-out pages. A pick is kept in this browser under the localStorage key `oh2o-theme`. A page follows the computer's own light or dark setting (`prefers-color-scheme`) when there is no pick, and keeps following it if that changes. Without JavaScript the page is dark.

The first script in `templates/partials/_head.html` sets the theme before the page paints, so a page never flashes the other theme. Two pages load no theme script and stay dark whatever the reader picks: the server-error page `templates/500.html` and the outage page `error-pages/503.html`.

### Grounds

The ground is the one background color a page sits on. A plain panel's fill at rest is the ground too.

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-base`, `--color-nav`, `--color-tile`, `--color-card` | #10161D | #F6F4EF | The ground |
| `--color-field`, `--color-inset` | #0A0F14 | #FFFFFF | A field to type in; a `.card-inset` panel |
| `--color-float`, `--color-elevated` | #18212B | #FFFFFF | Most opaque things that float over the page, such as a menu or a pop-out |
| `--color-hover` | white at 6% | the text color at 6% | Hover |

### Text

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-text-primary` | #E6EBEE | #161C21 | Body text, headings, the page title |
| `--color-text-secondary` | #B3BEC6 | #39424A | Form labels, sidebar links, the demonstration strip's sentences |
| `--color-text-tertiary` | #8494A0 | #576169 | Field and card labels, notes, the page head's description, sidebar section titles, the footer of a page in the frame |

Body text is plain, left-aligned prose. Do not reach for a color to emphasize a passage.

### Rules and outlines

| Token | Dark | Light | Named for |
|---|---|---|---|
| `--color-border` | white at 13% | #D9D4C9 | A section's rule and a panel's frame |
| `--color-row-rule` | white at 7% | #E5E1D7 | The rule under a table row |
| `--color-rule-strong` | white at 34% | #6F767B | The rule above a total |
| `--color-border-interactive` | white at 34% | #8F897D | A control's outline; keeps a 3:1 boundary against the ground (WCAG 1.4.11) |

Use `.data-table` for a new table; it draws its own rules, its rows with `--color-border` and its totals with a 2 px `--color-accent-muted` line. It reads neither `--color-row-rule` nor `--color-rule-strong`.

### Accent and focus

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-accent` | #46B3C4 | #0B6F66 | The logo, the bar beside the current page's link in the sidebar, links in body text, a data table's column headers, section labels and most keyboard focus rings, among other uses |
| `--color-focus` | #7FD6E3 | #0B6F66 | The focus ring on the search field, on the top bar's Settings, Sign out and Sign in links, and on the skip link |

### The primary button

The primary button reads its own tokens, not the accent and not gold. It is a light button in the dark theme and a dark button in the light theme.

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-primary-bg` | #EDF1F3 | #161C21 | The fill |
| `--color-primary-ink` | #10161D | #F6F4EF | The text |
| `--color-primary-hover` | #FFFFFF | #39424A | The fill on hover |

One older button, Record as filed at state on a report's page, overrides these with a green fill. Do not copy it.

### Gold

`--color-gold` (#D9A650 dark, #8A610F light) marks the Demo chip in the demonstration strip. An estimated reading's pill, a warning and a stale station read `--color-warning`, which holds the same two values. Gold marks nothing else. The small DEMO marker beside a record is gray on purpose.

Some older components break this rule. Do not copy them:

- the `.badge-gold` pills, among them an open period, an administrator and a pending use area
- the Home page's task icons
- a checked radio option's tint
- the `.text-gold` class

### Lead figures and status

Print a page's lead figure in the text color or in its status color, never gold. Meaning comes from the status colors: supplies are green, uses stay in the neutral text color, a deficit or negative balance is burnt orange, and red is only for a hard error.

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-supply` | #62BF87 | #2F7A2B | Supplies |
| `--color-deficit` | #E38B48 | #AE4A0A | A deficit or a negative balance |
| `--color-error` | #EE8C8C | #B3261E | A hard error |

### Blue

| Token | Dark | Light | Used for |
|---|---|---|---|
| `--color-blue-bright` | #3DB4E0 | #165F8C | The record links in a data table (`.data-table-link`) and the blue status chips, among a few other uses |
| `--color-blue` | #1B7FAF | #124E74 | A blue pill's outline, among a few other uses |

Use `--color-blue-bright` for small text: it is the one of the two that is readable at that size in both themes.

### Hover and keyboard focus

Hover and keyboard focus change color only, never geometry, and nothing moves. Older components that break this rule, not to be copied, include these:

- `.card-raised`, `.dashboard-card` and `.home-task-card` glow on hover; the glow is what not to copy, and `.card-raised` is still the panel to use
- a toast slides in
- a disclosure's chevron turns
- the station sync toggle's knob slides

### Map palette

The map has a palette of its own, the `--color-entity-*` tokens. `OH2O.colors` in `static/js/map-core.js` holds the same names and values for the JavaScript, and `tests/test_map_palette_single_source.py` fails when the two disagree. Wells are gold circles on the map, but `--color-entity-well` (#E0A446) is a value of its own, so a change to `--color-gold` repaints no well. The section Map symbols lists each mark.

### Data visualization

`static/css/tokens.css` defines three OKLCH tonal ramps of 8 stops each (100 to 800), 24 stops in all:

- Furnace Orange (hue 50)
- Reservoir Blue (hue 200)
- Forest Teal (hue 145)

The ramps are a published range: a chart takes a stop when it needs one, so keep a stop that nothing reads. The pages read `--furnace-400` and `--furnace-500` for form and upload errors, and `--forest-400` and `--forest-500` for success marks and the station sync toggle, among a few other uses.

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
- The outage page `error-pages/503.html` requests no stylesheet or font and shows the computer's own font.

The full stack is `"Inter", system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif`. Numbers and identifiers use the same face with tabular figures (`tabular-nums`), never a separate monospace; `--font-mono` is the same stack.

### Font files

`Inter-latin-variable.woff2` (73 KB) holds the Latin characters, and `InterVariable.woff2` (352 KB) is declared for every other code point. Their declared unicode ranges do not overlap, so a page holding only Latin characters fetches only the small file. The full file loads when a page holds a character outside that range, such as a check mark or a triangle.

`scripts/font_coverage.py --range` and `--range-rest` print the two ranges from the Latin file. Regenerate both if that file changes.

### Sizes

The frame's type sizes are three tokens:

| Token | Value | Used for |
|---|---|---|
| `--fs-xs` | 12.5px | A section title in the sidebar, the footer |
| `--fs-sm` | 13.5px | A sidebar link, the top bar, the page head's breadcrumbs and description |
| `--fs-h1` | 21.5px | The page title, weight 600 |

`--content-zoom` in `static/css/app.css` scales the content pane (`.app-content`). It is 1, so the sizes in the stylesheets are the sizes on screen. It is the one setting to change if the text should grow.

Body prose runs at 65 to 75 characters a line.

## Elevation

Use no shadows and no glow. Hierarchy comes from rules, type and space on one ground. Every shadow token (`--shadow-raised`, `--shadow-pop-sm`, `--shadow-pop-lg`, `--shadow-inset` and the rest) is `none`.

A one-color ring drawn with `box-shadow`, such as a form field's focus ring, is a line and not a shadow.

Older exceptions, not to be copied:

- the hover glow on `.card-raised`, `.dashboard-card` and `.home-task-card`
- the glow on the map legend's `.swatch-dot`
- the blurred text shadow on the map's scale bar

## Border Radius

| Token | Value | Used by |
|---|---|---|
| `--radius-sm` | 4px | Small parts (a chip, a swatch) and `.badge` |
| `--radius-md` | 4px | Among others, the buttons (`.btn-primary`, `.btn-secondary`), the form fields, the search results menu (`.global-search-results`), the station sync toggle, and some older cards (`.dashboard-card` and `.home-task-card` among them), map frames and pop-ups |
| `--radius-lg` | 0 | A panel, which is square |
| `--radius-xl` | 0 | Kept for the largest surfaces; no rule reads it |
| `--radius-pill` | 100px | Status chips |

The names stay separate where the values match, so that one line in `static/css/tokens.css` can move one kind of corner.

A new status chip takes `--radius-pill`, never a literal. `.badge` on its own reads `--radius-sm`; `.badge-pill` makes it a pill. `border-radius: 50%` is a circle (status dots, the data-freshness pips, the map legend's swatch dot) and needs no token.

`tests/test_radius_drift.py` reads every `border-radius` in `static/css/app.css`, `static/css/map-engine.css` and the templates. It fails on:

- a value that does not read a token and is not `50%` or `0`
- a literal `0` outside those two stylesheets
- a `0` without the words "Deliberately square" in a comment on its line or in the six lines above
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

The frame adds `--gutter`, the page's side margin: 28px, or 24px in a window narrower than 1,600 px. The page uses `--space-md`, 16px, in place of `--gutter` at 767 px and below.

## The frame

The frame is what every page built on `templates/base.html` sits in: the sidebar, the top bar, the page head, the demonstration strip and the footer. Nearly every signed-in page has it, and so do Home, About and the demonstration sources page for a visitor who has not signed in. The sign-in, sign-up and password-reset pages, the choose-a-password and sign-out pages, and the error pages 500 and 503 do not.

### Sidebar

The sidebar is 212 px wide (`--side-w`), on the ground, with a hairline on its right.

The brand row is 48 px high, the same as the top bar. The mark is the half-full drop, an inline SVG drawn in `currentColor`, which is the accent here, at 22 px. The wordmark follows 8 px after it in Inter 700 at 17 px, letter-spacing -0.01em, with "Open" in the text color and "H2O" in the accent.

- Section title: 12.5 px in the tertiary text color.
- Link: 13.5 px in the secondary text color, at least 28 px high (a long label wraps), with a 16 px icon at stroke width 1.6 in the tertiary color.
- Current page's link: the primary text color at weight 500, with a short accent bar (2 by 14 px) at its left edge, no filled background and no shadow.

The module entries and their order come from `core/modules.py`. Home, the Help pages, the grayed Reports entry and Send feedback are written in `templates/partials/_sidebar.html`. `lit_entry` in `core/modules.py` decides which link is the current page's. `tests/test_sidebar_lighting.py` and the sidebar goldens (`tests/test_nav_golden.py`) hold the entries and the lit link in place.

The toggle in the top bar (`#sidebar-toggle`) narrows the sidebar to a 56 px rail of icons and back. The sidebar starts off screen in a window of 767 px or less, where the toggle opens the full 212 px sidebar over the page.

### Top bar

The top bar is 48 px high (`--top-h`), on the ground, with a hairline underneath. The sidebar toggle and the search field are at the left; the search field is 410 by 30 px, on the field color with a control outline. These are at the right, 16 px apart:

- the Light | Dark switch
- Settings, for an administrator, or for everyone when roles are off
- the signed-in email, in the tertiary text color
- Sign out, or Sign in for a visitor who has not signed in

### Page head

The breadcrumbs come first. They do not print the current page, because the title names it. The title follows at 21.5 px, weight 600, with a status pill beside it when the page has one. The page's description, at 13.5 px, sits on the title's line when at least 40 characters of it fit there, and below the title when they do not. The page's actions sit at the end of the row.

The head has 12 px above and 10 px below, with no rule and no fill. It has 8 px above and below in a window of 767 px or less, where the description always sits below the title.

### Demonstration strip

Every page in the frame shows the strip (`.demo-notice`) under the page head on a site holding the demonstration data. It is one line on a wide window, not a card: a Demo chip and three short sentences. The chip is a pill, gold text on the gold tint at 12 px. The sentences are 13 px in the secondary text color, with their bold words in the primary color. The strip has 5 px above and below, and 8 px before the content.

### Footer

The footer has a hairline above and centered text at 12.5 px in the tertiary text color: "OpenH2O", the About link, the source code link and, on a build that carries one, the version.

### Signed-out pages

The sign-in and account pages show the brand row centered above a flat card, which is a hairline frame. The mark is 33 px and the name 25.5 px, one and a half times the sidebar's. The Light | Dark switch is in their footer.

### Widths

Every direct child of `.app-content` stops at `--page-measure`, 1,600 px, and centers, so a page that names no width class still stops there. `.page-wide` gives the same width to a block that sits deeper. The page head pads its sides to the same measure (its `--head-measure`), so the title and the body share one left edge.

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

- Cards: `.card-raised` is at rest a square hairline frame filled with the ground's color: a 1px border, a `var(--color-card)` background, which is the ground, and `--radius-lg`, which is 0. On hover its fill changes and it glows; do not copy the glow to anything else. Add `.card-inset` beside `.card-raised` on the same element for references and secondary aids; it fills the panel with `--color-inset`, the field color (#0A0F14 dark, #FFFFFF light). `.card-inset` alone is only the fill, with no frame and no padding.
- Form inputs: .form-input, .form-select, .form-textarea utility classes
- Tables: .table-scroll wrapper for horizontal overflow
- Toolbar: `.toolbar-row` for the filter bar above a table: it bottom-aligns its
  controls with a 16px gap. `.row-end` is the other one: it right-aligns a row of
  action buttons with an 8px gap. Filters pack to the start of the row; actions pack to the end.
- Empty states: SVG inline icons with secondary text
- Toasts: HTMX-driven notifications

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
- Wells: gold circles, 13 px, `--color-entity-well` #E0A446, `OH2O.marks.well`. Only the wells
  and a picked well's share lines are gold.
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
