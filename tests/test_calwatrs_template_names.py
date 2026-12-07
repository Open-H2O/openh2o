# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two CalWATRS report template names on a site seeded before they changed.

reporting migration 0009 renames a template still carrying an old name, matched
by its report type, and touches no other template.
"""

import importlib

import pytest

from reporting.models import ReportTemplate

migration = importlib.import_module("reporting.migrations.0009_calwatrs_template_names")

pytestmark = pytest.mark.django_db


def test_the_old_names_move_and_no_other_template_does():
    ReportTemplate.objects.filter(report_type__in=["calwatrs_a1", "calwatrs_a2"]).delete()
    direct = ReportTemplate.objects.create(name=migration.RENAMES["calwatrs_a1"][0], report_type="calwatrs_a1")
    storage = ReportTemplate.objects.create(name=migration.RENAMES["calwatrs_a2"][0], report_type="calwatrs_a2")
    own = ReportTemplate.objects.filter(report_type="gears_by_well").first() or ReportTemplate.objects.create(
        name="GEARS by well", report_type="gears_by_well")
    before = own.name

    assert migration.rename_templates(ReportTemplate) == 2

    direct.refresh_from_db()
    storage.refresh_from_db()
    own.refresh_from_db()
    assert direct.name == migration.RENAMES["calwatrs_a1"][1]
    assert storage.name == migration.RENAMES["calwatrs_a2"][1]
    assert "—" not in direct.name + storage.name
    assert own.name == before


# not wording: "Our diversions" stands for a name a site gave its own template; the test checks the migration leaves it.
def test_a_name_the_site_changed_is_kept():
    ReportTemplate.objects.filter(report_type="calwatrs_a1").delete()
    renamed = ReportTemplate.objects.create(name="Our diversions", report_type="calwatrs_a1")

    migration.rename_templates(ReportTemplate)

    renamed.refresh_from_db()
    assert renamed.name == "Our diversions"
