# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a map draws follows the base map under it, not the page's theme.

Two things drew from the page's theme and read wrongly on the wrong background. A
station's freshness mark took ``--color-fresh``, ``--color-stale`` and ``--color-dormant``
from the root, so a light-theme visitor on the aerial (the first state anyone sees) got
dark green, dark gold and near-black on a dark photo. And a key in the Layers panel
used the pale aerial colors on a pale panel, where the map itself draws them over a
dark casing. The table's status dots below the map keep the theme's colors.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = re.sub(
    r"/\*.*?\*/", "", (ROOT / "static/css/tokens.css").read_text(), flags=re.S
)
MAP_CSS = re.sub(
    r"/\*.*?\*/", "", (ROOT / "static/css/map-engine.css").read_text(), flags=re.S
)

# The dark theme's three freshness values, and the light theme's: what each base takes.
DARK = {
    "--color-fresh": "#62bf87",
    "--color-stale": "#d9a650",
    "--color-dormant": "#b3bec6",
}
LIGHT = {
    "--color-fresh": "#2f7a2b",
    "--color-stale": "#8a610f",
    "--color-dormant": "#39424a",
}


def _block(base):
    found = re.findall(r'\[data-map-base="%s"\]\s*\{([^{}]*)\}' % base, TOKENS)
    assert len(found) == 1, f'tokens.css needs one [data-map-base="{base}"] block'
    return {
        k: v.strip().lower()
        for k, v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", found[0])
    }


def _luminance(h):
    h = h.lstrip("#")
    r, g, b = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)
    ]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class TestFreshnessFollowsTheMapsBackground:
    def test_the_dark_base_takes_the_dark_themes_values_in_either_theme(self):
        block = _block("dark")
        assert {k: block.get(k) for k in DARK} == DARK

    def test_the_light_base_takes_the_light_themes_values(self):
        block = _block("light")
        assert {k: block.get(k) for k in LIGHT} == LIGHT

    def test_the_freshness_map_reads_the_colors_from_the_maps_own_element(self):
        text = (ROOT / "templates/datasync/partials/_freshness_map.html").read_text()
        reader = text[text.index("function freshToken") : text.index("var FRESH_META")]
        assert "documentElement" not in reader, (
            "the marks still read the page's theme off the root"
        )
        assert "getComputedStyle(el)" in reader

    def test_a_station_map_card_starts_on_the_dark_palette_before_its_script_runs(self):
        for rel in (
            "templates/datasync/station_list.html",
            "templates/datasync/partials/_monitoring_content.html",
        ):
            text = (ROOT / rel).read_text()
            assert re.search(r'<div class="card-raised" data-map-base="dark"', text), (
                rel
            )

    def test_the_status_dots_beside_the_table_keep_the_themes_colors(self):
        css = re.sub(
            r"/\*.*?\*/", "", (ROOT / "static/css/app.css").read_text(), flags=re.S
        )
        for state, token in (
            ("fresh", "fresh"),
            ("stale", "stale"),
            ("dead", "dormant"),
        ):
            rule = re.search(r"\.freshness-dot--%s\s*\{([^}]*)\}" % state, css).group(1)
            assert f"var(--color-{token})" in rule
        assert "data-map-base" not in css


class TestAKeyIsReadableOnItsOwnPanel:
    """Light theme, aerial palette: the swatch gets the casing the mark has on the map."""

    SELECTOR = re.compile(
        r'html\[data-theme="light"\] \[data-map-base="dark"\] ([^{]+)\{([^}]*)\}'
    )

    def _rules(self):
        return self.SELECTOR.findall(MAP_CSS)

    def test_every_line_and_mark_swatch_has_the_casing_outline(self):
        covered = " ".join(sel for sel, _ in self._rules())
        for cls in (
            ".swatch-line",
            ".swatch-dot",
            ".swatch-square",
            ".swatch-custom",
            ".layer-swatch-dashed",
            ".swatch-mark",
            ".swatch-triangle",
            ".swatch-diamond",
        ):
            assert cls in covered, (
                f"{cls} has no casing on a light panel over the aerial palette"
            )

    def test_the_outline_is_one_pixel_each_side_in_the_frame_casing_token(self):
        body = " ".join(b for _, b in self._rules())
        shadows = re.findall(r"drop-shadow\(([^)]*)\)", body)
        assert sorted(s.split()[0:2] for s in shadows) == sorted(
            [["1px", "0"], ["-1px", "0"], ["0", "1px"], ["0", "-1px"]]
        )
        assert all(
            "var(--color-entity-frame-casing" in s and s.split()[2] == "0"
            for s in shadows
        )

    def test_the_casing_reads_3_to_1_on_the_light_panel(self):
        root = re.search(
            r"--color-entity-frame-casing:\s*(#[0-9A-Fa-f]{6})", TOKENS
        ).group(1)
        card = re.findall(r"--color-card:\s*(#[0-9A-Fa-f]{6})", TOKENS)[
            1
        ]  # the light theme's
        assert card.lower() == "#f6f4ef"
        assert _contrast(root, card) >= 3

    def test_no_casing_where_the_panel_is_dark_or_the_palette_is_the_light_one(self):
        every = re.findall(r"drop-shadow", MAP_CSS)
        assert len(every) == len(
            re.findall(r"drop-shadow", " ".join(b for _, b in self._rules()))
        )
        assert '[data-map-base="light"] .swatch' not in MAP_CSS
        assert not re.search(r'html\[data-theme="dark"\][^{]*swatch', MAP_CSS)
