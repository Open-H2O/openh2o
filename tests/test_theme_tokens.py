# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two themes in static/css/tokens.css: every colour has a light value, and text reads on both grounds.

The site carries a dark theme (`:root`) and a light theme (`html[data-theme="light"]`). Every page takes
its colours from these tokens, so a colour token with no light value leaves the dark value on the light
page, and a text token that reads on one ground and not the other leaves a page that cannot be read.
`--color-entity-*` (the map palette, held equal to map-core.js by test_map_palette_single_source) is the
one family left to a single value. Contrast is WCAG's: 4.5 to 1 for text, with a translucent colour
composited over the ground it sits on.
"""

import re
from pathlib import Path

import pytest

TOKENS = (Path(__file__).resolve().parent.parent / "static" / "css" / "tokens.css").read_text()

# The text tokens and the grounds they are read on.
TEXT_TOKENS = (
    "--color-text-primary",
    "--color-text-secondary",
    "--color-text-tertiary",
    "--color-accent",
    "--color-link",
    "--color-supply",
    "--color-deficit",
    "--color-error",
    "--color-gold",
    "--color-blue-bright",
)
GROUNDS = ("--color-base", "--color-inset", "--color-elevated")


def _strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _block(selector_pattern):
    """The declarations of every rule whose selector matches, later rules winning."""
    css = _strip_comments(TOKENS)
    found = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(selector_pattern, sel.strip()):
            for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body):
                found[name] = " ".join(value.split())
    return found


DARK = _block(r"^:root$|^:root\s*,|html\[data-theme=\"dark\"\]")
LIGHT = _block(r"html\[data-theme=\"light\"\]")


def _rgba(value):
    value = value.strip()
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", value)
    if m:
        h = m.group(1)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)", value)
    if m:
        r, g, b, a = m.groups()
        return (int(r), int(g), int(b), float(a) if a is not None else 1.0)
    raise ValueError(f"not a plain colour: {value!r}")


def _resolve(theme, name):
    value = theme.get(name) or DARK[name]
    m = re.fullmatch(r"var\((--[\w-]+)\)", value)
    return _resolve(theme, m.group(1)) if m else value


def _over(fg, bg):
    r, g, b, a = fg
    return tuple(round(a * c + (1 - a) * d) for c, d in zip((r, g, b), bg[:3])) + (1.0,)


def _luminance(rgb):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg_value, bg_value, ground_value):
    ground = _rgba(ground_value)
    bg = _over(_rgba(bg_value), ground)
    fg = _over(_rgba(fg_value), bg)
    hi, lo = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_contrast_helper_matches_a_pair_worked_by_hand():
    # not wording: a numeric check of the helper. #FFFFFF on #000000 is 21:1 by WCAG's formula,
    # and white at 50% over black composites to #808080 (128), whose ratio to black is 5.32:1
    # (luminance 0.2159; (0.2159 + 0.05) / 0.05).
    assert contrast("#FFFFFF", "#000000", "#000000") == pytest.approx(21.0, abs=0.01)
    assert contrast("rgba(255, 255, 255, 0.5)", "#000000", "#000000") == pytest.approx(5.32, abs=0.01)


def test_the_light_theme_exists():
    assert LIGHT, "tokens.css has no html[data-theme=\"light\"] block"


def test_every_colour_token_has_a_light_value():
    colour_names = [n for n in DARK if n.startswith("--color-") and not n.startswith("--color-entity-")]
    missing = [n for n in colour_names if n not in LIGHT]
    assert not missing, f"colour tokens with no light value: {missing}"


@pytest.mark.parametrize("theme_name", ["dark", "light"])
@pytest.mark.parametrize("text", TEXT_TOKENS)
def test_text_reads_on_every_ground(theme_name, text):
    theme = DARK if theme_name == "dark" else {**DARK, **LIGHT}
    page = _resolve(theme, "--color-base")
    for ground in GROUNDS:
        ratio = contrast(_resolve(theme, text), _resolve(theme, ground), page)
        assert ratio >= 4.5, f"{theme_name}: {text} on {ground} is {ratio:.2f}:1, under 4.5:1"


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_no_shadows(theme_name):
    theme = DARK if theme_name == "dark" else {**DARK, **LIGHT}
    shadows = {n: v for n, v in theme.items() if n.startswith("--shadow-")}
    for name in shadows:
        value = theme[name]
        while (m := re.fullmatch(r"var\((--[\w-]+)\)", value)):
            value = theme[m.group(1)]
        assert value == "none", f"{theme_name}: {name} is {value!r}; the look has no shadows"
