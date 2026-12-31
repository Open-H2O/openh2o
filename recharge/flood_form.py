# SPDX-License-Identifier: AGPL-3.0-or-later
"""Words that are the Board's own: the self-certification of section 14.

Copied from the State Water Board's "Flood Recharge Diversions (Water Code
1242.1) Reporting Forms" as published on 2026-12-30: four groups, eighteen
boxes. The sheet prints them unticked, and OpenH2O stores no answer to any of
them. When the Board revises its form, change them here.
"""

SELF_CERTIFICATION = (
    ("Please verify that you HAVE NOT diverted at:", (
        "Any barns, ponds, or lands where manure or waste from an animal facility that generates "
        "waste from the feeding and housing of animals for more than 45 days per year in a "
        "confined area that is not vegetated are applied.",
        "Any agricultural field that has been identified as an outlier with respect to nitrogen "
        "application by any of the following: The board, appropriate regional board, "
        "agricultural coalition charged with implementation of the Irrigated Lands Regulatory "
        "Program.",
        "Any area that could cause damage to critical levees, infrastructure, wastewater and "
        "drinking water systems, drinking water wells or drinking water supplies, or exacerbate "
        "the threat of flood and other health and safety concerns.",
        "Any area that has not been in active irrigated agricultural cultivation within the past "
        "three years, including grazing lands, annual grasslands, and natural habitats. This "
        "limitation does not apply to facilities already constructed for the purpose of "
        "groundwater recharge or managed wetlands.",
    )),
    ("Please verify which of these apply:", (
        "Diversions utilize existing infrastructure.",
        "Diversions do not require new permanent construction.",
        "Diversions utilize temporary pumps.",
        "Diversions from tributaries to the Sacramento-San Joaquin Delta would occur under excess "
        "conditions as described in Water Board's Technical Guidance document.",
        "Screens constructed of any rigid material, perforated, woven, or slotted, that provides "
        "water passage while physically excluding fish.",
        "Screen face is parallel to the flow and adjacent to the water\u2019s edge.",
        "Upstream and downstream transitions to the screen structure are designed and "
        "constructed to minimize eddies upstream of, in front of, and downstream of the screen, "
        "while minimizing entrainment to the degree feasible.",
        "Diverter has reviewed fish screen recommendations and design parameters as described in "
        "Water Board's Technical Guidance document.",
    )),
    ("Please check if apply to either the LOCAL or REGIONAL AGENCY:", (
        "Has adopted a local plan of flood control.",
        "Has considered flood risk as part of its most recently adopted general plan.",
        "Diversion trigger identified by local or regional agency in a Proclaimed Drought "
        "County, per Executive Order N-16-25.",
        "Has given notice via its internet website/electronic distribution list/emergency "
        "notification service/another means of public notice, that flows downstream of the point "
        "of diversion are at imminent risk of flooding and inundation of land, roads, or "
        "structures. Request provide notice as attachment.",
    )),
    ("Check if the following APPLY to your diversions:", (
        "Ceased when the flood conditions described in the public notice have abated to the "
        "point there is no longer a risk of flooding.",
        "PERSON OR ENTITY MAKING THE DIVERSION FOR GROUNDWATER RECHARGE DOES NOT CLAIM ANY WATER "
        "RIGHT BASED ON THAT DIVERSION AND RECHARGE.",
    )),
)
