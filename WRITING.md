<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# OpenH2O Writing Rules

## Casing convention

UI labels, eyebrows, section headers, and disclosure triggers are **sentence
case**, not uppercase: "Account balance", not "ACCOUNT BALANCE".

**This governs the text you write, not how a component chooses to set it.** Two
components uppercase their own label in CSS (`.data-table th` and
`.content-section-label`, the teal tracked-out eyebrow above a section), and the
markup underneath still reads `Station freshness`. Write sentence case and let
the component decide; do not hand-type `STATION FRESHNESS`, and do not "fix" the
`text-transform` to match the rule. Cartographic map and legend labels follow
map convention and are exempt outright.

Two further exceptions: a **breadcrumb crumb** and a **`← Back to …` link** name a destination
page in Title Case ("Back to Sample Results"), and a **filter `<select>`'s
default option** is Title Case ("All Statuses").

## Copy rules

House rules for the words on screen. A rule with no measured instance behind it
does not belong here.

They are stated for the platform, not for one module.
`tests/test_drinking_readability.py` pins the mechanical ones in the drinking
module.

### 1. Casing

The section above. It governs labels *we* author. It does not govern a name
somebody else owns: see rule 2.

### 2. A published identifier keeps the publisher's own casing

Write a state or federal identifier exactly as the body that publishes it writes
it, even where that disagrees with sentence case. It is a proper name, not a
label of ours.

The authority is the source file, not preference. California's own SDWIS4 export
(`data/merced/drinking/merced_lab_results_3yr.tab.gz`) heads its column
**`PS Code`**, so that is the spelling, in prose, in a field label and in a
placeholder alike. Same for `PWSID`, `ELAP`, `MCL`.

`ID` is capitalised in prose as well as in labels.

### 3. American spelling in anything a reader sees

This binds **rendered text only**: page copy, labels, `help_text`, and the
strings in `drinking/provenance.py` and `drinking/glossary.py`. Template and
code comments are not copy and are left alone.

### 4. One name per thing, module-wide

If two screens in the same flow name one object two ways, one of them is wrong.
A **control that navigates to a named page carries that page's name**, so a button reading "View all sampling places" may not land
on a page titled "Sampling points".

### 5. Expand an acronym at its first appearance in prose on each page

Once per page, in prose, at first use: "the state's Groundwater Ambient
Monitoring and Assessment Program (GAMA)". Later uses on the same page are the
acronym alone.

**Not** in a `{% source_label %}` citation, **not** in a field label, and
**not** in a `<th>`. Those three are short by design: `drinking/provenance.py`
says in its own docstring that a publisher label "renders inline beside a
section header, not as body copy", and a six-word expansion in a two-column
field grid breaks the grid the reader is scanning.

A name that is a *file layout* rather than a system is not expandable:
`SDWIS.CSV` is the literal name of the state's export format and stays as it is.

### 6. Prose measure

Body prose caps at **75ch**, inside the 65–75ch band CLAUDE.md states.

### 7. No emphatic filler

"…arrives with no coordinates **at all**" says nothing "…arrives with no
coordinates" does not. Cut the intensifier and keep the fact.

### 8. An empty state states the fact and stops

It may say what the thing is and what to do next. It may **not** assert a cause
it has not counted. Count how many rows a cause holds for before writing it.

### 9. A message an operator reads may not name a database column

An error or status string that reaches a screen is copy, and it is bound by every
rule above. Field names, model attributes and payload keys are developer
vocabulary: they belong in a log line, an exception attribute, or a docstring.

Such a string can be raised outside a template: rule 3's list of code files
that hold copy is a list to keep extending, not a boundary. A test that checks
the message requires the readable wording **and** forbids the field name.

Split the two audiences: `str(exc)` is the operator's sentence, and an
attribute and the log line carry the key, as `UnmappableFacility` in
`drinking/envirofacts_mapping.py` does.
A message written to serve both ends up serving the one who is not reading it.

### 10. Multi-line template comments use `{% comment %}`

Not `<!-- -->`, which ships to the browser, and not `{# #}`, which closes at end
of line and renders its second line onward as page text: the defect
`test_no_template_syntax_leaks_into_the_page` was written to catch.

### 11. Explain the software and the data conventions, never the water

**The rule, in one sentence: explain the software and the data conventions;
never explain the water.**

**Who is reading.** OpenH2O is for anyone who keeps water records, anywhere in the United States: engineers and managers at water agencies and districts, growers, ditch tenders and drinking-water system operators.
Every one of these readers knows water, so OpenH2O explains its own software and data and never the water. Many of them have spent thirty years on what a well is, what a
canal does or what evapotranspiration means. A sentence telling that reader what a well is does not merely waste a line; it
tells them the product does not know who they are.

**The axis is ownership, not difficulty.** This rule is not "no jargon" and not
"keep it short". A hard software word gets explained. An easy water word does not. The
only question is *whose domain the word belongs to*.

**Three things are explainable, and stay explainable:**

1. **This platform's own coined concepts**: an Allocation Ceiling, a Use Area,
   a Water Account, a Zone, a Ledger Entry, a Closing Balance, a Recovery
   Horizon, a Methodology / Calculation Plan, a Health Check, a Monitoring
   Station, an ET-Demand Allocation. The operator cannot possibly know these:
   they are software, invented here, and the platform owes a definition.
2. **Agency and program names**: GEARS, CalWATRS, SGMA, GSA, GSP, CDEC, CIMIS,
   USGS, OpenET, EPA, DDW. These are filing conventions, not hydrology.
3. **Codes and abbreviations inside data the platform did not author**: EPA's
   `STBY`, `DST`, `RAW`, `GAC`, `IX`, `NO3`, and DDW's analyte codes. A federal
   record is shown verbatim, so the reader needs the key to it.

**The operational form of the rule for codes: expand the code, never describe
the thing.** `GAC` → "granular activated carbon" is the platform doing its job.
"A filter that removes organic chemicals" is the platform explaining
treatment to the person who runs the treatment.

**No exception for a clause about the filing.** The strongest case was `LCR`,
whose clause ("Lead and Copper Rule: samples taken at customer taps to check
for lead") describes what the regulation makes a district collect rather than
describing water. The rule is **decode only, with no exceptions**: one rule
anyone can follow and a test can hold beats a per-entry judgment a later
contributor re-derives differently.

**The worked example.** `FACILITY_TYPE_CHOICES` in `drinking/models.py` already carries EPA's
own label for all 22 codes, and the facility panel already renders "Well" from
it. Stacked beneath that heading, a second line read:

> **Well**
> A drilled well. Water comes up out of the ground here.

The first line is the data convention and is correct. The second is the defect,
and the fix is a deletion, not a rewrite, because the professional-reader
version already ships two lines above it.

**A test may never mandate a domain description.** The guard for this rule is `tests/test_domain_vocabulary.py`, and the term
list it scans against is `core/domain_vocabulary.py`.

**Its mirror image is `tests/test_operator_vocabulary.py`, and the two must not
be confused.** That gate says *you must define an infrastructure term before you
use it*; this one says *you must not define a water term at all*. Both are true
at once.

**The help-page exception.** Two help pages, How water balances work and Methods
behind the numbers, carry four sentences that explain the water: the acre-foot
sentence, "Plants give off water as they grow, and satellites can pick that up.",
"Not all the canal water reaches the crop: some soaks past the roots and some runs
off the end of the field.", and "A pump has to lift more water than the crop ends
up using, because some water soaks past the roots." They stay because those two
pages are written for a reader who does not work in water. Every other
page stays under the rule, and no other sentence of that kind may be added
anywhere without a ruling.

### 12. One vocabulary of water

**The rule, in one sentence: name each quantity once, and the same way on
every screen.**

The table below is where each quantity's name is written down.

**The operating form, for every test that touches a figure.** Three review
questions. (1) A numeric test asserts a value, never a direction:
`> 0`, `!= None` and `status == 200` all survive the defect they were written
to prevent. (2) A test may not re-derive the formula it tests: compute the
expected number by hand from the fixture, once, and paste the literal;
`assert remaining == budget - used` is true whatever `used` contains. (3) Any
figure that adds rows must say what makes them addable, and if the honest answer
is "they are all numbers", the total is wrong and the fix is to stop printing it.

**Rule 11 and this rule hold at once.** Rule 11 says never explain the water:
the reader knows what evapotranspiration is. This rule says name each quantity
once: the reader cannot know which of three quantities this product means by
"consumptive use" unless every screen means the same one. A sentence saying
"this column counts metered and calculated pumping" is a data convention and is
allowed under both.

**The guard is `tests/test_water_vocabulary.py`**, which reads the table below
through `core/water_vocabulary.py` and holds every gated phrase at a strict zero
inside its scope. The gate finds the table by the two HTML-comment markers, not
by this heading. The "Never called" column has a machine-readable shape: one or
more entries of the form `` `phrase` in `templates/<dir>/` `` or
`` `phrase` anywhere ``, or the words `no gated phrase` where the misuse is a
concept rather than a string. Phrases match case-sensitively, exactly as written,
and word-bounded, so `Surplus` (a badge) is a hit and `text-surplus` (a CSS
token) is not. "Computed as" names the function or field that already produces
the number; nothing in this table asks for a new calculation.

<!-- vocabulary: begin -->
| Term | Means | Computed as | Never called |
|---|---|---|---|
| **Crop ET** | The crop's evapotranspiration for one field and month, OpenET's satellite estimate. Gross, before effective precipitation. The headline use figure on the dashboard, the account page, the field page, the help pages and the glossary. The engineer's term replaces "crop water use" and the dashboard's "consumptive use", because DWR's handbook ties consumptive use to ETAW and the screen meant gross ET. | `consumptive_use_gross` = sum of `CalculationRun.gross_et_af` | `crop water use` in `templates/help/`, `crop water use` in `templates/accounting/`, `crop water use` in `templates/parcels/`, `Crop water use` in `templates/help/`, `Crop water use` in `templates/accounting/`, `Crop water use` in `templates/parcels/`, `Consumptive use` in `templates/help/`, `Consumptive use` in `templates/accounting/`, `Consumptive use` in `templates/parcels/`, `consumptive use` in `templates/help/`, `consumptive use` in `templates/accounting/`, `consumptive use` in `templates/parcels/` |
| **ETAW** | Evapotranspiration of applied water: crop ET minus effective precipitation, for one field and month. OpenH2O assigns it first to surface water, up to the delivery times the field's irrigation efficiency, and the rest to groundwater. Written "ETAW" on every screen; the glossary expands it. | `consumptive_use_net` = sum of `CalculationRun.net_consumptive_use_af` | `net consumptive use` in `templates/help/`, `net consumptive use` in `templates/accounting/`, `net consumptive use` in `templates/parcels/`, `Net consumptive use` in `templates/help/`, `Net consumptive use` in `templates/accounting/`, `Net consumptive use` in `templates/parcels/` |
| **Supplies** | Water that reached the field in the period: surface water delivered, groundwater extraction, effective precipitation. Never a credit, an allocation, or paper of any kind. Every screen adds the same groundwater figure. The dashboard and account pages list the pumped water the crop did not consume under Uses as Pumped water not consumed. The field's mass balance (`parcel_mass_balance()`, which no page prints) counts it, with the canal water the crop did not use, under Uses as Applied water not consumed. | dashboard and account pages: `consumptive_use_balance()`, where `supplies.groundwater` = `charged_groundwater(qs)` (extraction) and uses = `consumptive_use_gross` + `water_not_consumed`; the field page lists them by month (`parcel_water_use_months()`) and adds them in its Water balance line with the account page's figures (`parcel_consumptive_balance()`), and `parcel_mass_balance()["inputs"]` = `surface` + `precip` + `gw_recovered`, where `gw_recovered` = `_balance_dict(billable)["usage"]` (extraction) | no gated phrase |
| **Groundwater use** | What the groundwater budget is spent by, and the groundwater figure every Supplies column adds: groundwater extraction, never ETAW met by groundwater. A negative row counts when it is typed groundwater, is a `calculated` row, or is a `meter_reading` row without a water type. A `calculated` row charges the extracted figure its run stamped, or its recorded amount when the run stamped none; every other counted row charges as recorded. A hand entry or upload without a water type does not count. Never "consumptive use", and never "pumped" when the number also holds canal water. | `charged_groundwater(qs)`, read as `_balance_dict(...)["usage"]` and as `consumptive_use_balance()["groundwater_charged"]`; `consumptive_use_balance()["supplies"]["groundwater"]`; the rows are those `_groundwater_rows()` selects | no gated phrase |
| **Allocation** | Paper. A zone's ceiling for one water type in one period; an account's pro-rated share of it. A groundwater allocation and a surface allocation are managed by different agencies under different law and are never added. Never a supply. | `AllocationPlan.allocation_acre_feet`, filtered by `water_type` | no gated phrase |
| **Remaining** | Allocation, plus any carry-over, minus the use of the same water type: a groundwater allocation minus groundwater extraction; a surface allocation minus water delivered. Never "allocation minus consumptive use", and never allocation minus ETAW met by groundwater. | groundwater: `zone_groundwater_budget()["remaining"]` = `available` minus `zone_consumptive_balance(...)["groundwater_charged"]`, and the account row's `allocation - cu["groundwater_charged"]` in `accounting/views/common.py`; surface: the "allocation less delivered" branch in `geography/views.py` | `Allocation minus estimated consumptive use` anywhere; `Allocation minus usage` anywhere |
| **Credit** | Paper or banked water on a field's ledger: an allocation entry or a managed recharge entry. Stored positive. Never a supply, and never part of the field's water balance. | `source_type in ("allocation", "recharge")`, `amount_acre_feet > 0` (the `parcelledger_supply_rows_positive` constraint) | no gated phrase |
| **Delivered** | Surface water the ledger records as reaching the field in the month, from the district's own record: a meter at the gate, or the ditch tender's estimate. Where the district recorded only the canal total, the field's figure was divided up from the canal total by the shares entered on the point of diversion, or by acreage where none is entered, and its ledger row says so. Stored negative by the ledger's convention (water leaving its source). Never "debits", and never "usage" in a footer that also holds credits. Never the figure the calculation subtracts: that is the delivery times the field's irrigation efficiency. On a point of diversion's page, a point that serves no field shows what is left after canal losses as Delivered to its recharge site, or Not delivered to a use area. That figure is `CanalMonthLoss.unserved_af`: it is not a ledger entry, is on no field and is not credited to anyone. | `surface_diversion` rows, magnitude; on the run, `CalculationRun.surface_delivered_af` | `debits` in `templates/accounting/` |
| **Effective precipitation** | The month's rainfall for a field that OpenH2O counts against crop ET, estimated from gridMET rainfall by the method set on Methodology Settings (USDA-SCS unless changed). The dashboard's and the balances' short label for it as a supply is "Rain". | `CalculationRun.effective_precip_af`, from `accounting/steps.py::subtract_effective_precip` | `rain the crop could use` in `templates/help/`, `rain the crop could use` in `templates/accounting/`, `rain the crop could use` in `templates/parcels/`, `rain the crop could use` in `templates/surface/`, `rain the crop could use` in `templates/geography/`, `rain the crop could use` in `templates/reporting/` |
| **ETAW met by surface water** | The part of a field's ETAW that OpenH2O assigns to surface water: the month's delivery times the field's irrigation efficiency (its irrigation method's assigned efficiency, else the deployment's default on Delivery Settings, 75% unless changed), up to the month's ETAW. Any part of delivery times efficiency above ETAW is surface water in excess of ETAW. The field's mass balance (`parcel_mass_balance()`) counts the rest of the delivery and surface water in excess of ETAW together under Uses, as part of Applied water not consumed. | `CalculationRun.surface_water_af` = `surface_delivered_af` x `surface_efficiency` (`accounting/steps.py::subtract_surface_water`), of which the part up to `net_consumptive_use_af` meets ETAW | `canal water the crop could use` in `templates/help/`, `canal water the crop could use` in `templates/accounting/`, `canal water the crop could use` in `templates/parcels/`, `canal water the crop could use` in `templates/surface/`, `canal water the crop could use` in `templates/geography/`, `canal water the crop could use` in `templates/reporting/`, `Canal water the crop could use` in `templates/help/`, `Canal water the crop could use` in `templates/accounting/`, `Canal water the crop could use` in `templates/parcels/`, `Canal water the crop could use` in `templates/surface/`, `Canal water the crop could use` in `templates/geography/`, `Canal water the crop could use` in `templates/reporting/` |
| **ETAW met by groundwater** | The part of a field's ETAW that surface water does not meet, on a field with a well and no meter reading. The engine's estimate, not a reading. It is the `calculated` ledger row's magnitude. Never "pumped" or "pumping" (those mean groundwater extraction), never "measured", never "groundwater consumed" (no engineer uses it). | `CalculationRun.final_af`; the `calculated` row `run_calculations.py` writes with `PUMPING_ESTIMATE_WORDS` (or `NO_PUMPING_DERIVED_WORDS` at zero) | `Groundwater consumed` in `templates/help/`, `Groundwater consumed` in `templates/accounting/`, `Groundwater consumed` in `templates/parcels/`, `Groundwater consumed` in `templates/surface/`, `Groundwater consumed` in `templates/geography/`, `Groundwater consumed` in `templates/reporting/`, `groundwater consumed` in `templates/help/`, `groundwater consumed` in `templates/accounting/`, `groundwater consumed` in `templates/parcels/`, `groundwater consumed` in `templates/surface/`, `groundwater consumed` in `templates/geography/`, `groundwater consumed` in `templates/reporting/`, `well water the crop used` in `templates/help/`, `well water the crop used` in `templates/accounting/`, `well water the crop used` in `templates/parcels/`, `well water the crop used` in `templates/surface/`, `well water the crop used` in `templates/geography/`, `well water the crop used` in `templates/reporting/`, `billable groundwater` in `templates/help/`, `billable groundwater` in `templates/accounting/`, `billable groundwater` in `templates/parcels/`, `billable groundwater` in `templates/surface/`, `billable groundwater` in `templates/geography/`, `billable groundwater` in `templates/reporting/`, `Billable groundwater` in `templates/help/`, `Billable groundwater` in `templates/accounting/`, `Billable groundwater` in `templates/parcels/`, `Billable groundwater` in `templates/surface/`, `Billable groundwater` in `templates/geography/`, `Billable groundwater` in `templates/reporting/` |
| **Groundwater extraction** | What the well pumped: SGMA's term. On a metered field the meter reading. On a field with a well and no meter reading, ETAW met by groundwater divided by the field's irrigation efficiency (its irrigation method's, else the default on Delivery Settings, 75% unless changed; the same figure its surface water is multiplied by), stamped on the run so a later change to the setting moves no month already run, and called groundwater extraction (estimated) where it is shown. This is the figure the groundwater allocation is charged with, and the groundwater figure every Supplies column adds. Extraction minus ETAW met by groundwater is Pumped water not consumed on the dashboard and account pages and part of Applied water not consumed on the field's water balance. On a metered field the dashboard and account pages take it as the reading less the part of ETAW that surface water does not meet, never below 0, and the field's water balance does not count it. | `CalculationRun.gw_extracted_af`, from `run_calculations._groundwater_extraction()` = `final_af` / `parcels.services.field_efficiency()` at compute time, stamped as `groundwater_application_efficiency` with its source; null on a metered or no-well run; a metered field's `meter_reading` row is the figure | `Groundwater extracted` in `templates/help/`, `Groundwater extracted` in `templates/accounting/`, `Groundwater extracted` in `templates/parcels/`, `Groundwater extracted` in `templates/surface/`, `Groundwater extracted` in `templates/geography/`, `Groundwater extracted` in `templates/reporting/`, `groundwater extracted` in `templates/help/`, `groundwater extracted` in `templates/accounting/`, `groundwater extracted` in `templates/parcels/`, `groundwater extracted` in `templates/surface/`, `groundwater extracted` in `templates/geography/`, `groundwater extracted` in `templates/reporting/`, `share of pumped` in `templates/help/`, `share of pumped` in `templates/accounting/`, `share of pumped` in `templates/parcels/`, `share of pumped` in `templates/surface/`, `share of pumped` in `templates/geography/`, `share of pumped` in `templates/reporting/`, `Share of pumped` in `templates/help/`, `Share of pumped` in `templates/accounting/`, `Share of pumped` in `templates/parcels/`, `Share of pumped` in `templates/surface/`, `Share of pumped` in `templates/geography/`, `Share of pumped` in `templates/reporting/` |
| **Surface water in excess of ETAW** | The part of a month's delivery times the field's irrigation efficiency that exceeds the field's ETAW. Effective precipitation that on its own exceeded crop ET is not in it; the calculation keeps that apart. Recorded on every run. What else happens to it is a Delivery Settings choice: not credited to anyone (the default), or shown on the field's page as its own line, not a credit and not charged. Under every choice, the field's mass balance (`parcel_mass_balance()`) counts it under Uses, as part of Applied water not consumed. Every run records the choice it ran under. | `CalculationRun.over_delivery_af` (the floor step's `incidental_recharge_af`, `accounting/steps.py::clamp_floor`); the choice stamped as `CalculationRun.over_delivery_treatment`; the field page's own line `parcel_over_delivery_shown()` | `Canal water beyond` in `templates/help/`, `Canal water beyond` in `templates/accounting/`, `Canal water beyond` in `templates/parcels/`, `Canal water beyond` in `templates/surface/`, `Canal water beyond` in `templates/geography/`, `Canal water beyond` in `templates/reporting/`, `canal water beyond` in `templates/help/`, `canal water beyond` in `templates/accounting/`, `canal water beyond` in `templates/parcels/`, `canal water beyond` in `templates/surface/`, `canal water beyond` in `templates/geography/`, `canal water beyond` in `templates/reporting/`, `beyond crop use` in `templates/help/`, `beyond crop use` in `templates/accounting/`, `beyond crop use` in `templates/parcels/`, `beyond crop use` in `templates/surface/`, `beyond crop use` in `templates/geography/`, `beyond crop use` in `templates/reporting/`, `beyond what the crop could use` in `templates/help/`, `beyond what the crop could use` in `templates/accounting/`, `beyond what the crop could use` in `templates/parcels/`, `beyond what the crop could use` in `templates/surface/`, `beyond what the crop could use` in `templates/geography/`, `beyond what the crop could use` in `templates/reporting/` |
| **Residual** | The field's mass balance leftover: supplies minus uses (crop ET, applied water not consumed, managed recharge, storage change). Positive or negative. No page prints it: the use area page states the field's water use instead (its Water use card), and the closure checks read `parcel_mass_balance()`. The words below are kept for any page that prints it again. Badge words: Estimated / Residual / Deficit, and no word on a metered field. Estimated, grey, where the balance closes on the engine's estimate; Residual for a positive leftover and Deficit for a negative one on a field with no meter; no word on a metered field, where the figure is a difference between records and there is nothing to name it but the number. Never "Surplus", never "Balanced". | `parcel_mass_balance()["residual_af"]`; the band from `residual_band_status()` (`closes` within 0.01 AF, `realistic` within a quarter of crop ET, else `large`); whether the groundwater row is the engine's estimate from `parcel_mass_balance()["gw_is_estimated"]` | `Surplus` in `templates/parcels/`; `Balanced` in `templates/parcels/` |
| **Diverted / Returned to stream / Net diversion** | A diversion record's volume; the part returned to the stream; the difference. Net diversion is delivered (direct use) or taken to storage (recharge) according to the record's `diversion_type`, and only delivered water can be consumed. The method keeps its name because stored records and the CalWATRS generator read it; the column does not. | `volume_acre_feet`; `returned_af`; `consumed_acre_feet()` | `Retained` in `templates/surface/`, `Consumptive Use` in `templates/surface/` |
| **Water use recorded, no supply reported** | The part of a field's ETAW in the period that no surface water on record meets, on a field with no well. The platform's stored unmet demand (`residual_disposition = "unmet_demand"`). It states what the rows show and stops: it is never a finding about the grower, and it is never invented pumping (the help pages already say so). Zero renders nothing. | sum of `CalculationRun.unmet_demand_af` over the runs `runs_in_period()` selects for the parcel and period, where `residual_disposition == "unmet_demand"` | `unauthorized` in `templates/parcels/`, `unauthorized` in `templates/accounting/`, `unauthorized` in `templates/geography/`, `Unauthorized` in `templates/parcels/`, `Unauthorized` in `templates/accounting/`, `Unauthorized` in `templates/geography/`, `unpermitted` anywhere, `Unpermitted` anywhere, `unlawful` anywhere, `Unlawful` anywhere, `illegal` anywhere, `Illegal` anywhere, `stolen` anywhere, `Stolen` anywhere |
| **Uses** | The dashboard's and account page's uses: crop ET plus pumped water not consumed. | `consumptive_use_balance()` `consumptive_use_gross` + `water_not_consumed` | no gated phrase |
| **Pumped water not consumed** | Groundwater extraction minus ETAW met by groundwater on an estimated field; on a metered field the reading less the part of ETAW that surface water does not meet, never below 0. | `consumptive_use_balance()["water_not_consumed"]` | no gated phrase |
| **Applied water not consumed** | A term of the field's mass balance, which no page prints: canal water the crop did not use, surface water in excess of ETAW, and pumped water not consumed on an estimated field. | `parcel_mass_balance()` `deep_percolation_af` | no gated phrase |
<!-- vocabulary: end -->

### 13. A label under a heading says the remainder, never the heading again

A label is read under the heading above it. If the heading already says the thing, the label says what is
left to say: the arithmetic ("Not met by supplies"), the unit, the scope ("by source"). The settled phrase
stays the quantity's name where it stands alone (the use area page's popout is titled "Water use recorded,
no supply reported"); only the repeat under its own title goes. Rule 4 still holds: this stops a restating,
it never renames a quantity.

### 14. Text an engine writes onto a record is a sentence a reader can use

Rule 9 forbids a column name in a message; this rule requires more: a description an engine stores is copy, and it must
say what the row is in words the reader would use.

The four sentences are kept in one module,
`accounting/ledger_words.py`, beside the Water column's words, so every word the ledger shows lives in one
file: a share of a headgate's delivery split by estimated use ("Share of 214.58 AF delivered from Stevinson
Diversion Canal Headgate, divided up from the canal total in proportion to each use area's ETAW" (every
description of a demand-weighted split says it in those words, and the weight is each use area's net
consumptive use));
the same split by each use area's share of the canal on file ("…, divided up from the canal total by this use
area's share of the canal on file, 20%, because no use area the canal serves has an estimated use for the
month"); the pumping estimate ("Estimated pumping: the month's estimated use, less
rainfall and canal water delivered"); and the month with none ("No groundwater extraction was derived for
this month; rainfall and delivered surface water covered the estimated use."). The guards:
`tests/test_ledger_words.py` scans every constant through `tests/test_domain_vocabulary.py::scan` and the
rule-12 table, and `tests/test_template_hygiene.py` fails a template that carries an engine sentence or the
phrase "calculation engine" (the template prints the stored description; it composes nothing).

The figure in the sentence is the one the shares sum to
(`consumed_acre_feet()`, not the diverted volume), at the Amount column's precision (two decimals, a
thousands separator), never the four decimals the model stores. Identifiers
follow the map-card rule (DESIGN.md table rule 19, `core.map_labels.map_label`): the headgate's name, never its `MER-POD-…` code.

### 15. Explanatory prose is short, complete sentences

**The rule, in one sentence: a page description, a card intro, a help line, an instruction or an
empty-state line is one or more complete sentences, each with a subject and a finite verb.**

A heading is held to this rule too, and so is wording already approved.

Seven shapes are faults, in any heading or sentence a reader sees:

1. **Two clauses joined by a comma and posing as one heading or sentence.** "Who made it, and where the
   code is" becomes "Who made OpenH2O" or "Where to find the code". "Three sources, and how each is
   known" fails the same way.
2. **A trailing clause tacked on with a comma.** "How the month ends, by what the field has" becomes
   "How a month's figures depend on the field's supplies". "Setting up the platform, in order" fails the
   same way.
3. **A noun phrase presented as a statement.** "One facility of CITY OF MERCED, and the sampling points
   on it." says nothing has happened to anything. "This page holds the facility's record and lists its
   sampling points." is the sentence. A relationship left to "of", "on it", "with" or a colon-list where a
   verb would say it is the same fault.
4. **An em dash in running text.** It becomes a colon, a comma, a full stop or parentheses. A double
   hyphen used as a dash is the same fault.
5. **A filler word:** actually, genuinely, really, simply. It comes out.
6. **A thing acting like a person.** A page does not notice, a record does not arrive with anything, and
   software is not glad to keep learning. The sentence names who does it, or says what the software does.
7. **A slogan or a clever pairing.** "OpenH2O treats that work as the work." and "Real shapes, invented
   owners" are slogans. The plain statement of the fact replaces them.

What is not a fault: a complete imperative ("Pick a zone from the list."); a label of one to three words;
a column header, a map or legend label, a quantity's own name (rules 1 and 12); a colon that introduces
a genuine list after a complete clause ("The file needs three columns: name, date and value."). A heading
may be a plain question ("Who made OpenH2O?") or a plain statement; it may not be two clauses joined by a
comma. Rule 7 still holds: short does not mean padded, and a sentence that only restates its heading is
rule 13's fault, not this rule's cure.

**A table cell that ends with a full stop is a statement, and it has to be a sentence.** A cell with no
full stop is a label, and only shapes 4 to 7 apply to it.

**A definition may stay in dictionary form.** A short line that says what one field or one glossary word
means ("The date establishing seniority.") is a definition, not a statement, and may keep that form. It still carries no em dash.

**The guards.** `tests/test_writing_shapes.py` counts the shapes a pattern can find, in every template,
in the Python that writes onto a screen and in the public guides: an em dash or double hyphen between two
words, the four filler words, a heading of two clauses joined by ", and what" (or who, how, where, why,
when, which), and a heading ending in ", by what". Each file's count may only fall. The other shapes (a
noun phrase posing as a statement, a thing acting like a person, a slogan, and pairs the pattern misses)
need a reader with no project history, reading against this rule's text.
