"""A calculation that is waiting or running shows a turning spinner beside its line, and the
status block's own polls every 3 seconds do not flash the loading bar across the top of the page.

Before this, the only sign of a running calculation was the thin bar at the top of the window,
which every poll swept across and back, once every 3 seconds, for the whole run.
"""
from datetime import datetime
from pathlib import Path

import pytest

from tests.test_run_from_screen import (  # noqa: F401  (fixtures)
    LOS_ANGELES,
    _client,
    _request,
    _status_url,
    a_live_worker,
    operator,
)
from tests.test_run_accounting import world  # noqa: F401  (fixture)

BASE = Path(__file__).resolve().parent.parent / "templates" / "base.html"


def _status_html(period, operator):  # noqa: F811
    return _client(operator).get(_status_url(period)).content.decode()


def test_a_running_calculation_shows_a_spinner(world, operator):  # noqa: F811
    _request(
        world.period,
        status="running",
        months=[f"2024-{m:02d}" for m in range(1, 13)],
        months_done=4,
        started_at=datetime(2026, 12, 1, 17, 18, tzinfo=LOS_ANGELES),
    )
    with a_live_worker():
        html = _status_html(world.period, operator)
    assert 'class="spinner-sm"' in html
    assert "month 5 of 12" in html


def test_a_waiting_calculation_shows_a_spinner(world, operator):  # noqa: F811
    _request(world.period, status="queued")
    assert 'class="spinner-sm"' in _status_html(world.period, operator)


@pytest.mark.parametrize("status", ["succeeded", "finished_with_notes", "failed"])
def test_a_finished_calculation_shows_no_spinner(world, operator, status):  # noqa: F811
    _request(
        world.period,
        status=status,
        outcome="Calculated 2 months.",
        started_at=datetime(2026, 12, 1, 17, 18, tzinfo=LOS_ANGELES),
        finished_at=datetime(2026, 12, 1, 17, 19, tzinfo=LOS_ANGELES),
    )
    assert "spinner-sm" not in _status_html(world.period, operator)


def test_the_loading_bar_leaves_out_a_request_that_polls():
    """The bar's handler asks whether the element that sent the request polls (an
    hx-trigger of "every ...") and does nothing for it."""
    source = BASE.read_text()
    handler = source[source.index("// HTMX loading bar"):source.index("// Toast notification system")]
    assert "hx-trigger" in handler
    assert "every " in handler
