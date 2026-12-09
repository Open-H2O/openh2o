# Water budget terms

This page compares OpenH2O's water budget terms with two outside references: the
California Department of Water Resources' *Handbook for Water Budget Development: With or
Without Models*, and the budget columns that an IWFM (Integrated Water Flow Model)
groundwater model writes out.

OpenH2O calculates its figures in acre-feet for one use area and one month. The
handbook and an IWFM model work with larger areas: a water budget zone in the
handbook, and a subregion in an IWFM model.

DWR's *Handbook for Water Budget Development: With or Without Models* is a draft. The
published copy is marked DRAFT on its cover. No final version could be found to cite
when this page was checked in December 2026. Page numbers on this page are the
handbook's printed page numbers.

The IWFM columns come from the C2VSimFG v1.5 model package, the fine-grid version of
the California Central Valley Groundwater Surface Water Simulation model. Its budget
files were written by IWFM's root zone package version 4.11, and later IWFM versions
can name some columns differently. Several rows also cite the crosswalk in section 7
of the handbook: Figure 7-55 and sections 7.4.4 and 7.4.5. The Department of Water
Resources based that crosswalk on an older sample IWFM model.

## Term by term

| OpenH2O term | DWR handbook term | IWFM column | How they compare |
|---|---|---|---|
| Crop ET | Evapotranspiration: "Volume of water entering the atmosphere through the combined process of evaporation from soil and plant surfaces and transpiration from plants." (Table 1-1, p. 9) | Ag. Actual ET (-). The handbook's Figure 7-55 matches Evapotranspiration to the sum of Ag. Actual ET, Urban Actual ET and Native & Riparian Actual ET. | The handbook's term covers all the land in a budget zone. OpenH2O's figure covers the crop on one use area. |
| ETAW | ETAW: "ET of applied water (ETAW) is the amount of irrigation water needed to meet total crop ET in excess of effective precipitation." (section 3.2.1, p. 52) | Ag. ETAW | OpenH2O's calculation matches the handbook's definition, except that in a fallow month with rain ETAW is negative. Same name as IWFM's "Ag. ETAW"; compared by name only (see the note under the table). |
| Effective precipitation | Effective precipitation: "Effective precipitation is the amount of precipitation stored in the root zone that is available for crop ET." (section 3.2.1, p. 52) | Ag. Effective Precipitation | Same name as IWFM's "Ag. Effective Precipitation"; compared by name only (see the note under the table). |
| Delivered | Surface Water (SW) Delivery: "Volume of surface water delivered to a water budget zone." The definition goes on to say that a delivery is smaller than the diversion by the amount lost to conveyance seepage and evaporation along the way. (Table 1-1, p. 11) | Ag. Deliveries (-). The handbook's Figure 7-55 matches Surface Water Delivery to the sum of Ag. Deliveries and Urban Deliveries. | OpenH2O's figure and the handbook's term match closely. Each counts the water that reaches the land after conveyance losses. |
| ETAW met by surface water | None found. | None found. | OpenH2O defines this figure itself. |
| Infiltration of applied water | Percolation: "Volume of applied water and precipitation that travels from the root zone to the unsaturated zone of the aquifer; this water then travels either vertically into the groundwater system or horizontally into the surface stream system." (Table 1-1, p. 10) | Ag. Percolation (-) in the root zone budget. The matching line in the groundwater budget is Deep Percolation (+). | The handbook's term covers applied water and rain together. OpenH2O's figure covers canal water and pumped water, and OpenH2O calculates it from the irrigation efficiency and the month's ETAW. The name Infiltration of applied water follows the state's wording: 23 CCR 354.18(b)(2) lists inflow to the groundwater system by water source type, including "infiltration of precipitation, applied water, and surface water systems." |
| ETAW met by groundwater | None found. | Ag. ET from Groundwater is the nearest by name. | Compared by name only (see the note under the table). |
| Groundwater extraction | Groundwater (GW) Extraction: "Volume of groundwater pumped (extracted) from the underlying aquifer(s) for use within the water budget zone. It does not include groundwater export, stored water extraction, and stored water export." (Table 1-1, p. 9) | Ag. Pumping (-). The handbook's Figure 7-55 matches Groundwater Extraction to the sum of Ag. Pumping and Urban Pumping. | OpenH2O's figure matches the handbook's term closely. It is an estimate on a use area without a meter, and a measurement on a use area with one. |
| Surface water in excess of ETAW | None found. | None found. | OpenH2O defines this figure itself. The use area's mass balance counts it under Uses, in Infiltration of applied water, with the rest of the delivery that does not become ETAW. |
| Canal evaporation | Conveyance Evaporation: "Volume of water evaporated into the atmosphere from conveyance facilities, other than streams, during water delivery." (Table 1-1, p. 9) | Non-recoverable Loss, in the diversion budget. Section 7.4.4 of the handbook names the same column. | OpenH2O's figure matches the handbook's term. OpenH2O deducts the share from the headgate total before dividing the rest among the use areas, and does not credit this water to any zone or use area. |
| Canal seepage | Conveyance Seepage: "Volume of water recharged to the groundwater system from the conveyance facilities, other than streams, during water delivery." (Table 1-1, p. 9) | Recoverable Loss, in the diversion budget. Section 7.4.5 of the handbook names the same column. | OpenH2O's figure matches the handbook's term. OpenH2O deducts the share from the headgate total before dividing the rest among the use areas. |
| Spill | No term in Table 1-1. The handbook's guidance on return flow says to count operational spills as Return Flow (p. 143). | None found. | OpenH2O deducts the share from the headgate total before dividing the rest among the use areas, and does not credit this water to any zone or use area. The handbook counts the same water as return flow. |
| Return flow | Return Flow: "Volume of applied water that is not consumptively used and flows to the surface water system. It includes treated wastewater discharges to the surface water system." (Table 1-1, p. 10) | Ag. Net Return Flow. The handbook's Figure 7-55 matches Return Flow to the sum of Ag. Net Return Flow and Urban Net Return Flow. | The two match in part. The handbook's term covers applied water that is not consumptively used. OpenH2O's figure can also include water that passed through without being applied, such as a hydropower release. |
| Water use recorded, no supply reported | None found. | Ag. Shortage (=) is the nearest by name. | The two are calculated differently. In the IWFM column headers, Ag. Shortage equals Ag. Supply Requirement minus Ag. Pumping, Ag. Deliveries and "Ag. Inflow as Surface Runoff". OpenH2O's figure is crop ET minus effective precipitation and minus ETAW met by surface water. The figure comes from the records and does not describe what the grower did. |

The ETAW, Effective precipitation and ETAW met by groundwater rows compare OpenH2O's
terms with the IWFM columns "Ag. ETAW", "Ag. Effective Precipitation" and "Ag. ET from
Groundwater" by name only. Each column has the name, or the nearest name, of the OpenH2O
term. How IWFM calculates these columns has not been examined, and the two may differ.

## How OpenH2O calculates each figure

**Crop ET**

OpenET's satellite estimate of the use area's evapotranspiration for the month
(`gross_et_af`). For a use area with OpenET fields on record, OpenH2O adds up each
OpenET field's estimate on that field's acres inside the use area. In a month the use
area is marked fallow, OpenH2O counts it as 0.

**ETAW**

Crop ET minus effective precipitation (`net_consumptive_use_af`).

**Effective precipitation**

Calculated from gridMET rain by the method chosen on the Methodology Settings page
(`effective_precip_af`). The default method is USDA-SCS (TR-21).

**Delivered**

The canal water that the ledger's `surface_diversion` rows record as delivered to the
use area in the month. OpenH2O deducts the canal's losses before it divides a headgate's
total among the use areas.

**ETAW met by surface water**

The delivered water times the use area's irrigation efficiency, or the month's ETAW,
whichever is smaller. OpenH2O stores the full product as `surface_water_af`.

**Infiltration of applied water**

Infiltration of applied water is the canal water and pumped water applied to a use area
that its crop did not take up, counted alike as a canal part plus a pumped part and
summed over the months that have a calculation run; the Dashboard and the water account
pages list it under Uses, beside crop ET. A use area's mass balance has a term of the
same name, which the pages do not print: the Dashboard's figure reads the delivery each
month's run used, while the mass balance's term reads the deliveries on the ledger, and
the paragraphs below set that term out.

The surface part (`deep_percolation_surface_af`) is the canal water delivered to the use
area less the part the crop used:

- The delivery comes from the ledger's `surface_diversion` rows, before the irrigation
  efficiency is applied.
- The part the crop used is ETAW met by surface water. It is the surface water counted
  against ETAW (`surface_water_af`) minus the surface water in excess of ETAW
  (`over_delivery_af`).

The surface part is the surface part of the mass balance's `deep_percolation_af`.

The pumped part (`deep_percolation_gw_af`) applies on a use area with a well and no
meter reading. It is the groundwater extraction estimate (`gw_extracted_af`) less ETAW
met by groundwater (`final_af`).

The pumped part for a period is summed over the period's calculated months. The surface
part is every delivery in the period less the crop's use summed over the calculated
months. A delivery in a month with no calculation therefore counts in full. When the
period has no calculated month, infiltration of applied water is 0.

**ETAW met by groundwater**

On a use area with a well and no meter reading for the month, ETAW minus ETAW met by
surface water (`final_af`, which OpenH2O writes to the month's calculated ledger row).

**Groundwater extraction**

On a use area with a well and no meter reading, OpenH2O divides ETAW met by groundwater
by the use area's irrigation efficiency (`gw_extracted_af`). On a use area with a meter
reading, or with a share of its well's meter reading, OpenH2O uses that reading or that
share. OpenH2O charges this figure against a groundwater allocation.

**Surface water in excess of ETAW**

The part of the delivered water times the use area's irrigation efficiency that is above
the month's ETAW (`over_delivery_af`). When rain alone exceeds crop ET, the surplus rain
is not part of this figure. A setting on the Delivery Settings page controls how OpenH2O
treats this water.

**Canal evaporation**

A share of each month's direct-use diversion at a point of diversion into a canal or
ditch, after subtracting any water returned to the stream (`evaporation_fraction`). When
a point of diversion uses the default losses, the share is 1 percent for an open canal
and 0 for a pipe.

**Canal seepage**

A share of each month's direct-use diversion at a point of diversion into a canal or
ditch, after subtracting any water returned to the stream (`seepage_fraction`). When a
point of diversion uses the default losses, the share is 25 percent for an unlined
canal, 5 percent for a lined canal and 0 for a pipe, and 0 for a new point whose lining
is not stated. The defaults come from FAO Irrigation and Drainage Paper 61 and the
published water management plans of two irrigation districts whose canals are about 90
percent lined.

OpenH2O records the seepage in the water budget of the zone that contains the point of
diversion, outside that zone's Available groundwater, and credits a water account only
when an administrator chooses that on Delivery Settings. A zone is OpenH2O's record of
one management area with its own allocations. For a point outside every zone, OpenH2O
uses the zone of the use area that received the most water that month. When that use
area is outside every zone too, OpenH2O does not record the seepage in a zone.

**Spill**

A share of each month's direct-use diversion at a point of diversion into a canal or
ditch, after subtracting any water returned to the stream (`spill_fraction`). The share
is 0 unless the organization sets it, and the canal's lining does not change it.

**Return flow**

The part of a diversion that the organization records as returned to the stream
(`returned_af` on the diversion record).

**Water use recorded, no supply reported**

On a use area with no well, the part of the month's ETAW that the canal water on record
does not meet (`unmet_demand_af`).

Most of the code names on this page belong to `CalculationRun` in `accounting/models.py`.
The three canal-loss shares are on `PointOfDiversion`, and `returned_af` is on
`DiversionRecord`. Both of those models are in `surface/models.py`.

## Sources

- California Department of Water Resources, [*Handbook for Water Budget Development:
  With or Without Models* (draft)](https://data.cnra.ca.gov/dataset/260b8ce3-a012-48cb-bfc6-d7fe8e22db97/resource/bda1606e-34f4-44e6-8da4-8c8a615543ef/download/handbook-for-water-budget-development-with-or-without-models.pdf),
  link checked December 2026.
- [C2VSimFG v1.5 model package](https://data.cnra.ca.gov/dataset/31f3ddf8-752a-4b04-99e0-2a9f9139817a/resource/3b767c87-7abe-4686-91a1-550006d69e60/download/c2vsimfg_v1.5_model_files.zip.zip)
  (the Land and Water Use Budget, Root Zone Budget, Groundwater Budget and Diversion
  Budget workbooks), link checked December 2026.
