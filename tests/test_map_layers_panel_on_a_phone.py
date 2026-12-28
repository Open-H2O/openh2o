# SPDX-License-Identifier: AGPL-3.0-or-later
"""On a phone the Map page's Layers panel starts closed, and its tools show icons only.

Open, the panel covered nearly all of a 390 px screen's map. The suite has no browser, so
this reads the script and the stylesheet: the closed state must be set by the script, apply
only below 768 px, and leave a button that says whether the panel is open.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "static/js/map-engine.js").read_text()
CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "static/css/map-engine.css").read_text(), flags=re.S)


def _phone_rules(near=".panel-closed"):
    start = CSS.rindex("@media (max-width: 767px)", 0, CSS.index(near))
    depth = 0
    for i in range(CSS.index("{", start), len(CSS)):
        depth += {"{": 1, "}": -1}.get(CSS[i], 0)
        if depth == 0:
            return CSS[start:i], CSS[:start] + CSS[i + 1:]
    raise AssertionError("the phone block does not close")


def test_the_panel_starts_closed_and_its_button_says_so():
    assert "panel.classList.add('panel-closed')" in JS
    assert "openBtn.setAttribute('aria-expanded', 'false')" in JS
    assert "openBtn.setAttribute('aria-expanded', String(!closed))" in JS
    assert "openBtn.setAttribute('aria-controls', 'layers-panel-body')" in JS
    assert "body.id = 'layers-panel-body'" in JS


def test_the_closed_state_hides_rows_on_a_phone_only():
    phone, wide = _phone_rules()
    assert re.search(r"#controls\.panel-closed \.panel-body[^{]*\{[^}]*display:none", phone)
    assert re.search(r"\.panel-open \{[^}]*display:flex", phone)
    assert "panel-closed" not in wide
    assert re.search(r"\.panel-open \{ display:none; \}", wide)


def test_reset_north_and_measure_keep_their_names_when_only_the_icon_shows():
    page = (ROOT / "templates/geography/map.html").read_text()
    buttons = re.findall(r"<button[^>]*class=\"tb-btn\"[^>]*title=\"(\w+)\">.*?</button>", page, flags=re.S)
    words = re.findall(r'<span class="tb-word">(\w+)</span>', page)
    assert buttons == words == ["Reset", "North", "Measure"]
    phone, wide = _phone_rules(near="#toolbar .tb-word")
    assert "clip-path:inset(50%)" in phone
    assert "display:none" not in phone
    assert "tb-word" not in wide


def test_a_phone_frames_the_area_without_leaving_room_for_the_closed_panel():
    """The wide frame keeps 320 px free for the panel, more than a phone's map can give.

    MapLibre then refuses the fit and the map stays zoomed out to most of the state.
    """
    page = (ROOT / "templates/geography/map.html").read_text()
    pads = {
        name: {side: int(px) for side, px in re.findall(r"(\w+): (\d+)", body)}
        for name, body in re.findall(r"(fitBoundsPadding\w*): \{([^}]*)\}", page)
    }
    assert pads["fitBoundsPadding"]["right"] == 320
    phone = pads["fitBoundsPaddingPhone"]
    # A 320 px phone, the narrowest in use, keeps most of its width for the area.
    assert phone["left"] + phone["right"] <= 80
    assert "matchMedia('(max-width: 767px)')" in JS
    # The first frame, the frame once the layers load, and Reset all ask the same function.
    assert JS.count("map.fitBounds(MAP_CONFIG.fitBounds, { padding: framePadding(") == 3
    assert JS.count("map.fitBounds(MAP_CONFIG.fitBounds") == 3
