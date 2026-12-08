# SPDX-License-Identifier: AGPL-3.0-or-later
"""The About page's and the public landing page's source links follow SOURCE_CODE_URL.

The footer already follows the setting (test_source_code_url_footer). A site that
runs a modified copy must also send About-page and landing-page visitors to its
own copy, so these links read the same value the footer does, with the same
fallback when the value is not a web address.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

DEFAULT = "https://github.com/Open-H2O/openh2o"
FORK = "https://git.example.org/water-district/openh2o-fork"


def _page(name):
    response = Client().get(reverse(name))
    assert response.status_code == 200
    return response.content.decode()


def _repository_links(html):
    """Every link to the repository itself (not to a file inside it)."""
    return [href for href in re.findall(r'href="([^"]*)"', html) if href in (DEFAULT, FORK)]


def test_the_about_page_links_the_default_when_nothing_is_set(settings):
    settings.SOURCE_CODE_URL = DEFAULT
    assert _repository_links(_page("about")).count(DEFAULT) >= 3  # footer + two in the page


def test_a_configured_address_changes_every_about_page_link(settings):
    settings.SOURCE_CODE_URL = FORK
    links = _repository_links(_page("about"))
    assert DEFAULT not in links
    assert links.count(FORK) >= 3


def test_a_configured_address_changes_the_landing_page_link(settings):
    settings.SOURCE_CODE_URL = FORK
    links = _repository_links(_page("index"))
    assert DEFAULT not in links
    assert links.count(FORK) >= 2  # footer + the "run your own" line


def test_a_bad_address_leaves_the_page_links_on_the_default(settings):
    settings.SOURCE_CODE_URL = "javascript:alert(1)"
    for name in ("about", "index"):
        html = _page(name)
        assert 'href="javascript:' not in html
        assert _repository_links(html).count(DEFAULT) >= 2
