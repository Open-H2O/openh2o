"""The Add user form's role help names water years only on a site running accounting.

The Users page shows its water-year sentence under the same condition
(templates/core/users_list.html), so the two places say the same thing on every site.
"""

from core.forms import ROLE_HELP, ROLE_HELP_EVERY_SITE, UserCreateForm
from core.modules import ALL_MODULE_NAMES

# not wording: the module names a site without accounting leaves out.
NEEDS_ACCOUNTING = ("parcels", "accounting", "wells", "datasync", "surface", "recharge", "reporting")


def test_with_accounting_the_help_names_water_years(settings):
    settings.OPENH2O_MODULES = ALL_MODULE_NAMES
    help_text = UserCreateForm().fields["role"].help_text
    assert help_text == ROLE_HELP
    assert "water year" in help_text


def test_without_accounting_the_help_leaves_water_years_out(settings):
    settings.OPENH2O_MODULES = tuple(n for n in ALL_MODULE_NAMES if n not in NEEDS_ACCOUNTING)
    help_text = UserCreateForm().fields["role"].help_text
    assert help_text == ROLE_HELP_EVERY_SITE
    assert "water year" not in help_text
    assert "Administrators" in help_text
