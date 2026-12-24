# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Figures as filed comparison is cached per running version.

An upgrade can change how figures are counted without changing a record, a
calculation request or a statement. The cached comparison must then be computed
again, or a water year page opened in the week before the upgrade keeps printing
the old counting while the account and use area pages beside it show the new.
"""
from unittest import mock

import pytest
from django.core.cache import cache
from django.test import override_settings

from accounting import statements
from accounting.models import PeriodStatement
from tests.factories import ReportingPeriodFactory

pytestmark = pytest.mark.django_db


@pytest.fixture
def period_with_statement():
    period = ReportingPeriodFactory()
    PeriodStatement.objects.create(period=period, kind="filed")
    cache.clear()
    yield period
    cache.clear()


def test_a_new_version_computes_the_comparison_again(period_with_statement):
    with mock.patch.object(statements, "moved_figures", side_effect=[["before upgrade"], ["after upgrade"]]) as moved:
        with override_settings(APP_VERSION="v3.4-2-g1c5f4b40"):
            assert statements.cached_comparison(period_with_statement) == ["before upgrade"]
            assert statements.cached_comparison(period_with_statement) == ["before upgrade"]
        with override_settings(APP_VERSION="v3.5"):
            assert statements.cached_comparison(period_with_statement) == ["after upgrade"]
    assert moved.call_count == 2


def test_the_same_version_reads_the_cache(period_with_statement):
    with mock.patch.object(statements, "moved_figures", side_effect=[["first"], ["second"]]) as moved:
        with override_settings(APP_VERSION="v3.5"):
            statements.cached_comparison(period_with_statement)
            assert statements.cached_comparison(period_with_statement) == ["first"]
    assert moved.call_count == 1
