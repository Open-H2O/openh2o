"""A message above a page carries the mark of its own kind (templates/partials/_messages.html)."""

import pytest
from django.contrib.messages import constants
from django.contrib.messages.storage.base import Message
from django.template.loader import render_to_string


@pytest.mark.parametrize(
    ("level", "css_class"),
    [
        (constants.INFO, "alert-info"),
        (constants.SUCCESS, "alert-success"),
        (constants.WARNING, "alert-warning"),
        (constants.ERROR, "alert-error"),
    ],
)
def test_a_message_wears_its_own_kind(level, css_class):
    html = render_to_string("partials/_messages.html", {"messages": [Message(level, "x")]})
    assert f'class="{css_class}"' in html
