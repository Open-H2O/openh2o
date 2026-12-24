# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every map offers Map and Aerial, and Map follows the theme.

The dark and the light vector styles are both baked into each map's style, so
a switch of base or of theme is a visibility flip. They read one tile source and
share layer names such as ``water``, so the light layers carry a ``light-``
prefix; two layers with one id would make MapLibre refuse the style. The
browser behaviour (the swap, the camera staying put) is checked by the probe in
the phase's work folder; this pins what the file declares.
"""

import json
import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from tests.test_map_legend import UserFactory

ROOT = Path(__file__).resolve().parent.parent
MAP_CORE_JS = ROOT / "static/js/map-core.js"


def _array(name):
    """The JSON array assigned to ``OH2O.<name>`` in map-core.js."""
    source = MAP_CORE_JS.read_text()
    start = re.search(rf"OH2O\.{name}\s*=\s*", source).end()
    end = source.index(";\n", start)
    return json.loads(source[start:end])


class TestTheLightLayers:
    def test_every_light_layer_id_starts_with_light(self):
        layers = _array("_LIGHT_LAYERS")
        assert len(layers) >= 40, "the light style is missing: Positron has 55 layers"
        assert [
            layer["id"] for layer in layers if not layer["id"].startswith("light-")
        ] == []

    def test_no_light_id_repeats_a_dark_id(self):
        dark = {layer["id"] for layer in _array("_DARK_LAYERS")}
        light = {layer["id"] for layer in _array("_LIGHT_LAYERS")}
        assert dark & light == set()

    def test_the_id_list_names_exactly_the_light_layers(self):
        assert _array("_LIGHT_LAYER_IDS") == [
            layer["id"] for layer in _array("_LIGHT_LAYERS")
        ]

    def test_the_road_shields_are_left_out(self):
        assert [
            layer["id"] for layer in _array("_LIGHT_LAYERS") if "shield" in layer["id"]
        ] == []

    def test_light_layers_read_the_one_tile_source_the_dark_map_reads(self):
        sources = {
            layer["source"] for layer in _array("_LIGHT_LAYERS") if "source" in layer
        }
        assert sources == {"openmaptiles"}

    def test_the_two_grounds_are_the_themes_fields(self):
        source = MAP_CORE_JS.read_text()
        assert re.search(r"_GROUND = \{ dark: '#0A0F14', light: '#EFECE4' \}", source)
        ground = [
            layer for layer in _array("_DARK_LAYERS") if layer["id"] == "background"
        ][0]
        assert ground["paint"]["background-color"] == "#0A0F14"


@pytest.mark.django_db
class TestTheMapPageButton:
    def _page(self):
        client = Client()
        client.force_login(UserFactory())
        response = client.get(reverse("geography:map"))
        assert response.status_code == 200
        return response.content.decode()

    def test_the_button_reads_map_and_has_the_new_id(self):
        html = self._page()
        assert re.search(r'<button id="btn-map"[^>]*switchBase\(\'map\'\)', html)
        assert "btn-dark" not in html
        toolbar = html[html.index('<div id="toolbar">') :]
        assert re.search(r"</svg> Map\s*</button>", toolbar)
        assert "</svg> Dark" not in toolbar

    # not wording: a JavaScript option in the page source, which no person reads.
    def test_the_page_still_opens_on_aerial(self):
        assert "basemap: 'aerial'" in self._page()
