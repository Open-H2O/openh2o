# SPDX-License-Identifier: AGPL-3.0-or-later
"""A diversion amount written Infinity or NaN is a row error, not a stopped import."""
import pytest

from surface.diversion_import import import_diversion_rows
from surface.models import DiversionRecord
from tests.factories import PointOfDiversionFactory


@pytest.mark.django_db
@pytest.mark.parametrize("written", ["Infinity", "-inf", "NaN"])
@pytest.mark.parametrize("column", ["acre_feet", "returned"])
def test_an_amount_that_is_not_a_figure_refuses_its_month_and_saves_the_rest(written, column):
    point = PointOfDiversionFactory()
    bad = {"date": "2031-10-05", "acre_feet": "10", "returned": "0", column: written}
    good = {"date": "2031-11-05", "acre_feet": "12", "returned": "0"}
    result = import_diversion_rows(list(bad), [bad, good], whole_file_point=point)
    assert [e["line"] for e in result["errors"]] == [2]
    assert [f"{r.month:%Y-%m} {r.volume_acre_feet}" for r in DiversionRecord.objects.all()] == [
        "2031-11 12.0000"
    ]
