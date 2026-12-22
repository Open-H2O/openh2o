# SPDX-License-Identifier: AGPL-3.0-or-later
"""A list's short filter is a row of radio buttons that offers every choice the
view knows, marks the one in use, and sends the list's own request.

Each list keeps its filter's name and values, so an address saved with
`?status=active` still opens the same list. The expected choices come from the
view's own context, never from a copy here, so a new status that the control
does not offer fails.
"""

from html.parser import HTMLParser

import factory
import pytest
from django.contrib.auth.hashers import make_password
from django.test import Client
from django.urls import reverse


class UserFactory(factory.django.DjangoModelFactory):
    """Local, matching the house convention: every suite file defines its own."""

    class Meta:
        model = "core.User"

    username = factory.Sequence(lambda n: f"segmented{n}")
    email = factory.Sequence(lambda n: f"segmented{n}@example.com")
    password = factory.LazyFunction(lambda: make_password("testpass123"))
    is_active = True


@pytest.fixture
def auth_client(db):
    client = Client()
    client.force_login(UserFactory())
    return client


class _Radios(HTMLParser):
    """The radio buttons of one name inside a fieldset: value, words, checked, attributes."""

    def __init__(self, name):
        super().__init__()
        self.name, self.radios, self.legend = name, [], ""
        self._fieldset = self._label = self._legend = False
        self._words = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "fieldset":
            self._fieldset = True
        elif tag == "legend" and self._fieldset:
            self._legend = True
        elif tag == "label":
            self._label, self._words = True, []
        elif (
            tag == "input"
            and self._fieldset
            and attrs.get("type") == "radio"
            and attrs.get("name") == self.name
        ):
            self.radios.append({"value": attrs.get("value", ""), "checked": "checked" in attrs, "attrs": attrs})

    def handle_data(self, data):
        if self._legend:
            self.legend += data
        elif self._label:
            self._words.append(data)

    def handle_endtag(self, tag):
        if tag == "fieldset":
            self._fieldset = False
        elif tag == "legend":
            self._legend = False
        elif tag == "label":
            if self._label and self.radios and "words" not in self.radios[-1]:
                self.radios[-1]["words"] = " ".join("".join(self._words).split())
            self._label = False


STATIONS = [("1", "Syncing"), ("0", "Not syncing"), ("all", "All")]

# route, the filter's name, the words of its first choice, the context key its choices come from
LISTS = [
    ("wells:list", "status", "All statuses", "status_choices"),
    ("parcels:list", "status", "All statuses", "status_choices"),
    ("surface:pod_list", "status", "All statuses", "status_choices"),
    ("surface:water_rights_list", "status", "All statuses", "status_choices"),
    ("geography:zone_list", "zone_type", "All types", "zone_type_choices"),
    ("drinking:sampling_points", "point_type", "All Point Types", "point_type_choices"),
    ("datasync:station_list", "active", None, None),
]


def _read(client, route, name, value=None):
    response = client.get(reverse(route), {name: value} if value is not None else {})
    assert response.status_code == 200
    parser = _Radios(name)
    parser.feed(response.content.decode())
    return response, parser


def _expected(response, first, key):
    if key is None:
        return STATIONS
    return [("", first)] + [(str(v), str(label)) for v, label in response.context[key]]


@pytest.mark.parametrize("route,name,first,key", LISTS, ids=[row[0] for row in LISTS])
class TestSegmentedFilter:
    def test_it_offers_every_choice_and_five_at_most(self, auth_client, route, name, first, key):
        response, parser = _read(auth_client, route, name)
        assert [(r["value"], r["words"]) for r in parser.radios] == _expected(response, first, key)
        assert len(parser.radios) <= 5, "a longer list of choices stays a select"
        assert parser.legend.strip(), "the group of radio buttons has no name for a screen reader"

    def test_the_choice_in_use_is_the_one_marked(self, auth_client, route, name, first, key):
        response, parser = _read(auth_client, route, name)
        assert [r["checked"] for r in parser.radios].index(True) == 0
        assert sum(r["checked"] for r in parser.radios) == 1
        for value, _ in _expected(response, first, key)[1:]:
            _, picked = _read(auth_client, route, name, value)
            assert [r["value"] for r in picked.radios if r["checked"]] == [value]

    def test_a_choice_asks_the_list_for_its_rows_with_the_search_kept(self, auth_client, route, name, first, key):
        """The request sits on each radio or on the fieldset around them; either way the page
        names this list, the results it fills, and the search field it carries along."""
        response, parser = _read(auth_client, route, name)
        body = response.content.decode()
        block = body[body.rindex("<fieldset", 0, body.index(f'name="{name}"')):]
        block = block[: block.index("</fieldset>")]
        assert f'hx-get="{reverse(route)}"' in block
        assert 'hx-target="#results"' in block
        assert "[name='q']" in block or "#filter-search" in block
        assert f'<select id="filter-{name}"' not in body
