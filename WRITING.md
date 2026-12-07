<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Writing Rules

## Casing convention

UI labels, eyebrows, section headers and disclosure triggers are written in sentence case: "Account balance", not "ACCOUNT BALANCE".

The convention governs the text written in the markup. The look a component gives that text stays the component's.

Several components set their own label in capitals through `text-transform: uppercase` in `static/css/app.css`. Two of them are `.data-table th` and `.content-section-label`, the teal eyebrow above a section.

Write sentence case in the markup for these components, as the home page's eyebrow `Records on this site` does. Never type `RECORDS ON THIS SITE` by hand. Leave the `text-transform` as it is.

Map and legend labels follow map convention and fall outside the casing rule.

Two places take Title Case:

- A breadcrumb crumb or a back link names the destination page in Title Case, for example "Back to Sample Results".
- A filter select's default option is in Title Case, for example "All Statuses".

## Copy rules

These are the house rules for the words on screen. A rule belongs here only when a measured instance stands behind it. The rules hold for the whole platform, in every module.

Tests hold them:

- `tests/test_platform_readability.py` checks three things. It checks American spelling and looks for a bare lowercase id or "PS code" on every `.html` template and on every page it can render without a record's ID. It checks the comment tag on every `.html` template. It checks that those rendered pages carry a page description, apart from a listed few.
- `tests/test_drinking_readability.py` holds the drinking module's own checks.

Each rule keeps its number and heading, because other files and tests cite them as "copy rule 9" and the like.

### 1. Casing

Follow the casing convention above. It covers the labels OpenH2O writes. A name someone else owns falls under rule 2.

### 2. A published identifier keeps the publisher's own casing

Write a state or federal identifier exactly as its publisher writes it, even where that breaks sentence case. The identifier is a proper name.

The source file decides the spelling. California's SDWIS4 file, `data/merced/drinking/merced_lab_results_3yr.tab.gz`, heads its column `PS Code`. Write PS Code that way in prose, in field labels and in placeholders.

The same holds for PWSID, ELAP and MCL.

ID is capitalized in prose and in labels. `tests/test_platform_readability.py` checks it on every `.html` template and every page it renders.

### 3. American spelling in anything a reader sees

American spelling binds rendered text only. That covers page copy, labels, `help_text` and the strings in Python that reach a screen, such as those in `drinking/provenance.py` and `drinking/glossary.py`. Template comments and code comments fall outside the rule.

### 4. One name per thing, module-wide

One object has one name across all the screens of a flow. One of the names is wrong if one object has two names.

A control that opens a named page carries the page's name. For example, a button labeled "View all sampling places" may not open a page titled "Sampling points".

### 5. Expand an acronym at its first appearance in prose on each page

Expand an acronym once per page, in prose, at its first use. For example: "the state's Groundwater Ambient Monitoring and Assessment Program (GAMA)". After that, use the acronym alone for the rest of the page.

Do not expand an acronym in a `{% source_label %}` citation, a field label or a `th`. All three stay short. The docstring in `drinking/provenance.py` says the source labels "render inline beside a section header, not as body copy". A six-word expansion in a two-column field grid breaks the grid a reader scans.

Leave the name of a file layout as it is, unexpanded. For example, `SDWIS.CSV` names a layout in the Division of Drinking Water's data dictionary.

### 6. Prose measure

Body prose is at most 75ch wide. That keeps it inside the 65 to 75ch band set in CLAUDE.md.

### 7. No emphatic filler

Take out the intensifier and keep the fact. "…arrives with no coordinates at all" says the same as "…arrives with no coordinates".

### 8. An empty state states the fact and stops

An empty state may say what the thing is and what to do next. It names a cause only after you have counted the rows the cause holds for.

### 9. A message an operator reads may not name a database column

An error or status string that reaches a screen is copy. Every rule above binds it, and it does not name a database column.

Field names, model attributes and payload keys are developer vocabulary. They belong in a log line, an exception attribute or a docstring.

Such a string may be raised in Python, outside any template. Rule 3 binds it there too.

A test that checks such a message requires the readable wording and forbids the field name.

Each message has two audiences. `str(exc)` is the operator's sentence, and an attribute and the log line carry the key. `UnmappableFacility` in `drinking/envirofacts_mapping.py` does this. Its message says "state-assigned facility ID", and its field attribute holds "state_facility_id". A single message written for both audiences serves the reader it was not written for.

### 10. Multi-line template comments use `{% comment %}`

A template comment longer than one line uses `{% comment %}`. An HTML comment, `<!-- -->`, ships to the browser. A `{# #}` comment closes at the end of its line, so its second line onward renders as page text.

`tests/test_template_hygiene.py` and `tests/test_platform_readability.py` check every `.html` template for this. `test_no_template_syntax_leaks_into_the_page` checks six rendered drinking pages.

### 11. Explain the software and the data conventions, never the water

Screens explain OpenH2O's software and its data conventions. A screen never explains water.

The readers are anyone who keeps water records, anywhere in the United States. They include engineers and managers at water agencies and districts, growers, ditch tenders, and drinking-water system operators. They know water. They know what a well is, what a canal does and what evapotranspiration means. A sentence that explains a water term talks down to that reader. It also tells them the software does not know who uses it.

Ask whose domain a word belongs to when you decide whether to explain it. How hard or how long the word is does not matter. This rule is neither "no jargon" nor "keep it short". A hard software word gets explained, and an easy water word does not. Naming a well is the platform's job. Saying what a well is, is the fault.

A screen may explain three kinds of thing:

1. OpenH2O's own coined concepts, such as Allocation Ceiling, Use Area, Water Account, Management Zone, Ledger Entry, Closing Balance, Health Check, ET-Demand Allocation, Methodology / Calculation Plan, Monitoring Station and Recovery Horizon. These are software invented here. The reader cannot know them, so the platform defines them.
2. Agency and program names, such as GEARS, CalWATRS, SGMA, GSA, GSP, CDEC, CIMIS, USGS, OpenET, EPA and DDW. These are filing conventions.
3. Codes and abbreviations inside data OpenH2O did not author, such as EPA's STBY, DST, RAW, GAC, IX and NO3, and DDW's analyte codes. The reader needs the key to a federal record when a screen shows it as published.

All three kinds are listed in `ALLOWED` in `core/domain_vocabulary.py`.

Explain a code by expanding it and describing nothing about the thing it names. GAC expands to "Granular activated carbon." A made-up line such as "A filter that removes organic chemicals" shows the fault, because it explains treatment to the person who runs it. Codes for regulations and filings follow the same rule, and the decoding stops at the name with no exceptions. LCR is "Lead and Copper Rule." and nothing comes after it. A clause on what the regulation makes a system sample is cut too. The rule has no exceptions because anyone can follow one rule and a test can hold it. The next contributor makes the call differently when each entry is a judgment call.

Here is a worked example. `FACILITY_TYPE_CHOICES` in `drinking/models.py` carries the Division of Drinking Water's label for all 22 facility type codes (EPA's for WH), and the facility panel shows "Well" from it. The fault is a second line under that label:

> Well
>
> A drilled well. Water comes up out of the ground here.

The label is the data convention, and the second line is the fault. Delete the second line to fix the fault. The label above it already says what the reader needs.

`tests/test_domain_vocabulary.py` guards this rule, and its term list lives in `core/domain_vocabulary.py`. The test flags a listed water term that appears inside one of three definition shapes. No surface may gain a flag over its baseline. A term that is only named passes. A test never requires a description of water on a page.

A second gate mirrors the first. `tests/test_operator_vocabulary.py`, with `core/operator_vocabulary.py`, requires an operator document to define an infrastructure term before using it. Both gates hold at once: define an infrastructure term before its use, and never define a water term.

### 12. One vocabulary of water

Each water quantity has one name, and every screen uses that same name. The table below holds one row per quantity or group of related quantities, in four columns: Term, Means, Computed as, Never called.

Every test that touches a figure must answer three review questions:

1. Does the test assert a value? A numeric test asserts a value, and a direction is not an assertion. `> 0`, `!= None` and `status == 200` all pass with the defect they were written to catch.
2. Does the test re-derive the formula under test? It must not. Work out the expected number by hand from the fixture once, and paste it into the test as a literal. `assert remaining == budget - used` passes whatever `used` holds.
3. What makes the figure's rows addable, if it adds rows? The figure must be able to say. The total is wrong if the only answer is "they are all numbers", and the fix is then to stop printing it.

This rule and rule 11 both hold at once. Rule 11 has the screen assume the reader knows what evapotranspiration is. This rule exists because the reader cannot tell which of three quantities "consumptive use" means unless every screen means the same one. Both rules allow a sentence such as "this column counts metered and calculated pumping", because that sentence states a data convention.

The guard is `tests/test_water_vocabulary.py`. It reads the table through `core/water_vocabulary.py` and requires every phrase in the Never called column to appear zero times inside its scope. The guard reads template source, including every branch of every `if` and every HTMX partial. It also reads the platform glossary's definitions and `help_text` strings. It cannot reach text that comes from the database.

The guard finds the table by the two HTML comments around it, `vocabulary: begin` and `vocabulary: end`. It does not look for the heading.

A Never called cell holds one or more entries, each in one of two forms: `` `phrase` in `templates/<dir>/` `` or `` `phrase` anywhere ``. The cell holds the words `no gated phrase` instead when the misuse is a concept and not a string.

Matching is case-sensitive, exact and word-bounded. `Surplus`, a badge word, is a hit. `text-surplus`, a CSS token, is not a hit.

The Computed as cell names the function or field that already produces the number. The table never asks for a new calculation.

Two more tests read the table. `tests/test_ledger_words.py` checks the ledger's word constants against it, and `tests/test_glossary_words.py` checks nine glossary entries.

<!-- vocabulary: begin -->
| Term | Means | Computed as | Never called |
|---|---|---|---|
| **Crop ET** | The crop's evapotranspiration for one field and month, OpenET's satellite estimate. Gross, before effective precipitation. The headline use figure on the dashboard, the account page, the field page, the help pages and the glossary. The engineer's term replaces "crop water use" and the dashboard's "consumptive use", because DWR's handbook ties consumptive use to ETAW and the screen meant gross ET. | `consumptive_use_gross` = sum of `CalculationRun.gross_et_af` | `crop water use` in `templates/help/`, `crop water use` in `templates/accounting/`, `crop water use` in `templates/parcels/`, `Crop water use` in `templates/help/`, `Crop water use` in `templates/accounting/`, `Crop water use` in `templates/parcels/`, `Consumptive use` in `templates/help/`, `Consumptive use` in `templates/accounting/`, `Consumptive use` in `templates/parcels/`, `consumptive use` in `templates/help/`, `consumptive use` in `templates/accounting/`, `consumptive use` in `templates/parcels/` |
| **ETAW** | Evapotranspiration of applied water: crop ET minus effective precipitation, for one field and month. OpenH2O assigns it first to surface water, up to the delivery times the field's irrigation efficiency, and the rest to groundwater. Written "ETAW" on every screen; the glossary expands it. | `consumptive_use_net` = sum of `CalculationRun.net_consumptive_use_af` | `net consumptive use` in `templates/help/`, `net consumptive use` in `templates/accounting/`, `net consumptive use` in `templates/parcels/`, `Net consumptive use` in `templates/help/`, `Net consumptive use` in `templates/accounting/`, `Net consumptive use` in `templates/parcels/` |
| **Supplies** | Water that reached the field in the period: surface water delivered, groundwater extraction, effective precipitation. Never a credit, an allocation, or paper of any kind. Every screen adds the same groundwater figure. The dashboard and account pages list the pumped water the crop did not consume under Uses as Pumped water not consumed. The field's mass balance (`parcel_mass_balance()`, not printed on any page) counts it, with the canal water the crop did not use, under Uses as Applied water not consumed. | dashboard and account pages: `consumptive_use_balance()`, where `supplies.groundwater` = `charged_groundwater(qs)` (extraction) and uses = `consumptive_use_gross` + `water_not_consumed`; the field page lists them by month (`parcel_water_use_months()`) and adds them in its Water balance line with the account page's figures (`parcel_consumptive_balance()`), and `parcel_mass_balance()["inputs"]` = `surface` + `precip` + `gw_recovered`, where `gw_recovered` = `_balance_dict(billable)["usage"]` (extraction) | no gated phrase |
| **Groundwater use** | What the groundwater budget is spent by, and the groundwater figure every Supplies column adds: groundwater extraction, never ETAW met by groundwater. A negative row counts when it is typed groundwater, is a `calculated` row, or is a `meter_reading` row without a water type. A `calculated` row charges the extracted figure its run stamped, or its recorded amount when the run stamped none; every other counted row charges as recorded. A hand entry or upload without a water type does not count. Never "consumptive use", and never "pumped" when the number also holds canal water. | `charged_groundwater(qs)`, read as `_balance_dict(...)["usage"]` and as `consumptive_use_balance()["groundwater_charged"]`; `consumptive_use_balance()["supplies"]["groundwater"]`; the rows are those `_groundwater_rows()` selects | no gated phrase |
| **Allocation** | Paper. A zone's ceiling for one water type in one period; an account's pro-rated share of it. A groundwater allocation and a surface allocation are managed by different agencies under different law and are never added. Never a supply. | `AllocationPlan.allocation_acre_feet`, filtered by `water_type` | no gated phrase |
| **Remaining** | Allocation, plus any carry-over, minus the use of the same water type: a groundwater allocation minus groundwater extraction; a surface allocation minus water delivered. Never "allocation minus consumptive use", and never allocation minus ETAW met by groundwater. | groundwater: `zone_groundwater_budget()["remaining"]` = `available` minus `zone_consumptive_balance(...)["groundwater_charged"]`, and the account row's `allocation - cu["groundwater_charged"]` in `accounting/views/common.py`; surface: the "allocation less delivered" branch in `geography/views.py` | `Allocation minus estimated consumptive use` anywhere; `Allocation minus usage` anywhere |
| **Credit** | Paper or banked water on a field's ledger: an allocation entry or a managed recharge entry. Stored positive. Never a supply, and never part of the field's water balance. | `source_type in ("allocation", "recharge")`, `amount_acre_feet > 0` (the `parcelledger_supply_rows_positive` constraint) | no gated phrase |
| **Delivered** | Surface water the ledger records as reaching the field in the month, from the site's own record: a meter at the gate, or the ditch tender's estimate. Where only the canal total was recorded, the field's figure was divided up from the canal total by the shares entered on the point of diversion, or by acreage where none is entered, and its ledger row says so. Stored negative by the ledger's convention (water leaving its source). Never "debits", and never "usage" in a footer that also holds credits. Never the figure the calculation subtracts: that is the delivery times the field's irrigation efficiency. On a point of diversion's page, a point that does not serve a field shows what is left after canal losses as Delivered to its recharge site, or Not delivered to a use area. That figure is `CanalMonthLoss.unserved_af`: it is not a ledger entry, is on no field and is not credited to anyone. | `surface_diversion` rows, magnitude; on the run, `CalculationRun.surface_delivered_af` | `debits` in `templates/accounting/` |
| **Effective precipitation** | The month's rainfall for a field that OpenH2O counts against crop ET, estimated from gridMET rainfall by the method set on Methodology Settings (USDA-SCS unless changed). | `CalculationRun.effective_precip_af`, from `accounting/steps.py::subtract_effective_precip` | `rain the crop could use` in `templates/help/`, `rain the crop could use` in `templates/accounting/`, `rain the crop could use` in `templates/parcels/`, `rain the crop could use` in `templates/surface/`, `rain the crop could use` in `templates/geography/`, `rain the crop could use` in `templates/reporting/` |
| **ETAW met by surface water** | The part of a field's ETAW that OpenH2O assigns to surface water: the month's delivery times the field's irrigation efficiency (its irrigation method's assigned efficiency, else the deployment's default on Delivery Settings, 75% unless changed), up to the month's ETAW. Any part of delivery times efficiency above ETAW is surface water in excess of ETAW. The field's mass balance (`parcel_mass_balance()`) counts the rest of the delivery and surface water in excess of ETAW together under Uses, as part of Applied water not consumed. | `CalculationRun.surface_water_af` = `surface_delivered_af` x `surface_efficiency` (`accounting/steps.py::subtract_surface_water`), of which the part up to `net_consumptive_use_af` meets ETAW | `canal water the crop could use` in `templates/help/`, `canal water the crop could use` in `templates/accounting/`, `canal water the crop could use` in `templates/parcels/`, `canal water the crop could use` in `templates/surface/`, `canal water the crop could use` in `templates/geography/`, `canal water the crop could use` in `templates/reporting/`, `Canal water the crop could use` in `templates/help/`, `Canal water the crop could use` in `templates/accounting/`, `Canal water the crop could use` in `templates/parcels/`, `Canal water the crop could use` in `templates/surface/`, `Canal water the crop could use` in `templates/geography/`, `Canal water the crop could use` in `templates/reporting/` |
| **ETAW met by groundwater** | The part of a field's ETAW that surface water does not meet, on a field with a well and no meter reading. The engine's estimate. It is never a meter reading. It is the `calculated` ledger row's magnitude. Never "pumped" or "pumping" (those mean groundwater extraction), never "measured", never "groundwater consumed" (no engineer uses it). | `CalculationRun.final_af`; the `calculated` row `run_calculations.py` writes with `PUMPING_ESTIMATE_WORDS` (or `NO_PUMPING_DERIVED_WORDS` at zero) | `Groundwater consumed` in `templates/help/`, `Groundwater consumed` in `templates/accounting/`, `Groundwater consumed` in `templates/parcels/`, `Groundwater consumed` in `templates/surface/`, `Groundwater consumed` in `templates/geography/`, `Groundwater consumed` in `templates/reporting/`, `groundwater consumed` in `templates/help/`, `groundwater consumed` in `templates/accounting/`, `groundwater consumed` in `templates/parcels/`, `groundwater consumed` in `templates/surface/`, `groundwater consumed` in `templates/geography/`, `groundwater consumed` in `templates/reporting/`, `well water the crop used` in `templates/help/`, `well water the crop used` in `templates/accounting/`, `well water the crop used` in `templates/parcels/`, `well water the crop used` in `templates/surface/`, `well water the crop used` in `templates/geography/`, `well water the crop used` in `templates/reporting/`, `billable groundwater` in `templates/help/`, `billable groundwater` in `templates/accounting/`, `billable groundwater` in `templates/parcels/`, `billable groundwater` in `templates/surface/`, `billable groundwater` in `templates/geography/`, `billable groundwater` in `templates/reporting/`, `Billable groundwater` in `templates/help/`, `Billable groundwater` in `templates/accounting/`, `Billable groundwater` in `templates/parcels/`, `Billable groundwater` in `templates/surface/`, `Billable groundwater` in `templates/geography/`, `Billable groundwater` in `templates/reporting/` |
| **Groundwater extraction** | What the well pumped: SGMA's term. On a metered field the meter reading. On a field with a well and no meter reading, ETAW met by groundwater divided by the field's irrigation efficiency (its irrigation method's, else the default on Delivery Settings, 75% unless changed; the same figure its surface water is multiplied by), stamped on the run so a later change to the setting does not move a month already run, and called groundwater extraction (estimated) where it is shown. This is the figure the groundwater allocation is charged with, and the groundwater figure every Supplies column adds. Extraction minus ETAW met by groundwater is Pumped water not consumed on the dashboard and account pages and part of Applied water not consumed on the field's water balance. On a metered field the dashboard and account pages take it as the reading less the part of ETAW that surface water does not meet, never below 0, and the field's water balance does not count it. | `CalculationRun.gw_extracted_af`, from `run_calculations._groundwater_extraction()` = `final_af` / `parcels.services.field_efficiency()` at compute time, stamped as `groundwater_application_efficiency` with its source; null on a metered or no-well run; a metered field's `meter_reading` row is the figure | `Groundwater extracted` in `templates/help/`, `Groundwater extracted` in `templates/accounting/`, `Groundwater extracted` in `templates/parcels/`, `Groundwater extracted` in `templates/surface/`, `Groundwater extracted` in `templates/geography/`, `Groundwater extracted` in `templates/reporting/`, `groundwater extracted` in `templates/help/`, `groundwater extracted` in `templates/accounting/`, `groundwater extracted` in `templates/parcels/`, `groundwater extracted` in `templates/surface/`, `groundwater extracted` in `templates/geography/`, `groundwater extracted` in `templates/reporting/`, `share of pumped` in `templates/help/`, `share of pumped` in `templates/accounting/`, `share of pumped` in `templates/parcels/`, `share of pumped` in `templates/surface/`, `share of pumped` in `templates/geography/`, `share of pumped` in `templates/reporting/`, `Share of pumped` in `templates/help/`, `Share of pumped` in `templates/accounting/`, `Share of pumped` in `templates/parcels/`, `Share of pumped` in `templates/surface/`, `Share of pumped` in `templates/geography/`, `Share of pumped` in `templates/reporting/` |
| **Surface water in excess of ETAW** | The part of a month's delivery times the field's irrigation efficiency that exceeds the field's ETAW. Effective precipitation that on its own exceeded crop ET is not in it; the calculation keeps that apart. Recorded on every run. What else happens to it is a Delivery Settings choice: not credited to anyone (the default), or shown on the field's page as its own line, neither credited nor charged. Under every choice, the field's mass balance (`parcel_mass_balance()`) counts it under Uses, as part of Applied water not consumed. Every run records the choice it ran under. | `CalculationRun.over_delivery_af` (the floor step's `incidental_recharge_af`, `accounting/steps.py::clamp_floor`); the choice stamped as `CalculationRun.over_delivery_treatment`; the field page's own line `parcel_over_delivery_shown()` | `Canal water beyond` in `templates/help/`, `Canal water beyond` in `templates/accounting/`, `Canal water beyond` in `templates/parcels/`, `Canal water beyond` in `templates/surface/`, `Canal water beyond` in `templates/geography/`, `Canal water beyond` in `templates/reporting/`, `canal water beyond` in `templates/help/`, `canal water beyond` in `templates/accounting/`, `canal water beyond` in `templates/parcels/`, `canal water beyond` in `templates/surface/`, `canal water beyond` in `templates/geography/`, `canal water beyond` in `templates/reporting/`, `beyond crop use` in `templates/help/`, `beyond crop use` in `templates/accounting/`, `beyond crop use` in `templates/parcels/`, `beyond crop use` in `templates/surface/`, `beyond crop use` in `templates/geography/`, `beyond crop use` in `templates/reporting/`, `beyond what the crop could use` in `templates/help/`, `beyond what the crop could use` in `templates/accounting/`, `beyond what the crop could use` in `templates/parcels/`, `beyond what the crop could use` in `templates/surface/`, `beyond what the crop could use` in `templates/geography/`, `beyond what the crop could use` in `templates/reporting/` |
| **Residual** | The field's mass balance leftover: supplies minus uses (crop ET, applied water not consumed, managed recharge, storage change). Positive or negative. No page prints it: the use area page states the field's water use instead (its Water use card), and the closure checks read `parcel_mass_balance()`. The words below are kept for any page that prints it again. Badge words: Estimated / Residual / Deficit, and no word on a metered field. Estimated, grey, where the balance closes on the engine's estimate; Residual for a positive leftover and Deficit for a negative one on a field with no meter; no word on a metered field, where the figure is a difference between records and there is nothing to name it but the number. Never "Surplus", never "Balanced". | `parcel_mass_balance()["residual_af"]`; the band from `residual_band_status()` (`closes` within 0.01 AF, `realistic` within a quarter of crop ET, else `large`); whether the groundwater row is the engine's estimate from `parcel_mass_balance()["gw_is_estimated"]` | `Surplus` in `templates/parcels/`; `Balanced` in `templates/parcels/` |
| **Diverted / Returned to stream / Net diversion** | A diversion record's volume; the part returned to the stream; the difference. Net diversion is delivered (direct use) or taken to storage (recharge) according to the record's `diversion_type`, and only delivered water can be consumed. The method keeps its name because stored records and the CalWATRS generator read it; the column does not. | `volume_acre_feet`; `returned_af`; `consumed_acre_feet()` | `Retained` in `templates/surface/`, `Consumptive Use` in `templates/surface/` |
| **Water use recorded, no supply reported** | The part of a field's ETAW in the period that no surface water on record meets, on a field with no well. The platform's stored unmet demand (`residual_disposition = "unmet_demand"`). It states what the rows show and stops: it is never a finding about the grower, and it is never invented pumping (the help pages already say so). Zero renders nothing. | sum of `CalculationRun.unmet_demand_af` over the runs `runs_in_period()` selects for the parcel and period, where `residual_disposition == "unmet_demand"` | `unauthorized` in `templates/parcels/`, `unauthorized` in `templates/accounting/`, `unauthorized` in `templates/geography/`, `Unauthorized` in `templates/parcels/`, `Unauthorized` in `templates/accounting/`, `Unauthorized` in `templates/geography/`, `unpermitted` anywhere, `Unpermitted` anywhere, `unlawful` anywhere, `Unlawful` anywhere, `illegal` anywhere, `Illegal` anywhere, `stolen` anywhere, `Stolen` anywhere |
| **Uses** | The dashboard's and account page's uses: crop ET plus pumped water not consumed. | `consumptive_use_balance()` `consumptive_use_gross` + `water_not_consumed` | no gated phrase |
| **Pumped water not consumed** | Groundwater extraction minus ETAW met by groundwater on an estimated field; on a metered field the reading less the part of ETAW that surface water does not meet, never below 0. | `consumptive_use_balance()["water_not_consumed"]` | no gated phrase |
| **Applied water not consumed** | A term of the field's mass balance. No page prints it. It holds canal water the crop did not use, surface water in excess of ETAW, and pumped water not consumed on an estimated field. | `parcel_mass_balance()` `deep_percolation_af` | no gated phrase |
<!-- vocabulary: end -->

### 13. A label under a heading says the remainder, never the heading again

A label is read together with the heading above it. The label says what the heading leaves unsaid. That can be the arithmetic ("Not met by supplies"), the unit, or the scope ("by source").

A quantity's name stays wherever the label stands alone. One example is the use area page's pop-out title, "Water use recorded, no supply reported". The name comes out only where it would repeat the title directly above it.

Rule 4 still holds. This rule removes a repeat and does not rename a quantity.

### 14. Text an engine writes onto a record is a sentence a reader can use

A sentence that an engine stores on a record counts as copy. It says what the row is, in the reader's words. This goes further than rule 9, which only bans column names.

The sentences live in `accounting/ledger_words.py`, beside the Water column's words, so every word the ledger shows is in one file. `surface/services.py` and `run_calculations.py` import these sentences and do not write their own.

A demand-weighted split divides a delivery among use areas in proportion to each use area's ETAW (`CalculationRun.net_consumptive_use_af`).

The five stored sentences:

- Every demand-weighted split reads like this, ending with the words in `DELIVERY_SHARE_BY_USE`: "Share of 214.58 AF delivered from Stevinson Diversion Canal Headgate, divided up from the canal total in proportion to each use area's ETAW".
- The same split, made by each use area's share of the canal on file, ends with these words from `DELIVERY_SHARE_BY_FIXED` and `DELIVERY_SHARE_SOURCE`: "…, divided up from the canal total by this use area's share of the canal on file, 20%, taken from the shares entered for the canal, or from each use area's acreage where none were entered".
- The pumping estimate, `PUMPING_ESTIMATE_WORDS`, reads: "ETAW met by groundwater (estimated): ETAW − ETAW met by surface water."
- A month with zero groundwater extraction, `NO_PUMPING_DERIVED_WORDS`, reads: "Groundwater did not meet any of this month's ETAW, so the estimated groundwater extraction is zero."
- A well's meter share starts with `WELL_METER_SHARE_WORDS`, and `well_share_words()` writes the rest: "`From the well's meter: <well> pumped <volume> AF this month, this use area's share is <share>`". The calculation and the GEARS file both find these rows by their first words.

The figure in a canal share sentence is the record's consumed volume, `consumed_acre_feet()`: the diverted volume less the water returned. The sentence adds a clause that names both figures when water is partly returned, and one that names the canal losses when the point has them. Print the figure to two decimals with a thousands separator, the precision of the Amount column. Never print the four decimals the model stores.

The headgate's name goes through `core.map_labels.map_label`, the same helper the overview maps use. The stored `MER-POD-…` code never appears in a sentence.

Two tests guard these sentences. `tests/test_ledger_words.py` scans every sentence constant with `tests/test_domain_vocabulary.py::scan` and checks it against the rule 12 table. `tests/test_template_hygiene.py` fails any template that contains the zero-month sentence or the phrase "calculation engine)".

The template prints the stored description and does not compose it.

### 15. Explanatory prose is short, complete sentences

A page description, a card intro, a help line, an instruction or an empty-state line is written as one or more complete sentences. Each sentence has a subject and a finite verb.

The rule also covers headings. It covers wording already approved as well.

DESIGN.md table rule 17 applies the same rule to a card's subtitle: one short sentence saying what the card holds.

This rule lists seven fault shapes. Each one is a fault in any heading or sentence a reader sees.

1. A heading or sentence joins two clauses with a comma and poses as one. "Who made it, and where the code is" becomes "Who made OpenH2O" or "Where to find the code". "Three sources, and how each is known" is the same fault.
2. A heading or sentence adds a trailing clause with a comma. "How the month ends, by what the field has" becomes "How a month's figures depend on the field's supplies". "Setting up the platform, in order" is the same fault.
3. A noun phrase is presented as a statement. "One facility of CITY OF MERCED, and the sampling points on it." does not say what happens to anything, and "This page holds the facility's record and lists its sampling points." is the sentence. The same fault occurs when "of", "on it", "with" or a colon-list carries a relationship that a verb would state.
4. Running text contains an em dash. The dash becomes a colon, a comma, a full stop or parentheses. A double hyphen used as a dash is the same fault.
5. A sentence carries a filler word from "actually, genuinely, really, simply". The word comes out.
6. A thing acts like a person, as when a page notices something, a record arrives with something, or software is glad to keep learning. The fix is a sentence that names who acts or says what the software does.
7. A heading or sentence is a slogan or a clever pairing, such as "OpenH2O treats that work as the work." and "Real shapes, invented owners". The plain statement of the fact replaces it.

Some wording falls outside these faults. A complete imperative such as "Pick a zone from the list." is allowed. A label of one to three words, a column header, and a map or legend label are allowed too. A quantity's own name is governed by rules 1 and 12.

A colon that introduces a real list after a complete clause is allowed, as in "The file needs three columns: name, date and value."

A heading is a plain question, such as "Who made OpenH2O?", or a plain statement. A heading that joins two clauses with a comma is refused.

Rules 7 and 13 still apply. Short is no license to pad. A sentence that only restates its heading breaks rule 13.

A table cell that ends in a full stop is a statement and must be a sentence. A cell without a full stop is a label, and only shapes 4 to 7 apply to a label.

A short line that says what one field or one glossary word means may stay in dictionary form. "The date establishing seniority." is an example. It still may not hold an em dash.

The test `tests/test_writing_shapes.py` runs `scripts/writing_shapes.py`. A file may not gain a shape. A line that has to keep a shape is listed in the test's `EXCEPTIONS` with its reason.

The check reads every template, `.html` and `.txt` file. It reads the string literals of every application Python file, except docstrings, logger arguments, the migrations, management, settings and tests folders, and listed files. It also reads `static/js/`, the guides and the listed documents, and the GitHub issue forms and `config.yml`. It reads workflow, job and step names, and it reads the outage page.

The check counts thirteen shapes, which are listed in `SHAPES` in `scripts/writing_shapes.py`. They include the em dash, the double hyphen and the four filler words. They also include a paired heading, which has ", and" before what, who, how, where, why, when or which, and a trailing heading, which has ", by what" or ", by which". `SHAPES` lists eight more.

Some faults need a reader because the check does not count them. These are a noun phrase posing as a statement, a thing acting like a person, a slogan, and any pair the pattern misses. A reader with no project history reads the wording against the text of this rule.
