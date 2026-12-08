# SPDX-License-Identifier: AGPL-3.0-or-later
"""The administration site never deletes a record the pages only void.

A record a person entered or imported is a ``CorrectableRecord``
(core/corrections.py). The site's pages void or correct it and it stays,
struck through, with who voided it and why. The administration site at
/admin/ keeps the same promise:

- it refuses to delete a ``CorrectableRecord`` row, through its own admin or
  the changelist's delete action;
- it refuses to delete any other object whose delete would remove one,
  following every foreign key that says ``on_delete=CASCADE`` (a meter with a
  reading, a water system with a production record). Django's own delete page
  asks permission only for related objects whose model has an admin, so
  without this a meter's delete would remove its readings silently;
- an inline whose rows are correctable, or whose rows' delete would remove
  one, shows no delete box, because an inline formset deletes its rows
  without asking about each.

An object whose delete removes no such row, such as a meter with no
readings, still deletes. Management commands are not the administration site
and are not covered: ``remove_demonstration`` deletes the demonstration's
records on purpose.

``KeepsRecordsAdminSite`` is the project's admin site (``core.apps.AdminConfig``
names it), and its ``register`` adds ``KeepsRecordsAdmin`` to every admin
registered on it, so a new ``admin.register`` cannot leave the rule out.
tests/test_admin_keeps_voided_records.py checks the rule through the real
admin pages.
"""
from functools import cache

from django.contrib import admin
from django.db import models


def is_correctable(model):
    from core.corrections import CorrectableRecord

    return issubclass(model, CorrectableRecord)


def _cascade_paths(model, seen=()):
    """Yield (correctable model, lookup back to ``model``) for every chain of
    on_delete=CASCADE foreign keys from ``model`` to a correctable model."""
    for rel in model._meta.related_objects:
        if rel.many_to_many or rel.on_delete is not models.CASCADE:
            continue
        child, field = rel.related_model, rel.field.name
        if is_correctable(child):
            yield child, field
        elif child not in seen:
            for target, lookup in _cascade_paths(child, seen + (model,)):
                yield target, f"{lookup}__{field}"


@cache
def cascade_paths(model):
    return tuple(_cascade_paths(model))


def correctable_models_reached(model):
    """The correctable models whose rows a delete of a ``model`` row can remove."""
    return {target for target, _ in cascade_paths(model)}


def holds_correctable_rows(obj):
    """Whether deleting ``obj`` would remove at least one correctable row."""
    return any(
        target._base_manager.filter(**{lookup: obj}).exists()
        for target, lookup in cascade_paths(type(obj))
    )


class KeepsRecordsAdmin:
    """Mixed into every ModelAdmin on the site; see the module docstring."""

    def has_delete_permission(self, request, obj=None):
        if is_correctable(self.model):
            return False
        if obj is not None and holds_correctable_rows(obj):
            return False
        return super().has_delete_permission(request, obj)

    def get_inline_instances(self, request, obj=None):
        inlines = super().get_inline_instances(request, obj)
        for inline in inlines:
            if is_correctable(inline.model) or cascade_paths(inline.model):
                inline.can_delete = False
        return inlines


class KeepsRecordsAdminSite(admin.AdminSite):
    def register(self, model_or_iterable, admin_class=None, **options):
        admin_class = admin_class or admin.ModelAdmin
        if not issubclass(admin_class, KeepsRecordsAdmin):
            admin_class = type(
                admin_class.__name__,
                (KeepsRecordsAdmin, admin_class),
                {"__module__": admin_class.__module__, "__qualname__": admin_class.__qualname__},
            )
        super().register(model_or_iterable, admin_class, **options)
