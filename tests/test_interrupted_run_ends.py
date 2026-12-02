# SPDX-License-Identifier: AGPL-3.0-or-later
"""A calculation whose worker died (a restart or an upgrade during the run) ends itself.

The worker holds a Postgres advisory lock for as long as it runs, and the lock
goes with its database session when the process dies. The request row does not:
before this, a run interrupted by a restart read "running" for good, the card
polled "month 8 of 12" forever and the second-press rule refused every new
press. A running row with no lock held now ends as failed, naming the month it
stopped at, wherever it is read: the status block, a new press and the worker's
own queue.
"""
from datetime import datetime

import pytest

from accounting.engine_run import create_request, run_queue
from accounting.models import CalculationRequest
from tests.test_run_from_screen import (  # noqa: F401  (fixtures)
    LOS_ANGELES,
    _calculate_url,
    _client,
    _request,
    _status_url,
    a_live_worker,
    operator,
)
from tests.test_run_accounting import world  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db

# Default wording, approved by the maintainer on 2026-12-01. To change the wording, update this test in the same commit.
STOPPED_AT_FEBRUARY = (
    "The calculation stopped at February 2024 without finishing, probably because "
    "the server restarted. The month before, January 2024, stays as calculated. "
    "Run the calculation again."
)


def _interrupted(period):
    """A run that committed January of three months, then lost its worker."""
    return _request(
        period,
        status="running",
        months=["2024-01", "2024-02", "2024-03"],
        months_done=1,
        started_at=datetime(2026, 12, 1, 17, 58, tzinfo=LOS_ANGELES),
    )


def test_the_status_block_ends_a_run_no_worker_is_running(world, operator):  # noqa: F811
    stuck = _interrupted(world.period)

    html = _client(operator).get(_status_url(world.period)).content.decode()

    stuck.refresh_from_db()
    assert stuck.status == "failed"
    assert stuck.finished_at is not None
    assert stuck.outcome == STOPPED_AT_FEBRUARY
    assert stuck.error_detail  # what the administrator reads on Site Health
    assert STOPPED_AT_FEBRUARY in html
    assert "hx-trigger" not in html  # nothing left to poll


def test_after_the_card_ends_it_the_next_press_runs(world, operator):  # noqa: F811
    stuck = _interrupted(world.period)
    client = _client(operator)
    client.get(_status_url(world.period))

    client.post(_calculate_url(world.period))

    fresh = CalculationRequest.objects.exclude(pk=stuck.pk).get()
    assert fresh.status == "succeeded"
    assert fresh.months_done == 3


def test_a_press_ends_a_run_no_worker_is_running_and_starts_a_new_one(world, operator):  # noqa: F811
    stuck = _interrupted(world.period)

    _client(operator).post(_calculate_url(world.period))

    stuck.refresh_from_db()
    assert stuck.status == "failed"
    assert "February 2024" in stuck.outcome
    fresh = CalculationRequest.objects.exclude(pk=stuck.pk).get()
    assert fresh.status == "succeeded"


def test_the_queue_ends_a_run_its_worker_left_running(world):  # noqa: F811
    stuck = _interrupted(world.period)
    waiting = create_request("command", months=["2024-01"])

    assert run_queue() == [waiting.pk]

    stuck.refresh_from_db()
    waiting.refresh_from_db()
    assert stuck.status == "failed"
    assert "February 2024" in stuck.outcome
    assert waiting.status == "succeeded"


def test_a_press_starts_a_request_left_waiting_when_no_worker_is_running(world, operator):  # noqa: F811
    left = _request(world.period, status="queued", months=["2024-01"])

    _client(operator).post(_calculate_url(world.period))

    left.refresh_from_db()
    assert left.status == "succeeded"
    assert list(CalculationRequest.objects.all()) == [left]  # no second request


def test_a_run_whose_worker_holds_the_lock_is_left_alone(world, operator):  # noqa: F811
    running = _interrupted(world.period)

    with a_live_worker():
        client = _client(operator)
        html = client.get(_status_url(world.period)).content.decode()
        client.post(_calculate_url(world.period))

    running.refresh_from_db()
    assert running.status == "running"
    assert running.finished_at is None
    assert "month 2 of 3" in html
    assert list(CalculationRequest.objects.all()) == [running]


def test_a_run_stopped_at_its_first_month_names_no_month_before(world, operator):  # noqa: F811
    stuck = _interrupted(world.period)
    stuck.months_done = 0
    stuck.save(update_fields=["months_done"])

    _client(operator).get(_status_url(world.period))

    stuck.refresh_from_db()
    assert stuck.outcome.startswith("The calculation stopped at January 2024 without finishing")
    assert "stay" not in stuck.outcome
