# SPDX-License-Identifier: AGPL-3.0-or-later
"""URL routes for the recharge app."""
from django.urls import path

from recharge import flood_views, views

app_name = "recharge"

urlpatterns = [
    path("", views.recharge_sites_list, name="list"),
    path("<int:pk>/", views.recharge_site_detail, name="detail"),
    path("<int:pk>/events/add/", views.recharge_event_create, name="event_create"),
    path("<int:pk>/account/", views.recharge_site_account, name="site_account"),
    path("<int:pk>/zone/", views.recharge_site_zone, name="site_zone"),
    path("<int:pk>/events/<int:event_pk>/edit/", views.recharge_event_edit, name="event_edit"),
    path("sites/geojson/", views.recharge_sites_geojson, name="sites_geojson"),
    path("flood/", flood_views.flood_list, name="flood_list"),
    path("flood/add/", flood_views.flood_add, name="flood_add"),
    path("flood/<int:pk>/", flood_views.flood_detail, name="flood_detail"),
    path("flood/<int:pk>/edit/", flood_views.flood_edit, name="flood_edit"),
    path("flood/<int:pk>/sheet/", flood_views.flood_sheet, name="flood_sheet"),
    path(
        "flood/<int:pk>/sent/<str:report>/<str:recipient>/",
        flood_views.flood_sent_edit,
        name="flood_sent_edit",
    ),
    path("flood/<int:pk>/points/add/", flood_views.flood_point_add, name="flood_point_add"),
    path(
        "flood/<int:pk>/points/<int:row_pk>/edit/",
        flood_views.flood_point_edit,
        name="flood_point_edit",
    ),
    path(
        "flood/<int:pk>/points/<int:row_pk>/remove/",
        flood_views.flood_point_remove,
        name="flood_point_remove",
    ),
    path("flood/<int:pk>/parcels/add/", flood_views.flood_parcel_add, name="flood_parcel_add"),
    path(
        "flood/<int:pk>/parcels/<int:row_pk>/edit/",
        flood_views.flood_parcel_edit,
        name="flood_parcel_edit",
    ),
    path(
        "flood/<int:pk>/parcels/<int:row_pk>/remove/",
        flood_views.flood_parcel_remove,
        name="flood_parcel_remove",
    ),
    path(
        "flood/<int:pk>/estimates/add/",
        flood_views.flood_estimate_add,
        name="flood_estimate_add",
    ),
    path("flood/<int:pk>/files/add/", flood_views.flood_file_add, name="flood_file_add"),
    path(
        "flood/<int:pk>/files/<int:file_pk>/",
        flood_views.flood_file_download,
        name="flood_file_download",
    ),
]
