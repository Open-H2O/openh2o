# SPDX-License-Identifier: AGPL-3.0-or-later
"""The map's controls are opaque, flat and read tokens only.

Design E draws a map control opaque on the ground color inside a control outline,
with no blur, no shadow and no glow. The old panels mixed the ground with
transparent in ``oklch``, whose lost hue computes as red: pink in the light theme,
brown in the dark one. This reads ``map-engine.css`` as written, since the browser
measurement (the computed background of ``#controls`` equals ``--color-card`` in
both themes) lives in the phase's probe.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = re.sub(
    r"/\*.*?\*/", "", (ROOT / "static/css/map-engine.css").read_text(), flags=re.S
)


def test_no_control_blurs_or_mixes_with_transparent():
    assert "backdrop-filter" not in CSS
    assert "color-mix" not in CSS


def test_the_only_shadow_declared_is_none():
    """MapLibre's own stylesheet shadows its zoom group and popups; those are switched off."""
    shadows = re.findall(r"box-shadow\s*:\s*([^;]+);", CSS)
    assert [s.strip() for s in shadows if not s.strip().startswith("none")] == []
    assert "text-shadow" not in CSS


def test_no_color_literal_and_no_dead_fallback():
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", CSS) == []
    assert re.findall(r"var\(--[a-z0-9-]+\s*,", CSS) == []
    assert "rgba(" not in CSS


def test_the_panel_title_is_plain_and_the_section_names_are_sentence_case():
    title = re.search(r"#controls h3, \.panel-head h3 \{([^}]*)\}", CSS).group(1)
    assert (
        "text-transform" not in title
        and "::before" not in CSS.split("#controls h3")[1][:400]
    )
    section = re.search(r"\.layer-section-header \{([^}]*)\}", CSS).group(1)
    assert (
        "uppercase" not in section
        and "14px"
        in (ROOT / "static/css/tokens.css").read_text().split("--fs-xs:")[1][:8]
    )


def test_a_popup_has_a_square_hairline_frame_and_no_colored_edge():
    popup = re.search(r"\.maplibregl-popup-content \{([^}]*)\}", CSS).group(1)
    assert "border-left" not in popup
    assert "border-radius:var(--radius-lg)" in popup.replace(" ", "")
    title = re.search(
        r"\.maplibregl-popup-content strong:first-child \{([^}]*)\}", CSS
    ).group(1)
    assert "background" not in title


def test_a_layer_row_is_28_px_and_a_count_is_a_plain_figure():
    assert re.search(r"\.layer-toggle \{[^}]*height:28px", CSS)
    count = re.search(r"\.layer-count \{([^}]*)\}", CSS).group(1)
    assert "background" not in count and "mono" not in count


def test_the_pressed_button_takes_the_primary_buttons_colors():
    active = re.search(r"\.tb-btn\.active \{([^}]*)\}", CSS).group(1)
    assert "var(--color-primary-bg)" in active and "var(--color-primary-ink)" in active


def test_the_map_page_keeps_no_zoom_rules_of_its_own():
    page = (ROOT / "templates/geography/map.html").read_text()
    style = page[page.index("<style>") : page.index("</style>")]
    assert not re.search(r"(?<![\w-])zoom\s*:", style)
