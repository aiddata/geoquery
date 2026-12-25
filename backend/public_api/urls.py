from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from . import data_views, stats, views

app_name = "public_api"

# Passed to the schema view below so OpenAPI generation only ever
# traverses these routes, never the internal /api/* endpoints used by
# the frontend.
#
# NOTE: datasets/categories/ and datasets/coverage/ must be listed
# before datasets/<str:name>/, otherwise Django would match "categories"
# or "coverage" as a dataset name first. Same reason boundaries/autocomplete/
# and boundaries/presets/ must be listed before boundaries/<str:name>/.
api_urlpatterns = [
    path("datasets/", views.PublicDatasetListView.as_view(), name="dataset-list"),
    path(
        "datasets/categories/",
        views.PublicDatasetCategoryView.as_view(),
        name="dataset-categories",
    ),
    path(
        "datasets/coverage/",
        views.PublicDatasetCoverageView.as_view(),
        name="dataset-coverage",
    ),
    path("datasets/<str:name>/", views.PublicDatasetDetailView.as_view(), name="dataset-detail"),
    path(
        "datasets/<str:name>/resources/",
        data_views.DatasetResourcesView.as_view(),
        name="dataset-resources",
    ),
    path(
        "boundaries/autocomplete/",
        views.PublicBoundaryAutocompleteView.as_view(),
        name="boundary-autocomplete",
    ),
    path(
        "boundaries/presets/",
        views.PublicBoundaryPresetsView.as_view(),
        name="boundary-presets",
    ),
    path("boundaries/<str:name>/", views.PublicBoundaryDetailView.as_view(), name="boundary-detail"),
    path("available/", data_views.AvailableView.as_view(), name="available"),
    path("data/", data_views.DataView.as_view(), name="data"),
    path("citations/", data_views.CitationsView.as_view(), name="citations"),
    path("me/", data_views.MeView.as_view(), name="me"),
    path("requests/", data_views.RequestListView.as_view(), name="request-list"),
    path("requests/preview/", data_views.RequestPreviewView.as_view(), name="request-preview"),
    path("requests/<uuid:request_id>/", data_views.RequestDetailView.as_view(), name="request-detail"),
    path("stats/", stats.PublicStatsView.as_view(), name="stats"),
    path("stats/timeseries/", stats.PublicStatsTimeseriesView.as_view(), name="stats-timeseries"),
    path("stats/status/", stats.PublicStatsStatusView.as_view(), name="stats-status"),
]

urlpatterns = api_urlpatterns + [
    path(
        "schema/",
        SpectacularAPIView.as_view(patterns=api_urlpatterns),
        name="schema",
    ),
    path(
        "docs/",
        SpectacularSwaggerView.as_view(url_name="public_api:schema"),
        name="docs",
    ),
]
