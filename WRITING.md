<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Writing Rules

## Casing convention

Write UI labels, eyebrows, section headers, data-table column headers and disclosure triggers in sentence case: "Account balance", not "ACCOUNT BALANCE". The convention governs the text written in the markup.

The one label CSS sets in capitals is the group names in the top bar's search results (`.search-group-label`).

The map's own layout sets the boundary's name in capitals on the Map page (`text-transform` in `templates/geography/map.html`), as the base maps set some place names. Map and legend labels follow map convention and are outside this rule.

Two kinds of label take Title Case:

- A breadcrumb crumb or back link names its destination page in Title Case ("Back to Sample Results").
- A filter select's default option is in Title Case ("All Statuses").

## Copy rules

These are the house rules for the words on screen. They apply to the whole platform, in every module. A rule belongs here only when a measured instance stands behind it.

Two test files hold the checks shared across modules: `tests/test_platform_readability.py` for the whole platform, and `tests/test_drinking_readability.py` for the drinking module.

Each rule keeps its number and heading. Other files and tests cite the rules as "copy rule 9" and the like, so do not renumber or retitle them.

### 1. Casing

Follow the casing convention above. It covers labels that OpenH2O writes. A name that someone else owns falls under rule 2.

### 2. A published identifier keeps the publisher's own casing

Write a state or federal identifier exactly as its publisher writes it, even where that goes against sentence case, because it is a proper name.

The source file decides the spelling. California's SDWIS4 file, `data/merced/drinking/merced_lab_results_3yr.tab.gz`, heads its column PS Code. So write PS Code in prose, in field labels and in placeholders alike.

The same applies to PWSID, ELAP and MCL. ID is capitalized in both prose and labels.

`tests/test_platform_readability.py` checks the casing of ID.

### 3. American spelling in anything a reader sees

Use American spelling in rendered text. Rendered text includes:

- page copy
- labels
- `help_text`
- strings in Python that reach a screen, such as those in `drinking/provenance.py` and `drinking/glossary.py`

Template comments and code comments are outside this rule. `tests/test_platform_readability.py` checks it.

### 4. One name per thing, module-wide

Give one object one name across all the screens of a flow. Change one of an object's two names to match the other.

A control that opens a named page carries the page's name. For example, a button reading "View all sampling places" may not open a page titled "Sampling points".

### 5. Expand an acronym at its first appearance in prose on each page

Expand an acronym once per page, in prose, at its first use. For example: "the state's Groundwater Ambient Monitoring and Assessment Program (GAMA)". After that, use the acronym alone on the same page.

Do not expand an acronym in these places, which all stay short:

- a `{% source_label %}` citation
- a field label
- a `th`

The reason is in the docstring of `drinking/provenance.py`: the source labels "render inline beside a section header, not as body copy". A six-word expansion in a two-column field grid breaks the grid a reader scans.

The name of a file layout stays as it is, unexpanded. For example, SDWIS.CSV names the layout in the Division of Drinking Water's data dictionary, so write it that way.

### 6. Prose measure

Keep body prose to a measure of at most 75ch. DESIGN.md, "Typography", gives the body line length as 65 to 75ch.

### 7. No emphatic filler

Remove the intensifier and keep the fact. "…arrives with no coordinates at all" says no more than "…arrives with no coordinates", so write the second.

### 8. An empty state states the fact and stops

An empty state may say what the thing is and what to do next. It may give a cause only after you have counted the rows the cause holds for.

### 9. A message an operator reads may not name a database column

An error or status string that reaches a screen is copy. Every rule above applies to it, and it does not name a database column.

Developer vocabulary includes field names, model attributes and payload keys. Its place is a log line, an exception attribute or a docstring.

Such a string may also be raised in Python, outside a template. Rule 3 applies to it there too.

Split the two audiences. `str(exc)` is the operator's sentence, and an attribute and the log line carry the key. `UnmappableFacility` in `drinking/envirofacts_mapping.py` works this way: its message says "state-assigned facility ID", while its field attribute holds "state_facility_id".

A test that checks such a message must require the readable wording and forbid the field name.

### 10. Multi-line template comments use `{% comment %}`

A template comment longer than one line uses `{% comment %}`. The other forms fail:

- `<!-- -->` ships to the browser.
- `{# #}` closes at the end of its line, so its second line onward renders as page text.

`tests/test_template_hygiene.py` checks this rule.

### 11. Explain the software and the data conventions, never the water

Screens explain OpenH2O's software and its data conventions. A screen never explains water.

The people who read these screens are anyone who keeps water records, anywhere in the United States. They include engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators. They already know water: what a well is, what a canal does, what evapotranspiration means. A sentence that explains a water term talks down to that reader. It also tells them the software does not know who uses it.

Ask whose domain a word belongs to when you decide whether it needs explaining. Difficulty and length are beside the point, so this rule is neither "no jargon" nor "keep it short". A hard software word gets explained. An easy water word does not. Naming a well is the platform's job, and explaining what a well is breaks this rule.

A screen may explain three kinds of thing:

1. OpenH2O's own coined concepts, such as Allocation Ceiling, Use Area, Water Account, Management Zone, Ledger Entry, Closing Balance, Health Check, ET-Demand Allocation, Methodology / Calculation Plan, Monitoring Station and Recovery Horizon. These are software invented here, so the reader cannot know them, and the platform defines them.
2. Agency and program names, such as GEARS, CalWATRS, SGMA, GSA, GSP, CDEC, CIMIS, USGS, OpenET, EPA and DDW. These are filing conventions.
3. Codes and abbreviations inside data OpenH2O did not author, such as EPA's STBY, DST, RAW, GAC, IX and NO3, and DDW's analyte codes. A federal record is shown as published, and the reader needs the key to it.

All three kinds are listed in `ALLOWED` in `core/domain_vocabulary.py`.

Expand a code when you decode it, and describe nothing about the thing it names. GAC expands to "Granular activated carbon." and the entry ends there. A made-up example of the fault is "A filter that removes organic chemicals". That line explains treatment to the person who runs it.

A filing clause gets cut too, because the decoding stops at the name with no exceptions. LCR is "Lead and Copper Rule." and nothing after it, so a clause on what the regulation makes a system sample also comes out. The rule has no exceptions because one rule is something anyone can follow and a test can hold. A judgment made entry by entry gets made differently by the next contributor.

Here is a worked example. The facility panel shows "Well", the Division of Drinking Water's label for that facility type. The fault is a second line under that label:

> Well
>
> A drilled well. Water comes up out of the ground here.

The label is the data convention. The second line is the fault. The fix is to delete the second line, because the label above it already says what the reader needs.

Never write a test that requires a description of water on a page.

Operator documents follow the mirror of this rule: an operator document defines an infrastructure term before using it, and `tests/test_operator_vocabulary.py` checks that.

`tests/test_domain_vocabulary.py` enforces this rule against the term list in `core/domain_vocabulary.py`.

### 12. One vocabulary of water

Each water quantity has one name, and every screen uses that same name. The table below gives one row to each quantity or group of related quantities, under four columns: Term, Means, Computed as and Never called.

This rule and rule 11 hold at once. Rule 11 holds that the reader already knows what evapotranspiration is. This rule holds that the reader still cannot tell which of three quantities "consumptive use" means unless every screen means the same one. Both rules allow a sentence such as "this column counts metered and calculated pumping", because that sentence states a data convention.

The test for this rule reads the table below. Leave the two HTML comments around the table in place, because the guard finds the table by them.

A Never called cell holds one or more entries in the form `` `phrase` in `templates/<dir>/` `` or `` `phrase` anywhere ``. An entry may name several phrases and several folders, joined by commas or "and", and then forbids each phrase in each folder. The cell holds the words `no gated phrase` instead where the misuse is a concept and not a string. Matching is case-sensitive, exact and word-bounded. So `Surplus`, a badge word, is a hit, and `text-surplus`, a CSS token, is not.

The Computed as cell names the function or field that already produces the number. The table asks for no new calculation.

The test for this rule is `tests/test_water_vocabulary.py`.

<!-- vocabulary: begin -->
| Term | Means | Computed as | Never called |
|---|---|---|---|
| **Crop ET** | The crop's evapotranspiration for one field and month, OpenET's satellite estimate. Gross, before effective precipitation. The headline use figure on the dashboard, the account page, the field page, the help pages and the glossary. | `consumptive_use_gross` = sum of `CalculationRun.gross_et_af` | `crop water use`, `Crop water use`, `Consumptive use` and `consumptive use` in `templates/help/`, `templates/accounting/` and `templates/parcels/` |
| **ETAW** | Evapotranspiration of applied water: crop ET minus effective precipitation, for one field and month. OpenH2O assigns it first to surface water, up to the delivery times the field's irrigation efficiency, and the rest to groundwater. Written "ETAW" on every screen; the glossary expands it. | `consumptive_use_net` = sum of `CalculationRun.net_consumptive_use_af` | `net consumptive use` and `Net consumptive use` in `templates/help/`, `templates/accounting/` and `templates/parcels/` |
| **Supplies** | Water that reached the field in the period: surface water delivered, groundwater extraction, effective precipitation. Never a credit, an allocation, or paper of any kind. Every screen adds the same groundwater figure. The dashboard and account pages list the canal water and the pumped water the crop did not take up under Uses as Infiltration of applied water. The field's mass balance (`parcel_mass_balance()`, not printed on any page) has a term of the same name, which counts every delivery in the period less the crop's use of it, and the pumped water on an estimated field only. | dashboard and account pages: `consumptive_use_balance()`, where `supplies.groundwater` = `charged_groundwater(qs)` (extraction) and uses = `consumptive_use_gross` + `water_not_consumed`; the field page lists them by month (`parcel_water_use_months()`) and adds them in its Water balance line with the account page's figures (`parcel_consumptive_balance()`), and `parcel_mass_balance()["inputs"]` = `surface` + `precip` + `gw_recovered`, where `gw_recovered` = `_balance_dict(billable)["usage"]` (extraction) | no gated phrase |
| **Groundwater use** | What the groundwater budget is spent by, and the groundwater figure every Supplies column adds: groundwater extraction, never ETAW met by groundwater. A negative row counts when it is typed groundwater, is a `calculated` row, or is a `meter_reading` row without a water type. A `calculated` row charges the extracted figure its run stamped, or its recorded amount when the run stamped none; every other counted row charges as recorded. A hand entry or upload without a water type does not count. Never "consumptive use", and never "pumped" when the number also holds canal water. | `charged_groundwater(qs)`, read as `_balance_dict(...)["usage"]` and as `consumptive_use_balance()["groundwater_charged"]`; `consumptive_use_balance()["supplies"]["groundwater"]`; the rows are those `_groundwater_rows()` selects | no gated phrase |
| **Allocation** | Paper. A zone's ceiling for one water type in one period; an account's pro-rated share of it. A groundwater allocation and a surface allocation are managed by different agencies under different law and are never added. Never a supply. | `AllocationPlan.allocation_acre_feet`, filtered by `water_type` | no gated phrase |
| **Remaining** | The allocation left after use of the same water type. It is, for a water account's groundwater, the account's allocation plus its credits for the water year, less groundwater extraction. A credit can be negative, which is water owed. It is, for a zone's groundwater, the zone's allocation plus its carry-over from last year, which can be a debt, less groundwater extraction. An account's carried-forward credit is not the zone's carry-over but a separate credit row: the account adds credits only, and the zone adds carry-over only. It is, for surface water, the zone's surface allocation less what was delivered, with no credits or carry-over. Never "allocation minus consumptive use", and never allocation minus ETAW met by groundwater. | Account groundwater: `remaining` = `allocation` + the sum of `AccountCredit.amount_af` for the water year, groundwater type (origins `carried_forward`, `managed_recharge`, `canal_seepage`), minus `used`. `allocation` is the account's acre share of each zone's groundwater allocation, or an even share by count when the zone has no acres. `used` is `account_consumptive_balance(...)["groundwater_charged"]`, which charges a calculated row at its run's extracted figure, or at its recorded amount when the run stamped none. `allocation` and `remaining` are `None` when no zone of the account has a groundwater plan, and a template shows a dash. Zone groundwater: `zone_groundwater_budget()` returns `remaining` = `available` minus `used`, and returns no `remaining` when the zone has no groundwater plan. `available` is the allocation adjusted by the zone's signed `AllocationCarryover` row of origin `allocation_carryover`; the pool rows in that table are left out. A debt is added at full size. The budget passes the default `depreciation_rate` of 0, so no depreciation applies on this path and a surplus is added in full. The result is rounded to 4 decimals. Here `used` is the zone's groundwater extraction. Surface: the zone's allocation minus delivered, with no credit rows. | `Allocation minus estimated consumptive use` and `Allocation minus usage` anywhere |
| **Credit** | Paper or banked water on a field's ledger: an allocation entry or a managed recharge entry. Stored positive. Never a supply, and never part of the field's water balance. | `source_type in ("allocation", "recharge")`, `amount_acre_feet > 0` (the `parcelledger_supply_rows_positive` constraint) | no gated phrase |
| **Delivered** | Surface water the ledger records as reaching the field in the month, from the site's own record: a meter at the gate, or the ditch tender's estimate. Where only the canal total was recorded, the field's figure was divided up from what was left of the canal total after canal losses and the other fields' own deliveries. Its ledger row says how it was divided. Stored negative by the ledger's convention (water leaving its source). Never "debits", and never "usage" in a footer that also holds credits. Never the figure the calculation subtracts: that is the delivery times the field's irrigation efficiency. On a point of diversion's page, a point that does not serve a field shows what is left after canal losses as Delivered to its recharge site, or Not delivered to a use area. That figure is `CanalMonthLoss.unserved_af`: it is not a ledger entry, is on no field and is not credited to anyone. | `surface_diversion` rows, magnitude; on the run, `CalculationRun.surface_delivered_af` | `debits` in `templates/accounting/` |
| **Effective precipitation** | The month's rainfall for a field that OpenH2O counts against crop ET, estimated from gridMET rainfall by the method set on Methodology Settings (USDA-SCS unless changed). | `CalculationRun.effective_precip_af`, from `accounting/steps.py::subtract_effective_precip` | `rain the crop could use` in `templates/help/`, `templates/accounting/`, `templates/parcels/`, `templates/surface/`, `templates/geography/` and `templates/reporting/` |
| **ETAW met by surface water** | The part of a field's ETAW that OpenH2O assigns to surface water: the month's delivery times the field's irrigation efficiency (its irrigation method's assigned efficiency, else the deployment's default on Delivery Settings, 75% unless changed), up to the month's ETAW. Any part of delivery times efficiency above ETAW is surface water in excess of ETAW. The field's mass balance (`parcel_mass_balance()`) counts the rest of the delivery and surface water in excess of ETAW together under Uses, as part of Infiltration of applied water, and so do the dashboard and account pages. | `CalculationRun.surface_water_af` = `surface_delivered_af` x `surface_efficiency` (`accounting/steps.py::subtract_surface_water`), of which the part up to `net_consumptive_use_af` meets ETAW | `canal water the crop could use` and `Canal water the crop could use` in `templates/help/`, `templates/accounting/`, `templates/parcels/`, `templates/surface/`, `templates/geography/` and `templates/reporting/` |
| **ETAW met by groundwater** | The part of a field's ETAW that surface water does not meet, on a field with a well and no meter reading. The engine's estimate. It is never a meter reading. It is the `calculated` ledger row's magnitude. Never "pumped" or "pumping" (those mean groundwater extraction), never "measured", never "groundwater consumed". | `CalculationRun.final_af`; the `calculated` row `run_calculations.py` writes with `PUMPING_ESTIMATE_WORDS` (or `NO_PUMPING_DERIVED_WORDS` at zero) | `Groundwater consumed`, `groundwater consumed`, `well water the crop used`, `billable groundwater` and `Billable groundwater` in `templates/help/`, `templates/accounting/`, `templates/parcels/`, `templates/surface/`, `templates/geography/` and `templates/reporting/` |
| **Groundwater extraction** | What the well pumped: SGMA's term. On a metered field the meter reading. On a field with a well and no meter reading, ETAW met by groundwater divided by the field's irrigation efficiency (its irrigation method's, else the default on Delivery Settings, 75% unless changed; the same figure its surface water is multiplied by), stamped on the run so a later change to the setting does not move a month already run, and called groundwater extraction (estimated) where it is shown. This is the figure the groundwater allocation is charged with, and the groundwater figure every Supplies column adds. Extraction minus ETAW met by groundwater is the pumped part of Infiltration of applied water, on the dashboard and account pages and in the field's mass balance, and the run stores it as Infiltration of applied groundwater. On a metered field the dashboard and account pages take it as the reading less the part of ETAW that surface water does not meet, never below 0, and the field's mass balance does not count it. | `CalculationRun.gw_extracted_af`, from `run_calculations._groundwater_extraction()` = `final_af` / `parcels.services.field_efficiency()` at compute time, stamped as `groundwater_application_efficiency` with its source; null on a metered or no-well run; a metered field's `meter_reading` row is the figure | `Groundwater extracted`, `groundwater extracted`, `share of pumped` and `Share of pumped` in `templates/help/`, `templates/accounting/`, `templates/parcels/`, `templates/surface/`, `templates/geography/` and `templates/reporting/` |
| **Surface water in excess of ETAW** | The part of a month's delivery times the field's irrigation efficiency that exceeds the field's ETAW. Effective precipitation that on its own exceeded crop ET is not in it; the calculation keeps that apart. Recorded on every run. What else happens to it is a Delivery Settings choice: not credited to anyone (the default), or shown on the field's page as its own line, neither credited nor charged. Under every choice, the field's mass balance (`parcel_mass_balance()`) counts it under Uses, as part of Infiltration of applied water, and so do the dashboard and account pages. Every run records the choice it ran under. | `CalculationRun.over_delivery_af` (the floor step's `incidental_recharge_af`, `accounting/steps.py::clamp_floor`); the choice stamped as `CalculationRun.over_delivery_treatment`; the field page's own line `parcel_over_delivery_shown()` | `Canal water beyond`, `canal water beyond`, `beyond crop use` and `beyond what the crop could use` in `templates/help/`, `templates/accounting/`, `templates/parcels/`, `templates/surface/`, `templates/geography/` and `templates/reporting/` |
| **Residual** | The field's mass balance leftover: supplies minus uses (crop ET, infiltration of applied water, managed recharge, storage change). Positive or negative. No page prints it: the use area page states the field's water use instead (its Water use card), and the closure checks read `parcel_mass_balance()`. The words below are kept for any page that prints it again. Badge words: Estimated / Residual / Deficit, and no word on a metered field. Estimated, grey, where the balance closes on the engine's estimate; Residual for a positive leftover and Deficit for a negative one on a field with no meter; no word on a metered field, where the figure is a difference between records and there is nothing to name it but the number. Never "Surplus", never "Balanced". | `parcel_mass_balance()["residual_af"]`; the band from `residual_band_status()` (`closes` within 0.01 AF, `realistic` within a quarter of crop ET, else `large`); whether the groundwater row is the engine's estimate from `parcel_mass_balance()["gw_is_estimated"]` | `Surplus` and `Balanced` in `templates/parcels/` |
| **Diverted / Returned to stream / Net diversion** | Diverted is the volume taken at the point of diversion. Returned to stream is the part sent back, labelled Returned to stream (AF) on the form and Return flow in the record table. Net diversion is diverted minus returned, shown in the table's Net diversion column. Net diversion is either delivered or taken to storage according to `diversion_type`, and only delivered water can be consumed. The method that computes net diversion keeps the name `consumed_acre_feet()` because stored-record code and the CalWATRS generator read it. The word "consumed" names the method only, never a screen column, and this table's Never called column bars `Consumptive Use` from the surface screens in `templates/surface/`. | `volume_acre_feet`; `returned_af`; `consumed_acre_feet()` | `Retained` and `Consumptive Use` in `templates/surface/` |
| **Water use recorded, no supply reported** | The part of a field's ETAW in the period that no surface water on record meets, on a field with no well and no meter reading in the month. The platform's stored unmet demand (`residual_disposition = "unmet_demand"`). It states what the rows show and stops: it is never a finding about the grower, and it is never invented pumping (the help pages already say so). Zero renders nothing. | sum of `CalculationRun.unmet_demand_af` over the runs `runs_in_period()` selects for the parcel and period, where `residual_disposition == "unmet_demand"` | `unauthorized` and `Unauthorized` in `templates/parcels/`, `templates/accounting/` and `templates/geography/`; `unpermitted`, `Unpermitted`, `unlawful`, `Unlawful`, `illegal`, `Illegal`, `stolen` and `Stolen` anywhere |
| **Uses** | The dashboard's and account page's uses: crop ET plus infiltration of applied water. | `consumptive_use_balance()` `consumptive_use_gross` + `water_not_consumed` | no gated phrase |
| **Infiltration of applied groundwater** | The pumped part of infiltration of applied water on an estimated field, as a run stores it: groundwater extraction minus ETAW met by groundwater. The administration site's label for that stored field. | `CalculationRun.deep_percolation_gw_af` | no gated phrase |
| **Infiltration of applied water** | The canal water and the pumped water the crop did not take up, counted alike. On the dashboard and account pages it is a use beside crop ET, summed over the months with a calculation run: the canal part is the month's delivery less ETAW met by surface water, and the pumped part is the estimated extraction less ETAW met by groundwater, or on a metered field the reading less the part of ETAW that surface water does not meet, never below 0. The field's mass balance has a term of the same name, which counts every delivery in the period less the crop's use of it, and the pumped part on an estimated field only. | `consumptive_use_balance()["water_not_consumed"]` (`infiltration_canal` + `infiltration_pumped`); `parcel_mass_balance()` `deep_percolation_af` | `not consumed`, `did not consume` and `did not use` anywhere |
<!-- vocabulary: end -->

### 13. A label under a heading says the remainder, never the heading again

A label is read together with the heading above it. It says what the heading leaves unsaid: the arithmetic ("Not met by supplies"), the unit, or the scope ("by source"). It never repeats the heading.

A quantity's name stays wherever it stands alone. The pop-out title on the use area page, "Water use recorded, no supply reported", keeps its full wording. Only a repeat of a name under its own title goes.

Rule 4 still holds. This rule removes a repeat, and it does not rename a quantity.

### 14. Text an engine writes onto a record is a sentence a reader can use

A sentence that an engine stores on a record is copy. It says what the row is, in the reader's words. This goes further than rule 9's ban on column names.

`surface/services.py` and `run_calculations.py` take their sentences from `accounting/ledger_words.py`, so add or change a stored sentence in that file.

A demand-weighted split weights each use area by its ETAW. The stored sentences read as follows:

- A share by use: "Share of 214.58 AF delivered from Stevinson Diversion Canal Headgate, divided up from the canal total in proportion to each use area's ETAW". Every demand-weighted split ends in those words.
- A share on file, the same split made by each use area's share of the canal on file: "…, divided up from the canal total by this use area's share of the canal on file, 20%, taken from the shares entered for the canal, or from each use area's acreage where none were entered"
- The pumping estimate: "ETAW met by groundwater (estimated): ETAW − ETAW met by surface water."
- The month with none: "Groundwater did not meet any of this month's ETAW, so the estimated groundwater extraction is zero."
- A well's meter share: `From the well's meter: <well> pumped <volume> AF this month, this use area's share is <share>`. The calculation and the GEARS file find these rows by their first words, so keep those words as they are.

The figure in a canal share sentence is the record's consumed volume, which is the amount diverted minus the amount returned. Print it with two decimals and a thousands separator. Never print the four decimals the model stores. A partial return adds a clause to the sentence, and so do canal losses.

The headgate's name goes through `core.map_labels.map_label`, the helper the overview maps use. The stored `MER-POD-…` code never appears.

The guards are `tests/test_ledger_words.py` and `tests/test_template_hygiene.py`, and the template prints the stored description as it is.

### 15. Explanatory prose is short, complete sentences

A screen carries labels, formats, states, counts, errors and what the law or the accounts require. It does not explain itself. Explanation goes in the help pages and the public guides.

On a screen:

- A label, a hint, a count, a table cell or an empty state is a word or a phrase: "CSV, up to 25 MB", "Required unless the well has one meter", "No saved imports". It does not take a full stop.
- A hint gives a format or a condition. When the label says it all, there is no hint.
- OpenH2O is not the subject. "OpenH2O imported 12 readings" is "New readings 12". A screen does not say what the program does, reads, skips or keeps.
- An error says what is wrong and what to do. It may be a sentence.
- A sentence of explanation is added only after a person using the page got stuck without it.

`scripts/screen_text.py` counts the explaining words on each screen, and `tests/test_screen_text.py` fails when a screen gains any. The words on the import pages are in `core/import_screens.py`.

In the help pages, the guides and the other public documents, explanatory prose is written as complete sentences. Each sentence has a subject and a finite verb. A heading is held to the shapes below on a screen too. It applies to wording that is already approved as well as to new wording.

The faults take seven shapes. Each shape is a fault in any heading or sentence a reader sees.

1. Two clauses joined by a comma pose as one heading or sentence. "Who made it, and where the code is" becomes "Who made OpenH2O" or "Where to find the code". "Three sources, and how each is known" is the same fault.
2. A trailing clause is added with a comma. "How the month ends, by what the field has" becomes "How a month's figures depend on the field's supplies". "Setting up the platform, in order" is the same fault.
3. A noun phrase is presented as a statement. "Water levels, and the wells they belong to." does not say what happens to anything. "OpenH2O skips a row already on file." is a sentence. A relationship left to "of", "on it", "with" or a colon-list where a verb would state it is the same fault.
4. An em dash appears in running text. It becomes a colon, a comma, a full stop or parentheses. A double hyphen used as a dash is the same fault.
5. A filler word appears in the text. Examples are "actually, genuinely, really, simply". The word comes out.
6. A thing acts like a person. Examples are a page that notices, a record that arrives with something and software that is glad to keep learning. The fix is a sentence that names who acts or says what the software does.
7. The text uses a slogan or a clever pairing. "OpenH2O treats that work as the work." and "Real shapes, invented owners" are examples. The plain statement of the fact replaces it.

Some forms fall outside the faults. One is a complete imperative: "Pick a zone from the list." The others are a label of one to three words, a column header and a map or legend label. A quantity's own name falls outside them too, because rules 1 and 12 govern it.

A colon may introduce a real list after a complete clause: "The file needs three columns: name, date and value."

A heading is a plain question or a plain statement. "Who made OpenH2O?" is a plain question. A heading made of two clauses joined by a comma is refused.

Rules 7 and 13 still apply. A sentence that only restates its heading breaks rule 13.

Only shapes 4 to 7 apply to a label or a table cell.

A short line that says what one field or one glossary word means may stay in dictionary form. An example is "The date establishing seniority." It still may not hold an em dash.

The test `tests/test_writing_shapes.py` runs `scripts/writing_shapes.py` over the templates, the application's Python strings and the public documents. The script leaves out the files and folders it lists as exclusions. The check counts thirteen shapes, which are listed in `SHAPES` in `scripts/writing_shapes.py`. A file may not gain a shape. A line that must keep a shape is listed in the test's `EXCEPTIONS` with its reason.

The check catches only some forms of the shapes. Shapes 3, 6 and 7 always need a reader. A reader with no project history reads the change against this rule.

### 16. Leave out a line that repeats what the screen shows

Add a line of explanation only when a reader would act differently for having read it. These lines come out:

- a page description that narrates its page, such as "This page shows the well's details" or "Search or filter the list". A page with a clear title does not need a description.
- help that restates its label, such as "The type of this well" beside Well type
- a list of a menu's own choices beside the menu
- a sentence that says what "Not recorded" means
- a state file's column names on a form a person fills in by hand. They belong on the import page.
- a regulation's paragraph number on each field. The page cites the regulation once.

A line stays when it changes what a figure means, what a save does or what a file must hold.

`tests/test_platform_readability.py` fails a page description that opens by narrating the page.
