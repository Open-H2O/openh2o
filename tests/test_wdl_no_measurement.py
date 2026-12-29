# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Water Data Library visit with no reading is a visit, not a bad record.

DWR's periodic groundwater measurements keep a row for every field visit. When
the crew cannot take a reading, the row has no depth (`gse_gwe` empty) and says
why: `wlm_qa_desc` "No measurement" and a reason in `wlm_qa_detail` such as
"Tape hung up", "Dry well" or "Pumping". The adapter used to ask only for the
depth, so such a row parsed as a reading with no value, `validate` rejected it,
and a night whose only new rows were visits like this ended PARTIAL ("fetched
but 0 staged") every night, with nothing saying why.

The visit is now set aside with its date and reason and printed in the sync
output, and it does not count as a fetched record. An empty depth WITHOUT the
"No measurement" code is still a rejected record, so a real change in DWR's
format still shows as PARTIAL.

The two rows below are the real rows that caused it: Merced Subbasin wells
370000N1200000W001 and 370000N1200000W002, visited 2026-10-15.
"""

from datetime import date
from io import StringIO
from types import SimpleNamespace

import pytest
from django.contrib.gis.geos import Point
from django.core.management import call_command

from datasync.adapters.dwr_wdl import DWRWDLAdapter
from datasync.models import DataSource, DataSyncLog, MonitoredStation

VISIT_TAPE = {
    "site_code": "370000N1200000W002",
    "msmt_date": "2026-10-15T12:00:00",
    "gse_gwe": None,
    "wlm_qa_desc": "No measurement",
    "wlm_qa_detail": "Tape hung up",
    "msmt_cmt": None,
}
VISIT_DRY = {
    "site_code": "370000N1200000W001",
    "msmt_date": "2025-10-15T12:00:00",
    "gse_gwe": None,
    "wlm_qa_desc": "No measurement",
    "wlm_qa_detail": "Special/Other",
    "msmt_cmt": "Apparently dry. Well went dry immediately after operated.",
}
GOOD = {
    "site_code": "370000N1200000W002",
    "msmt_date": "2025-03-07T08:52:00",
    "gse_gwe": "65.500",
    "wlm_qa_desc": "Good",
    "wlm_qa_detail": None,
    "msmt_cmt": None,
}
EMPTY_WITHOUT_REASON = {
    "site_code": "370000N1200000W002",
    "msmt_date": "2026-11-01T12:00:00",
    "gse_gwe": None,
    "wlm_qa_desc": None,
    "wlm_qa_detail": None,
    "msmt_cmt": None,
}


def _payload(*rows):
    return {"result": {"records": list(rows)}}


class TestParse:
    def test_a_visit_with_no_measurement_is_not_a_record(self):
        adapter = DWRWDLAdapter()
        records = adapter.parse(_payload(VISIT_TAPE, GOOD))

        assert [r["value"] for r in records] == [65.5]
        assert len(adapter.no_measurement_visits) == 1
        visit = adapter.no_measurement_visits[0]
        assert visit["station_id"] == "370000N1200000W002"
        assert visit["observation_date"] == "2026-10-15T12:00:00"
        assert visit["reason"] == "Tape hung up"

    def test_the_field_comment_is_kept_with_the_visit(self):
        adapter = DWRWDLAdapter()
        adapter.parse(_payload(VISIT_DRY))

        assert adapter.no_measurement_visits[0]["comment"] == VISIT_DRY["msmt_cmt"]
        assert adapter.no_measurement_visits[0]["reason"] == "Special/Other"

    def test_an_empty_depth_without_the_code_is_still_rejected(self):
        adapter = DWRWDLAdapter()
        records = adapter.parse(_payload(EMPTY_WITHOUT_REASON))
        valid, rejected = adapter.validate(records)

        assert adapter.no_measurement_visits == []
        assert len(records) == 1
        assert valid == []
        assert rejected[0]["rejection_reason"] == "null value"

    def test_each_parse_starts_a_fresh_list(self):
        adapter = DWRWDLAdapter()
        adapter.parse(_payload(VISIT_TAPE))
        adapter.parse(_payload(GOOD))

        assert adapter.no_measurement_visits == []


def test_fetch_asks_for_the_reason_columns():
    adapter = DWRWDLAdapter()
    captured = {}

    def fake_request(method, url, **kwargs):
        captured["sql"] = kwargs["params"]["sql"]
        return SimpleNamespace(json=lambda: _payload())

    adapter._request = fake_request
    adapter.fetch(
        SimpleNamespace(external_station_id="370000N1200000W002"),
        date(2026, 5, 3),
        date(2026, 12, 29),
    )

    for column in ("gse_gwe", "wlm_qa_desc", "wlm_qa_detail", "msmt_cmt"):
        assert column in captured["sql"]


@pytest.mark.django_db
class TestNightlySync:
    @pytest.fixture
    def station(self, settings):
        settings.DATASYNC_MOCK_MODE = False
        src, _ = DataSource.objects.get_or_create(
            code="dwr_wdl", defaults={"name": "DWR Water Data Library"}
        )
        src.is_active = True
        src.save()
        return MonitoredStation.objects.create(
            data_source=src,
            external_station_id="370000N1200000W002",
            station_name="Well #16",
            location=Point(-120.0, 37.0, srid=4326),
            is_active=True,
        )

    def _sync(self, monkeypatch, *rows):
        monkeypatch.setattr(
            DWRWDLAdapter,
            "_request",
            lambda self, method, url, **kw: SimpleNamespace(json=lambda: _payload(*rows)),
        )
        out = StringIO()
        call_command("sync_source", "dwr_wdl", stdout=out)
        log = DataSyncLog.objects.filter(data_source__code="dwr_wdl").latest("started_at")
        return log, out.getvalue()

    def test_a_night_of_only_visits_is_a_success_and_names_each_visit(
        self, station, monkeypatch
    ):
        log, output = self._sync(monkeypatch, VISIT_TAPE)

        assert log.status == "success"
        assert log.records_fetched == 0
        assert "2026-10-15" in output
        assert "Tape hung up" in output
        assert "1 visit" in output

    def test_an_empty_depth_without_the_code_still_makes_the_night_partial(
        self, station, monkeypatch
    ):
        log, _ = self._sync(monkeypatch, EMPTY_WITHOUT_REASON)

        assert log.status == "partial"
        assert log.records_fetched == 1
        assert log.records_staged == 0
